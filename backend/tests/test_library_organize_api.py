"""Library organize (dry-run + copy/move) API behavior on an isolated database.

Source photos are created in temporary folders; the configured Library Root and
thumbnail/manifest outputs also live in a temporary project root.
"""

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from sqlalchemy import create_engine, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.api import library as library_api
from app.core.database import Base, get_db
from app.main import app
from app.models import LogicalPhoto, LogicalPhotoMember, Photo
from app.services.library_settings import set_library_root
from test_photos_api import get_json, request


JOB_KEYS = {
    "job_id",
    "status",
    "stage",
    "source",
    "target",
    "mode",
    "counts",
    "result",
    "error",
    "created_at",
    "finished_at",
}
ORGANIZE_RESULT_KEYS = {
    "planned",
    "organized",
    "copied",
    "moved",
    "undated",
    "skipped_conflict",
    "already_in_place",
    "errors",
    "manifest_path",
}
COUNT_KEYS = {
    "planned",
    "organized",
    "copied",
    "moved",
    "undated",
    "skipped_conflict",
    "already_in_place",
    "errors",
    "scanned_files",
    "media_assets",
    "new",
    "updated",
    "unchanged",
    "missing_marked",
    "metadata_errors",
    "scan_errors",
    "thumbnail_total",
    "thumbnail_generated",
    "thumbnail_skipped",
    "thumbnail_errors",
    "logical_photos",
    "members",
    "two_member_groups",
    "singletons",
}


def send_json(method: str, path: str, payload=None) -> tuple:
    body = json.dumps(payload).encode("utf-8") if payload is not None else b""
    status, _headers, response_body = request(path, method=method, body=body)
    return status, (json.loads(response_body) if response_body else {})


class LibraryOrganizeApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_dir.name)
        self.project_root = self.root / "project"
        (self.project_root / "data").mkdir(parents=True)
        self.library = self.root / "图库"
        self.library.mkdir()
        self.source = self.root / "待整理 照片"
        self.source.mkdir()

        database_path = self.root / "organize api.db"
        self.engine = create_engine(
            URL.create("sqlite+pysqlite", database=str(database_path))
        )
        Base.metadata.create_all(bind=self.engine)
        self.SessionLocal = sessionmaker(bind=self.engine)

        def isolated_db():
            with self.SessionLocal() as session:
                yield session

        app.dependency_overrides[get_db] = isolated_db
        self._patches = [
            patch("app.api.library.SessionLocal", self.SessionLocal),
            patch("app.api.library.init_db"),
            patch("app.api.library.PROJECT_ROOT", self.project_root),
            patch("app.services.thumbnail.PROJECT_ROOT", self.project_root),
            patch("app.services.library_organizer.PROJECT_ROOT", self.project_root),
            patch("app.services.library_settings.PROJECT_ROOT", self.project_root),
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

    def make_jpeg(
        self, path: Path, date_text: str = None, color=(120, 30, 60)
    ) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        with Image.new("RGB", (24, 18), color) as image:
            if date_text:
                exif = Image.Exif()
                exif[36867] = date_text
                image.save(path, format="JPEG", exif=exif.tobytes())
            else:
                image.save(path, format="JPEG")
        return path

    def configure_root(self, path: Path = None) -> None:
        with self.SessionLocal() as session:
            set_library_root(session, str(path or self.library))

    def count(self, model) -> int:
        with self.SessionLocal() as session:
            return len(session.scalars(select(model)).all())

    def photos(self) -> list:
        with self.SessionLocal() as session:
            return session.scalars(select(Photo).order_by(Photo.id)).all()

    def start_organize(self, payload: dict) -> tuple:
        with patch("app.api.library._start_organize_job") as start_mock:
            status, body = send_json(
                "POST", "/api/library/organize", payload
            )
        if status == 200:
            start_mock.assert_called_once_with(body["job_id"])
        else:
            start_mock.assert_not_called()
        return status, body

    def organize(self, payload: dict) -> tuple:
        status, body = self.start_organize(payload)
        self.assertEqual(status, 200)
        library_api._run_organize_job(body["job_id"])
        return body["job_id"], get_json(
            f"/api/library/organize/jobs/{body['job_id']}"
        )[1]

    def preview(self, payload: dict) -> tuple:
        return send_json("POST", "/api/library/organize/preview", payload)

    # ---------- preview ----------

    def test_preview_groups_dates_and_undated_read_only(self) -> None:
        self.make_jpeg(self.source / "a.jpg", "2026:09:05 10:00:00")
        self.make_jpeg(self.source / "b.jpg", "2026:09:05 11:30:00")
        self.make_jpeg(self.source / "c.jpg", "2025:01:02 09:00:00")
        self.make_jpeg(self.source / "no-date.jpg")
        (self.source / "sidecar.xmp").write_bytes(b"sidecar")
        self.configure_root()

        status, body = self.preview(
            {"source_path": str(self.source), "scope": "source"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["source"], str(self.source.resolve()))
        self.assertEqual(body["target"], str(self.library.resolve()))
        self.assertEqual(body["scope"], "source")
        self.assertEqual(body["total"], 4)
        self.assertEqual(body["dated"], 3)
        self.assertEqual(body["undated"], 1)
        self.assertEqual(body["conflicts"], 0)
        self.assertEqual(body["already_in_place"], 0)
        self.assertEqual(
            body["by_date"],
            [
                {"date": "2025-01-02", "count": 1},
                {"date": "2026-09-05", "count": 2},
            ],
        )
        self.assertEqual(len(body["sample"]), 4)
        first = body["sample"][0]
        self.assertEqual(
            first["destination_path"],
            str(self.library.resolve() / "2026" / "2026-09-05" / "a.jpg"),
        )
        self.assertEqual(first["date"], "2026-09-05")
        self.assertIn(
            str(self.library.resolve() / "未识别日期" / "no-date.jpg"),
            [sample["destination_path"] for sample in body["sample"]],
        )
        # Read-only: no directories created and no DB rows written.
        self.assertEqual(list(self.library.iterdir()), [])
        self.assertEqual(len(list(self.source.iterdir())), 5)
        self.assertEqual(self.count(Photo), 0)

    def test_preview_loose_scope_ignores_date_subfolders(self) -> None:
        self.make_jpeg(self.library / "loose.jpg", "2026:09:05 10:00:00")
        self.make_jpeg(
            self.library / "2026" / "2026-09-05" / "already.jpg",
            "2026:09:05 11:00:00",
        )
        self.configure_root()

        status, body = self.preview({"scope": "loose"})
        self.assertEqual(status, 200)
        self.assertEqual(body["source"], str(self.library.resolve()))
        self.assertEqual(body["target"], str(self.library.resolve()))
        self.assertEqual(body["scope"], "loose")
        self.assertEqual(body["total"], 1)
        self.assertEqual(
            body["sample"][0]["destination_path"],
            str(self.library.resolve() / "2026" / "2026-09-05" / "loose.jpg"),
        )

    # ---------- execute ----------

    def test_execute_copy_organizes_and_runs_pipeline(self) -> None:
        self.make_jpeg(self.source / "a.jpg", "2026:09:05 10:00:00")
        self.make_jpeg(self.source / "b.jpg", "2026:09:05 11:00:00")
        self.make_jpeg(self.source / "undated.jpg")
        self.configure_root()

        job_id, job = self.organize(
            {"source_path": str(self.source), "scope": "source", "mode": "copy"}
        )
        self.assertEqual(set(job), JOB_KEYS)
        self.assertEqual(job["job_id"], job_id)
        self.assertEqual(job["status"], "done")
        self.assertEqual(job["stage"], "done")
        self.assertIsNone(job["error"])
        self.assertEqual(set(job["counts"]), COUNT_KEYS)
        self.assertEqual(set(job["result"]), ORGANIZE_RESULT_KEYS)
        self.assertEqual(job["result"]["planned"], 3)
        self.assertEqual(job["result"]["organized"], 3)
        self.assertEqual(job["result"]["copied"], 3)
        self.assertEqual(job["result"]["moved"], 0)
        self.assertEqual(job["result"]["undated"], 1)
        self.assertEqual(job["result"]["skipped_conflict"], 0)
        self.assertEqual(job["result"]["errors"], 0)

        dated_dir = self.library / "2026" / "2026-09-05"
        self.assertTrue((dated_dir / "a.jpg").is_file())
        self.assertTrue((dated_dir / "b.jpg").is_file())
        self.assertTrue((self.library / "未识别日期" / "undated.jpg").is_file())
        self.assertEqual(len(list(self.source.iterdir())), 3)

        manifest_path = Path(job["result"]["manifest_path"])
        self.assertTrue(manifest_path.is_file())
        self.assertTrue(
            manifest_path.resolve().is_relative_to(
                self.project_root / "data" / "organize-manifests"
            )
        )
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest["mode"], "copy")
        self.assertEqual(len(manifest["actions"]), 3)
        self.assertEqual(
            {action["action"] for action in manifest["actions"]}, {"copied"}
        )

        self.assertEqual(job["counts"]["new"], 3)
        self.assertEqual(job["counts"]["thumbnail_generated"], 3)
        self.assertEqual(job["counts"]["logical_photos"], 3)
        self.assertEqual(job["counts"]["members"], 3)
        self.assertEqual(self.count(Photo), 3)
        self.assertEqual(self.count(LogicalPhoto), 3)
        self.assertEqual(self.count(LogicalPhotoMember), 3)
        for photo in self.photos():
            self.assertIsNotNone(photo.thumbnail_path)
            self.assertTrue(
                (self.project_root / photo.thumbnail_path).is_file()
            )

    def test_execute_move_removes_sources(self) -> None:
        self.make_jpeg(self.source / "a.jpg", "2026:09:05 10:00:00")
        self.make_jpeg(self.source / "b.jpg", "2026:09:05 10:00:00")
        self.configure_root()

        _job_id, job = self.organize(
            {"source_path": str(self.source), "scope": "source", "mode": "move"}
        )
        self.assertEqual(job["status"], "done")
        self.assertEqual(job["result"]["moved"], 2)
        self.assertEqual(job["result"]["copied"], 0)
        self.assertEqual(job["result"]["organized"], 2)
        self.assertEqual(list(self.source.iterdir()), [])
        dated_dir = self.library / "2026" / "2026-09-05"
        self.assertTrue((dated_dir / "a.jpg").is_file())
        self.assertTrue((dated_dir / "b.jpg").is_file())
        self.assertEqual(job["counts"]["new"], 2)

    def test_conflict_is_skipped_and_never_overwrites(self) -> None:
        self.make_jpeg(self.source / "dup.jpg", "2026:09:05 10:00:00")
        target_file = self.library / "2026" / "2026-09-05" / "dup.jpg"
        target_file.parent.mkdir(parents=True)
        target_file.write_bytes(b"ORIGINAL CONTENT")
        self.configure_root()

        status, preview = self.preview(
            {"source_path": str(self.source), "scope": "source"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(preview["conflicts"], 1)
        self.assertEqual(preview["sample"][0]["destination_path"], str(target_file))

        _job_id, job = self.organize(
            {"source_path": str(self.source), "scope": "source", "mode": "copy"}
        )
        self.assertEqual(job["status"], "done")
        self.assertEqual(job["result"]["skipped_conflict"], 1)
        self.assertEqual(job["result"]["copied"], 0)
        self.assertEqual(job["result"]["organized"], 0)
        self.assertEqual(target_file.read_bytes(), b"ORIGINAL CONTENT")
        self.assertTrue((self.source / "dup.jpg").is_file())
        manifest = json.loads(
            Path(job["result"]["manifest_path"]).read_text(encoding="utf-8")
        )
        self.assertEqual(
            [action["action"] for action in manifest["actions"]],
            ["conflict"],
        )

    def test_duplicate_destination_in_plan_is_a_conflict(self) -> None:
        self.make_jpeg(self.source / "a" / "same.jpg", "2026:09:05 10:00:00")
        self.make_jpeg(self.source / "b" / "same.jpg", "2026:09:05 11:00:00")
        self.configure_root()
        _status, preview = self.preview(
            {"source_path": str(self.source), "scope": "source"}
        )
        self.assertEqual(preview["total"], 2)
        self.assertEqual(preview["conflicts"], 1)
        _job_id, job = self.organize(
            {"source_path": str(self.source), "scope": "source", "mode": "copy"}
        )
        self.assertEqual(job["result"]["copied"], 1)
        self.assertEqual(job["result"]["skipped_conflict"], 1)

    def test_already_in_place_is_not_copied_again(self) -> None:
        self.configure_root()
        organized = self.make_jpeg(
            self.library / "2026" / "2026-09-05" / "photo.jpg",
            "2026:09:05 10:00:00",
        )
        _status, preview = self.preview(
            {"source_path": str(organized.parent), "scope": "source"}
        )
        self.assertEqual(preview["total"], 1)
        self.assertEqual(preview["already_in_place"], 1)

        _job_id, job = self.organize(
            {"source_path": str(organized.parent), "scope": "source", "mode": "copy"}
        )
        self.assertEqual(job["result"]["already_in_place"], 1)
        self.assertEqual(job["result"]["copied"], 0)
        self.assertTrue(organized.is_file())

    def test_loose_scope_moves_only_root_files(self) -> None:
        root_file = self.make_jpeg(
            self.library / "loose.jpg", "2026:09:05 10:00:00"
        )
        organized = self.make_jpeg(
            self.library / "2026" / "2026-09-05" / "kept.jpg",
            "2026:09:05 11:00:00",
        )
        self.configure_root()

        _job_id, job = self.organize({"scope": "loose", "mode": "move"})
        self.assertEqual(job["status"], "done")
        self.assertEqual(job["result"]["moved"], 1)
        self.assertFalse(root_file.exists())
        self.assertTrue(
            (self.library / "2026" / "2026-09-05" / "loose.jpg").is_file()
        )
        self.assertTrue(organized.is_file())

    def test_polling_organize_job_through_api(self) -> None:
        self.make_jpeg(self.source / "a.jpg", "2026:09:05 10:00:00")
        self.configure_root()
        status, body = send_json(
            "POST",
            "/api/library/organize",
            {"source_path": str(self.source), "scope": "source", "mode": "copy"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "queued")
        deadline = time.time() + 60
        job = None
        while time.time() < deadline:
            status, job = get_json(
                f"/api/library/organize/jobs/{body['job_id']}"
            )
            self.assertEqual(status, 200)
            if job["status"] in ("done", "failed"):
                break
            time.sleep(0.05)
        self.assertIsNotNone(job)
        self.assertEqual(job["status"], "done")
        self.assertEqual(job["result"]["copied"], 1)

    # ---------- validation ----------

    def test_unconfigured_root_is_rejected(self) -> None:
        status, body = self.preview({"scope": "loose"})
        self.assertEqual(status, 422)
        self.assertEqual(body["detail"], "请先在设置中绑定图库文件夹")
        self.make_jpeg(self.source / "a.jpg", "2026:09:05 10:00:00")
        status, body = self.start_organize(
            {"source_path": str(self.source), "scope": "source", "mode": "copy"}
        )
        self.assertEqual(status, 422)
        self.assertEqual(body["detail"], "请先在设置中绑定图库文件夹")

    def test_organize_validation_errors(self) -> None:
        self.configure_root()
        self.make_jpeg(self.source / "a.jpg", "2026:09:05 10:00:00")
        for payload in (
            {"source_path": str(self.source), "scope": "source"},
            {"source_path": str(self.source), "scope": "source", "mode": "delete"},
            {"source_path": str(self.source), "scope": "all", "mode": "copy"},
            {"source_path": str(self.root / "missing"), "scope": "source", "mode": "copy"},
        ):
            with self.subTest(payload=payload):
                self.assertEqual(
                    send_json("POST", "/api/library/organize", payload)[0], 422
                )

        plain_file = self.root / "not-a-folder.jpg"
        plain_file.write_bytes(b"x")
        self.assertEqual(
            send_json(
                "POST",
                "/api/library/organize/preview",
                {"source_path": str(plain_file), "scope": "source"},
            )[0],
            422,
        )

        data_source = self.project_root / "data"
        self.assertEqual(
            send_json(
                "POST",
                "/api/library/organize/preview",
                {"source_path": str(data_source), "scope": "source"},
            )[0],
            422,
        )

        # Equal source/target is only allowed for the loose scope.
        status, body = send_json(
            "POST",
            "/api/library/organize/preview",
            {"source_path": str(self.library), "scope": "source"},
        )
        self.assertEqual(status, 422)

        # The Library Root cannot live inside the source folder.
        container = self.root / "container"
        inner_library = container / "inner-library"
        inner_library.mkdir(parents=True)
        with self.SessionLocal() as session:
            set_library_root(session, str(inner_library))
        status, body = send_json(
            "POST",
            "/api/library/organize/preview",
            {"source_path": str(container), "scope": "source"},
        )
        self.assertEqual(status, 422)
        self.assertIn("内部", body["detail"])

    def test_library_root_override_works_without_setting(self) -> None:
        self.make_jpeg(self.source / "a.jpg", "2026:09:05 10:00:00")
        override_root = self.root / "override-library"
        override_root.mkdir()
        status, body = self.preview(
            {
                "source_path": str(self.source),
                "scope": "source",
                "library_root": str(override_root),
            }
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["target"], str(override_root.resolve()))

    def test_unknown_job_and_jobs_list(self) -> None:
        status, body = get_json("/api/library/organize/jobs/not-a-job")
        self.assertEqual(status, 404)
        self.assertIn("detail", body)

        self.configure_root()
        self.make_jpeg(self.source / "a.jpg", "2026:09:05 10:00:00")
        first_id, _first = self.organize(
            {"source_path": str(self.source), "scope": "source", "mode": "copy"}
        )
        second_source = self.root / "second source"
        second_source.mkdir()
        self.make_jpeg(second_source / "b.jpg", "2026:09:05 10:00:00")
        second_id, _second = self.organize(
            {"source_path": str(second_source), "scope": "source", "mode": "copy"}
        )
        status, listing = get_json("/api/library/organize/jobs")
        self.assertEqual(status, 200)
        self.assertEqual(
            [item["job_id"] for item in listing["items"][:2]],
            [second_id, first_id],
        )
        for item in listing["items"]:
            self.assertEqual(set(item), JOB_KEYS)


if __name__ == "__main__":
    unittest.main()
