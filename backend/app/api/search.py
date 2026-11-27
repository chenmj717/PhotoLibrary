"""Embedding build jobs, semantic search and similar-photo API (phase 1).

The heavy CLIP work never happens on the request thread: POST creates a job
that a daemon thread processes (progress is polled by the UI). Semantic search
encodes one text query and scores it against a versioned numpy cache; similar
photos only need stored vectors. Unit tests monkeypatch the tagger and the
job starter, so no model/network is touched by the test suite.
"""

import copy
import logging
import threading
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Literal, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, PositiveInt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.logical_photos import build_logical_photo_item, logical_photo_rows
from app.core.database import get_db
from app.models.logical_photo import LogicalPhoto
from app.schemas.photo import PhotoListItem
from app.services import embeddings


router = APIRouter(tags=["search"])
logger = logging.getLogger(__name__)

MAX_RECENT_JOBS = 20
JOBS_QUEUED = "queued"
JOBS_RUNNING = "running"
JOBS_DONE = "done"
JOBS_FAILED = "failed"

_JOBS_LOCK = threading.Lock()
_JOBS: "OrderedDict[str, dict]" = OrderedDict()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _short_error(prefix: str, error: Exception) -> str:
    message = f"{type(error).__name__}: {error}"
    if len(message) > 160:
        message = message[:157] + "..."
    return f"{prefix}{message}"


def _register_job(job: dict) -> None:
    with _JOBS_LOCK:
        _JOBS[job["job_id"]] = job
        while len(_JOBS) > MAX_RECENT_JOBS:
            _JOBS.popitem(last=False)


def _snapshot_job(job_id: str) -> Optional[dict]:
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        return copy.deepcopy(job) if job is not None else None


def _update_job(job_id: str, **fields: object) -> None:
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if job is not None:
            job.update(fields)


def _list_jobs() -> list:
    with _JOBS_LOCK:
        return [copy.deepcopy(job) for job in reversed(_JOBS.values())]


def _clear_embedding_jobs() -> None:
    with _JOBS_LOCK:
        _JOBS.clear()


def _ensure_model_ready() -> None:
    reason = embeddings.model_unavailable_reason()
    if reason is not None:
        raise HTTPException(status_code=409, detail=reason)


# ---------------------------------------------------------------------------
# Public JSON shapes
# ---------------------------------------------------------------------------


class EmbeddingBuildRequest(BaseModel):
    scope: Literal["missing", "all"] = "missing"
    logical_photo_ids: list[PositiveInt] = Field(
        default_factory=list, max_length=5000
    )


class EmbeddingBuildQueued(BaseModel):
    job_id: str


class EmbeddingJob(BaseModel):
    job_id: str
    status: str
    stage: str
    processed: int
    total: int
    errors: int
    error: Optional[str]
    created_at: datetime
    finished_at: Optional[datetime]


class EmbeddingJobList(BaseModel):
    items: list[EmbeddingJob]


class EmbeddingStatusResponse(BaseModel):
    model_name: str
    model_installed: bool
    runtime_available: bool
    total_logical_photos: int
    embedded: int
    missing: int
    dim: int
    index_version: str
    cache_dir: str
    estimated_memory_bytes: int


class ScoredLogicalPhotoItem(BaseModel):
    logical_photo_id: int
    score: float
    representative: PhotoListItem


class SemanticSearchResponse(BaseModel):
    query: str
    items: list[ScoredLogicalPhotoItem]
    total: int


class SimilarPhotosResponse(BaseModel):
    logical_photo_id: int
    items: list[ScoredLogicalPhotoItem]
    total: int


# ---------------------------------------------------------------------------
# Embedding build job
# ---------------------------------------------------------------------------


def _new_job(job_id: str, scope: str, logical_photo_ids) -> dict:
    return {
        "job_id": job_id,
        "status": JOBS_QUEUED,
        "stage": "queued",
        "processed": 0,
        "total": 0,
        "errors": 0,
        "error": None,
        "created_at": _utc_now(),
        "finished_at": None,
        # Internal inputs; the API response model ignores them.
        "scope": scope,
        "logical_photo_ids": list(logical_photo_ids or []),
    }


def _run_embedding_job(job_id: str) -> None:
    job = _snapshot_job(job_id)
    if job is None:
        return

    def progress(processed: int, total: int, result) -> None:
        _update_job(
            job_id,
            processed=int(getattr(result, "processed", processed)),
            total=int(total),
            errors=int(getattr(result, "errors", 0)),
        )

    try:
        _update_job(job_id, status=JOBS_RUNNING, stage="running")
        result = embeddings.build_embeddings(
            scope=job["scope"],
            logical_photo_ids=job.get("logical_photo_ids") or None,
            progress=progress,
        )
        _update_job(
            job_id,
            status=JOBS_DONE,
            stage=JOBS_DONE,
            processed=int(getattr(result, "processed", 0)),
            total=int(getattr(result, "total", 0)),
            errors=int(getattr(result, "errors", 0)),
            finished_at=_utc_now(),
        )
    except Exception as error:  # noqa: BLE001 - job failure stays isolated
        logger.exception("嵌入构建任务失败: %s", job_id)
        _update_job(
            job_id,
            status=JOBS_FAILED,
            stage=JOBS_FAILED,
            error=_short_error("嵌入构建失败：", error),
            finished_at=_utc_now(),
        )


