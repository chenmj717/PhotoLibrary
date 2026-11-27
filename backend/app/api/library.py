"""Library management API: folder import, Library Root settings and dates.

All heavy work reuses the existing services; jobs run in daemon threads with
their own database session per stage and are tracked in small in-memory
registries. Source photos are never modified by preview or import.
"""

import copy
import logging
import os
import sqlite3
import threading
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.database import (
    DATABASE_PATH,
    PROJECT_ROOT,
    SessionLocal,
    get_db,
    init_db,
)
from app.schemas.library import (
    IMPORT_NOTE,
    LibraryImportJob,
    LibraryImportJobListResponse,
    LibraryImportPreviewResponse,
    LibraryImportQueuedResponse,
    LibraryImportRequest,
    LibraryBackupCreateRequest,
    LibraryBackupItem,
    LibraryBackupListResponse,
    LibraryBackupRestoreResponse,
    LibrarySettingsResponse,
    LibrarySettingsUpdateRequest,
    LibrarySettingsUpdateResponse,
    OrganizeJob,
    OrganizeJobListResponse,
    OrganizePreviewRequest,
    OrganizePreviewResponse,
    OrganizeQueuedResponse,
    OrganizeRequest,
)
from app.services.backups import (
    create_backup,
    ensure_backup_before_mutation,
    list_backups,
    restore_backup,
)
from app.services.library_organizer import (
    ORGANIZE_MODES,
    ORGANIZE_SCOPES,
    build_organize_plan,
    execute_organize_plan,
    summarize_organize_plan,
    validate_organize_paths,
)
from app.services.library_settings import (
    count_photos_under_root,
    describe_library_root,
    get_library_root,
    normalize_library_root,
    set_library_root,
)
from app.services.library_sync import sync_library
from app.services.logical_grouping import (
    analyze_incremental_groups,
    apply_incremental_groups,
)
from app.services.media_types import MediaType
from app.services.scanner import ScanRootError, scan_library
from app.models import (
    AlbumPhoto,
    AutoTagProcessed,
    LogicalPhoto,
    LogicalPhotoLocation,
    LogicalPhotoLocationClear,
    LogicalPhotoMember,
    LogicalPhotoTag,
    Photo,
    PhotoChecksum,
    PhotoEmbedding,
    PhotoTagSuggestion,
    TripPhoto,
)
from app.services.thumbnail import generate_missing_thumbnails


router = APIRouter(prefix="/api/library", tags=["library"])
logger = logging.getLogger(__name__)

DATA_DIR_MESSAGE = "不能导入 PhotoLibrary 数据目录"
MAX_RECENT_JOBS = 20
JOB_QUEUED = "queued"
JOB_RUNNING = "running"
JOB_DONE = "done"
JOB_FAILED = "failed"

COUNT_KEYS = (
    "scanned_files",
    "media_assets",
    "new",
    "updated",
    "unchanged",
    "missing_marked",
    "metadata_errors",
    "scan_errors",
    "thumbnail_total",
    "thumbnail_generated",
    "thumbnail_skipped",
    "thumbnail_errors",
    "logical_photos",
    "members",
    "two_member_groups",
    "singletons",
)

_JOB_LOCK = threading.Lock()
_JOBS: "OrderedDict[str, dict]" = OrderedDict()


# ---------------------------------------------------------------------------
# Path helpers (read-only; never create or modify anything)
# ---------------------------------------------------------------------------


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _zero_counts() -> dict:
    return {key: 0 for key in COUNT_KEYS}


def _data_directory() -> Path:
    return (Path(PROJECT_ROOT) / "data").resolve()


def _is_data_directory(path: Path) -> bool:
    data_directory = os.path.normcase(str(_data_directory()))
    candidate = os.path.normcase(str(path))
    return candidate == data_directory or candidate.startswith(
        data_directory + os.sep
    )


def _resolve_path(raw: str) -> Optional[Path]:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        return Path(text).expanduser().resolve(strict=False)
    except (OSError, RuntimeError, ValueError):
        return None


def _empty_preview(path_text: str) -> LibraryImportPreviewResponse:
    return LibraryImportPreviewResponse(
        path=path_text,
        exists=False,
        is_directory=False,
        media_files=0,
        standard_images=0,
        raw_images=0,
        edited_media=0,
        sidecars=0,
        note=IMPORT_NOTE,
    )


