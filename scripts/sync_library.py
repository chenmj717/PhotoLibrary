"""Synchronize a local photo directory into PhotoLibrary's SQLite index."""

import argparse
import sys
from pathlib import Path


for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from sqlalchemy.exc import SQLAlchemyError  # noqa: E402

from app.core.database import DATABASE_PATH, SessionLocal, init_db  # noqa: E402
from app.services.library_sync import sync_library  # noqa: E402
from app.services.scanner import ScanRootError  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="将物理摄影媒体增量写入 PhotoLibrary 数据库")
    parser.add_argument("root", type=Path, help="照片根目录（原文件只读）")
    args = parser.parse_args()

    print("PhotoLibrary Sync")
    print(f"Database (write): {DATABASE_PATH}")
    try:
        init_db()
        with SessionLocal() as session:
            result = sync_library(args.root, session)
    except ScanRootError as error:
        parser.exit(status=2, message=f"错误: {error}\n")
    except SQLAlchemyError as error:
        parser.exit(status=3, message=f"数据库同步失败: {error}\n")

    print(f"Root:              {result.root}")
    print(f"Scanned files:     {result.scanned_files}")
    print(f"Media assets:      {result.media_assets}")
    print(f"New:               {result.new}")
    print(f"Updated:           {result.updated}")
    print(f"Unchanged:         {result.unchanged}")
    print(f"Missing marked:    {result.missing_marked}")
    print(f"Missing deferred:  {'yes' if result.missing_deferred else 'no'}")
    print(f"Standard images:   {result.standard_images}")
    print(f"RAW images:        {result.raw_images}")
    print(f"Edited media:      {result.edited_media}")
    print(f"Sidecars:          {result.sidecars}")
    print(f"Other files:       {result.other_files}")
    print(f"Metadata errors:   {result.metadata_errors}")
    print(f"Scan errors:       {result.scan_errors}")

    for detail in result.metadata_error_details[:3]:
        print(f"Metadata error:    {detail.path}: {detail.message}", file=sys.stderr)
    for detail in result.scan_error_details[:3]:
        print(f"Scan error:        {detail.path}: {detail.message}", file=sys.stderr)
    return 1 if result.metadata_errors or result.scan_errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
