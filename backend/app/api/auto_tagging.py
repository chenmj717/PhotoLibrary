"""Local auto-tagging API: model management, background runs, suggestions."""

import copy
import logging
import threading
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.api.tags import get_or_create_tag
from app.core.database import get_db
from app.models.auto_tagging import PhotoTagSuggestion
from app.models.tag import LogicalPhotoTag
from app.schemas.auto_tagging import (
    AutoTagRunJob,
    AutoTagRunJobListResponse,
    AutoTagRunQueuedResponse,
    AutoTagRunRequest,
    AutoTaggingStatusResponse,
    ModelDownloadJob,
    ModelDownloadJobListResponse,
    ModelDownloadQueuedResponse,
    SuggestionAcceptResponse,
    SuggestionListItem,
    SuggestionListResponse,
    SuggestionRejectResponse,
    SuggestionSelectionRequest,
)
from app.services import auto_tagging as tagger_service


router = APIRouter(prefix="/api/auto-tagging", tags=["auto-tagging"])
logger = logging.getLogger(__name__)

MAX_RECENT_JOBS = 20
JOB_QUEUED = "queued"
JOB_RUNNING = "running"
JOB_DONE = "done"
JOB_FAILED = "failed"

_DOWNLOAD_LOCK = threading.Lock()
_DOWNLOAD_JOBS: "OrderedDict[str, dict]" = OrderedDict()
_RUN_LOCK = threading.Lock()
_RUN_JOBS: "OrderedDict[str, dict]" = OrderedDict()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _short_error(prefix: str, error: Exception) -> str:
    message = f"{type(error).__name__}: {error}"
    if len(message) > 160:
        message = message[:157] + "..."
    return f"{prefix}{message}"


# ---------------------------------------------------------------------------
# Small thread-safe job registries (download + run), max 20 recent each
# ---------------------------------------------------------------------------


def _register_job(registry: dict, lock, job: dict) -> None:
    with lock:
        registry[job["job_id"]] = job
        while len(registry) > MAX_RECENT_JOBS:
            registry.popitem(last=False)


def _snapshot_job(registry: dict, lock, job_id: str) -> Optional[dict]:
    with lock:
        job = registry.get(job_id)
        return copy.deepcopy(job) if job is not None else None


def _update_job(registry: dict, lock, job_id: str, **fields: object) -> None:
    with lock:
        job = registry.get(job_id)
        if job is not None:
            job.update(fields)


def _list_jobs(registry: dict, lock) -> list:
    with lock:
        return [copy.deepcopy(job) for job in reversed(registry.values())]


def _clear_auto_tag_jobs() -> None:
    with _DOWNLOAD_LOCK:
        _DOWNLOAD_JOBS.clear()
    with _RUN_LOCK:
        _RUN_JOBS.clear()


# ---------------------------------------------------------------------------
# Model download jobs
# ---------------------------------------------------------------------------


def _new_download_job(job_id: str) -> dict:
    return {
        "job_id": job_id,
        "status": JOB_QUEUED,
        "stage": "queued",
        "downloaded_bytes": 0,
        "total_bytes": 0,
        "file": None,
        "error": None,
        "created_at": _utc_now(),
        "finished_at": None,
    }


def _run_model_download_job(job_id: str) -> None:
    job = _snapshot_job(_DOWNLOAD_JOBS, _DOWNLOAD_LOCK, job_id)
    if job is None:
        return

    def progress(downloaded_bytes: int, total_bytes: int, file_name: str) -> None:
        _update_job(
            _DOWNLOAD_JOBS,
            _DOWNLOAD_LOCK,
            job_id,
            downloaded_bytes=downloaded_bytes,
            total_bytes=total_bytes,
            file=file_name,
        )

    try:
        _update_job(
            _DOWNLOAD_JOBS, _DOWNLOAD_LOCK, job_id,
            status=JOB_RUNNING, stage="downloading",
        )
        tagger_service.download_model(progress)
        _update_job(
            _DOWNLOAD_JOBS,
            _DOWNLOAD_LOCK,
            job_id,
            status=JOB_DONE,
            stage=JOB_DONE,
            file=None,
            finished_at=_utc_now(),
        )
    except Exception as error:  # noqa: BLE001 - job failure must stay isolated
        logger.exception("模型下载失败: %s", job_id)
        _update_job(
            _DOWNLOAD_JOBS,
            _DOWNLOAD_LOCK,
            job_id,
            status=JOB_FAILED,
            stage=JOB_FAILED,
            error=_short_error("模型下载失败：", error),
            finished_at=_utc_now(),
        )


