"""Generate WebP previews for PhotoLibrary's indexed media files."""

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
from app.services.thumbnail import generate_missing_thumbnails  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="为已入库媒体生成独立 WebP 预览")
    parser.add_argument("--force", action="store_true", help="重新生成已有预览")
    args = parser.parse_args()

    print("PhotoLibrary Thumbnails")
    print(f"Database: {DATABASE_PATH}")
    print(f"Output:   {PROJECT_ROOT / 'data' / 'thumbnails'}")
    try:
        init_db()
        with SessionLocal() as session:
            batch = generate_missing_thumbnails(session, force=args.force)
    except SQLAlchemyError as error:
        parser.exit(status=3, message=f"数据库读取失败: {error}\n")

    print(f"Total records:       {batch.total}")
    print(f"Generated:           {batch.generated}")
    print(f"Skipped:             {batch.skipped}")
    print(f"Missing:             {batch.missing}")
    print(f"Errors:              {batch.errors}")
    print(f"Standard images:     {batch.standard_images}")
    print(f"RAW images:          {batch.raw_images}")
    print(f"Edited media:        {batch.edited_media}")
    print(
        f"JPG:                 {batch.extension_totals['.jpg']} total, "
        f"{batch.generated_by_extension['.jpg']} generated, "
        f"{batch.errors_by_extension['.jpg']} failed"
    )
    print(
        f"NEF:                 {batch.extension_totals['.nef']} total, "
        f"{batch.generated_by_extension['.nef']} generated, "
        f"{batch.errors_by_extension['.nef']} failed"
    )
    print(f"RAW embedded JPEG:   {batch.raw_embedded_jpeg}")
    print(f"RAW embedded bitmap: {batch.raw_embedded_bitmap}")
    print(f"RAW postprocess:     {batch.raw_postprocess}")
    print(f"RAW failed:          {batch.raw_failed}")

    failures = [result for result in batch.results if result.error]
    for result in failures[:3]:
        print(f"Thumbnail error: {result.source_path}: {result.error}", file=sys.stderr)
    return 1 if batch.errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