def _directory_media_counts(directory: Path) -> dict:
    scan = scan_library(directory)
    standard = scan.media_type_counts[MediaType.STANDARD_IMAGE]
    raw = scan.media_type_counts[MediaType.RAW_IMAGE]
    edited = scan.media_type_counts[MediaType.EDITED_MEDIA]
    return {
        "media_files": standard + raw + edited,
        "standard_images": standard,
        "raw_images": raw,
        "edited_media": edited,
        "sidecars": scan.media_type_counts[MediaType.SIDECAR],
    }


def _validated_import_directory(raw: str) -> Path:
    resolved = _resolve_path(raw)
    if resolved is None:
        raise HTTPException(status_code=422, detail="导入路径不能为空或无效")
    if _is_data_directory(resolved):
        raise HTTPException(status_code=422, detail=DATA_DIR_MESSAGE)
    if not resolved.exists() or not resolved.is_dir():
        raise HTTPException(status_code=422, detail="导入路径不存在或不是目录")
    return resolved


# ---------------------------------------------------------------------------
# In-memory job registry (thread safe, max 20 recent jobs)
# ---------------------------------------------------------------------------


def _new_job(
    job_id: str,
    path: str,
    generate_thumbnails: bool,
    group: bool,
) -> dict:
    return {
        "job_id": job_id,
        "path": path,
        "status": JOB_QUEUED,
        "stage": "queued",
        "created_at": _utc_now(),
        "finished_at": None,
        "counts": _zero_counts(),
        "error": None,
        # Internal flags used by the worker; API response models ignore them.
        "generate_thumbnails": bool(generate_thumbnails),
        "group": bool(group),
    }


def _register_job(job: dict) -> None:
    with _JOB_LOCK:
        _JOBS[job["job_id"]] = job
        while len(_JOBS) > MAX_RECENT_JOBS:
            _JOBS.popitem(last=False)


def _snapshot_job(job_id: str) -> Optional[dict]:
    with _JOB_LOCK:
        job = _JOBS.get(job_id)
        return copy.deepcopy(job) if job is not None else None


def _update_job(job_id: str, **fields: object) -> None:
    with _JOB_LOCK:
        job = _JOBS.get(job_id)
        if job is None:
            return
        job.update(fields)


def _list_jobs() -> list:
    with _JOB_LOCK:
        return [copy.deepcopy(job) for job in reversed(_JOBS.values())]


def _clear_import_jobs() -> None:
    with _JOB_LOCK:
        _JOBS.clear()


# ---------------------------------------------------------------------------
# Background import job
# ---------------------------------------------------------------------------


def _short_error(error: Exception) -> str:
    message = f"{type(error).__name__}: {error}"
    if len(message) > 160:
        message = message[:157] + "..."
    return f"导入失败：{message}"


def _run_incremental_grouping():
    """Plan and apply groups only for Photos that are not grouped yet.

    Incremental grouping is additive: existing Logical Photos and memberships
    are never modified, so importing into an already populated library works.
    """
    with SessionLocal() as session:
        analysis = analyze_incremental_groups(session)
    with SessionLocal() as session:
        result = apply_incremental_groups(session)
    return analysis, result


def _session_database_path() -> Optional[Path]:
    """The database the configured SessionLocal actually writes, if known."""
    try:
        with SessionLocal() as probe:
            url = getattr(probe.get_bind(), "url", None)
            database = getattr(url, "database", None)
        return Path(database) if database else None
    except Exception:  # noqa: BLE001 - best-effort introspection only
        return None


def _ensure_mutation_backup(reason: str) -> None:
    """Automatic backup for import/organize; keeps isolated DBs isolated."""
    database_path = _session_database_path()
    if database_path is None:
        ensure_backup_before_mutation(reason)
        return
    if os.path.normcase(str(database_path)) == os.path.normcase(
        str(DATABASE_PATH)
    ):
        ensure_backup_before_mutation(reason)
    else:
        ensure_backup_before_mutation(reason, database_path=database_path)


