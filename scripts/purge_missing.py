"""Remove database records for photos whose files are gone.

Preview by default; use --apply to write. Original files are never touched.
  python scripts\\purge_missing.py
  python scripts\\purge_missing.py --apply
"""

from __future__ import annotations

import argparse
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB = Path(__file__).resolve().parents[1] / "data" / "photolibrary.db"


def main() -> int:
    parser = argparse.ArgumentParser(description="Purge missing photo records")
    parser.add_argument("--apply", action="store_true", help="write changes")
    args = parser.parse_args()

    con = sqlite3.connect(str(DB), timeout=30)
    con.execute("PRAGMA foreign_keys=ON")
    try:
        cur = con.cursor()
        photo_ids = [r[0] for r in cur.execute("SELECT id FROM photos WHERE is_missing=1")]
        logical_ids = [r[0] for r in cur.execute(
            "SELECT DISTINCT m.logical_photo_id FROM logical_photo_members m JOIN photos p ON p.id=m.photo_id WHERE p.is_missing=1"
        )]
        print("missing photos:", len(photo_ids), "logical groups:", len(logical_ids))
        if not args.apply:
            print("preview only; add --apply to write")
            return 0
        suffix = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        backup = DB.parent / "backups" / f"photolibrary-{suffix}-before-purge-missing.db"
        backup.parent.mkdir(parents=True, exist_ok=True)
        target = sqlite3.connect(str(backup))
        try:
            con.backup(target)
        finally:
            target.close()
        con.execute("BEGIN")
        def delete_ids(table, column, ids):
            if not ids:
                return 0
            marks = ",".join("?" for _ in ids)
            cur.execute(f"DELETE FROM {table} WHERE {column} IN ({marks})", ids)
            return cur.rowcount
        for table, column in [
            ("logical_photo_tags", "logical_photo_id"),
            ("photo_tag_suggestions", "logical_photo_id"),
            ("photo_embeddings", "logical_photo_id"),
            ("logical_photo_locations", "logical_photo_id"),
            ("logical_photo_location_clears", "logical_photo_id"),
            ("album_photos", "logical_photo_id"),
            ("trip_photos", "logical_photo_id"),
            ("auto_tag_processed", "logical_photo_id"),
            ("logical_photo_members", "logical_photo_id"),
        ]:
            delete_ids(table, column, logical_ids)
        delete_ids("logical_photos", "id", logical_ids)
        cur.execute("DELETE FROM logical_photos WHERE id NOT IN (SELECT logical_photo_id FROM logical_photo_members)")
        delete_ids("photo_checksums", "photo_id", photo_ids)
        delete_ids("photos", "id", photo_ids)
        con.commit()
        print("purged; backup:", backup)
        return 0
    finally:
        con.close()


if __name__ == "__main__":
    raise SystemExit(main())