def _start_embedding_job(job_id: str) -> None:
    threading.Thread(
        target=_run_embedding_job,
        args=(job_id,),
        name=f"embedding-build-{job_id[:8]}",
        daemon=True,
    ).start()


@router.post("/api/embeddings/build", response_model=EmbeddingBuildQueued)
def start_embedding_build(
    payload: EmbeddingBuildRequest,
) -> EmbeddingBuildQueued:
    """Queue a resumable embedding build (missing / all, optional id subset)."""
    _ensure_model_ready()
    job_id = uuid4().hex
    _register_job(
        _new_job(job_id, payload.scope, payload.logical_photo_ids or [])
    )
    _start_embedding_job(job_id)
    return EmbeddingBuildQueued(job_id=job_id)


@router.get("/api/embeddings/jobs/{job_id}", response_model=EmbeddingJob)
def get_embedding_job(job_id: str) -> EmbeddingJob:
    job = _snapshot_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="嵌入任务不存在")
    return EmbeddingJob.model_validate(job)


@router.get("/api/embeddings/jobs", response_model=EmbeddingJobList)
def list_embedding_jobs() -> EmbeddingJobList:
    return EmbeddingJobList(
        items=[EmbeddingJob.model_validate(job) for job in _list_jobs()]
    )


@router.get("/api/embeddings/status", response_model=EmbeddingStatusResponse)
def get_embedding_status(
    db: Session = Depends(get_db),
) -> EmbeddingStatusResponse:
    return EmbeddingStatusResponse(**embeddings.embedding_status(db))


# ---------------------------------------------------------------------------
# Scored result assembly
# ---------------------------------------------------------------------------


def _scored_items(db: Session, scored) -> list:
    ids = [logical_photo_id for logical_photo_id, _score in scored]
    if not ids:
        return []
    rows = logical_photo_rows(
        db,
        page=1,
        page_size=len(ids),
        id_subquery=select(LogicalPhoto.id).where(LogicalPhoto.id.in_(ids)),
    )
    by_id = {}
    for row in rows:
        item = build_logical_photo_item(*row)
        by_id[item.id] = item
    return [
        ScoredLogicalPhotoItem(
            logical_photo_id=int(logical_photo_id),
            score=round(float(score), 6),
            representative=by_id[int(logical_photo_id)].representative,
        )
        for logical_photo_id, score in scored
        if int(logical_photo_id) in by_id
    ]


# ---------------------------------------------------------------------------
# Semantic search and similar photos
# ---------------------------------------------------------------------------


@router.get("/api/search/semantic", response_model=SemanticSearchResponse)
def semantic_search(
    q: str = Query(..., min_length=1, max_length=200),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> SemanticSearchResponse:
    """Text-to-image semantic search over the cached CLIP embedding index."""
    query = q.strip()
    if not query:
        raise HTTPException(status_code=422, detail="搜索词不能为空")
    _ensure_model_ready()
    try:
        scored, total = embeddings.semantic_search(db, query, limit=limit)
    except embeddings.EmbeddingError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except Exception as error:  # noqa: BLE001 - surface a clear Chinese error
        logger.exception("语义搜索失败")
        raise HTTPException(
            status_code=500,
            detail=f"语义搜索失败：{type(error).__name__}",
        ) from error
    return SemanticSearchResponse(
        query=query,
        items=_scored_items(db, scored),
        total=int(total),
    )


@router.get(
    "/api/logical-photos/{logical_photo_id}/similar",
    response_model=SimilarPhotosResponse,
)
def list_similar_logical_photos(
    logical_photo_id: int,
    limit: int = Query(24, ge=1, le=200),
    db: Session = Depends(get_db),
) -> SimilarPhotosResponse:
    """Cosine-similar Logical Photos of one embedded photo (itself excluded)."""
    if db.get(LogicalPhoto, logical_photo_id) is None:
        raise HTTPException(status_code=404, detail="Logical Photo 不存在")
    try:
        scored, total = embeddings.similar_logical_photos(
            db, logical_photo_id, limit=limit
        )
    except embeddings.NoEmbeddingError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except embeddings.EmbeddingError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except Exception as error:  # noqa: BLE001 - surface a clear Chinese error
        logger.exception("相似照片检索失败")
        raise HTTPException(
            status_code=500,
            detail=f"相似照片检索失败：{type(error).__name__}",
        ) from error
    return SimilarPhotosResponse(
        logical_photo_id=int(logical_photo_id),
        items=_scored_items(db, scored),
        total=int(total),
    )
