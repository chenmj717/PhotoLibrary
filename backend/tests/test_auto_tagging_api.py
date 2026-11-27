"""Local auto-tagging API and service behavior on an isolated database.

No test performs network access or real inference: the urllib opener, tagger
factory and background job starters are monkeypatched.
"""

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.api import auto_tagging as auto_api
from app.core.database import Base, get_db
from app.main import app
from app.models import (
    AutoTagProcessed,
    LogicalPhoto,
    LogicalPhotoMember,
    Photo,
    PhotoTagSuggestion,
    Tag,
    LogicalPhotoTag,
)
from app.services import auto_tagging as tagger_service
from test_photos_api import get_json, request


STATUS_KEYS = {
    "runtime_available",
    "model_installed",
    "model_size_bytes",
    "model_dir",
    "labels",
    "pending_suggestions",
    "processed_photos",
}
DOWNLOAD_JOB_KEYS = {
    "job_id",
    "status",
    "stage",
    "downloaded_bytes",
    "total_bytes",
    "file",
    "error",
    "created_at",
    "finished_at",
}
RUN_JOB_KEYS = {
    "job_id",
    "status",
    "stage",
    "scope",
    "threshold",
    "processed",
    "total",
    "suggestions",
    "errors",
    "error",
    "created_at",
    "finished_at",
}


def send_json(method: str, path: str, payload=None) -> tuple:
    body = json.dumps(payload).encode("utf-8") if payload is not None else b""
    status, _headers, response_body = request(path, method=method, body=body)
    return status, (json.loads(response_body) if response_body else {})


class FakeResponse:
    def __init__(self, payload: bytes) -> None:
        self.payload = payload
        self.offset = 0
        self.headers = {"Content-Length": str(len(payload))}

    def read(self, size: int) -> bytes:
        chunk = self.payload[self.offset:self.offset + size]
        self.offset += len(chunk)
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeTagger:
    def __init__(self, scores=None, fail_tokens=()) -> None:
        self.scores = scores or [
            {"name": "风景", "score": 0.9},
            {"name": "建筑", "score": 0.4},
            {"name": "动物", "score": 0.1},
        ]
        self.fail_tokens = tuple(fail_tokens)
        self.seen_paths = []

    def classify(self, image_path) -> list:
        text = str(image_path)
        self.seen_paths.append(text)
        if any(token in text for token in self.fail_tokens):
            raise RuntimeError("simulated inference error")
        return list(self.scores)


class AutoTaggingApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_dir.name)
        self.project_root = self.root / "project"
        self.model_dir = (
            self.project_root
            / "data"
            / "models"
            / "clip-vit-base-patch32"
        )
        self.model_dir.mkdir(parents=True)

        database_path = self.root / "auto tagging.db"
        self.engine = create_engine(
            URL.create("sqlite+pysqlite", database=str(database_path))
        )
        Base.metadata.create_all(bind=self.engine)
        self.SessionLocal = sessionmaker(bind=self.engine)
        self.serial = 0

        def isolated_db():
            with self.SessionLocal() as session:
                yield session

        app.dependency_overrides[get_db] = isolated_db
        self._patches = [
            patch("app.services.auto_tagging.PROJECT_ROOT", self.project_root),
            patch(
                "app.services.auto_tagging.SessionLocal", self.SessionLocal
            ),
        ]
        for started in self._patches:
            started.start()
        auto_api._clear_auto_tag_jobs()

    def tearDown(self) -> None:
        auto_api._clear_auto_tag_jobs()
        for started in self._patches:
            started.stop()
        app.dependency_overrides.clear()
        self.engine.dispose()
        self.temporary_dir.cleanup()

    # ---------- helpers ----------

    def install_model_files(self, size: int = 32) -> None:
        for file_name in tagger_service.MODEL_FILES:
            (self.model_dir / file_name).write_bytes(b"x" * size)
        tagger_service.ensure_labels_file()

    def add_logical_photo(
        self,
        name: str = None,
        thumbnail_path: str = None,
        capture_time=None,
    ) -> int:
        self.serial += 1
        file_name = name or f"照片-{self.serial}.JPG"
        with self.SessionLocal() as session:
            photo = Photo(
                file_path=f"C:\\test-sources\\{self.serial}-{file_name}",
                file_name=file_name,
                extension=Path(file_name).suffix.casefold(),
                file_size=1,
                capture_time=capture_time,
                thumbnail_path=thumbnail_path,
            )
            session.add(photo)
            session.flush()
            logical_photo = LogicalPhoto(
                representative_photo_id=photo.id, grouping_method="singleton"
            )
            session.add(logical_photo)
            session.flush()
            session.add(
                LogicalPhotoMember(
                    logical_photo_id=logical_photo.id,
                    photo_id=photo.id,
                    role="standard_image",
                    match_method="singleton",
                    confidence=1.0,
                )
            )
            session.commit()
            return logical_photo.id

    def add_suggestion(
        self,
        logical_photo_id: int,
        name: str = "风景",
        confidence: float = 0.8,
        batch_id: str = "batch-1",
    ) -> int:
        with self.SessionLocal() as session:
            suggestion = PhotoTagSuggestion(
                logical_photo_id=logical_photo_id,
                name=name,
                confidence=confidence,
                batch_id=batch_id,
                status="suggested",
            )
            session.add(suggestion)
            session.commit()
            return suggestion.id

    def count(self, model) -> int:
        with self.SessionLocal() as session:
            return session.scalar(select(func.count()).select_from(model)) or 0

    def start_run(self, payload: dict) -> tuple:
        with patch.object(
            auto_api, "_start_auto_tagging_job"
        ) as start_mock:
            status, body = send_json("POST", "/api/auto-tagging/run", payload)
        if status == 200:
            start_mock.assert_called_once_with(body["job_id"])
        else:
            start_mock.assert_not_called()
        return status, body

    # ---------- labels / status ----------

    def test_labels_file_defaults_and_reading(self) -> None:
        path = tagger_service.ensure_labels_file()
        self.assertTrue(path.is_file())
        labels = json.loads(path.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(labels), 15)
        names = {item["name"] for item in labels}
        self.assertIn("风景", names)
        self.assertIn("夜景", names)
        self.assertTrue(all(item.get("prompt") for item in labels))
        # ensure_labels_file must not overwrite a user-edited file.
        path.write_text(
            json.dumps([{"name": "我的标签", "prompt": "custom prompt"}]),
            encoding="utf-8",
        )
        tagger_service.ensure_labels_file()
        self.assertEqual(
            tagger_service.load_labels(),
            [{"name": "我的标签", "prompt": "custom prompt"}],
        )

    def test_status_without_model(self) -> None:
        status, body = get_json("/api/auto-tagging/status")
        self.assertEqual(status, 200)
        self.assertEqual(set(body), STATUS_KEYS)
        self.assertFalse(body["model_installed"])
        self.assertEqual(body["model_size_bytes"], 0)
        self.assertEqual(body["model_dir"], str(self.model_dir))
        self.assertTrue(Path(body["model_dir"]).is_dir())
        self.assertTrue(body["labels"])
        self.assertIn("风景", {label["name"] for label in body["labels"]})
        self.assertEqual(
            (body["pending_suggestions"], body["processed_photos"]), (0, 0)
        )

    def test_status_with_model_and_counts(self) -> None:
        self.install_model_files(size=64)
        photo_id = self.add_logical_photo()
        self.add_suggestion(photo_id, "风景")
        self.add_suggestion(photo_id, "建筑", confidence=0.6)
        with self.SessionLocal() as session:
            session.add(
                AutoTagProcessed(
                    logical_photo_id=photo_id, batch_id="batch-1"
                )
            )
            session.commit()

        status, body = get_json("/api/auto-tagging/status")
        self.assertEqual(status, 200)
        self.assertTrue(body["model_installed"])
        self.assertEqual(
            body["model_size_bytes"],
            len(tagger_service.MODEL_FILES) * 64,
        )
        self.assertEqual(
            (body["pending_suggestions"], body["processed_photos"]), (2, 1)
        )

        with patch.object(
            tagger_service, "runtime_available", return_value=False
        ):
            status, body = get_json("/api/auto-tagging/status")
        self.assertFalse(body["runtime_available"])

    # ---------- model download ----------

    def test_download_model_is_atomic_and_reports_progress(self) -> None:
        payloads = {
            file_name: f"payload-{file_name}".encode("utf-8")
            for file_name in tagger_service.MODEL_FILES
        }
        calls = []

        def fake_urlopen(url, timeout=0):
            calls.append(url)
            file_name = str(url).rsplit("/", 1)[-1]
            return FakeResponse(payloads[file_name])

        progress = []
        with patch(
            "app.services.auto_tagging.urllib.request.urlopen",
            side_effect=fake_urlopen,
        ):
            result = tagger_service.download_model(
                lambda downloaded, total, file_name: progress.append(
                    (downloaded, total, file_name)
                )
            )
        self.assertTrue(result["model_installed"])
        self.assertEqual(len(calls), len(tagger_service.MODEL_FILES))
        for file_name, payload in payloads.items():
            self.assertEqual(
                (self.model_dir / file_name).read_bytes(), payload
            )
            self.assertFalse(
                (self.model_dir / f"{file_name}.part").exists()
            )
        self.assertEqual(
            {call[2] for call in progress}, set(tagger_service.MODEL_FILES)
        )
        self.assertTrue(
            all(downloaded <= total for downloaded, total, _ in progress)
        )
        labels_path = self.model_dir / "labels.json"
        self.assertTrue(labels_path.is_file())

        # Existing files are not downloaded again.
        calls.clear()
        with patch(
            "app.services.auto_tagging.urllib.request.urlopen",
            side_effect=fake_urlopen,
        ):
            tagger_service.download_model()
        self.assertEqual(calls, [])

    def test_download_model_failure_cleans_partial_file(self) -> None:
        def failing_urlopen(url, timeout=0):
            raise OSError("simulated network failure")

        with patch(
            "app.services.auto_tagging.urllib.request.urlopen",
            side_effect=failing_urlopen,
        ):
            with self.assertRaises(RuntimeError):
                tagger_service.download_model()
        self.assertFalse(
            (self.model_dir / tagger_service.MODEL_FILES[0]).exists()
        )
        self.assertEqual(list(self.model_dir.glob("*.part")), [])

    def test_model_download_job_api(self) -> None:
        def fake_download(progress=None):
            if progress is not None:
                progress(10, 20, "vision_model_quantized.onnx")
                progress(20, 20, "vision_model_quantized.onnx")
            return {"model_installed": True}

        with patch.object(
            auto_api, "_start_model_download_job"
        ) as start_mock, patch.object(
            tagger_service, "download_model", side_effect=fake_download
        ):
            status, body = send_json(
                "POST", "/api/auto-tagging/model/download"
            )
            self.assertEqual(status, 200)
            self.assertEqual(body["status"], "queued")
            start_mock.assert_called_once_with(body["job_id"])
            auto_api._run_model_download_job(body["job_id"])
        status, job = get_json(
            f"/api/auto-tagging/model/jobs/{body['job_id']}"
        )
        self.assertEqual(status, 200)
        self.assertEqual(set(job), DOWNLOAD_JOB_KEYS)
        self.assertEqual(job["status"], "done")
        self.assertEqual(job["stage"], "done")
        self.assertEqual(
            (job["downloaded_bytes"], job["total_bytes"]), (20, 20)
        )
        self.assertIsNone(job["error"])
        self.assertIsNotNone(job["finished_at"])
        listing = get_json("/api/auto-tagging/model/jobs")[1]
        self.assertEqual(listing["items"][0]["job_id"], body["job_id"])
        self.assertEqual(
            get_json("/api/auto-tagging/model/jobs/unknown")[0], 404
        )

    # ---------- service: run + suggestions ----------

    def test_run_service_stores_suggestions_and_processed_rows(self) -> None:
        first = self.add_logical_photo("one.jpg")
        second = self.add_logical_photo("two.jpg")
        fake = FakeTagger()
        result = tagger_service.run_auto_tagging(
            scope="selected",
            logical_photo_ids=[first, second],
            threshold=0.25,
            tagger=fake,
        )
        self.assertEqual(
            (result.total, result.processed, result.suggestions, result.errors),
            (2, 2, 4, 0),
        )
        with self.SessionLocal() as session:
            suggestions = session.scalars(
                select(PhotoTagSuggestion).order_by(PhotoTagSuggestion.id)
            ).all()
            self.assertEqual(len(suggestions), 4)
            self.assertEqual(
                {suggestion.name for suggestion in suggestions},
                {"风景", "建筑"},
            )
            self.assertTrue(
                all(suggestion.status == "suggested" for suggestion in suggestions)
            )
            self.assertTrue(
                all(suggestion.batch_id == result.batch_id for suggestion in suggestions)
            )
            processed = session.scalars(select(AutoTagProcessed)).all()
            self.assertEqual(
                {row.logical_photo_id for row in processed}, {first, second}
            )

        # unprocessed scope skips already processed photos entirely.
        repeated = tagger_service.run_auto_tagging(
            scope="unprocessed", threshold=0.25, tagger=FakeTagger()
        )
        self.assertEqual(
            (repeated.total, repeated.processed, repeated.suggestions),
            (0, 0, 0),
        )
        self.assertEqual(self.count(PhotoTagSuggestion), 4)
        self.assertEqual(self.count(AutoTagProcessed), 2)

        # all scope re-runs without creating duplicate suggestion rows.
        all_run = tagger_service.run_auto_tagging(
            scope="all", threshold=0.25, tagger=FakeTagger()
        )
        self.assertEqual(
            (all_run.processed, all_run.suggestions), (2, 4)
        )
        self.assertEqual(self.count(PhotoTagSuggestion), 4)

    def test_run_threshold_and_per_photo_errors(self) -> None:
        good = self.add_logical_photo("good.jpg")
        broken = self.add_logical_photo("fail.jpg")
        fake = FakeTagger(fail_tokens=("fail.jpg",))
        result = tagger_service.run_auto_tagging(
            scope="selected",
            logical_photo_ids=[good, broken],
            threshold=0.5,
            tagger=fake,
        )
        self.assertEqual(
            (result.processed, result.suggestions, result.errors), (1, 1, 1)
        )
        with self.SessionLocal() as session:
            names = session.scalars(
                select(PhotoTagSuggestion.name)
            ).all()
            self.assertEqual(set(names), {"风景"})
            processed = session.scalars(
                select(AutoTagProcessed.logical_photo_id)
            ).all()
            self.assertEqual(list(processed), [good])

    def test_run_uses_thumbnail_when_available(self) -> None:
        thumbnail_path = "data/thumbnails/aa/preview.webp"
        thumbnail_file = self.project_root / thumbnail_path
        thumbnail_file.parent.mkdir(parents=True, exist_ok=True)
        thumbnail_file.write_bytes(b"fake-thumb")
        photo_id = self.add_logical_photo(
            "original.jpg", thumbnail_path=thumbnail_path
        )
        fake = FakeTagger()
        tagger_service.run_auto_tagging(
            scope="selected",
            logical_photo_ids=[photo_id],
            threshold=0.25,
            tagger=fake,
        )
        self.assertEqual(len(fake.seen_paths), 1)
        self.assertIn("preview.webp", fake.seen_paths[0])

    # ---------- API run jobs ----------

    def test_run_job_api_with_fake_service(self) -> None:
        self.install_model_files()
        first = self.add_logical_photo("one.jpg")

        def fake_run(scope, logical_photo_ids=None, threshold=0.25, progress=None):
            result = SimpleNamespace(
                total=1, processed=1, suggestions=2, errors=0, batch_id="batch"
            )
            if progress is not None:
                progress(1, 1, result)
            return result

        with patch.object(
            tagger_service, "run_auto_tagging", side_effect=fake_run
        ):
            status, body = self.start_run(
                {"scope": "selected", "logical_photo_ids": [first]}
            )
            self.assertEqual(status, 200)
            self.assertEqual(body["status"], "queued")
            auto_api._run_auto_tagging_job(body["job_id"])
        status, job = get_json(f"/api/auto-tagging/jobs/{body['job_id']}")
        self.assertEqual(status, 200)
        self.assertEqual(set(job), RUN_JOB_KEYS)
        self.assertEqual(job["status"], "done")
        self.assertEqual(job["stage"], "done")
        self.assertEqual(
            (
                job["processed"],
                job["total"],
                job["suggestions"],
                job["errors"],
            ),
            (1, 1, 2, 0),
        )
        self.assertEqual((job["scope"], job["threshold"]), ("selected", 0.25))
        listing = get_json("/api/auto-tagging/jobs")[1]
        self.assertEqual(listing["items"][0]["job_id"], body["job_id"])
        self.assertEqual(get_json("/api/auto-tagging/jobs/unknown")[0], 404)

    def test_run_job_integration_with_fake_tagger(self) -> None:
        self.install_model_files()
        photo_id = self.add_logical_photo("integration.jpg")
        fake = FakeTagger()

        with patch.object(
            tagger_service, "_create_tagger", return_value=fake
        ), patch.object(auto_api, "_start_auto_tagging_job") as start_mock:
            status, body = send_json(
                "POST",
                "/api/auto-tagging/run",
                {"scope": "selected", "logical_photo_ids": [photo_id]},
            )
            self.assertEqual(status, 200)
            start_mock.assert_called_once_with(body["job_id"])
            auto_api._run_auto_tagging_job(body["job_id"])
        job = get_json(f"/api/auto-tagging/jobs/{body['job_id']}")[1]
        self.assertEqual(job["status"], "done")
        self.assertEqual(
            (job["processed"], job["suggestions"], job["errors"]), (1, 2, 0)
        )
        self.assertEqual(self.count(PhotoTagSuggestion), 2)
        self.assertEqual(self.count(AutoTagProcessed), 1)

    def test_run_validation_and_model_availability(self) -> None:
        photo_id = self.add_logical_photo()
        for payload in (
            {"scope": "everything"},
            {"scope": "selected"},
            {"scope": "selected", "logical_photo_ids": []},
            {"scope": "all", "threshold": 0.04},
            {"scope": "all", "threshold": 0.91},
        ):
            with self.subTest(payload=str(payload)):
                self.assertEqual(send_json("POST", "/api/auto-tagging/run", payload)[0], 422)

        status, body = self.start_run({"scope": "all"})
        self.assertEqual(status, 409)
        self.assertEqual(body["detail"], "模型未安装")

        self.install_model_files()
        assert photo_id
        with patch.object(
            tagger_service, "runtime_available", return_value=False
        ):
            status, body = self.start_run({"scope": "all"})
        self.assertEqual(status, 409)
        self.assertEqual(body["detail"], "推理依赖不可用")

    # ---------- suggestions API ----------

    def test_suggestions_list_groups_names(self) -> None:
        first = self.add_logical_photo()
        second = self.add_logical_photo()
        self.add_suggestion(first, "风景", 0.9)
        self.add_suggestion(second, "风景", 0.7)
        self.add_suggestion(second, "建筑", 0.5)

        status, body = get_json("/api/auto-tagging/suggestions")
        self.assertEqual(status, 200)
        self.assertEqual(set(body), {"items", "total", "pending_photos"})
        self.assertEqual(body["total"], 2)
        self.assertEqual(body["pending_photos"], 2)
        by_name = {item["name"]: item for item in body["items"]}
        self.assertEqual(by_name["风景"]["count"], 2)
        self.assertAlmostEqual(by_name["风景"]["avg_confidence"], 0.8)
        self.assertEqual(by_name["建筑"]["count"], 1)
        self.assertEqual(
            body["items"][0]["name"], "风景"
        )
        limited = get_json("/api/auto-tagging/suggestions?limit=1")[1]
        self.assertEqual((limited["total"], len(limited["items"])), (2, 1))
        self.assertEqual(
            get_json("/api/auto-tagging/suggestions?limit=0")[0], 422
        )

    def test_accept_suggestions_creates_tags_and_links(self) -> None:
        first = self.add_logical_photo()
        second = self.add_logical_photo()
        self.add_suggestion(first, "风景", 0.9)
        self.add_suggestion(second, "风景", 0.8)
        self.add_suggestion(first, "建筑", 0.4)

        status, body = send_json(
            "POST",
            "/api/auto-tagging/suggestions/accept",
            {"names": ["风景"]},
        )
        self.assertEqual(status, 200)
        self.assertEqual(set(body), {"accepted", "tags_created", "photos_linked"})
        self.assertEqual(
            (body["accepted"], body["tags_created"], body["photos_linked"]),
            (2, 1, 2),
        )
        with self.SessionLocal() as session:
            tags = session.scalars(select(Tag)).all()
            links = session.scalars(select(LogicalPhotoTag)).all()
            remaining = session.scalars(select(PhotoTagSuggestion)).all()
            self.assertEqual([tag.name for tag in tags], ["风景"])
            self.assertEqual(
                {link.logical_photo_id for link in links}, {first, second}
            )
            self.assertEqual([row.name for row in remaining], ["建筑"])

        repeated = send_json(
            "POST",
            "/api/auto-tagging/suggestions/accept",
            {"names": ["风景"]},
        )[1]
        self.assertEqual(
            (
                repeated["accepted"],
                repeated["tags_created"],
                repeated["photos_linked"],
            ),
            (0, 0, 0),
        )

    def test_accept_by_ids_and_existing_links(self) -> None:
        first = self.add_logical_photo()
        suggestion_a = self.add_suggestion(first, "风景", 0.9)
        suggestion_b = self.add_suggestion(first, "建筑", 0.4)
        with self.SessionLocal() as session:
            tag = Tag(name="建筑")
            session.add(tag)
            session.flush()
            session.add(
                LogicalPhotoTag(logical_photo_id=first, tag_id=tag.id)
            )
            session.commit()

        status, body = send_json(
            "POST",
            "/api/auto-tagging/suggestions/accept",
            {"ids": [suggestion_a, suggestion_b]},
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            (body["accepted"], body["tags_created"], body["photos_linked"]),
            (2, 1, 1),
        )
        self.assertEqual(self.count(PhotoTagSuggestion), 0)

    def test_reject_suggestions(self) -> None:
        first = self.add_logical_photo()
        second = self.add_logical_photo()
        self.add_suggestion(first, "风景")
        self.add_suggestion(second, "建筑")

        status, body = send_json(
            "POST",
            "/api/auto-tagging/suggestions/reject",
            {"names": ["风景"]},
        )
        self.assertEqual(status, 200)
        self.assertEqual(body, {"rejected": 1})
        self.assertEqual(self.count(PhotoTagSuggestion), 1)
        self.assertEqual(self.count(Tag), 0)

        status, body = send_json(
            "POST",
            "/api/auto-tagging/suggestions/reject",
            {"ids": [self.add_suggestion(first, "夜景")]},
        )
        self.assertEqual((status, body["rejected"]), (200, 1))
        self.assertEqual(self.count(PhotoTagSuggestion), 1)

    def test_suggestion_selection_validation(self) -> None:
        for path in (
            "/api/auto-tagging/suggestions/accept",
            "/api/auto-tagging/suggestions/reject",
        ):
            for payload in ({}, {"names": []}, {"names": ["   "]}):
                with self.subTest(path=path, payload=str(payload)):
                    self.assertEqual(
                        send_json("POST", path, payload)[0], 422
                    )


if __name__ == "__main__":
    unittest.main()
