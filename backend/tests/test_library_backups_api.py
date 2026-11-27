"""SQLite backup/restore API behavior against an isolated temp database."""

import json
import os
import re
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.api import library as library_api
from app.core.database import Base, get_db
from app.main import app
from app.models import Place
from app.services import backups as backups_service
from test_photos_api import get_json, request


BACKUP_ITEM_KEYS = {"name", "path", "size_bytes", "created_at"}
NAME_PATTERN = re.compile(r"^photolibrary-\d{8}T\d{12}Z-[A-Za-z0-9_.-]+\.db$")


def send_json(method: str, path: str, payload=None) -> tuple:
    body = json.dumps(payload).encode("utf-8") if payload is not None else b""
    status, _headers, response_body = request(path, method=method, body=body)
    return status, (json.loads(response_body) if response_body else {})


class LibraryBackupsApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_dir.name)
        self.project_root = self.root / "project"
        self.backup_dir = self.project_root / "data" / "backups"
        self.db_path = self.root / "db" / "photolibrary.db"
        self.db_path.parent.mkdir(parents=True)

        self.engine = create_engine(
            URL.create("sqlite+pysqlite", database=str(self.db_path))
        )
        Base.metadata.create_all(bind=self.engine)
        self.SessionLocal = sessionmaker(bind=self.engine)

        def isolated_db():
            with self.SessionLocal() as session:
                yield session

        app.dependency_overrides[get_db] = isolated_db
        self._patches = [
            patch("app.services.backups.PROJECT_ROOT", self.project_root),
            patch("app.services.backups.DATABASE_PATH", self.db_path),
            patch("app.api.library.SessionLocal", self.SessionLocal),
        ]
        for started in self._patches:
            started.start()
        library_api._clear_import_jobs()
        library_api._clear_organize_jobs()

    def tearDown(self) -> None:
        library_api._clear_import_jobs()
        library_api._clear_organize_jobs()
        for started in self._patches:
            started.stop()
        app.dependency_overrides.clear()
        self.engine.dispose()
        self.temporary_dir.cleanup()

    # ---------- helpers ----------

    def add_place(self, name: str = "Lost place") -> int:
        with self.SessionLocal() as session:
            place = Place(name=name, country="Japan", city="Kyoto")
            session.add(place)
            session.commit()
            return place.id

    def place_count(self) -> int:
        self.engine.dispose()
        with self.SessionLocal() as session:
            return (
                session.scalar(select(func.count()).select_from(Place)) or 0
            )

    def place_names(self) -> list:
        self.engine.dispose()
        with self.SessionLocal() as session:
            return [
                place.name
                for place in session.scalars(select(Place).order_by(Place.id))
            ]

    def backup_files(self) -> list:
        if not self.backup_dir.is_dir():
            return []
        return sorted(self.backup_dir.glob("photolibrary-*.db"))

    def sqlite_rows(self, path: Path, table: str) -> int:
        connection = sqlite3.connect(str(path))
        try:
            return connection.execute(
                f"SELECT COUNT(*) FROM {table}"
            ).fetchone()[0]
        finally:
            connection.close()

    def sqlite_integrity(self, path: Path) -> str:
        connection = sqlite3.connect(str(path))
        try:
            return connection.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            connection.close()

    # ---------- create / list ----------

    def test_create_backup_returns_metadata_and_valid_sqlite(self) -> None:
        self.add_place("Kiyomizu-dera")
        status, body = send_json(
            "POST", "/api/library/backups", {"reason": "unit test"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(set(body), BACKUP_ITEM_KEYS)
        self.assertRegex(body["name"], NAME_PATTERN)
        self.assertIn("-unit-test.db", body["name"])
        backup_path = Path(body["path"])
        self.assertTrue(backup_path.is_file())
        self.assertTrue(backup_path.resolve().is_relative_to(self.backup_dir))
        self.assertEqual(body["size_bytes"], backup_path.stat().st_size)
        self.assertGreater(body["size_bytes"], 0)
        self.assertEqual(self.sqlite_integrity(backup_path), "ok")
        self.assertEqual(self.sqlite_rows(backup_path, "places"), 1)

    def test_create_backup_without_body_uses_manual_reason(self) -> None:
        self.add_place()
        status, body = send_json("POST", "/api/library/backups")
        self.assertEqual(status, 200)
        self.assertTrue(body["name"].endswith("-manual.db"))
        self.assertTrue(Path(body["path"]).is_file())

    def test_list_is_newest_first_and_pruned_to_20(self) -> None:
        self.add_place()
        for _ in range(25):
            backups_service.create_backup("auto")
            time.sleep(0.002)
        files = self.backup_files()
        self.assertEqual(len(files), 20)

        metadata = backups_service.list_backups()
        self.assertEqual(len(metadata), 20)
        self.assertEqual(
            [item["created_at"] for item in metadata],
            sorted(
                (item["created_at"] for item in metadata), reverse=True
            ),
        )
        status, listing = get_json("/api/library/backups")
        self.assertEqual(status, 200)
        self.assertEqual(len(listing["items"]), 20)
        for item in listing["items"]:
            self.assertEqual(set(item), BACKUP_ITEM_KEYS)
            self.assertTrue(Path(item["path"]).is_file())
        self.assertEqual(
            [item["name"] for item in listing["items"]],
            [item["name"] for item in metadata],
        )
        status, limited = get_json("/api/library/backups?limit=5")
        self.assertEqual(status, 200)
        self.assertEqual(len(limited["items"]), 5)
        self.assertEqual(
            [item["name"] for item in limited["items"]],
            [item["name"] for item in metadata[:5]],
        )

    # ---------- validation ----------

    def test_invalid_names_are_rejected(self) -> None:
        invalid_names = (
            "not-a-backup.db",
            "photolibrary-bad.txt",
            "photolibrary-.db",
            "photolibrary-",
            ".db",
        )
        for name in invalid_names:
            with self.subTest(name=name):
                status, body = send_json(
                    "POST", f"/api/library/backups/{name}/restore"
                )
                self.assertEqual(status, 422)
                self.assertIn("detail", body)

        for name in ("../evil.db", "..\\evil.db", "/tmp/x.db", ""):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    backups_service.restore_backup(name)

    def test_unknown_backup_is_404_and_missing_db_backup_is_409(self) -> None:
        unknown = "photolibrary-20260101T000000000000Z-manual.db"
        status, body = send_json(
            "POST", f"/api/library/backups/{unknown}/restore"
        )
        self.assertEqual(status, 404)
        self.assertEqual(body["detail"], "备份不存在")

        with patch(
            "app.services.backups.DATABASE_PATH",
            self.root / "missing" / "photolibrary.db",
        ):
            status, body = send_json("POST", "/api/library/backups", {})
        self.assertEqual(status, 409)
        self.assertIn("detail", body)

    def test_backup_api_validation(self) -> None:
        for query in ("limit=0", "limit=201", "limit=abc"):
            with self.subTest(query=query):
                self.assertEqual(
                    get_json(f"/api/library/backups?{query}")[0], 422
                )
        self.add_place()
        status, _body = send_json(
            "POST", "/api/library/backups", {"reason": 123}
        )
        self.assertEqual(status, 422)

    # ---------- restore ----------

    def test_restore_roundtrip_restores_data_and_creates_safety_backup(
        self,
    ) -> None:
        self.add_place("Fushimi Inari Taisha")
        status, created = send_json(
            "POST", "/api/library/backups", {"reason": "before-mistake"}
        )
        self.assertEqual(status, 200)
        chosen_name = created["name"]
        chosen_path = Path(created["path"])
        self.assertTrue(chosen_path.is_file())

        with self.SessionLocal() as session:
            place = session.scalar(select(Place))
            session.delete(place)
            session.commit()
        self.assertEqual(self.place_count(), 0)

        status, restored = send_json(
            "POST", f"/api/library/backups/{chosen_name}/restore"
        )
        self.assertEqual(status, 200)
        self.assertTrue(restored["restored"])
        safety_name = restored["safety_backup"]
        self.assertIsNotNone(safety_name)
        self.assertNotEqual(safety_name, chosen_name)
        self.assertRegex(safety_name, NAME_PATTERN)
        self.assertIn("-before-restore.db", safety_name)
        safety_path = self.backup_dir / safety_name
        self.assertTrue(safety_path.is_file())
        # The chosen backup file itself must never be deleted or overwritten.
        self.assertTrue(chosen_path.is_file())
        self.assertEqual(
            self.sqlite_rows(chosen_path, "places"), 1
        )
        # The safety backup captured the pre-restore (deleted) state.
        self.assertEqual(self.sqlite_integrity(safety_path), "ok")
        self.assertEqual(self.sqlite_rows(safety_path, "places"), 0)
        # The live database contains the restored row again.
        self.assertEqual(self.place_count(), 1)
        self.assertEqual(self.place_names(), ["Fushimi Inari Taisha"])

    def test_restore_accepts_a_manually_renamed_backup(self) -> None:
        self.add_place("Renamed source")
        _status, created = send_json(
            "POST", "/api/library/backups", {"reason": "rename-test"}
        )
        renamed = self.backup_dir / "photolibrary-renamed-copy.db"
        renamed.write_bytes(Path(created["path"]).read_bytes())

        status, restored = send_json(
            "POST", "/api/library/backups/photolibrary-renamed-copy.db/restore"
        )
        self.assertEqual(status, 200)
        self.assertTrue(restored["restored"])
        self.assertIsNotNone(restored["safety_backup"])
        self.assertTrue(renamed.is_file())
        self.assertEqual(self.place_names(), ["Renamed source"])

    # ---------- automatic pre-mutation backups ----------

    def test_ensure_backup_before_mutation_throttles_and_never_raises(
        self,
    ) -> None:
        self.add_place()
        first = backups_service.ensure_backup_before_mutation("before-import")
        self.assertIsNotNone(first)
        self.assertEqual(len(self.backup_files()), 1)
        self.assertTrue(Path(first["path"]).is_file())

        second = backups_service.ensure_backup_before_mutation("before-import")
        self.assertIsNone(second)
        self.assertEqual(len(self.backup_files()), 1)

        newest_path = Path(first["path"])
        old_time = time.time() - 120
        os.utime(newest_path, (old_time, old_time))
        third = backups_service.ensure_backup_before_mutation("before-import")
        self.assertIsNotNone(third)
        self.assertEqual(len(self.backup_files()), 2)

        with patch(
            "app.services.backups.DATABASE_PATH",
            self.root / "missing" / "photolibrary.db",
        ):
            self.assertIsNone(
                backups_service.ensure_backup_before_mutation("before-import")
            )
        with patch(
            "app.services.backups.create_backup",
            side_effect=RuntimeError("simulated failure"),
        ):
            self.assertIsNone(
                backups_service.ensure_backup_before_mutation("before-import")
            )

    def test_import_and_organize_jobs_take_automatic_backups(self) -> None:
        ensure_mock = Mock(return_value=None)
        with patch(
            "app.api.library.ensure_backup_before_mutation", ensure_mock
        ):
            import_job = library_api._new_job(
                "job-import", str(self.root / "photos"), False, False
            )
            library_api._register_job(import_job)
            sync_result = SimpleNamespace(
                scanned_files=0,
                media_assets=0,
                new=0,
                updated=0,
                unchanged=0,
                missing_marked=0,
                metadata_errors=0,
                scan_errors=0,
            )
            with patch(
                "app.api.library.sync_library", return_value=sync_result
            ):
                library_api._run_import_job("job-import")
            self.assertEqual(
                ensure_mock.call_args.args[0], "before-import"
            )

            organize_job = library_api._new_organize_job(
                "job-organize",
                str(self.root / "source"),
                str(self.root / "target"),
                "copy",
                "loose",
            )
            library_api._register_organize_job(organize_job)
            execute_result = SimpleNamespace(
                planned=0,
                organized=0,
                copied=0,
                moved=0,
                undated=0,
                skipped_conflict=0,
                already_in_place=0,
                errors=0,
                manifest_path="manifest.json",
                counts={},
            )
            with patch(
                "app.api.library.build_organize_plan",
                return_value=SimpleNamespace(),
            ), patch(
                "app.api.library.execute_organize_plan",
                return_value=execute_result,
            ):
                library_api._run_organize_job("job-organize")
            self.assertEqual(
                ensure_mock.call_args.args[0], "before-organize"
            )

        self.assertEqual(
            library_api._snapshot_job("job-import")["status"], "done"
        )
        self.assertEqual(
            library_api._snapshot_organize_job("job-organize")["status"],
            "done",
        )


if __name__ == "__main__":
    unittest.main()