def _start_model_download_job(job_id: str) -> None:
    threading.Thread(
        target=_run_model_download_job,
        args=(job_id,),
        name=f"auto-tag-download-{job_id[:8]}",
        daemon=True,
    ).start()


# ---------------------------------------------------------------------------
# Auto-tagging run jobs
# ---------------------------------------------------------------------------


def _new_run_job(
    job_id: str,
    scope: str,
    threshold: float,
    logical_photo_ids,
) -> dict:
    return {
        "job_id": job_id,
        "status": JOB_QUEUED,
        "stage": "queued",
        "scope": scope,
        "threshold": threshold,
        "processed": 0,
        "total": 0,
        "suggestions": 0,
        "errors": 0,
        "error": None,
        "created_at": _utc_now(),
        "finished_at": None,
        # Internal input; API response models ignore it.
        "logical_photo_ids": logical_photo_ids,
    }


def _run_auto_tagging_job(job_id: str) -> None:
    job = _snapshot_job(_RUN_JOBS, _RUN_LOCK, job_id)
    if job is None:
        return

    def progress(processed: int, total: int, result) -> None:
        _update_job(
            _RUN_JOBS,
            _RUN_LOCK,
            job_id,
            processed=getattr(result, "processed", 0),
            total=total,
            suggestions=getattr(result, "suggestions", 0),
            errors=getattr(result, "errors", 0),
        )

    try:
        _update_job(
            _RUN_JOBS, _RUN_LOCK, job_id,
            status=JOB_RUNNING, stage="running",
        )
        result = tagger_service.run_auto_tagging(
            scope=job["scope"],
            logical_photo_ids=job.get("logical_photo_ids"),
            threshold=job["threshold"],
            progress=progress,
        )
        _update_job(
            _RUN_JOBS,
            _RUN_LOCK,
            job_id,
            status=JOB_DONE,
            stage=JOB_DONE,
            processed=getattr(result, "processed", 0),
            total=getattr(result, "total", 0),
            suggestions=getattr(result, "suggestions", 0),
            errors=getattr(result, "errors", 0),
            finished_at=_utc_now(),
        )
    except Exception as error:  # noqa: BLE001 - job failure must stay isolated
        logger.exception("自动标签任务失败: %s", job_id)
        _update_job(
            _RUN_JOBS,
            _RUN_LOCK,
            job_id,
            status=JOB_FAILED,
            stage=JOB_FAILED,
            error=_short_error("自动标签任务失败：", error),
            finished_at=_utc_now(),
        )


def _start_auto_tagging_job(job_id: str) -> None:
    threading.Thread(
        target=_run_auto_tagging_job,
        args=(job_id,),
        name=f"auto-tag-run-{job_id[:8]}",
        daemon=True,
    ).start()


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.get("/status", response_model=AutoTaggingStatusResponse)
def get_auto_tagging_status(
    db: Session = Depends(get_db),
) -> AutoTaggingStatusResponse:
    return AutoTaggingStatusResponse(**tagger_service.model_status(db))


@router.post(
    "/model/download", response_model=ModelDownloadQueuedResponse
)
def start_model_download() -> ModelDownloadQueuedResponse:
    job_id = uuid4().hex
    _register_job(_DOWNLOAD_JOBS, _DOWNLOAD_LOCK, _new_download_job(job_id))
    _start_model_download_job(job_id)
    return ModelDownloadQueuedResponse(job_id=job_id, status=JOB_QUEUED)


@router.get(
    "/model/jobs/{job_id}", response_model=ModelDownloadJob
)
def get_model_download_job(job_id: str) -> ModelDownloadJob:
    job = _snapshot_job(_DOWNLOAD_JOBS, _DOWNLOAD_LOCK, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="下载任务不存在")
    return ModelDownloadJob.model_validate(job)


@router.get(
    "/model/jobs", response_model=ModelDownloadJobListResponse
)
def list_model_download_jobs() -> ModelDownloadJobListResponse:
    return ModelDownloadJobListResponse(
        items=[
            ModelDownloadJob.model_validate(job)
            for job in _list_jobs(_DOWNLOAD_JOBS, _DOWNLOAD_LOCK)
        ]
    )


@router.post("/run", response_model=AutoTagRunQueuedResponse)
def start_auto_tagging_run(
    payload: AutoTagRunRequest,
) -> AutoTagRunQueuedResponse:
    """Queue one background tagging batch (validated before starting)."""
    if payload.scope not in {"unprocessed", "all", "selected"}:
        raise HTTPException(
            status_code=422,
            detail="scope 必须是 unprocessed / all / selected",
        )
    if payload.scope == "selected" and not payload.logical_photo_ids:
        raise HTTPException(
            status_code=422, detail="selected 模式需要 logical_photo_ids"
        )
    if not tagger_service.model_installed():
        raise HTTPException(status_code=409, detail="模型未安装")
    if not tagger_service.runtime_available():
        raise HTTPException(status_code=409, detail="推理依赖不可用")
    job_id = uuid4().hex
    _register_job(
        _RUN_JOBS,
        _RUN_LOCK,
        _new_run_job(
            job_id,
            payload.scope,
            payload.threshold,
            list(payload.logical_photo_ids or []),
        ),
    )
    _start_auto_tagging_job(job_id)
    return AutoTagRunQueuedResponse(job_id=job_id, status=JOB_QUEUED)


