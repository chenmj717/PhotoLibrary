import asyncio
import json
import tempfile
import unittest
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Optional
from urllib.parse import unquote, urlsplit
from unittest.mock import patch

from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.main import app
from app.models.photo import Photo


def _jpeg_bytes() -> bytes:
    buffer = BytesIO()
    with Image.new("RGB", (8, 8), (30, 60, 90)) as image:
        image.save(buffer, format="JPEG")
    return buffer.getvalue()


def request(
    path: str,
    *,
    origin: str = "",
    method: str = "GET",
    body: bytes = b"",
    content_type: str = "application/json",
    extra_headers: tuple = (),
    asgi_app=None,
) -> tuple[int, dict[str, str], bytes]:
    """Call the real ASGI app without an extra HTTP test-client dependency."""
    url = urlsplit(path)
    messages = []
    request_sent = False

    async def receive():
        nonlocal request_sent
        if not request_sent:
            request_sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        # Keep the connection open while streaming responses finish; an
        # immediate http.disconnect makes ASGI streaming responses abort.
        await asyncio.Event().wait()

    async def send(message):
        messages.append(message)

    headers = [(b"host", b"testserver")]
    headers.extend(extra_headers)
    if origin:
        headers.append((b"origin", origin.encode("ascii")))
    if body:
        headers.append((b"content-length", str(len(body)).encode("ascii")))
        headers.append((b"content-type", content_type.encode("latin-1")))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": unquote(url.path),
        "raw_path": url.path.encode("utf-8"),
        "query_string": url.query.encode("ascii"),
        "headers": headers,
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
    }
    target_app = app if asgi_app is None else asgi_app
    asyncio.run(target_app(scope, receive, send))
    start = next(message for message in messages if message["type"] == "http.response.start")
    response_headers = {
        key.decode("latin-1").lower(): value.decode("latin-1")
        for key, value in start["headers"]
    }
    body = b"".join(
        message.get("body", b"")
        for message in messages
        if message["type"] == "http.response.body"
    )
    return start["status"], response_headers, body


def get_json(path: str) -> tuple[int, dict]:
    status, _, body = request(path)
    return status, json.loads(body)


class PhotoApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        self.project = Path(self.temporary_dir.name) / "项目 with space"
        self.project.mkdir()
        db_path = self.project / "test-api.db"
        self.engine = create_engine(URL.create("sqlite+pysqlite", database=str(db_path)))
        Base.metadata.create_all(bind=self.engine)
        self.SessionLocal = sessionmaker(bind=self.engine)
        self.project_patch = patch("app.api.photos.PROJECT_ROOT", self.project)
        self.project_patch.start()
        self.photo_serial = 0

        def isolated_db():
            with self.SessionLocal() as session:
                yield session

        app.dependency_overrides[get_db] = isolated_db

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        self.project_patch.stop()
        self.engine.dispose()
        self.temporary_dir.cleanup()

    def add_photo(
        self,
        *,
        name: str = "照片.jpg",
        capture_time: Optional[datetime] = None,
        thumbnail_path: Optional[str] = None,
        is_missing: bool = False,
    ) -> int:
        self.photo_serial += 1
        with self.SessionLocal() as session:
            photo = Photo(
                file_path=f"C:\\test-photo-sources\\{name}-{self.photo_serial}",
                file_name=name,
                extension=Path(name).suffix.casefold(),
                file_size=123,
                file_mtime_ns=456,
                capture_time=capture_time,
                camera_make="Nikon",
                camera_model="Z 8",
                focal_length=35.0,
                aperture=2.8,
                shutter_speed=0.008,
                iso=200,
                thumbnail_path=thumbnail_path,
                is_missing=is_missing,
            )
            session.add(photo)
            session.commit()
            return photo.id

    def add_file_photo(self, relative_name: str, data: bytes) -> int:
        path = self.project / relative_name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        stat = path.stat()
        with self.SessionLocal() as session:
            photo = Photo(
                file_path=str(path.resolve()),
                file_name=path.name,
                extension=path.suffix.casefold(),
                file_size=stat.st_size,
                file_mtime_ns=stat.st_mtime_ns,
            )
            session.add(photo)
            session.commit()
            return photo.id

    def make_webp(self, relative: str) -> bytes:
        output = self.project / relative
        output.parent.mkdir(parents=True, exist_ok=True)
        with Image.new("RGB", (20, 12), (40, 90, 130)) as image:
            image.save(output, format="WEBP")
        return output.read_bytes()

    def test_empty_list_has_page_shape(self) -> None:
        status, payload = get_json("/api/photos")
        self.assertEqual(status, 200)
        self.assertEqual(payload, {"items": [], "page": 1, "page_size": 50, "total": 0, "pages": 0})

    def test_default_pagination_and_out_of_range_page(self) -> None:
        with self.SessionLocal() as session:
            session.add_all(
                Photo(
                    file_path=f"C:\\fixtures\\photo-{number}.jpg",
                    file_name=f"photo-{number}.jpg",
                    extension=".jpg",
                    file_size=number,
                )
                for number in range(55)
            )
            session.commit()
        status, first = get_json("/api/photos")
        self.assertEqual(status, 200)
        self.assertEqual((len(first["items"]), first["page_size"], first["total"], first["pages"]), (50, 50, 55, 2))
        _, second = get_json("/api/photos?page=2")
        self.assertEqual(len(second["items"]), 5)
        self.assertTrue(set(item["id"] for item in first["items"]).isdisjoint(item["id"] for item in second["items"]))
        _, beyond = get_json("/api/photos?page=3")
        self.assertEqual(beyond["items"], [])

    def test_invalid_page_and_page_size_are_422(self) -> None:
        for query in ("page=0", "page_size=0", "page_size=201"):
            with self.subTest(query=query):
                status, _ = get_json(f"/api/photos?{query}")
                self.assertEqual(status, 422)

    def test_sort_is_stable_and_null_capture_time_is_last(self) -> None:
        null_first = self.add_photo(name="null-1.jpg")
        old = self.add_photo(name="old.jpg", capture_time=datetime(2020, 1, 1))
        same_first = self.add_photo(name="same-1.jpg", capture_time=datetime(2026, 9, 5, 14, 23, 1))
        same_second = self.add_photo(name="same-2.jpg", capture_time=datetime(2026, 9, 5, 14, 23, 1))
        null_second = self.add_photo(name="null-2.jpg")
        _, first = get_json("/api/photos")
        _, repeated = get_json("/api/photos")
        expected = [same_second, same_first, old, null_second, null_first]
        self.assertEqual([item["id"] for item in first["items"]], expected)
        self.assertEqual([item["id"] for item in repeated["items"]], expected)

    def test_list_hides_internal_paths_and_detail_returns_requested_fields(self) -> None:
        photo_id = self.add_photo(
            name="京都 旅行.NEF",
            capture_time=datetime(2026, 9, 5, 14, 23, 1),
            thumbnail_path="data/thumbnails/aa/preview.webp",
        )
        status, listed = get_json("/api/photos")
        self.assertEqual(status, 200)
        item = listed["items"][0]
        self.assertEqual(item["file_name"], "京都 旅行.NEF")
        self.assertEqual(item["media_type"], "RAW_IMAGE")
        self.assertEqual(item["capture_time"], "2026-09-05T14:23:01")
        self.assertEqual(item["thumbnail_url"], f"/api/photos/{photo_id}/thumbnail")
        self.assertEqual((item["focal_length"], item["aperture"], item["shutter_speed"]), (35.0, 2.8, 0.008))
        self.assertIsNone(item["latitude"])
        self.assertNotIn("file_path", item)
        self.assertNotIn("thumbnail_path", item)

        status, detail = get_json(f"/api/photos/{photo_id}")
        self.assertEqual(status, 200)
        self.assertIn("file_path", detail)
        self.assertEqual(detail["file_size"], 123)
        self.assertEqual(detail["file_mtime_ns"], 456)
        self.assertIn("lens_model", detail)
        self.assertIn("location_source", detail)
        self.assertIn("created_at", detail)
        self.assertIn("updated_at", detail)
        self.assertIn("last_seen_at", detail)
        self.assertNotIn("thumbnail_path", detail)

    def test_missing_photo_is_clear_404(self) -> None:
        for path in ("/api/photos/999", "/api/photos/999/thumbnail"):
            with self.subTest(path=path):
                status, payload = get_json(path)
                self.assertEqual(status, 404)
                self.assertEqual(payload, {"detail": "照片不存在"})

    def test_valid_cached_webp_and_missing_photo_flag(self) -> None:
        relative = "data/thumbnails/ab/preview.webp"
        expected = self.make_webp(relative)
        photo_id = self.add_photo(thumbnail_path=relative, is_missing=True)
        status, headers, body = request(f"/api/photos/{photo_id}/thumbnail")
        self.assertEqual(status, 200)
        self.assertEqual(headers["content-type"], "image/webp")
        self.assertEqual(body, expected)
        with Image.open(BytesIO(body)) as image:
            self.assertEqual(image.format, "WEBP")
        _, detail = get_json(f"/api/photos/{photo_id}")
        self.assertTrue(detail["is_missing"])

    def test_null_and_nonexistent_preview_are_404(self) -> None:
        null_id = self.add_photo(name="null.jpg")
        missing_id = self.add_photo(name="missing.jpg", thumbnail_path="data/thumbnails/ab/missing.webp")
        for photo_id in (null_id, missing_id):
            with self.subTest(photo_id=photo_id):
                status, payload = get_json(f"/api/photos/{photo_id}/thumbnail")
                self.assertEqual(status, 404)
                self.assertEqual(payload, {"detail": "预览图不存在"})

    def test_path_traversal_windows_absolute_and_sibling_prefix_are_rejected(self) -> None:
        outside = self.project / "outside.webp"
        outside.write_bytes(b"private fixture")
        malicious = (
            "../../README.md",
            "data/thumbnails/../../outside.webp",
            "data/thumbnails_fake/outside.webp",
            str(outside),
            "C:\\Windows\\secret.webp",
            "data/thumbnails/ab/preview.txt",
        )
        for index, relative in enumerate(malicious):
            with self.subTest(relative=relative):
                photo_id = self.add_photo(name=f"malicious-{index}.jpg", thumbnail_path=relative)
                status, _, body = request(f"/api/photos/{photo_id}/thumbnail")
                self.assertEqual(status, 404)
                self.assertNotIn(b"private fixture", body)

    def test_extension_filter_is_parameterized_and_case_insensitive(self) -> None:
        self.add_photo(name="a.jpg")
        self.add_photo(name="b.jpg")
        raw_id = self.add_photo(name="c.NEF")
        status, filtered = get_json("/api/photos?extension=.NEF")
        self.assertEqual(status, 200)
        self.assertEqual((filtered["total"], len(filtered["items"])), (1, 1))
        self.assertEqual(filtered["items"][0]["id"], raw_id)
        status, jpgs = get_json("/api/photos?extension=.jpg")
        self.assertEqual((status, jpgs["total"]), (200, 2))
        for query in ("extension=nef", "extension=.nef%27%20OR%201%3D1"):
            with self.subTest(query=query):
                status, _ = get_json(f"/api/photos?{query}")
                self.assertEqual(status, 422)

    def test_docs_health_and_development_cors(self) -> None:
        status, health = get_json("/health")
        self.assertEqual((status, health), (200, {"status": "ok"}))
        _, openapi = get_json("/openapi.json")
        for path in ("/api/photos", "/api/photos/{photo_id}", "/api/photos/{photo_id}/thumbnail"):
            self.assertIn(path, openapi["paths"])
        status, headers, _ = request("/api/photos", origin="http://localhost:5173")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("access-control-allow-origin"), "http://localhost:5173")
        _, headers, _ = request("/api/photos", origin="http://untrusted.example")
        self.assertNotIn("access-control-allow-origin", headers)


    def test_original_file_streams_full_bytes_and_range(self) -> None:
        data = bytes(range(40))
        photo_id = self.add_file_photo("clips/旅行 clip.mp4", data)

        status, headers, body = request(f"/api/photos/{photo_id}/file")
        self.assertEqual(status, 200)
        self.assertEqual(body, data)
        self.assertEqual(headers["content-type"], "video/mp4")
        self.assertEqual(headers["accept-ranges"], "bytes")
        self.assertEqual(headers["content-length"], str(len(data)))
        self.assertIn("filename*=UTF-8''", headers["content-disposition"])

        status, headers, body = request(
            f"/api/photos/{photo_id}/file",
            extra_headers=((b"range", b"bytes=4-9"),),
        )
        self.assertEqual((status, body), (206, data[4:10]))
        self.assertEqual(headers["content-range"], f"bytes 4-9/{len(data)}")
        self.assertEqual(headers["content-length"], "6")

        status, headers, body = request(
            f"/api/photos/{photo_id}/file",
            extra_headers=((b"range", b"bytes=-4"),),
        )
        self.assertEqual((status, body), (206, data[-4:]))
        self.assertEqual(headers["content-range"], f"bytes 36-39/{len(data)}")

        status, headers, body = request(
            f"/api/photos/{photo_id}/file",
            extra_headers=((b"range", b"bytes=39-99"),),
        )
        self.assertEqual((status, body), (206, data[-1:]))
        self.assertEqual(headers["content-range"], f"bytes 39-39/{len(data)}")

        for header in (b"bytes=99-100", b"bytes=abc", b"items=0-1", b"bytes=-0"):
            with self.subTest(header=header):
                status, headers, body = request(
                    f"/api/photos/{photo_id}/file",
                    extra_headers=((b"range", header),),
                )
                self.assertEqual(status, 416)
                self.assertEqual(
                    headers.get("content-range"), f"bytes */{len(data)}"
                )

    def test_original_file_content_types_and_missing_files(self) -> None:
        heic_id = self.add_file_photo("photo.heic", b"heic fixture")
        status, headers, body = request(f"/api/photos/{heic_id}/file")
        self.assertEqual((status, body), (200, b"heic fixture"))
        self.assertEqual(headers["content-type"], "image/heic")

        jpg_id = self.add_file_photo("photo.jpg", _jpeg_bytes())
        status, headers, _body = request(f"/api/photos/{jpg_id}/file")
        self.assertEqual((status, headers["content-type"]), (200, "image/jpeg"))

        missing_id = self.add_photo(name="missing.mp4")
        status, payload = get_json(f"/api/photos/{missing_id}/file")
        self.assertEqual(status, 404)
        self.assertEqual(payload["detail"], "原文件不存在")
        status, payload = get_json("/api/photos/999999/file")
        self.assertEqual(status, 404)
        self.assertEqual(payload["detail"], "照片不存在")

if __name__ == "__main__":
    unittest.main()