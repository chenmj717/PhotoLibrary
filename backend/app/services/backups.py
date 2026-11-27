"""SQLite online backups so user classifications survive mistakes.

Copies use the sqlite3 backup API, so a backup is consistent even while the
application is running. Restoring replaces the live database file from a
validated backup; apps should avoid restoring while background jobs run and
retry later if the database is temporarily busy (a short busy timeout is used).
"""

import logging
import os
import re
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from app.core.database import DATABASE_PATH, PROJECT_ROOT


logger = logging.getLogger(__name__)

BACKUP_DIR = Path(PROJECT_ROOT) / "data" / "backups"
_DEFAULT_BACKUP_DIR = BACKUP_DIR
_DEFAULT_PROJECT_ROOT = Path(PROJECT_ROOT)
_DEFAULT_DATABASE_PATH = Path(DATABASE_PATH)
BACKUP_PREFIX = "photolibrary-"
BACKUP_SUFFIX = ".db"
KEEP_BACKUPS = 20
MUTATION_BACKUP_MIN_INTERVAL_SECONDS = 60
_BUSY_TIMEOUT_SECONDS = 2.0
_TIMESTAMP_PATTERN = re.compile(r"^(\d{8}T\d{12}Z)-")


def _database_path(override: Optional[Path] = None) -> Path:
    return Path(override) if override is not None else Path(DATABASE_PATH)


def _backup_directory(override_db: Optional[Path] = None) -> Path:
    if override_db is not None:
        # Isolated callers (tests, alternate libraries) keep backups next to
        # their own database instead of touching the real data directory.
        directory = Path(override_db).parent / "backups"
    elif BACKUP_DIR != _DEFAULT_BACKUP_DIR:
        # Honor a monkeypatched BACKUP_DIR.
        directory = Path(BACKUP_DIR)
    elif Path(PROJECT_ROOT) != _DEFAULT_PROJECT_ROOT:
        # Honor a monkeypatched PROJECT_ROOT (tests).
        directory = Path(PROJECT_ROOT) / "data" / "backups"
    elif Path(DATABASE_PATH) != _DEFAULT_DATABASE_PATH:
        directory = Path(DATABASE_PATH).parent / "backups"
    elif Path(DATABASE_PATH) != _DEFAULT_PROJECT_ROOT / "data" / "photolibrary.db":
        # Running with PHOTOLIBRARY_DATA_DIR from process start: keep backups
        # next to the demo database instead of the real data directory.
        directory = Path(DATABASE_PATH).parent / "backups"
    else:
        directory = Path(PROJECT_ROOT) / "data" / "backups"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_reason(reason: str) -> str:
    text = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(reason or "").strip())
    text = text.strip("-._")
    if not text:
        text = "manual"
    return text[:40]


def _parse_created_at(name: str) -> Optional[datetime]:
    match = _TIMESTAMP_PATTERN.match(name)
    if match is None:
        return None
    try:
        return datetime.strptime(
            match.group(1), "%Y%m%dT%H%M%S%fZ"
        ).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _metadata(path: Path) -> dict:
    stat = path.stat()
    created_at = _parse_created_at(path.name)
    if created_at is None:
        created_at = datetime.fromtimestamp(stat.st_mtime, timezone.utc)
    return {
        "name": path.name,
        "path": str(path),
        "size_bytes": stat.st_size,
        "created_at": created_at.isoformat(),
    }


def _backup_files(override_db: Optional[Path] = None) -> list:
    directory = _backup_directory(override_db)
    files = [
        path
        for path in directory.glob(f"{BACKUP_PREFIX}*{BACKUP_SUFFIX}")
        if path.is_file()
    ]

    def sort_key(path: Path) -> float:
        created_at = _parse_created_at(path.name)
        if created_at is not None:
            return created_at.timestamp()
        try:
            return path.stat().st_mtime
        except OSError:
            return 0.0

    files.sort(key=sort_key, reverse=True)
    return files


def _prune_backups(
    keep: int = KEEP_BACKUPS, override_db: Optional[Path] = None
) -> None:
    for stale in _backup_files(override_db)[keep:]:
        try:
            stale.unlink()
        except OSError as error:
            logger.warning("无法删除旧备份 %s: %s", stale, error)