def _run_import_job(job_id: str) -> None:
    job = _snapshot_job(job_id)
    if job is None:
        return
    _ensure_mutation_backup("before-import")
    counts = _zero_counts()
    path = job["path"]
    generate_thumbnails = bool(job.get("generate_thumbnails", True))
    group = bool(job.get("group", True))
    try:
        _update_job(job_id, status=JOB_RUNNING, stage="scanning")
        with SessionLocal() as session:
            sync_result = sync_library(Path(path), session)
        counts.update(
            {
                "scanned_files": sync_result.scanned_files,
                "media_assets": sync_result.media_assets,
                "new": sync_result.new,
                "updated": sync_result.updated,
                "unchanged": sync_result.unchanged,
                "missing_marked": sync_result.missing_marked,
                "metadata_errors": sync_result.metadata_errors,
                "scan_errors": sync_result.scan_errors,
            }
        )
        _update_job(job_id, counts=dict(counts))

        if generate_thumbnails:
            _update_job(job_id, stage="thumbnails")
            with SessionLocal() as session:
                thumbnail_result = generate_missing_thumbnails(session)
            counts.update(
                {
                    "thumbnail_total": thumbnail_result.total,
                    "thumbnail_generated": thumbnail_result.generated,
                    "thumbnail_skipped": thumbnail_result.skipped,
                    "thumbnail_errors": thumbnail_result.errors,
                }
            )
            _update_job(job_id, counts=dict(counts))

        if group:
            _update_job(job_id, stage="grouping")
            analysis, apply_result = _run_incremental_grouping()
            counts.update(
                {
                    "logical_photos": apply_result.groups_after,
                    "members": apply_result.members_after,
                    "two_member_groups": analysis.strict_matches,
                    "singletons": analysis.singletons,
                }
            )
            _update_job(job_id, counts=dict(counts))

        _update_job(
            job_id,
            status=JOB_DONE,
            stage=JOB_DONE,
            finished_at=_utc_now(),
        )
    except Exception as error:  # noqa: BLE001 - a job failure must stay isolated
        logger.exception("库导入任务失败: %s", job_id)
        _update_job(
            job_id,
            status=JOB_FAILED,
            stage=JOB_FAILED,
            error=_short_error(error),
            finished_at=_utc_now(),
            counts=dict(counts),
        )


def _start_import_job(job_id: str) -> None:
    thread = threading.Thread(
        target=_run_import_job,
        args=(job_id,),
        name=f"library-import-{job_id[:8]}",
        daemon=True,
    )
    thread.start()


# ---------------------------------------------------------------------------
# API endpoints
# ---------------------------------------------------------------------------


@router.get("/import/preview", response_model=LibraryImportPreviewResponse)
def preview_library_import(
    path: str = Query("", description="要导入的照片文件夹"),
) -> LibraryImportPreviewResponse:
    """Count supported media in a folder without touching the database."""
    resolved = _resolve_path(path)
    if resolved is None:
        return _empty_preview("")
    if _is_data_directory(resolved):
        raise HTTPException(status_code=422, detail=DATA_DIR_MESSAGE)
    if not resolved.is_dir():
        return LibraryImportPreviewResponse(
            path=str(resolved),
            exists=resolved.exists(),
            is_directory=False,
            media_files=0,
            standard_images=0,
            raw_images=0,
            edited_media=0,
            sidecars=0,
            note=IMPORT_NOTE,
        )
    try:
        counts = _directory_media_counts(resolved)
    except ScanRootError:
        logger.warning("无法读取导入目录: %s", resolved)
        counts = {
            "media_files": 0,
            "standard_images": 0,
            "raw_images": 0,
            "edited_media": 0,
            "sidecars": 0,
        }
    return LibraryImportPreviewResponse(
        path=str(resolved),
        exists=True,
        is_directory=True,
        note=IMPORT_NOTE,
        **counts,
    )


@router.post("/import", response_model=LibraryImportQueuedResponse)
def start_library_import(
    payload: LibraryImportRequest,
) -> LibraryImportQueuedResponse:
    """Validate the folder, initialize the DB and queue a background import."""
    directory = _validated_import_directory(payload.path)
    init_db()
    job_id = uuid4().hex
    _register_job(
        _new_job(
            job_id,
            str(directory),
            payload.generate_thumbnails,
            payload.group,
        )
    )
    _start_import_job(job_id)
    return LibraryImportQueuedResponse(job_id=job_id, status=JOB_QUEUED)


@router.get("/import/jobs/{job_id}", response_model=LibraryImportJob)
def get_library_import_job(job_id: str) -> LibraryImportJob:
    job = _snapshot_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="导入任务不存在")
    return LibraryImportJob.model_validate(job)


