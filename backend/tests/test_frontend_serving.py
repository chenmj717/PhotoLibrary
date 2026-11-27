"""Single-port entry: built frontend serving and missing-build hint."""

import json
import tempfile
import unittest
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.main import create_app
from test_photos_api import request


class FrontendServingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        root = Path(self.temporary_dir.name)
        database_path = root / "entry.db"
        self.engine = create_engine(
            URL.create("sqlite+pysqlite", database=str(database_path))
        )
        Base.metadata.create_all(bind=self.engine)
        self.SessionLocal = sessionmaker(bind=self.engine)

        self.dist = root / "dist"
        (self.dist / "assets").mkdir(parents=True)
        (self.dist / "index.html").write_text(
            '<!doctype html><html><body><div id="root"></div>'
            '<script type="module" src="/assets/app-test.js"></script></body></html>',
            encoding="utf-8",
        )
        (self.dist / "assets" / "app-test.js").write_text(
            "console.log('ok')", encoding="utf-8"
        )

        self.app = create_app(frontend_dist=self.dist)

        def isolated_db():
            with self.SessionLocal() as session:
                yield session

        self.app.dependency_overrides[get_db] = isolated_db

    def tearDown(self) -> None:
        self.app.dependency_overrides.clear()
        self.engine.dispose()
        self.temporary_dir.cleanup()

    def call(self, path: str, *, app=None, method: str = "GET", body: bytes = b""):
        return request(
            path, method=method, body=body, asgi_app=app or self.app
        )

    def test_root_serves_built_index(self) -> None:
        status, headers, body = self.call("/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers.get("content-type", ""))
        self.assertIn(b'id="root"', body)
        self.assertIn(b"/assets/app-test.js", body)

    def test_assets_api_and_health_coexist(self) -> None:
        status, _headers, body = self.call("/assets/app-test.js")
        self.assertEqual(status, 200)
        self.assertIn(b"console.log", body)

        api_status, api_headers, api_body = self.call("/api/logical-photos")
        self.assertEqual(api_status, 200)
        self.assertIn("application/json", api_headers.get("content-type", ""))
        self.assertEqual(json.loads(api_body)["total"], 0)

        health_status, _headers, health_body = self.call("/health")
        self.assertEqual(health_status, 200)
        self.assertEqual(json.loads(health_body), {"status": "ok"})

    def test_hashed_asset_path_is_served(self) -> None:
        (self.dist / "assets" / "index-abc123.js").write_text(
            "export{}", encoding="utf-8"
        )
        status, _headers, body = self.call("/assets/index-abc123.js")
        self.assertEqual(status, 200)
        self.assertEqual(body, b"export{}")

    def test_api_is_not_shadowed_by_static_mount(self) -> None:
        expected = (
            ("/api/photos", 200),
            ("/api/logical-photos", 200),
            ("/api/places", 200),
            ("/health", 200),
            ("/api/logical-photos/1/location", 404),
        )
        for path, status_code in expected:
            with self.subTest(path=path):
                status, headers, _body = self.call(path)
                self.assertEqual(status, status_code)
                # JSON responses prove the static mount did not swallow /api.
                self.assertIn("application/json", headers.get("content-type", ""))

    def test_missing_build_returns_503_hint_but_api_works(self) -> None:
        empty_dist = Path(self.temporary_dir.name) / "empty-dist"
        empty_dist.mkdir()
        app = create_app(frontend_dist=empty_dist)
        app.dependency_overrides[get_db] = self.app.dependency_overrides[get_db]

        status, _headers, body = self.call("/", app=app)
        self.assertEqual(status, 503)
        payload = json.loads(body)
        self.assertIn("npm run build", payload["detail"])

        api_status, _headers, api_body = self.call("/api/logical-photos", app=app)
        self.assertEqual(api_status, 200)
        self.assertEqual(json.loads(api_body)["total"], 0)
        self.assertEqual(self.call("/health", app=app)[0], 200)

    def test_static_cache_headers(self) -> None:
        status, headers, _body = self.call("/assets/app-test.js")
        self.assertEqual(status, 200)
        self.assertEqual(
            headers.get("cache-control"), "public, max-age=31536000, immutable"
        )

        status, headers, _body = self.call("/")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("cache-control"), "no-cache")

        _status, api_headers, _body = self.call("/api/logical-photos")
        self.assertIsNone(api_headers.get("cache-control"))
        self.assertNotEqual(api_headers.get("cache-control"), "immutable")

        missing_status, missing_headers, _body = self.call(
            "/assets/missing-asset.js"
        )
        self.assertEqual(missing_status, 404)
        self.assertIsNone(missing_headers.get("cache-control"))

    def test_module_level_app_exists(self) -> None:
        from app.main import app as module_app

        self.assertEqual(self.call("/health", app=module_app)[0], 200)