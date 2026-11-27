"""Suggest places for GPS-less photos from temporally nearby located photos.

Dry-run by default; --apply writes unconfirmed time_context suggestions only.
Fully offline: no network requests, no photo files are opened.
"""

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
from app.services.time_context_locations import (  # noqa: E402
    DEFAULT_WINDOW_MINUTES,
    analyze_time_context_suggestions,
    apply_time_context_suggestions,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="无 GPS 照片的时间邻近地点建议（默认只分析，不写入）"
    )
    parser.add_argument("--apply", action="store_true", help="写入未确认的 time_context 建议")
    parser.add_argument(
        "--window-minutes",
        type=int,
        default=DEFAULT_WINDOW_MINUTES,
        help=f"时间窗口（分钟），默认 {DEFAULT_WINDOW_MINUTES}",
    )
    parser.add_argument("--limit", type=int, default=None, help="本次最多处理的建议数量")
    args = parser.parse_args()
    if args.window_minutes < 1:
        parser.exit(status=2, message="--window-minutes 必须大于 0\n")
    if args.limit is not None and args.limit < 1:
        parser.exit(status=2, message="--limit 必须大于 0\n")
    if not DATABASE_PATH.is_file():
        parser.exit(
            status=2,
            message=f"数据库不存在，分析不会创建它: {DATABASE_PATH}\n",
        )

    try:
        with SessionLocal() as session:
            analysis = analyze_time_context_suggestions(
                session, window_minutes=args.window_minutes
            )
    except ValueError as error:
        parser.exit(status=2, message=f"时间邻近分析参数错误: {error}\n")

    print("PhotoLibrary Time-Context Locations")
    print(f"Database:              {DATABASE_PATH}")
    print(f"Mode:                  {'apply' if args.apply else 'dry-run (no writes)'}")
    print(f"Window:                {args.window_minutes} minutes")
    print(f"Logical photos:        {analysis.logical_photos}")
    print(f"Located anchors:       {analysis.located_anchors}")
    print(f"Eligible targets:      {analysis.targets_without_location}")
    print(f"Ignored (raw GPS):     {analysis.ignored_with_gps}")
    print(f"Ignored (no time):     {analysis.ignored_without_capture_time}")
    print(f"Suggestions:           {len(analysis.suggestions)}")
    print(f"Ambiguous skipped:     {analysis.ambiguous}")
    print(f"No anchor in window:   {analysis.no_anchor_in_window}")
    for suggestion in analysis.suggestions[:10]:
        print(
            f"  logical photo {suggestion.logical_photo_id} -> "
            f"{suggestion.place_name} "
            f"(confidence {suggestion.confidence:.2f}, "
            f"nearest {suggestion.nearest_seconds}s, "
            f"before={suggestion.anchors_before}, after={suggestion.anchors_after})"
        )

    if not args.apply:
        return 0
    if not analysis.suggestions:
        print("Nothing to apply.")
        return 0

    init_db()  # Creates only registered, missing tables.
    try:
        with SessionLocal() as session:
            result = apply_time_context_suggestions(
                session, analysis, limit=args.limit
            )
    except SQLAlchemyError as error:
        parser.exit(status=3, message=f"时间邻近建议写入失败: {error}\n")

    print(f"Applied:               {result.applied}")
    print(f"Created:               {result.created}")
    print(f"Updated:               {result.updated}")
    print(f"Unchanged:             {result.unchanged}")
    print(f"Protected:             {result.protected}")
    print(f"Skipped (stale):       {result.skipped}")
    print(f"Errors:                {len(result.errors)}")
    for detail in result.errors[:10]:
        print(
            f"Error: logical photo {detail.logical_photo_id} [{detail.error_type}]: {detail.message}",
            file=sys.stderr,
        )
    return 1 if result.errors else 0


if __name__ == "__main__":
    raise SystemExit(main())