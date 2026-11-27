"""Analyze GPS locations; optionally geocode them into automatic place suggestions.

Default mode is a read-only, offline analysis. Reverse geocoding requires both
PHOTOLIBRARY_GEOCODING_ENABLED=1 and the explicit --apply flag.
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
from app.services.geocoding import (  # noqa: E402
    GeocodingClient,
    load_geocoding_config,
)
from app.services.location_assignments import (  # noqa: E402
    analyze_gps_locations,
    apply_gps_geocoding,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="GPS 逆地理编码并写入自动地点建议（默认只分析，不联网、不写入）"
    )
    parser.add_argument("--apply", action="store_true", help="联网逆地理编码并使用受控写入")
    parser.add_argument("--limit", type=int, default=None, help="本次最多处理的 Logical Photo 数量")
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="重新计算已有的自动建议（不会触碰用户确认 / 手工记录）",
    )
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.exit(status=2, message="--limit 必须大于 0\n")
    if not DATABASE_PATH.is_file():
        parser.exit(
            status=2,
            message=f"数据库不存在，分析不会创建它: {DATABASE_PATH}\n",
        )

    try:
        config = load_geocoding_config()
    except ValueError as error:
        parser.exit(status=2, message=f"逆地理编码配置错误: {error}\n")

    print("PhotoLibrary GPS Locations")
    print(f"Database:            {DATABASE_PATH}")
    print(f"Mode:                {'apply' if args.apply else 'dry-run (no network, no writes)'}")
    print(f"Geocoding enabled:   {'yes' if config.enabled else 'no'}")
    print(f"Provider endpoint:   {config.endpoint}")
    print(f"User agent:          {config.user_agent}")
    print(f"Rate limit:          {config.min_interval_seconds:g}s per request")

    with SessionLocal() as session:
        analysis = analyze_gps_locations(session)

    print(f"Logical photos:      {analysis.logical_photos}")
    print(f"With GPS:            {analysis.with_gps}")
    print(f"User protected:      {analysis.user_protected}")
    print(f"Auto assigned:       {analysis.auto_assigned}")
    print(f"Needs geocoding:     {analysis.needs_geocoding}")
    print(f"Without GPS:         {analysis.missing_gps}")
    candidates = analysis.needs_geocoding + (
        analysis.auto_assigned if args.refresh else 0
    )
    print(f"Candidates:          {candidates}")

    if not args.apply:
        if not config.enabled:
            print("Next: set PHOTOLIBRARY_GEOCODING_ENABLED=1 and rerun with --apply")
        return 0
    if not config.enabled:
        parser.exit(
            status=2,
            message="逆地理编码默认关闭：设置 PHOTOLIBRARY_GEOCODING_ENABLED=1 后再加 --apply\n",
        )
    if candidates == 0:
        print("Nothing to geocode.")
        return 0

    init_db()  # Creates only registered, missing tables.
    client = GeocodingClient(config)
    try:
        with SessionLocal() as session:
            result = apply_gps_geocoding(
                session,
                client.reverse,
                refresh_auto=args.refresh,
                limit=args.limit,
            )
    except SQLAlchemyError as error:
        parser.exit(status=3, message=f"逆地理编码写入失败: {error}\n")

    print(f"Geocoded:            {result.geocoded}")
    print(f"Created:             {result.created}")
    print(f"Updated:             {result.updated}")
    print(f"Unchanged:           {result.unchanged}")
    print(f"Places created:      {result.places_created}")
    print(f"Protected skipped:   {result.protected_skipped}")
    print(f"Auto skipped:        {result.already_auto_skipped}")
    print(f"Errors:              {len(result.errors)}")
    for detail in result.errors[:10]:
        print(
            f"Error: logical photo {detail.logical_photo_id} [{detail.error_type}]: {detail.message}",
            file=sys.stderr,
        )
    return 1 if result.errors else 0


if __name__ == "__main__":
    raise SystemExit(main())