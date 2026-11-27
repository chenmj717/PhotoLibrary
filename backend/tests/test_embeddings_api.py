"""CLIP embedding build jobs, semantic search and similar photos.

Every test replaces the ONNX tagger with a deterministic fake and the job
starter with a monkeypatch, so no test loads the real model or touches the
network. A local FastAPI app is built from the new router so the tests do not
depend on main.py router registration.
"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from fastapi import FastAPI
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.api import search as search_api
from app.core.database import Base, get_db
from app.models import LogicalPhoto, LogicalPhotoMember, Photo, PhotoEmbedding
from app.services import embeddings as emb
from test_photos_api import request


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
SCORED_ITEM_KEYS = {"logical_photo_id", "score", "representative"}
REPRESENTATIVE_KEYS = {
    "id",
    "file_name",
    "extension",
    "media_type",
    "capture_time",
    "width",
    "height",
    "camera_make",
    "camera_model",
    "focal_length",
    "aperture",
    "shutter_speed",
    "iso",
    "rating",
    "favorite",
    "is_missing",
    "thumbnail_url",
    "latitude",
    "longitude",
    "country",
    "region",
    "city",
    "district",
    "place_name",
}


def send_json(method: str, path: str, payload=None, asgi_app=None) -> tuple:
    body = json.dumps(payload).encode("utf-8") if payload is not None else b""
    status, _headers, raw = request(
        path, method=method, body=body, asgi_app=asgi_app
    )
    return status, (json.loads(raw) if raw else {})


def get_json(path: str, asgi_app=None) -> tuple:
    status, _headers, raw = request(path, asgi_app=asgi_app)
    return status, (json.loads(raw) if raw else {})


class FakeTagger:
    """Deterministic stand-in for the ONNX CLIP tagger."""

    def __init__(self, image_vectors=None, text_vectors=None, fail_tokens=()):
        self.image_vectors = dict(image_vectors or {})
        self.text_vectors = dict(text_vectors or {})
        self.fail_tokens = tuple(fail_tokens)
        self.seen_images = []
        self.seen_texts = []

    def embed_image(self, image_path):
        self.seen_images.append(str(image_path))
        text = str(image_path)
        for token in self.fail_tokens:
            if token in text:
                raise RuntimeError("simulated inference error")
        name = Path(image_path).name
        vector = self.image_vectors.get(name)
        if vector is None:
            vector = [0.0, 1.0, 0.0, 0.0]
        return np.asarray(vector, dtype=np.float32)

    def embed_texts(self, texts):
        self.seen_texts.extend(str(text) for text in texts)
        rows = []
        for text in texts:
            vector = self.text_vectors.get(str(text))
            if vector is None:
                vector = [1.0, 0.0, 0.0, 0.0]
            rows.append(np.asarray(vector, dtype=np.float32))
        return np.asarray(rows, dtype=np.float32)


class EmbeddingsApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_dir.name)
        self.source_dir = self.root / "photos"
        self.source_dir.mkdir()
        database_path = self.root / "embeddings api.db"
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
        self.app.include_router(search_api.router)
        self.app.dependency_overrides[get_db] = isolated_db

        self.patches = [
            patch.object(emb, "SessionLocal", self.SessionLocal),
            patch.object(emb, "CACHE_DIR", self.root / "cache"),
            patch.object(emb, "runtime_available", return_value=True),
            patch.object(emb, "model_installed", return_value=True),
        ]
        for started in self.patches:
            started.start()
        emb.reset_tagger_cache()
        emb.invalidate_index_cache()
        search_api._clear_embedding_jobs()

    def tearDown(self) -> None:
        search_api._clear_embedding_jobs()
        emb.reset_tagger_cache()
        emb.invalidate_index_cache()
        for started in self.patches:
            started.stop()
        self.engine.dispose()
        self.temporary_dir.cleanup()

    # ---------- helpers ----------

    def add_logical_photo(
        self, name: str = None, *, exists: bool = True, capture_time=None
    ) -> int:
        self.serial += 1
        file_name = name or f"photo-{self.serial}.jpg"
        path = self.source_dir / file_name
        if exists:
            path.write_bytes(b"fake-image-" + file_name.encode("utf-8"))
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

    def embedding_rows(self) -> list:
        with self.SessionLocal() as session:
            return list(
                session.execute(
                    select(
                        PhotoEmbedding.logical_photo_id,
                        PhotoEmbedding.vector,
                        PhotoEmbedding.dim,
                    ).order_by(PhotoEmbedding.logical_photo_id)
                ).all()
            )

    def run_build(self, payload: dict, fake: FakeTagger) -> tuple:
        started = []
        emb.reset_tagger_cache()
        with patch.object(
            emb, "_create_tagger", return_value=fake
        ), patch.object(
            search_api, "_start_embedding_job", side_effect=started.append
        ):
            status, body = send_json(
                "POST", "/api/embeddings/build", payload, asgi_app=self.app
            )
            if status == 200:
                self.assertEqual(started, [body["job_id"]])
                search_api._run_embedding_job(body["job_id"])
        return status, body

    def build_job(self, job_id: str) -> dict:
        status, body = get_json(
            f"/api/embeddings/jobs/{job_id}", asgi_app=self.app
        )
        self.assertEqual(status, 200)
        return body

    def get_search(self, path: str, fake=None) -> tuple:
        if fake is None:
            return get_json(path, asgi_app=self.app)
        emb.reset_tagger_cache()
        with patch.object(emb, "_create_tagger", return_value=fake):
            return get_json(path, asgi_app=self.app)

    # ---------- build jobs ----------

    def test_build_missing_stores_normalized_vectors_and_job_shape(self) -> None:
        first = self.add_logical_photo("first.jpg")
        second = self.add_logical_photo("second.jpg")
        fake = FakeTagger(image_vectors={"first.jpg": [3.0, 4.0, 0.0, 0.0]})

        status, body = self.run_build({"scope": "missing"}, fake)
        self.assertEqual(status, 200)
        self.assertEqual(set(body), {"job_id"})

        job = self.build_job(body["job_id"])
        self.assertEqual(set(job), JOB_KEYS)
        self.assertEqual((job["status"], job["stage"]), ("done", "done"))
        self.assertEqual(
            (job["processed"], job["total"], job["errors"]), (2, 2, 0)
        )
        self.assertIsNone(job["error"])
        self.assertIsNotNone(job["finished_at"])

        rows = self.embedding_rows()
        self.assertEqual([row[0] for row in rows], [first, second])
        for _logical_photo_id, raw, dim in rows:
            self.assertEqual(dim, 4)
            self.assertEqual(len(raw), 4 * 4)
            vector = np.frombuffer(raw, dtype=np.float32)
            self.assertAlmostEqual(float(np.linalg.norm(vector)), 1.0, places=6)
        first_vector = np.frombuffer(rows[0][1], dtype=np.float32)
        np.testing.assert_allclose(
            first_vector, np.asarray([0.6, 0.8, 0.0, 0.0], dtype=np.float32),
            rtol=1e-6,
            atol=1e-6,
        )

        listing = get_json("/api/embeddings/jobs", asgi_app=self.app)[1]
        self.assertEqual(listing["items"][0]["job_id"], body["job_id"])

    def test_build_missing_is_resumable_and_all_scope_upserts(self) -> None:
        first = self.add_logical_photo("first.jpg")
        self.run_build({"scope": "missing"}, FakeTagger())

        third = self.add_logical_photo("third.jpg")
        status, body = self.run_build({"scope": "missing"}, FakeTagger())
        self.assertEqual(status, 200)
        job = self.build_job(body["job_id"])
        self.assertEqual(
            (job["processed"], job["total"], job["errors"]), (1, 1, 0)
        )
        self.assertEqual(
            [row[0] for row in self.embedding_rows()], [first, third]
        )

        fake = FakeTagger(image_vectors={"first.jpg": [0.0, 0.0, 1.0, 0.0]})
        self.run_build({"scope": "all"}, fake)
        rows = self.embedding_rows()
        self.assertEqual([row[0] for row in rows], [first, third])
        first_vector = np.frombuffer(rows[0][1], dtype=np.float32)
        np.testing.assert_allclose(
            first_vector, np.asarray([0.0, 0.0, 1.0, 0.0], dtype=np.float32),
            atol=1e-6,
        )

    def test_build_selected_ids_restrict_candidates(self) -> None:
        first = self.add_logical_photo("first.jpg")
        second = self.add_logical_photo("second.jpg")
        self.run_build(
            {"scope": "missing", "logical_photo_ids": [second]}, FakeTagger()
        )
        self.assertEqual([row[0] for row in self.embedding_rows()], [second])

        self.run_build(
            {"scope": "missing", "logical_photo_ids": [first, second]},
            FakeTagger(),
        )
        self.assertEqual(
            [row[0] for row in self.embedding_rows()], [first, second]
        )

    def test_build_skips_missing_files_and_isolates_broken_photos(self) -> None:
        good = self.add_logical_photo("good.jpg")
        missing = self.add_logical_photo("gone.jpg", exists=False)
        broken = self.add_logical_photo("broken.jpg")
        fake = FakeTagger(fail_tokens=("broken.jpg",))

        status, body = self.run_build({"scope": "all"}, fake)
        self.assertEqual(status, 200)
        job = self.build_job(body["job_id"])
        self.assertEqual((job["status"], job["errors"]), ("done", 1))
        self.assertEqual(job["total"], 3)
        self.assertEqual(job["processed"], 1)
        rows = self.embedding_rows()
        self.assertEqual([row[0] for row in rows], [good])
        self.assertNotIn(missing, [row[0] for row in rows])
        self.assertNotIn(broken, [row[0] for row in rows])

    def test_build_requires_model_runtime_and_valid_payload(self) -> None:
        self.add_logical_photo("photo.jpg")
        for payload in ({"scope": "everything"}, {"logical_photo_ids": [0]}):
            with self.subTest(payload=str(payload)):
                self.assertEqual(
                    send_json(
                        "POST",
                        "/api/embeddings/build",
                        payload,
                        asgi_app=self.app,
                    )[0],
                    422,
                )

        with patch.object(emb, "model_installed", return_value=False):
            status, body = send_json(
                "POST",
                "/api/embeddings/build",
                {"scope": "missing"},
                asgi_app=self.app,
            )
        self.assertEqual(status, 409)
        self.assertIn("模型", body["detail"])
        self.assertEqual(
            get_json("/api/embeddings/jobs", asgi_app=self.app)[1]["items"], []
        )

        with patch.object(emb, "runtime_available", return_value=False):
            status, body = send_json(
                "POST",
                "/api/embeddings/build",
                {"scope": "missing"},
                asgi_app=self.app,
            )
        self.assertEqual(status, 409)
        self.assertIn("依赖", body["detail"])

    def test_unknown_job_is_404_and_status_reports_coverage(self) -> None:
        logical_photo_id = self.add_logical_photo("photo.jpg")
        self.assertEqual(
            get_json("/api/embeddings/jobs/unknown", asgi_app=self.app)[0], 404
        )
        status, body = get_json("/api/embeddings/status", asgi_app=self.app)
        self.assertEqual(status, 200)
        self.assertEqual(
            set(body),
            {
                "model_name",
                "model_installed",
                "runtime_available",
                "total_logical_photos",
                "embedded",
                "missing",
                "dim",
                "index_version",
                "cache_dir",
                "estimated_memory_bytes",
            },
        )
        self.assertEqual(
            (body["total_logical_photos"], body["embedded"], body["missing"]),
            (1, 0, 1),
        )
        self.store(logical_photo_id, [1.0, 0.0, 0.0, 0.0])
        body = get_json("/api/embeddings/status", asgi_app=self.app)[1]
        self.assertEqual((body["embedded"], body["missing"], body["dim"]), (1, 0, 4))

    # ---------- semantic search ----------

    def seed_search_fixtures(self) -> dict:
        ids = {
            "a": self.add_logical_photo("a.jpg"),
            "b": self.add_logical_photo("b.jpg"),
            "c": self.add_logical_photo("c.jpg"),
            "d": self.add_logical_photo("d.jpg"),
        }
        self.store(ids["a"], [1.0, 0.0, 0.0, 0.0])
        self.store(ids["b"], [0.0, 1.0, 0.0, 0.0])
        self.store(ids["c"], [0.9, 0.43589, 0.0, 0.0])
        self.store(ids["d"], [0.7, 0.71414, 0.0, 0.0])
        return ids

    def test_semantic_search_ranking_limit_and_shape(self) -> None:
        ids = self.seed_search_fixtures()
        fake = FakeTagger(text_vectors={"beach": [1.0, 0.0, 0.0, 0.0]})
        status, body = self.get_search(
            "/api/search/semantic?q=beach&limit=3", fake
        )
        self.assertEqual(status, 200)
        self.assertEqual(set(body), {"query", "items", "total"})
        self.assertEqual(body["query"], "beach")
        self.assertEqual(body["total"], 4)
        self.assertEqual(len(body["items"]), 3)
        self.assertEqual(fake.seen_texts, ["beach"])
        self.assertEqual(
            [item["logical_photo_id"] for item in body["items"]],
            [ids["a"], ids["c"], ids["d"]],
        )
        first = body["items"][0]
        self.assertEqual(set(first), SCORED_ITEM_KEYS)
        self.assertAlmostEqual(first["score"], 1.0, places=6)
        scores = [item["score"] for item in body["items"]]
        self.assertEqual(scores, sorted(scores, reverse=True))
        self.assertEqual(set(first["representative"]), REPRESENTATIVE_KEYS)
        self.assertNotIn("file_path", first["representative"])
        self.assertEqual(first["representative"]["id"], first["logical_photo_id"])

        limited = self.get_search("/api/search/semantic?q=beach&limit=1", fake)[1]
        self.assertEqual((len(limited["items"]), limited["total"]), (1, 4))

    def test_semantic_search_validation_and_model_errors(self) -> None:
        self.seed_search_fixtures()
        fake = FakeTagger()
        for path in (
            "/api/search/semantic",
            "/api/search/semantic?q=%20%20%20",
            "/api/search/semantic?q=beach&limit=0",
            "/api/search/semantic?q=beach&limit=201",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.get_search(path, fake)[0], 422)

        with patch.object(emb, "model_installed", return_value=False):
            status, body = get_json(
                "/api/search/semantic?q=beach", asgi_app=self.app
            )
        self.assertEqual(status, 409)
        self.assertIn("模型", body["detail"])

        with patch.object(emb, "runtime_available", return_value=False):
            status, body = get_json(
                "/api/search/semantic?q=beach", asgi_app=self.app
            )
        self.assertEqual(status, 409)
        self.assertIn("依赖", body["detail"])

    def test_semantic_search_empty_index_and_cache_invalidation(self) -> None:
        fake = FakeTagger()
        status, body = self.get_search("/api/search/semantic?q=beach", fake)
        self.assertEqual(status, 200)
        self.assertEqual(body, {"query": "beach", "items": [], "total": 0})

        first = self.add_logical_photo("a.jpg")
        self.store(first, [1.0, 0.0, 0.0, 0.0])
        self.assertEqual(
            self.get_search("/api/search/semantic?q=beach", fake)[1]["total"], 1
        )
        second = self.add_logical_photo("b.jpg")
        self.store(second, [0.0, 1.0, 0.0, 0.0])
        body = self.get_search("/api/search/semantic?q=beach", fake)[1]
        self.assertEqual(body["total"], 2)
        self.assertEqual(
            [item["logical_photo_id"] for item in body["items"]],
            [first, second],
        )

    def test_semantic_search_does_not_rescan_rows_per_request(self) -> None:
        self.seed_search_fixtures()
        fake = FakeTagger()
        statements = []

        def record_sql(_connection, _cursor, statement, _parameters, _context, _many):
            if "photo_embeddings" in statement and statement.lstrip().upper().startswith("SELECT"):
                statements.append(statement)

        emb.invalidate_index_cache()
        event.listen(self.engine, "before_cursor_execute", record_sql)
        try:
            first = self.get_search("/api/search/semantic?q=beach", fake)
            first_statements = list(statements)
            statements.clear()
            second = self.get_search("/api/search/semantic?q=beach", fake)
            second_statements = list(statements)
        finally:
            event.remove(self.engine, "before_cursor_execute", record_sql)
        self.assertEqual(first[0], 200)
        self.assertEqual(second[0], 200)
        # First request: fingerprint aggregate + one bulk row read.
        self.assertEqual(len(first_statements), 2)
        # Cached request: only the cheap fingerprint aggregate.
        self.assertEqual(len(second_statements), 1)

    # ---------- similar photos ----------

    def test_similar_photos_scores_and_excludes_self(self) -> None:
        ids = self.seed_search_fixtures()
        status, body = get_json(
            f"/api/logical-photos/{ids['a']}/similar?limit=10",
            asgi_app=self.app,
        )
        self.assertEqual(status, 200)
        self.assertEqual(set(body), {"logical_photo_id", "items", "total"})
        self.assertEqual(body["logical_photo_id"], ids["a"])
        self.assertEqual(body["total"], 3)
        returned = [item["logical_photo_id"] for item in body["items"]]
        self.assertNotIn(ids["a"], returned)
        self.assertEqual(returned, [ids["c"], ids["d"], ids["b"]])
        scores = [item["score"] for item in body["items"]]
        self.assertEqual(scores, sorted(scores, reverse=True))
        self.assertEqual(set(body["items"][0]), SCORED_ITEM_KEYS)

        limited = get_json(
            f"/api/logical-photos/{ids['a']}/similar?limit=1",
            asgi_app=self.app,
        )[1]
        self.assertEqual((len(limited["items"]), limited["total"]), (1, 3))

    def test_similar_photos_errors_and_validation(self) -> None:
        ids = self.seed_search_fixtures()
        no_embedding = self.add_logical_photo("plain.jpg")
        self.assertEqual(
            get_json("/api/logical-photos/999999/similar", asgi_app=self.app)[0],
            404,
        )
        self.assertEqual(
            get_json(
                f"/api/logical-photos/{no_embedding}/similar", asgi_app=self.app
            )[0],
            409,
        )
        for limit in ("0", "201"):
            with self.subTest(limit=limit):
                self.assertEqual(
                    get_json(
                        f"/api/logical-photos/{ids['a']}/similar?limit={limit}",
                        asgi_app=self.app,
                    )[0],
                    422,
                )

        empty_index = emb.EmbeddingIndex(
            ids=np.zeros((0,), dtype=np.int64),
            vectors=np.zeros((0, 0), dtype=np.float32),
            dim=0,
            fingerprint="empty",
            source="empty",
        )
        with patch.object(emb, "get_embedding_index", return_value=empty_index):
            self.assertEqual(
                get_json(
                    f"/api/logical-photos/{ids['a']}/similar", asgi_app=self.app
                )[0],
                409,
            )

    # ---------- read-only requests ----------

    def test_search_and_similar_requests_are_read_only(self) -> None:
        self.seed_search_fixtures()
        fake = FakeTagger()
        with self.SessionLocal() as session:
            before = (
                session.scalar(select(func.count()).select_from(PhotoEmbedding)),
                session.scalar(select(func.count()).select_from(Photo)),
                session.scalar(select(func.count()).select_from(LogicalPhoto)),
            )
        writes = []

        def record_sql(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
                writes.append(statement)

        event.listen(self.engine, "before_cursor_execute", record_sql)
        try:
            self.assertEqual(
                self.get_search("/api/search/semantic?q=beach", fake)[0], 200
            )
            self.assertEqual(
                get_json(
                    f"/api/logical-photos/{self.serial}/similar",
                    asgi_app=self.app,
                )[0],
                200,
            )
        finally:
            event.remove(self.engine, "before_cursor_execute", record_sql)
        self.assertEqual(writes, [])
        with self.SessionLocal() as session:
            after = (
                session.scalar(select(func.count()).select_from(PhotoEmbedding)),
                session.scalar(select(func.count()).select_from(Photo)),
                session.scalar(select(func.count()).select_from(LogicalPhoto)),
            )
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
