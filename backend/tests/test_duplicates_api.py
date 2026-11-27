"""Duplicate review API: exact sha256 groups and fake-embedding similar groups.

Embeddings are inserted directly (no model is loaded) and original files are
tiny temporary files, so duplicate detection is tested without inference,
network access or user photos.
"""

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import numpy as np
from fastapi import FastAPI
from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.api import duplicates as duplicates_api
from app.core.database import Base, get_db
from app.models import (
    LogicalPhoto,
    LogicalPhotoMember,
    Photo,
    PhotoChecksum,
)
from app.services import duplicates as duplicate_service
from app.services import embeddings as emb
from test_photos_api import request


GROUP_KEYS = {"group_id", "kind", "score", "items"}
GROUP_ITEM_KEYS = {
    "logical_photo_id",
    "representative",
    "file_name",
    "capture_time",
}
JOB_KEYS = {
    "job_id",
    "status",
    "stage",
    "processed",
    "total",
    "errors",
    "error",
    "created_at",
    "finished_at",
}
BASE_TIME = datetime(2026, 9, 5, 9, 0, 0)


def send_json(method: str, path: str, payload=None, asgi_app=None) -> tuple:
    body = json.dumps(payload).encode("utf-8") if payload is not None else b""
    status, _headers, raw = request(
        path, method=method, body=body, asgi_app=asgi_app
    )
    return status, (json.loads(raw) if raw else {})


def get_json(path: str, asgi_app=None) -> tuple:
    status, _headers, raw = request(path, asgi_app=asgi_app)
    return status, (json.loads(raw) if raw else {})


class DuplicatesApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_dir.name)
        self.source_dir = self.root / "photos"
        self.source_dir.mkdir()
        database_path = self.root / "duplicates api.db"
        self.engine = create_engine(
            URL.create("sqlite+pysqlite", database=str(database_path))
        )
        Base.metadata.create_all(bind=self.engine)
        self.SessionLocal = sessionmaker(bind=self.engine)
        self.serial = 0

        def isolated_db():
            with self.SessionLocal() as session:
                yield session

        self.app = FastAPI()
        self.app.include_router(duplicates_api.router)
        self.app.dependency_overrides[get_db] = isolated_db

        self.patches = [
            patch.object(emb, "SessionLocal", self.SessionLocal),
            patch.object(emb, "CACHE_DIR", self.root / "cache"),
            patch.object(
                duplicate_service, "SessionLocal", self.SessionLocal
            ),
        ]
        for started in self.patches:
            started.start()
        emb.reset_tagger_cache()
        emb.invalidate_index_cache()
        duplicates_api._clear_duplicate_jobs()

    def tearDown(self) -> None:
        duplicates_api._clear_duplicate_jobs()
        emb.reset_tagger_cache()
        emb.invalidate_index_cache()
        for started in self.patches:
            started.stop()
        self.engine.dispose()
        self.temporary_dir.cleanup()

    # ---------- helpers ----------

    def add_logical_photo(
        self,
        name: str = None,
        content: bytes = None,
        *,
        capture_time=None,
        exists: bool = True,
    ) -> int:
        self.serial += 1
        file_name = name or f"dup-{self.serial}.jpg"
        path = self.source_dir / file_name
        if exists:
            path.write_bytes(
                content if content is not None else (b"content-" + file_name.encode())
            )
        with self.SessionLocal() as session:
            photo = Photo(
                file_path=str(path),
                file_name=file_name,
                extension=".jpg",
                file_size=path.stat().st_size if exists else 0,
                capture_time=capture_time,
                width=10,
                height=10,
            )
            session.add(photo)
            session.flush()
            logical = LogicalPhoto(
                representative_photo_id=photo.id, grouping_method="singleton"
            )
            session.add(logical)
            session.flush()
            session.add(
                LogicalPhotoMember(
                    logical_photo_id=logical.id,
                    photo_id=photo.id,
                    role="standard_image",
                    match_method="singleton",
                    confidence=1.0,
                )
            )
            session.commit()
            return logical.id

    def store(self, logical_photo_id: int, vector) -> None:
        with self.SessionLocal() as session:
            emb.store_embedding(session, logical_photo_id, vector)
            session.commit()

    def checksum_count(self) -> int:
        with self.SessionLocal() as session:
            return (
                session.scalar(select(func.count()).select_from(PhotoChecksum))
                or 0
            )

    def get_duplicates(self, query: str = "") -> tuple:
        return get_json(f"/api/duplicates{query}", asgi_app=self.app)

    # ---------- exact groups ----------

    def test_exact_duplicates_group_shape_counts_and_read_only(self) -> None:
        first = self.add_logical_photo(
            "first.jpg", b"identical-bytes", capture_time=BASE_TIME
        )
        second = self.add_logical_photo(
            "second.jpg", b"identical-bytes", capture_time=BASE_TIME
        )
        self.add_logical_photo("unique.jpg", b"unique-bytes")
        original_reads = {
            path.name: path.read_bytes()
            for path in self.source_dir.iterdir()
        }

        status, body = self.get_duplicates()
        self.assertEqual(status, 200)
        self.assertEqual(
            set(body),
            {
                "threshold",
                "limit",
                "items",
                "total",
                "exact_groups",
                "similar_groups",
                "photos",
                "exact_photos",
                "similar_photos",
                "embedded",
                "checksummed",
                "checksums_pending",
            },
        )
        self.assertEqual(body["total"], 1)
        self.assertEqual(
            (body["exact_groups"], body["similar_groups"]), (1, 0)
        )
        self.assertEqual((body["photos"], body["exact_photos"]), (2, 2))
        self.assertEqual((body["embedded"], body["checksummed"]), (0, 3))
        self.assertEqual(body["checksums_pending"], 0)

        group = body["items"][0]
        self.assertEqual(set(group), GROUP_KEYS)
        self.assertEqual(group["kind"], "exact")
        self.assertAlmostEqual(group["score"], 1.0)
        self.assertEqual(
            [item["logical_photo_id"] for item in group["items"]],
            [first, second],
        )
        for item in group["items"]:
            self.assertEqual(set(item), GROUP_ITEM_KEYS)
            self.assertEqual(item["representative"]["file_name"], item["file_name"])
            self.assertEqual(item["capture_time"], "2026-09-05T09:00:00")
            self.assertEqual(
                item["representative"]["thumbnail_url"],
                None,
            )

        # Repeated scans are idempotent and never rewrite original files.
        repeated = self.get_duplicates()[1]
        self.assertEqual(repeated["items"], body["items"])
        self.assertEqual(self.checksum_count(), 3)
        self.assertEqual(
            {path.name: path.read_bytes() for path in self.source_dir.iterdir()},
            original_reads,
        )

    def test_exact_group_limit_keeps_real_total(self) -> None:
        for index in range(3):
            self.add_logical_photo(
                f"pair-{index}-a.jpg", f"pair-{index}".encode()
            )
            self.add_logical_photo(
                f"pair-{index}-b.jpg", f"pair-{index}".encode()
            )
        status, body = self.get_duplicates("?limit=2")
        self.assertEqual(status, 200)
        self.assertEqual((len(body["items"]), body["total"]), (2, 3))
        self.assertEqual(body["exact_groups"], 3)
        self.assertEqual(body["photos"], 6)
        self.assertTrue(
            all(group["kind"] == "exact" for group in body["items"])
        )

    # ---------- similar groups ----------

    def test_similar_embedding_group(self) -> None:
        first = self.add_logical_photo("first.jpg", b"one")
        second = self.add_logical_photo("second.jpg", b"two")
        unrelated = self.add_logical_photo("third.jpg", b"three")
        self.store(first, [1.0, 0.0])
        self.store(second, [0.995, 0.0999])
        self.store(unrelated, [0.0, 1.0])

        status, body = self.get_duplicates("?threshold=0.96")
        self.assertEqual(status, 200)
        self.assertEqual(body["exact_groups"], 0)
        self.assertEqual(body["similar_groups"], 1)
        self.assertEqual(body["embedded"], 3)
        group = body["items"][0]
        self.assertEqual(group["kind"], "similar")
        self.assertAlmostEqual(group["score"], 0.995, places=2)
        self.assertEqual(
            [item["logical_photo_id"] for item in group["items"]],
            [first, second],
        )
        self.assertNotIn(
            unrelated,
            {item["logical_photo_id"] for item in group["items"]},
        )

    def test_similar_groups_are_unioned_transitively(self) -> None:
        first = self.add_logical_photo("a.jpg", b"a")
        second = self.add_logical_photo("b.jpg", b"b")
        third = self.add_logical_photo("c.jpg", b"c")
        self.store(first, [1.0, 0.0])
        self.store(second, [0.8660, 0.5])
        self.store(third, [0.5, 0.8660])

        body = self.get_duplicates("?threshold=0.8")[1]
        self.assertEqual(body["total"], 1)
        self.assertEqual(body["similar_groups"], 1)
        self.assertEqual(
            body["items"][0]["items"] and [
                item["logical_photo_id"]
                for item in body["items"][0]["items"]
            ],
            [first, second, third],
        )

    def test_exact_and_similar_membership_is_unique(self) -> None:
        first = self.add_logical_photo("first.jpg", b"same-bytes")
        second = self.add_logical_photo("second.jpg", b"same-bytes")
        third = self.add_logical_photo("third.jpg", b"other-bytes")
        self.store(second, [1.0, 0.0])
        self.store(third, [0.995, 0.0999])

        body = self.get_duplicates("?threshold=0.96")[1]
        self.assertEqual(body["total"], 1)
        self.assertEqual(
            (body["exact_groups"], body["similar_groups"]), (0, 1)
        )
        group = body["items"][0]
        self.assertEqual(group["kind"], "similar")
        self.assertEqual(
            [item["logical_photo_id"] for item in group["items"]],
            [first, second, third],
        )
        all_ids = [
            item["logical_photo_id"]
            for entry in body["items"]
            for item in entry["items"]
        ]
        self.assertEqual(len(all_ids), len(set(all_ids)))

    # ---------- edge cases ----------

    def test_duplicates_validation_and_empty_database(self) -> None:
        status, body = self.get_duplicates()
        self.assertEqual(status, 200)
        self.assertEqual(
            (body["items"], body["total"], body["checksummed"]), ([], 0, 0)
        )
        for query in (
            "?threshold=0.4",
            "?threshold=1.2",
            "?limit=0",
            "?limit=201",
        ):
            with self.subTest(query=query):
                self.assertEqual(self.get_duplicates(query)[0], 422)

    def test_missing_original_files_are_skipped(self) -> None:
        self.add_logical_photo("present.jpg", b"present")
        self.add_logical_photo("gone.jpg", exists=False)
        status, body = self.get_duplicates()
        self.assertEqual(status, 200)
        self.assertEqual((body["checksummed"], body["checksums_pending"]), (1, 1))

    # ---------- background checksum scan ----------

    def test_checksum_scan_job_progress_resume_and_listing(self) -> None:
        for index in range(3):
            self.add_logical_photo(f"photo-{index}.jpg", f"data-{index}".encode())
        started = []
        with patch.object(
            duplicates_api,
            "_start_duplicate_scan_job",
            side_effect=started.append,
        ):
            status, body = send_json(
                "POST", "/api/duplicates/scan?limit=2", asgi_app=self.app
            )
        self.assertEqual(status, 200)
        self.assertEqual(set(body), {"job_id"})
        self.assertEqual(started, [body["job_id"]])
        duplicates_api._run_duplicate_scan_job(body["job_id"])

        job = get_json(
            f"/api/duplicates/jobs/{body['job_id']}", asgi_app=self.app
        )[1]
        self.assertEqual(set(job), JOB_KEYS)
        self.assertEqual((job["status"], job["stage"]), ("done", "done"))
        self.assertEqual(
            (job["processed"], job["total"], job["errors"]), (2, 2, 0)
        )
        self.assertEqual(self.checksum_count(), 2)

        # A second scan resumes with the remaining photo.
        with patch.object(
            duplicates_api,
            "_start_duplicate_scan_job",
            side_effect=started.append,
        ):
            status, body = send_json(
                "POST", "/api/duplicates/scan?limit=2", asgi_app=self.app
            )
        duplicates_api._run_duplicate_scan_job(body["job_id"])
        resumed = get_json(
            f"/api/duplicates/jobs/{body['job_id']}", asgi_app=self.app
        )[1]
        self.assertEqual(
            (resumed["processed"], resumed["total"]), (1, 1)
        )
        self.assertEqual(self.checksum_count(), 3)

        listing = get_json("/api/duplicates/jobs", asgi_app=self.app)[1]
        self.assertEqual(listing["items"][0]["job_id"], body["job_id"])
        self.assertEqual(
            get_json(
                "/api/duplicates/jobs/unknown", asgi_app=self.app
            )[0],
            404,
        )
        self.assertEqual(
            send_json(
                "POST", "/api/duplicates/scan?limit=0", asgi_app=self.app
            )[0],
            422,
        )


if __name__ == "__main__":
    unittest.main()
