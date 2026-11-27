"""Analyze physical Photo assets; write logical groups only with --apply."""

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
from app.services.logical_grouping import (  # noqa: E402
    ExistingGroupingConflict,
    analyze_logical_groups,
    apply_logical_groups,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="严格分析 RAW/JPG 物理资产并建立 Logical Photo")
    parser.add_argument("--apply", action="store_true", help="显式写入 Logical Photo 表")
    args = parser.parse_args()

    if not DATABASE_PATH.is_file():
        parser.exit(status=2, message=f"数据库不存在，dry-run 不会创建它: {DATABASE_PATH}\n")

    try:
        with SessionLocal() as session:
            analysis = analyze_logical_groups(session)
        print("PhotoLibrary Logical Grouping")
        print(f"Database:                  {DATABASE_PATH}")
        print(f"Mode:                      {'apply' if args.apply else 'dry-run (no writes)'}")
        print(f"Physical assets:           {analysis.physical_assets}")
        print(f"RAW + standard candidates: {analysis.pair_candidates}")
        print(f"Strict matches:            {analysis.strict_matches}")
        print(f"Candidate conflicts:       {analysis.candidate_conflicts}")
        print(f"Singletons:               {analysis.singletons}")
        print(f"Logical photos after apply:{analysis.expected_logical_photos:>8}")
        for reason, count in sorted(analysis.conflict_reasons.items()):
            print(f"Conflict reason:           {reason}: {count}")

        if not args.apply:
            return 0

        init_db()  # Creates only registered, missing tables; photos schema is unchanged.
        with SessionLocal() as session:
            current_analysis = analyze_logical_groups(session)
            if current_analysis != analysis:
                raise ExistingGroupingConflict("Physical metadata changed after dry-run; retry")
            result = apply_logical_groups(session, current_analysis)
        print(f"Applied logical photos:   {result.logical_photos}")
        print(f"Applied members:          {result.members}")
        print(f"Two-member groups:        {result.two_member_groups}")
        print(f"Singleton groups:         {result.singletons}")
        print(f"Already up to date:       {'yes' if result.unchanged else 'no'}")
        return 0
    except (ExistingGroupingConflict, ValueError, SQLAlchemyError) as error:
        parser.exit(status=3, message=f"归组未写入或已回滚: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
