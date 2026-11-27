"""Shift capture_time for a camera whose clock was wrong.

Preview by default; use --apply to write. Original files are never touched.

Example (Sony ILCE-6000 was +119 days from 2025 onward):
  python scripts\\shift_camera_dates.py --camera "ILCE-6000" --days -119 --from 2025-01-01
  python scripts\\shift_camera_dates.py --camera "ILCE-6000" --days -119 --from 2025-01-01 --apply
"""

from __future__ import annotations

import argparse
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB = Path(__file__).resolve().parents[1] / "data" / "photolibrary.db"


def main() -> int:
    parser = argparse.ArgumentParser(description="Shift capture_time for one camera model")
    parser.add_argument("--camera", required=True, help="camera model, e.g. ILCE-6000")
    parser.add_argument("--days", type=int, required=True, help="days to add (negative to go back)")
    parser.add_argument("--from", dest="from_date", default="2025-01-01")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    con = sqlite3.connect(str(DB), timeout=30)
    con.execute("PRAGMA foreign_keys=ON")
    try:
        cur = con.cursor()
        where = "camera_model LIKE ? AND capture_time >= ?"
        like = f"%{args.camera}%"
        total = cur.execute(f"SELECT COUNT(*) FROM photos WHERE {where}", (like, args.from_date)).fetchone()[0]
        samples = cur.execute(
            f"SELECT id, file_name, capture_time FROM photos WHERE {where} ORDER BY capture_time LIMIT 5",
            (like, args.from_date),
        ).fetchall()
        print("matched:", total)
        for row in samples:
            print(" ", row)
        if not args.apply:
            print("preview only; add --apply to write")
            return 0
        suffix = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        backup = DB.parent / "backups" / f"photolibrary-{suffix}-before-camera-shift.db"
        backup.parent.mkdir(parents=True, exist_ok=True)
        target = sqlite3.connect(str(backup))
        try:
            con.backup(target)
        finally:
            target.close()
        cur.execute(
            f"UPDATE photos SET capture_time = datetime(capture_time, ?) WHERE {where}",
            (f"{args.days:+d} days", like, args.from_date),
        )
        updated = cur.rowcount
        con.commit()
        print("updated:", updated, "backup:", backup)
        return 0
    finally:
        con.close()


if __name__ == "__main__":
    raise SystemExit(main())