@router.get("/jobs/{job_id}", response_model=AutoTagRunJob)
def get_auto_tagging_job(job_id: str) -> AutoTagRunJob:
    job = _snapshot_job(_RUN_JOBS, _RUN_LOCK, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return AutoTagRunJob.model_validate(job)


@router.get("/jobs", response_model=AutoTagRunJobListResponse)
def list_auto_tagging_jobs() -> AutoTagRunJobListResponse:
    return AutoTagRunJobListResponse(
        items=[
            AutoTagRunJob.model_validate(job)
            for job in _list_jobs(_RUN_JOBS, _RUN_LOCK)
        ]
    )


@router.get("/suggestions", response_model=SuggestionListResponse)
def list_suggestions(
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> SuggestionListResponse:
    """Grouped pending suggestions: count and average confidence per label."""
    count_expression = func.count(
        func.distinct(PhotoTagSuggestion.logical_photo_id)
    )
    rows = db.execute(
        select(
            PhotoTagSuggestion.name,
            count_expression,
            func.avg(PhotoTagSuggestion.confidence),
        )
        .where(PhotoTagSuggestion.status == "suggested")
        .group_by(PhotoTagSuggestion.name)
        .order_by(count_expression.desc(), PhotoTagSuggestion.name)
        .limit(limit)
    ).all()
    total = (
        db.scalar(
            select(func.count(func.distinct(PhotoTagSuggestion.name))).where(
                PhotoTagSuggestion.status == "suggested"
            )
        )
        or 0
    )
    pending_photos = (
        db.scalar(
            select(
                func.count(
                    func.distinct(PhotoTagSuggestion.logical_photo_id)
                )
            ).where(PhotoTagSuggestion.status == "suggested")
        )
        or 0
    )
    return SuggestionListResponse(
        items=[
            SuggestionListItem(
                name=name,
                count=count,
                avg_confidence=float(average or 0.0),
            )
            for name, count, average in rows
        ],
        total=total,
        pending_photos=pending_photos,
    )


def _suggestion_conditions(payload: SuggestionSelectionRequest) -> list:
    conditions = []
    if payload.names:
        conditions.append(PhotoTagSuggestion.name.in_(payload.names))
    if payload.ids:
        conditions.append(PhotoTagSuggestion.id.in_(payload.ids))
    return conditions


@router.post(
    "/suggestions/accept", response_model=SuggestionAcceptResponse
)
def accept_suggestions(
    payload: SuggestionSelectionRequest,
    db: Session = Depends(get_db),
) -> SuggestionAcceptResponse:
    """Turn selected suggestions into real tags on their Logical Photos."""
    suggestions = list(
        db.scalars(
            select(PhotoTagSuggestion)
            .where(or_(*_suggestion_conditions(payload)))
            .order_by(PhotoTagSuggestion.id)
        )
    )
    accepted = 0
    tags_created = 0
    photos_linked = 0
    for suggestion in suggestions:
        tag, created = get_or_create_tag(db, suggestion.name)
        if created:
            tags_created += 1
        link = db.scalar(
            select(LogicalPhotoTag).where(
                LogicalPhotoTag.logical_photo_id
                == suggestion.logical_photo_id,
                LogicalPhotoTag.tag_id == tag.id,
            )
        )
        if link is None:
            db.add(
                LogicalPhotoTag(
                    logical_photo_id=suggestion.logical_photo_id,
                    tag_id=tag.id,
                )
            )
            photos_linked += 1
        db.delete(suggestion)
        accepted += 1
    db.commit()
    return SuggestionAcceptResponse(
        accepted=accepted,
        tags_created=tags_created,
        photos_linked=photos_linked,
    )


@router.post(
    "/suggestions/reject", response_model=SuggestionRejectResponse
)
def reject_suggestions(
    payload: SuggestionSelectionRequest,
    db: Session = Depends(get_db),
) -> SuggestionRejectResponse:
    result = db.execute(
        delete(PhotoTagSuggestion).where(
            or_(*_suggestion_conditions(payload))
        )
    )
    db.commit()
    return SuggestionRejectResponse(rejected=result.rowcount or 0)
