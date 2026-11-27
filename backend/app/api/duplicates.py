"""Duplicate review API: exact checksum groups plus embedding-similar groups.

GET /api/duplicates is a bounded, review-only scan: checksums are filled lazily
in small batches, candidates are generated from checksums and embedding kNN /
capture-date+size blocking, and union-find keeps every Logical Photo in at most
one group. POST /api/duplicates/scan warms checksums in the background with
progress and can be resumed by starting another scan.
"""

import copy
import logging
import threading
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Literal, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.logical_photos import logical_photo_list_item
from app.core.database import get_db
from app.schemas.photo import PhotoListItem
from app.services import duplicates


router = APIRouter(prefix="/api/duplicates", tags=["duplicates"])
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


def _clear_duplicate_jobs() -> None:
    with _JOBS_LOCK:
        _JOBS.clear()


# ---------------------------------------------------------------------------
# Public JSON shapes
# ---------------------------------------------------------------------------


class DuplicatePhotoItem(BaseModel):
    logical_photo_id: int
    representative: PhotoListItem
    file_name: str
    capture_time: Optional[datetime]


class DuplicateGroupPayload(BaseModel):
    group_id: str
    kind: Literal["exact", "similar"]
    score: float
    items: list[DuplicatePhotoItem]


class DuplicateGroupsResponse(BaseModel):
    threshold: float
    limit: int
    items: list[DuplicateGroupPayload]
    total: int
    exact_groups: int
    similar_groups: int
    photos: int
    exact_photos: int
    similar_photos: int
    embedded: int
    checksummed: int
    checksums_pending: int


class DuplicateScanQueued(BaseModel):
    job_id: str


class DuplicateJob(BaseModel):
    job_id: str
    status: str
    stage: str
    processed: int
    total: int
    errors: int
    error: Optional[str]
    created_at: datetime
    finished_at: Optional[datetime]


class DuplicateJobList(BaseModel):
    items: list[DuplicateJob]


# ---------------------------------------------------------------------------
# Group assembly
# ---------------------------------------------------------------------------


def _group_payload(db: Session, group) -> Optional[DuplicateGroupPayload]:
    items = []
    for logical_photo_id in group.logical_photo_ids:
        item = logical_photo_list_item(db, logical_photo_id)
        if item is None:
            continue
        items.append(
            DuplicatePhotoItem(
                logical_photo_id=int(logical_photo_id),
                representative=item.representative,
                file_name=item.representative.file_name,
                capture_time=item.representative.capture_time,
            )
        )
    if len(items) < 2:
        return None
    return DuplicateGroupPayload(
        group_id=group.group_id,
        kind=group.kind,
        score=float(group.score),
        items=items,
    )


@router.get("", response_model=DuplicateGroupsResponse)
def list_duplicate_groups(
    threshold: float = Query(0.96, ge=0.5, le=1.0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> DuplicateGroupsResponse:
    """Bounded duplicate review: exact sha256 groups + similar embedding groups."""
    try:
        result = duplicates.find_duplicate_groups(
            db, threshold=float(threshold), limit=limit
        )
    except Exception as error:  # noqa: BLE001 - surface a clear Chinese error
        logger.exception("重复照片扫描失败")
        raise HTTPException(
            status_code=500,
            detail=f"重复照片扫描失败：{type(error).__name__}",
        ) from error
    items = []
    for group in result.groups:
        payload = _group_payload(db, group)
        if payload is not None:
            items.append(payload)
    return DuplicateGroupsResponse(
        threshold=float(threshold),
        limit=int(limit),
        items=items,
        total=int(result.total),
        exact_groups=int(result.exact_groups),
        similar_groups=int(result.similar_groups),
        photos=int(result.photos),
        exact_photos=int(result.exact_photos),
        similar_photos=int(result.similar_photos),
        embedded=int(result.embedded),
        checksummed=int(result.checksummed),
        checksums_pending=int(duplicates.count_missing_checksums(db)),
    )


# ---------------------------------------------------------------------------
# Background checksum warm-up (resumable)
# ---------------------------------------------------------------------------


def _new_job(job_id: str, limit: int) -> dict:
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
        # Internal input; the API response model ignores it.
        "limit": int(limit),
    }


def _run_duplicate_scan_job(job_id: str) -> None:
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
        result = duplicates.run_checksum_scan(
            limit=job["limit"], progress=progress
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
        logger.exception("重复照片校验任务失败: %s", job_id)
        _update_job(
            job_id,
            status=JOBS_FAILED,
            stage=JOBS_FAILED,
            error=_short_error("重复照片校验失败：", error),
            finished_at=_utc_now(),
        )


def _start_duplicate_scan_job(job_id: str) -> None:
    threading.Thread(
        target=_run_duplicate_scan_job,
        args=(job_id,),
        name=f"duplicate-scan-{job_id[:8]}",
        daemon=True,
    ).start()


@router.post("/scan", response_model=DuplicateScanQueued)
def start_duplicate_scan(
    limit: int = Query(duplicates.DEFAULT_SCAN_LIMIT, ge=1, le=100000),
) -> DuplicateScanQueued:
    """Queue a resumable checksum warm-up job for the duplicate scanner."""
    job_id = uuid4().hex
    _register_job(_new_job(job_id, limit))
    _start_duplicate_scan_job(job_id)
    return DuplicateScanQueued(job_id=job_id)


@router.get("/jobs/{job_id}", response_model=DuplicateJob)
def get_duplicate_scan_job(job_id: str) -> DuplicateJob:
    job = _snapshot_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="重复照片扫描任务不存在")
    return DuplicateJob.model_validate(job)


@router.get("/jobs", response_model=DuplicateJobList)
def list_duplicate_scan_jobs() -> DuplicateJobList:
    return DuplicateJobList(
        items=[DuplicateJob.model_validate(job) for job in _list_jobs()]
    )