def create_backup(
    reason: str = "manual", *, database_path: Optional[Path] = None
) -> dict:
    """Create a consistent copy of the live database and prune old backups."""
    live_database = _database_path(database_path)
    if not live_database.is_file():
        raise FileNotFoundError(f"数据库不存在: {live_database}")
    directory = _backup_directory(database_path)
    reason_slug = _safe_reason(reason)
    timestamp = _utc_now().strftime("%Y%m%dT%H%M%S%fZ")
    destination = directory / (
        f"{BACKUP_PREFIX}{timestamp}-{reason_slug}{BACKUP_SUFFIX}"
    )
    counter = 1
    while destination.exists():
        destination = directory / (
            f"{BACKUP_PREFIX}{timestamp}-{reason_slug}-{counter}{BACKUP_SUFFIX}"
        )
        counter += 1

    source_connection = sqlite3.connect(
        str(live_database), timeout=_BUSY_TIMEOUT_SECONDS
    )
    destination_connection = sqlite3.connect(
        str(destination), timeout=_BUSY_TIMEOUT_SECONDS
    )
    try:
        source_connection.backup(destination_connection)
        destination_connection.commit()
    finally:
        destination_connection.close()
        source_connection.close()
    _prune_backups(override_db=database_path)
    metadata = _metadata(destination)
    logger.info("已创建数据库备份: %s", metadata["name"])
    return metadata


def list_backups(limit: int = 20) -> list:
    """Newest-first backup metadata; creates the backup directory if needed."""
    files = _backup_files()
    try:
        count = int(limit)
    except (TypeError, ValueError):
        count = 20
    if count < 0:
        count = 0
    return [_metadata(path) for path in files[:count]]


def _validate_backup_name(name: str) -> str:
    text = str(name or "")
    if (
        not text
        or text != Path(text).name
        or "/" in text
        or "\\" in text
        or not text.startswith(BACKUP_PREFIX)
        or not text.endswith(BACKUP_SUFFIX)
        or len(text) <= len(BACKUP_PREFIX + BACKUP_SUFFIX)
    ):
        raise ValueError("备份名称无效")
    return text


def _dispose_app_engine() -> None:
    """Drop pooled SQLAlchemy connections so restored pages are re-read."""
    try:
        from app.core.database import engine

        engine.dispose()
    except Exception as error:  # noqa: BLE001 - never fail a restore for this
        logger.warning("恢复备份后释放数据库连接失败: %s", error)


def restore_backup(name: str) -> dict:
    """Replace the live database with a validated backup (never deletes it)."""
    backup_name = _validate_backup_name(name)
    directory = _backup_directory()
    backup_path = directory / backup_name
    if not backup_path.is_file():
        raise FileNotFoundError(f"备份不存在: {backup_name}")
    database_path = _database_path()
    database_path.parent.mkdir(parents=True, exist_ok=True)

    safety_backup: Optional[dict] = None
    if database_path.is_file():
        safety_backup = create_backup("before-restore")

    source_connection = sqlite3.connect(
        str(backup_path), timeout=_BUSY_TIMEOUT_SECONDS
    )
    destination_connection = sqlite3.connect(
        str(database_path), timeout=_BUSY_TIMEOUT_SECONDS
    )
    try:
        source_connection.backup(destination_connection)
        destination_connection.commit()
    finally:
        destination_connection.close()
        source_connection.close()
    _dispose_app_engine()
    logger.warning("已从备份恢复数据库: %s", backup_name)
    return {
        "restored": True,
        "safety_backup": safety_backup["name"] if safety_backup else None,
    }


def ensure_backup_before_mutation(
    reason: str = "auto", *, database_path: Optional[Path] = None
) -> Optional[dict]:
    """Best-effort auto backup, throttled to at most one per minute.

    Never raises: a failed backup must not block an import or organize job.
    An explicit database_path is used by isolated callers so tests never write
    into the real data directory.
    """
    try:
        live_database = _database_path(database_path)
        if not live_database.is_file():
            return None
        existing = _backup_files(database_path)
        if existing:
            try:
                age = time.time() - os.path.getmtime(str(existing[0]))
            except OSError:
                age = MUTATION_BACKUP_MIN_INTERVAL_SECONDS + 1
            if age < MUTATION_BACKUP_MIN_INTERVAL_SECONDS:
                return None
        return create_backup(reason, database_path=database_path)
    except Exception as error:  # noqa: BLE001 - auto backup is best effort
        logger.warning("自动备份失败（已忽略，不影响操作）: %s", error)
        return None