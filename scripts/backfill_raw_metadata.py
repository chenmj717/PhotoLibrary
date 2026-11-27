"""Backfill RAW EXIF metadata and merge same-name RAW/standard singleton groups.

Preview by default; use --apply to write. A database backup is created before
any write, source photo files are never touched, and foreign keys are checked
at the end.

  python scripts\backfill_raw_metadata.py
  python scripts\backfill_raw_metadata.py --apply
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path


for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from app.core.database import DATABASE_PATH, SessionLocal  # noqa: E402
from app.services.metadata_sync import (  # noqa: E402
    foreign_key_violations,
    merge_raw_standard_name_pairs,
    refresh_raw_photo_metadata,
    sync_logical_member_metadata,
)


def _backup_database() -> Path:
    backup_dir = DATABASE_PATH.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    target_path = (
        backup_dir / f"photolibrary-{timestamp}-before-raw-backfill.db"
    )
    source = sqlite3.connect(str(DATABASE_PATH), timeout=30)
    target = sqlite3.connect(str(target_path), timeout=30)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    return target_path


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Backfill RAW EXIF metadata and merge same-name RAW/JPG groups"
    )
    parser.add_argument("--apply", action="store_true", help="write changes")
    args = parser.parse_args()

    if not DATABASE_PATH.is_file():
        parser.exit(
            status=2,
            message=f"数据库不存在: {DATABASE_PATH}\n",
        )

    print("PhotoLibrary RAW metadata backfill")
    print(f"Database: {DATABASE_PATH}")
    print(f"Mode:     {'apply' if args.apply else 'dry-run (no writes)'}")

    backup_path = _backup_database() if args.apply else None

    with SessionLocal() as session:
        raw_result = refresh_raw_photo_metadata(session, apply=args.apply)
        merge_result = merge_raw_standard_name_pairs(session, apply=args.apply)
        sync_result = (
            sync_logical_member_metadata(session) if args.apply else None
        )
        violations = foreign_key_violations(session)

    print(f"RAW candidates:        {raw_result.candidates}")
    print(f"RAW files missing:     {raw_result.missing_files}")
    print(f"RAW read errors:       {raw_result.errors}")
    print(f"RAW photos updated:    {raw_result.updated} ({raw_result.fields_updated} fields)")
    print(f"Merge candidates:      {merge_result.candidates}")
    print(f"Merged pairs:          {merge_result.merged}")
    print(f"Merge errors:          {merge_result.errors}")
    if sync_result is not None:
        print(f"Metadata groups:       {sync_result.multi_member_groups}")
        print(f"Metadata photos filled:{sync_result.photos_updated} ({sync_result.fields_filled} fields)")
    print(f"Foreign-key violations:{len(violations)}")
    if backup_path is not None:
        print(f"Backup:                {backup_path}")
    if not args.apply:
        print("Preview only; add --apply to write.")
    if violations:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