@router.get("/import/jobs", response_model=LibraryImportJobListResponse)
def list_library_import_jobs() -> LibraryImportJobListResponse:
    return LibraryImportJobListResponse(
        items=[LibraryImportJob.model_validate(job) for job in _list_jobs()]
    )

# ---------------------------------------------------------------------------
# Organize jobs (date layout inside the Library Root)
# ---------------------------------------------------------------------------

ORGANIZE_COUNT_KEYS = COUNT_KEYS + (
    "planned",
    "organized",
    "copied",
    "moved",
    "undated",
    "skipped_conflict",
    "already_in_place",
    "errors",
)

_ORGANIZE_LOCK = threading.Lock()
_ORGANIZE_JOBS: "OrderedDict[str, dict]" = OrderedDict()


def _zero_organize_counts() -> dict:
    return {key: 0 for key in ORGANIZE_COUNT_KEYS}


def _new_organize_job(
    job_id: str,
    source: str,
    target: str,
    mode: str,
    scope: str,
) -> dict:
    return {
        "job_id": job_id,
        "status": JOB_QUEUED,
        "stage": "queued",
        "source": source,
        "target": target,
        "mode": mode,
        "counts": _zero_organize_counts(),
        "result": None,
        "error": None,
        "created_at": _utc_now(),
        "finished_at": None,
        # Internal flag used by the worker; API response models ignore it.
        "scope": scope,
    }


def _register_organize_job(job: dict) -> None:
    with _ORGANIZE_LOCK:
        _ORGANIZE_JOBS[job["job_id"]] = job
        while len(_ORGANIZE_JOBS) > MAX_RECENT_JOBS:
            _ORGANIZE_JOBS.popitem(last=False)


def _snapshot_organize_job(job_id: str) -> Optional[dict]:
    with _ORGANIZE_LOCK:
        job = _ORGANIZE_JOBS.get(job_id)
        return copy.deepcopy(job) if job is not None else None


def _update_organize_job(job_id: str, **fields: object) -> None:
    with _ORGANIZE_LOCK:
        job = _ORGANIZE_JOBS.get(job_id)
        if job is None:
            return
        job.update(fields)


def _list_organize_jobs() -> list:
    with _ORGANIZE_LOCK:
        return [copy.deepcopy(job) for job in reversed(_ORGANIZE_JOBS.values())]


def _clear_organize_jobs() -> None:
    with _ORGANIZE_LOCK:
        _ORGANIZE_JOBS.clear()


def _short_organize_error(error: Exception) -> str:
    message = f"{type(error).__name__}: {error}"
    if len(message) > 160:
        message = message[:157] + "..."
    return f"整理失败：{message}"


def _organize_result_payload(result) -> dict:
    return {
        "planned": result.planned,
        "organized": result.organized,
        "copied": result.copied,
        "moved": result.moved,
        "undated": result.undated,
        "skipped_conflict": result.skipped_conflict,
        "already_in_place": result.already_in_place,
        "errors": result.errors,
        "manifest_path": result.manifest_path,
    }


def _run_organize_job(job_id: str) -> None:
    job = _snapshot_organize_job(job_id)
    if job is None:
        return
    _ensure_mutation_backup("before-organize")
    counts = _zero_organize_counts()
    try:
        _update_organize_job(job_id, status=JOB_RUNNING, stage="planning")
        plan = build_organize_plan(
            None,
            Path(job["source"]),
            Path(job["target"]),
            scope=job.get("scope", "loose"),
        )
        _update_organize_job(job_id, stage="organizing", counts=dict(counts))
        with SessionLocal() as session:
            result = execute_organize_plan(
                plan, job["mode"], session, after_sync=True
            )
        counts.update(
            {
                "planned": result.planned,
                "organized": result.organized,
                "copied": result.copied,
                "moved": result.moved,
                "undated": result.undated,
                "skipped_conflict": result.skipped_conflict,
                "already_in_place": result.already_in_place,
                "errors": result.errors,
            }
        )
        counts.update(result.counts or {})
        _update_organize_job(
            job_id,
            status=JOB_DONE,
            stage=JOB_DONE,
            counts=dict(counts),
            result=_organize_result_payload(result),
            finished_at=_utc_now(),
        )
    except Exception as error:  # noqa: BLE001 - a job failure must stay isolated
        logger.exception("整理任务失败: %s", job_id)
        _update_organize_job(
            job_id,
            status=JOB_FAILED,
            stage=JOB_FAILED,
            error=_short_organize_error(error),
            finished_at=_utc_now(),
            counts=dict(counts),
        )


