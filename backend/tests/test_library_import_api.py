"""In-app folder import API behavior against an isolated database.

The thumbnail service writes into a temporary project root; the real data
directory is never touched. Source photos stay byte-for-byte unchanged.
"""

import json
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

from PIL import Image
from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.api import library as library_api
from app.core.database import Base, get_db
from app.main import app
from app.models import LogicalPhoto, LogicalPhotoMember, Photo
from app.services.logical_grouping import analyze_logical_groups, apply_logical_groups
from test_photos_api import get_json, request


JOB_KEYS = {
    "job_id",
    "path",
    "status",
    "stage",
    "created_at",
    "finished_at",
    "counts",
    "error",
}
COUNT_KEYS = {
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
PREVIEW_KEYS = {
    "path",
    "exists",
    "is_directory",
    "media_files",
    "standard_images",
    "raw_images",
    "edited_media",
    "sidecars",
    "note",
}
NOTE = "将增量导入，不会修改原始照片"


def send_json(method: str, path: str, payload=None) -> tuple:
    body = json.dumps(payload).encode("utf-8") if payload is not None else b""
    status, _headers, response_body = request(path, method=method, body=body)
    return status, (json.loads(response_body) if response_body else {})


def preview_json(folder: Path) -> tuple:
    return get_json(
        "/api/library/import/preview?path=" + quote(str(folder), safe="")
    )


class LibraryImportApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_dir.name)
        self.photos_dir = self.root / "照片 素材"
        self.photos_dir.mkdir()
        self.project_root = self.root / "project"
        (self.project_root / "data").mkdir(parents=True)

        database_path = self.root / "import api.db"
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
        ]
        for started in self._patches:
            started.start()
        library_api._clear_import_jobs()

        self.jpeg_names = ("a.jpg", "b.jpg", "c.jpg")
        colors = ((200, 30, 30), (30, 160, 60), (40, 60, 200))
        for name, color in zip(self.jpeg_names, colors):
            with Image.new("RGB", (32, 24), color) as image:
                image.save(self.photos_dir / name, format="JPEG")

    def tearDown(self) -> None:
        library_api._clear_import_jobs()
        for started in self._patches:
            started.stop()
        app.dependency_overrides.clear()
        self.engine.dispose()
        self.temporary_dir.cleanup()

    # ---------- helpers ----------

    def count(self, model) -> int:
        with self.SessionLocal() as session:
            return session.scalar(select(func.count()).select_from(model)) or 0

    def source_snapshot(self) -> dict:
        return {
            path.name: (path.read_bytes(), path.stat().st_mtime_ns)
            for path in sorted(self.photos_dir.iterdir())
        }

    def make_folder(self, name: str, count: int) -> Path:
        folder = self.root / name
        folder.mkdir()
        for index in range(count):
            color = ((index * 37) % 255, (index * 73) % 255, (index * 113) % 255)
            with Image.new("RGB", (20, 16), color) as image:
                image.save(folder / f"photo-{index}.jpg", format="JPEG")
        return folder

    def seed_indexed_photos(self, count: int) -> list:
        photos = []
        for index in range(count):
            name = f"SEED_{index}.JPG"
            photos.append(
                Photo(
                    file_path=f"C:\\seed-library\\{name}",
                    file_name=name,
                    extension=".jpg",
                    file_size=1,
                    capture_time=datetime(2020, 1, 1),
                )
            )
        with self.SessionLocal() as session:
            session.add_all(photos)
            session.commit()
            return [photo.id for photo in photos]

    def apply_full_grouping(self):
        with self.SessionLocal() as session:
            analysis = analyze_logical_groups(session)
        with self.SessionLocal() as session:
            return apply_logical_groups(session, analysis)

    def group_snapshot(self) -> tuple:
        with self.SessionLocal() as session:
            groups = [
                (group.id, group.representative_photo_id, group.grouping_method)
                for group in session.scalars(
                    select(LogicalPhoto).order_by(LogicalPhoto.id)
                )
            ]
            members = [
                (
                    member.id,
                    member.logical_photo_id,
                    member.photo_id,
                    member.role,
                    member.match_method,
                    member.confidence,
                )
                for member in session.scalars(
                    select(LogicalPhotoMember).order_by(LogicalPhotoMember.id)
                )
            ]
        return groups, members

    def start_import(self, payload: dict) -> tuple:
        with patch("app.api.library._start_import_job") as start_mock:
            status, body = send_json("POST", "/api/library/import", payload)
        if status == 200:
            start_mock.assert_called_once_with(body["job_id"])
        else:
            start_mock.assert_not_called()
        return status, body

    def import_folder(self, **overrides) -> tuple:
        payload = {"path": str(self.photos_dir)}
        payload.update(overrides)
        status, body = self.start_import(payload)
        self.assertEqual(status, 200)
        library_api._run_import_job(body["job_id"])
        return body["job_id"], get_json(
            f"/api/library/import/jobs/{body['job_id']}"
        )[1]

    # ---------- preview ----------

    def test_preview_counts_supported_media_without_writing(self) -> None:
        status, body = preview_json(self.photos_dir)
        self.assertEqual(status, 200)
        self.assertEqual(set(body), PREVIEW_KEYS)
        self.assertEqual(body["path"], str(self.photos_dir.resolve()))
        self.assertTrue(body["exists"])
        self.assertTrue(body["is_directory"])
        self.assertEqual(body["media_files"], 3)
        self.assertEqual(body["standard_images"], 3)
        self.assertEqual(body["raw_images"], 0)
        self.assertEqual(body["edited_media"], 0)
        self.assertEqual(body["sidecars"], 0)
        self.assertEqual(body["note"], NOTE)
        self.assertEqual(self.count(Photo), 0)

    def test_preview_invalid_missing_and_file_paths(self) -> None:
        missing = self.root / "missing folder"
        status, body = preview_json(missing)
        self.assertEqual(status, 200)
        self.assertEqual(body["path"], str(missing.resolve()))
        self.assertFalse(body["exists"])
        self.assertFalse(body["is_directory"])
        self.assertEqual(
            (
                body["media_files"],
                body["standard_images"],
                body["raw_images"],
                body["edited_media"],
                body["sidecars"],
            ),
            (0, 0, 0, 0, 0),
        )
        self.assertEqual(body["note"], NOTE)

        plain_file = self.root / "not-a-folder.jpg"
        plain_file.write_bytes(b"not really a jpeg")
        status, body = preview_json(plain_file)
        self.assertEqual(status, 200)
        self.assertTrue(body["exists"])
        self.assertFalse(body["is_directory"])
        self.assertEqual(body["media_files"], 0)

        status, body = get_json("/api/library/import/preview")
        self.assertEqual(status, 200)
        self.assertFalse(body["exists"])
        self.assertFalse(body["is_directory"])
        self.assertEqual(body["media_files"], 0)

    def test_preview_and_import_reject_data_directory(self) -> None:
        data_dir = self.project_root / "data"
        status, body = preview_json(data_dir)
        self.assertEqual(status, 422)
        self.assertEqual(body["detail"], "不能导入 PhotoLibrary 数据目录")

        nested = data_dir / "thumbnails"
        nested.mkdir()
        status, body = preview_json(nested)
        self.assertEqual(status, 422)
        self.assertEqual(body["detail"], "不能导入 PhotoLibrary 数据目录")

        status, body = self.start_import({"path": str(data_dir)})
        self.assertEqual(status, 422)
        self.assertEqual(body["detail"], "不能导入 PhotoLibrary 数据目录")
        self.assertEqual(get_json("/api/library/import/jobs")[1]["items"], [])

    # ---------- import job ----------

    def test_import_runs_all_stages_and_persists(self) -> None:
        before = self.source_snapshot()
        job_id, job = self.import_folder()
        self.assertEqual(set(job), JOB_KEYS)
        self.assertEqual(job["job_id"], job_id)
        self.assertEqual(job["path"], str(self.photos_dir.resolve()))
        self.assertEqual(job["status"], "done")
        self.assertEqual(job["stage"], "done")
        self.assertIsNotNone(job["finished_at"])
        self.assertIsNone(job["error"])
        self.assertEqual(set(job["counts"]), COUNT_KEYS)
        self.assertEqual(
            job["counts"],
            {
                "scanned_files": 3,
                "media_assets": 3,
                "new": 3,
                "updated": 0,
                "unchanged": 0,
                "missing_marked": 0,
                "metadata_errors": 0,
                "scan_errors": 0,
                "thumbnail_total": 3,
                "thumbnail_generated": 3,
                "thumbnail_skipped": 0,
                "thumbnail_errors": 0,
                "logical_photos": 3,
                "members": 3,
                "two_member_groups": 0,
                "singletons": 3,
            },
        )
        self.assertEqual(self.count(Photo), 3)
        self.assertEqual(self.count(LogicalPhoto), 3)
        self.assertEqual(self.count(LogicalPhotoMember), 3)
        with self.SessionLocal() as session:
            photos = session.scalars(select(Photo)).all()
            self.assertTrue(all(photo.thumbnail_path for photo in photos))
            for photo in photos:
                self.assertTrue(photo.thumbnail_path.startswith("data/thumbnails/"))
                self.assertTrue(
                    (self.project_root / photo.thumbnail_path).is_file()
                )
        self.assertEqual(self.source_snapshot(), before)
        self.assertEqual(
            {path.name for path in self.photos_dir.iterdir()},
            set(self.jpeg_names),
        )

    def test_reimport_is_idempotent(self) -> None:
        _, first = self.import_folder()
        self.assertEqual(first["counts"]["new"], 3)
        _, second = self.import_folder()
        self.assertEqual(second["status"], "done")
        self.assertEqual(second["counts"]["new"], 0)
        self.assertEqual(second["counts"]["updated"], 0)
        self.assertEqual(second["counts"]["unchanged"], 3)
        self.assertEqual(second["counts"]["thumbnail_generated"], 0)
        self.assertEqual(second["counts"]["thumbnail_skipped"], 3)
        self.assertEqual(second["counts"]["thumbnail_errors"], 0)
        self.assertEqual(second["counts"]["logical_photos"], 3)
        self.assertEqual(second["counts"]["members"], 3)
        self.assertEqual(self.count(Photo), 3)
        self.assertEqual(self.count(LogicalPhoto), 3)

    def test_import_can_skip_thumbnails_and_grouping(self) -> None:
        _, job = self.import_folder(generate_thumbnails=False, group=False)
        self.assertEqual(job["status"], "done")
        counts = job["counts"]
        self.assertEqual(counts["new"], 3)
        self.assertEqual(counts["thumbnail_total"], 0)
        self.assertEqual(counts["thumbnail_generated"], 0)
        self.assertEqual(counts["logical_photos"], 0)
        self.assertEqual(counts["members"], 0)
        self.assertEqual(self.count(Photo), 3)
        self.assertEqual(self.count(LogicalPhoto), 0)
        with self.SessionLocal() as session:
            photos = session.scalars(select(Photo)).all()
            self.assertTrue(all(photo.thumbnail_path is None for photo in photos))

    def test_import_invalid_paths_are_422(self) -> None:
        plain_file = self.root / "folder-less.jpg"
        plain_file.write_bytes(b"x")
        invalid_payloads = (
            {"path": str(self.root / "does not exist")},
            {"path": str(plain_file)},
            {"path": ""},
            {"path": "   "},
            {"path": None},
            {"path": 123},
            {},
        )
        for payload in invalid_payloads:
            with self.subTest(payload=str(payload)[:60]):
                self.assertEqual(
                    send_json("POST", "/api/library/import", payload)[0], 422
                )
        self.assertEqual(get_json("/api/library/import/jobs")[1]["items"], [])

    def test_import_body_flag_validation(self) -> None:
        for payload in (
            {"path": str(self.photos_dir), "generate_thumbnails": "maybe"},
            {"path": str(self.photos_dir), "group": "maybe"},
        ):
            with self.subTest(payload=str(payload)[:80]):
                self.assertEqual(
                    send_json("POST", "/api/library/import", payload)[0], 422
                )

    def test_unknown_job_is_404(self) -> None:
        status, body = get_json("/api/library/import/jobs/not-a-real-job")
        self.assertEqual(status, 404)
        self.assertIn("detail", body)

    def test_jobs_list_is_recent_first_and_capped(self) -> None:
        _, first = self.import_folder()
        _, second = self.import_folder()
        status, body = get_json("/api/library/import/jobs")
        self.assertEqual(status, 200)
        self.assertEqual(len(body["items"]), 2)
        self.assertEqual(body["items"][0]["job_id"], second["job_id"])
        self.assertEqual(body["items"][1]["job_id"], first["job_id"])
        for item in body["items"]:
            self.assertEqual(set(item), JOB_KEYS)

        for index in range(25):
            library_api._register_job(
                library_api._new_job(
                    f"fake-{index}", str(self.photos_dir), True, True
                )
            )
        capped = get_json("/api/library/import/jobs")[1]["items"]
        self.assertEqual(len(capped), library_api.MAX_RECENT_JOBS)
        self.assertEqual(capped[0]["job_id"], "fake-24")
        self.assertNotIn("fake-0", [item["job_id"] for item in capped])
        self.assertIn("fake-5", [item["job_id"] for item in capped])

    def test_post_calls_init_db(self) -> None:
        with patch("app.api.library.init_db") as init_mock:
            status, _body = self.start_import({"path": str(self.photos_dir)})
        self.assertEqual(status, 200)
        init_mock.assert_called_once_with()

    # ---------- background thread and failures ----------

    def test_polling_job_through_api_until_done(self) -> None:
        status, body = send_json(
            "POST", "/api/library/import", {"path": str(self.photos_dir)}
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "queued")
        deadline = time.time() + 30
        job = None
        while time.time() < deadline:
            status, job = get_json(
                f"/api/library/import/jobs/{body['job_id']}"
            )
            self.assertEqual(status, 200)
            if job["status"] in ("done", "failed"):
                break
            time.sleep(0.05)
        self.assertIsNotNone(job)
        self.assertEqual(job["status"], "done")
        self.assertEqual(job["counts"]["new"], 3)
        self.assertEqual(job["counts"]["logical_photos"], 3)

    def test_failed_thumbnail_stage_keeps_partial_counts(self) -> None:
        with patch(
            "app.api.library.generate_missing_thumbnails",
            side_effect=RuntimeError("simulated thumbnail failure"),
        ):
            _, job = self.import_folder()
        self.assertEqual(job["status"], "failed")
        self.assertEqual(job["stage"], "failed")
        self.assertIn("导入失败", job["error"])
        self.assertIn("simulated thumbnail failure", job["error"])
        self.assertIsNotNone(job["finished_at"])
        self.assertEqual(job["counts"]["new"], 3)
        self.assertEqual(job["counts"]["thumbnail_generated"], 0)
        self.assertEqual(self.count(Photo), 3)

    def test_failed_scan_stage_reports_chinese_error(self) -> None:
        with patch(
            "app.api.library.sync_library",
            side_effect=RuntimeError("simulated scan failure"),
        ):
            _, job = self.import_folder()
        self.assertEqual(job["status"], "failed")
        self.assertIn("导入失败", job["error"])
        self.assertIn("simulated scan failure", job["error"])
        self.assertEqual(job["counts"], {key: 0 for key in COUNT_KEYS})


    # ---------- importing into an already populated library ----------

    def test_import_into_existing_grouping_keeps_existing_groups(self) -> None:
        first_folder = self.make_folder("第一批", 2)
        _first_id, first_job = self.import_folder(path=str(first_folder))
        self.assertEqual(first_job["status"], "done")
        self.assertEqual(first_job["counts"]["logical_photos"], 2)
        before_groups, before_members = self.group_snapshot()
        self.assertEqual((len(before_groups), len(before_members)), (2, 2))

        second_folder = self.make_folder("第二批", 3)
        job_id, job = self.import_folder(path=str(second_folder))
        self.assertEqual(job["job_id"], job_id)
        self.assertEqual(job["status"], "done")
        self.assertIsNone(job["error"])
        self.assertEqual(job["counts"]["new"], 3)
        self.assertEqual(job["counts"]["logical_photos"], 5)
        self.assertEqual(job["counts"]["members"], 5)
        self.assertEqual(job["counts"]["two_member_groups"], 0)
        self.assertEqual(job["counts"]["singletons"], 3)

        after_groups, after_members = self.group_snapshot()
        self.assertEqual(after_groups[:2], before_groups)
        self.assertEqual(after_members[:2], before_members)
        self.assertEqual((len(after_groups), len(after_members)), (5, 5))

        status_body = get_json("/api/logical-photos/status")[1]
        self.assertEqual(status_body["physical_photos"], 5)
        self.assertEqual(status_body["grouped_photos"], 5)
        self.assertEqual(status_body["ungrouped_photos"], 0)
        self.assertEqual(status_body["logical_photos"], 5)
        self.assertTrue(status_body["grouping_complete"])

        _repeat_id, repeated = self.import_folder(path=str(second_folder))
        self.assertEqual(repeated["status"], "done")
        self.assertEqual(repeated["counts"]["new"], 0)
        self.assertEqual(repeated["counts"]["unchanged"], 3)
        self.assertEqual(repeated["counts"]["logical_photos"], 5)
        self.assertEqual(self.group_snapshot(), (after_groups, after_members))

    def test_import_into_seeded_full_apply_library(self) -> None:
        seeded_ids = self.seed_indexed_photos(2)
        self.apply_full_grouping()
        before_groups, before_members = self.group_snapshot()
        self.assertEqual((len(before_groups), len(before_members)), (2, 2))

        job_id, job = self.import_folder()
        self.assertEqual(job["job_id"], job_id)
        self.assertEqual(job["status"], "done")
        self.assertIsNone(job["error"])
        self.assertEqual(job["counts"]["new"], 3)
        self.assertEqual(job["counts"]["logical_photos"], 5)
        self.assertEqual(job["counts"]["members"], 5)
        self.assertEqual(job["counts"]["singletons"], 3)
        self.assertEqual(job["counts"]["two_member_groups"], 0)
        self.assertEqual(job["counts"]["thumbnail_generated"], 3)

        after_groups, after_members = self.group_snapshot()
        self.assertEqual(after_groups[:2], before_groups)
        self.assertEqual(after_members[:2], before_members)
        self.assertEqual((len(after_groups), len(after_members)), (5, 5))
        self.assertEqual(
            len(
                [
                    member
                    for member in after_members
                    if member[2] in set(seeded_ids)
                ]
            ),
            2,
        )

        status_body = get_json("/api/logical-photos/status")[1]
        self.assertEqual(status_body["physical_photos"], 5)
        self.assertEqual(status_body["grouped_photos"], 5)
        self.assertEqual(status_body["ungrouped_photos"], 0)
        self.assertTrue(status_body["grouping_complete"])

        _repeat_id, repeated = self.import_folder()
        self.assertEqual(repeated["status"], "done")
        self.assertEqual(repeated["counts"]["new"], 0)
        self.assertEqual(repeated["counts"]["unchanged"], 3)
        self.assertEqual(repeated["counts"]["logical_photos"], 5)
        self.assertEqual(self.group_snapshot(), (after_groups, after_members))

if __name__ == "__main__":
    unittest.main()