def _start_organize_job(job_id: str) -> None:
    thread = threading.Thread(
        target=_run_organize_job,
        args=(job_id,),
        name=f"library-organize-{job_id[:8]}",
        daemon=True,
    )
    thread.start()


def _organize_target(db: Session, override: Optional[str]) -> Path:
    """Resolve the Library Root from the request or the saved setting."""
    if override is not None and str(override).strip():
        try:
            return normalize_library_root(override)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
    root = get_library_root(db)
    if root is None:
        raise HTTPException(
            status_code=422, detail="请先在设置中绑定图库文件夹"
        )
    if not root.exists() or not root.is_dir():
        raise HTTPException(
            status_code=422, detail="图库文件夹不存在或不是目录"
        )
    return root


@router.get("/settings", response_model=LibrarySettingsResponse)
def get_library_settings(
    db: Session = Depends(get_db),
) -> LibrarySettingsResponse:
    """Configured Library Root plus the number of indexed photos inside it."""
    info = describe_library_root(db)
    return LibrarySettingsResponse(
        library_root=str(info.library_root) if info.library_root else None,
        exists=info.exists,
        is_directory=info.is_directory,
        photo_count=info.photo_count,
    )


@router.put("/settings", response_model=LibrarySettingsUpdateResponse)
def update_library_settings(
    payload: LibrarySettingsUpdateRequest,
    db: Session = Depends(get_db),
) -> LibrarySettingsUpdateResponse:
    """Persist the Library Root; optionally remap already indexed paths."""
    try:
        result = set_library_root(
            db,
            payload.library_root,
            remap_existing=payload.remap_existing,
        )
    except ValueError as error:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(error)) from error
    return LibrarySettingsUpdateResponse(
        library_root=str(result.new_root),
        exists=result.exists,
        is_directory=result.is_directory,
        photo_count=count_photos_under_root(db, result.new_root),
        remapped=result.remapped,
        previous_root=str(result.old_root) if result.old_root else None,
    )


@router.post("/organize/preview", response_model=OrganizePreviewResponse)
def preview_library_organize(
    payload: OrganizePreviewRequest,
    db: Session = Depends(get_db),
) -> OrganizePreviewResponse:
    """Read-only plan: no directories are created and no files are touched."""
    target = _organize_target(db, payload.library_root)
    source = payload.source_path or str(target)
    try:
        plan = build_organize_plan(
            None, Path(source), target, scope=payload.scope
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    summary = summarize_organize_plan(plan)
    return OrganizePreviewResponse(
        source=plan.source,
        target=plan.target,
        scope=plan.scope,
        **summary,
    )


@router.post("/organize", response_model=OrganizeQueuedResponse)
def start_library_organize(
    payload: OrganizeRequest,
    db: Session = Depends(get_db),
) -> OrganizeQueuedResponse:
    """Validate and queue a copy/move organization job."""
    if payload.scope not in ORGANIZE_SCOPES:
        raise HTTPException(
            status_code=422, detail="scope 必须是 source 或 loose"
        )
    if payload.mode not in ORGANIZE_MODES:
        raise HTTPException(
            status_code=422, detail="mode 必须是 copy 或 move"
        )
    target = _organize_target(db, payload.library_root)
    source = payload.source_path or str(target)
    try:
        source_path, target_path = validate_organize_paths(
            Path(source), target, payload.scope
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    init_db()
    job_id = uuid4().hex
    _register_organize_job(
        _new_organize_job(
            job_id,
            str(source_path),
            str(target_path),
            payload.mode,
            payload.scope,
        )
    )
    _start_organize_job(job_id)
    return OrganizeQueuedResponse(job_id=job_id, status=JOB_QUEUED)


@router.get("/organize/jobs/{job_id}", response_model=OrganizeJob)
def get_library_organize_job(job_id: str) -> OrganizeJob:
    job = _snapshot_organize_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="整理任务不存在")
    return OrganizeJob.model_validate(job)


@router.get("/organize/jobs", response_model=OrganizeJobListResponse)
def list_library_organize_jobs() -> OrganizeJobListResponse:
    return OrganizeJobListResponse(
        items=[OrganizeJob.model_validate(job) for job in _list_organize_jobs()]
    )

# ---------------------------------------------------------------------------
# Database backups (manual + automatic, restore path)
# ---------------------------------------------------------------------------


@router.get("/backups", response_model=LibraryBackupListResponse)
def list_library_backups(
    limit: int = Query(20, ge=1, le=200),
) -> LibraryBackupListResponse:
    """Newest-first database backup list (data/backups)."""
    return LibraryBackupListResponse(
        items=[
            LibraryBackupItem(**metadata)
            for metadata in list_backups(limit=limit)
        ]
    )


@router.post("/backups", response_model=LibraryBackupItem)
def create_library_backup(
    payload: Optional[LibraryBackupCreateRequest] = None,
) -> LibraryBackupItem:
    """Create a consistent SQLite backup and prune the oldest ones."""
    reason = payload.reason if payload is not None else "manual"
    try:
        metadata = create_backup(reason)
    except FileNotFoundError as error:
        raise HTTPException(
            status_code=409, detail="数据库不存在，无法创建备份"
        ) from error
    return LibraryBackupItem(**metadata)


@router.post(
    "/backups/{name}/restore", response_model=LibraryBackupRestoreResponse
)
def restore_library_backup(name: str) -> LibraryBackupRestoreResponse:
    """Restore the live database from a validated backup file.

    The chosen backup is never deleted. A safety backup of the current database
    is created first. If the database is busy (for example while an import job
    is running) callers should retry later.
    """
    try:
        result = restore_backup(name)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except FileNotFoundError as error:
        raise HTTPException(status_code=404, detail="备份不存在") from error
    except sqlite3.OperationalError as error:
        raise HTTPException(
            status_code=409, detail="数据库正忙，请稍后重试"
        ) from error
    except OSError as error:
        raise HTTPException(status_code=500, detail="恢复备份失败") from error
    return LibraryBackupRestoreResponse(**result)

# ---------------------------------------------------------------------------
# Missing-photo maintenance (user deleted files outside PhotoLibrary)
# ---------------------------------------------------------------------------


@router.get("/missing")
def missing_photos_summary(db: Session = Depends(get_db)) -> dict:
    missing_photos = db.scalar(
        select(func.count()).select_from(Photo).where(Photo.is_missing.is_(True))
    ) or 0
    missing_logical = db.scalar(
        select(func.count(func.distinct(LogicalPhotoMember.logical_photo_id)))
        .select_from(LogicalPhotoMember)
        .join(Photo, Photo.id == LogicalPhotoMember.photo_id)
        .where(Photo.is_missing.is_(True))
    ) or 0
    return {"missing_photos": int(missing_photos), "missing_logical_photos": int(missing_logical)}


@router.post("/missing/purge")
def purge_missing_photos(db: Session = Depends(get_db)) -> dict:
    """Remove DB records whose files are gone. Never touches original files."""
    photo_ids = list(db.scalars(select(Photo.id).where(Photo.is_missing.is_(True))).all())
    if not photo_ids:
        return {"purged_photos": 0, "purged_logical_photos": 0}
    logical_ids = list(db.scalars(
        select(func.distinct(LogicalPhotoMember.logical_photo_id))
        .where(LogicalPhotoMember.photo_id.in_(photo_ids))
    ).all())

    for model in (
        LogicalPhotoTag,
        PhotoTagSuggestion,
        PhotoEmbedding,
        LogicalPhotoLocation,
        LogicalPhotoLocationClear,
        AlbumPhoto,
        TripPhoto,
        AutoTagProcessed,
    ):
        if logical_ids:
            db.execute(delete(model).where(model.logical_photo_id.in_(logical_ids)))
    if logical_ids:
        db.execute(delete(LogicalPhotoMember).where(LogicalPhotoMember.logical_photo_id.in_(logical_ids)))
        db.execute(delete(LogicalPhoto).where(LogicalPhoto.id.in_(logical_ids)))
    # Remove groups that became empty because some members were deleted.
    db.execute(
        delete(LogicalPhoto).where(
            ~LogicalPhoto.id.in_(select(LogicalPhotoMember.logical_photo_id))
        )
    )
    db.execute(delete(PhotoChecksum).where(PhotoChecksum.photo_id.in_(photo_ids)))
    db.execute(delete(Photo).where(Photo.id.in_(photo_ids)))
    db.commit()
    return {"purged_photos": len(photo_ids), "purged_logical_photos": len(logical_ids)}
