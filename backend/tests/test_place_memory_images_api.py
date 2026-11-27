"""Custom souvenir image upload for place memories."""

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from sqlalchemy import create_engine, event, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, _enable_sqlite_foreign_keys, get_db
from app.main import app
from app.models import Place, PlaceMemory
from test_photos_api import get_json, request


def _image_bytes(image_format: str, size=(24, 16), color=(30, 90, 160)) -> bytes:
    buffer = io.BytesIO()
    with Image.new("RGB", size, color) as image:
        image.save(buffer, format=image_format)
    return buffer.getvalue()


def _multipart(filename: str, content: bytes, content_type: str):
    boundary = "----photolibrary-memory-image-test"
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n"
    ).encode("utf-8") + content + f"\r\n--{boundary}--\r\n".encode("utf-8")
    return body, f"multipart/form-data; boundary={boundary}"


class PlaceMemoryImageApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_dir.name)
        database_path = self.root / "place memory image.db"
        self.engine = create_engine(
            URL.create("sqlite+pysqlite", database=str(database_path))
        )
        event.listen(self.engine, "connect", _enable_sqlite_foreign_keys)
        Base.metadata.create_all(bind=self.engine)
        self.SessionLocal = sessionmaker(bind=self.engine)
        self.storage = self.root / "place_memories"
        self.storage_patch = patch(
            "app.api.places.PLACE_MEMORY_IMAGES_ROOT", self.storage
        )
        self.storage_patch.start()

        def isolated_db():
            with self.SessionLocal() as session:
                yield session

        app.dependency_overrides[get_db] = isolated_db

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        self.storage_patch.stop()
        self.engine.dispose()
        self.temporary_dir.cleanup()

    # ---------- helpers ----------

    def add_place(self, name: str = "Kyoto") -> int:
        with self.SessionLocal() as session:
            place = Place(name=name)
            session.add(place)
            session.commit()
            return place.id

    def upload(
        self,
        place_id: int,
        filename: str,
        content: bytes,
        content_type: str = "image/png",
    ) -> tuple:
        body, multipart_type = _multipart(filename, content, content_type)
        status, _headers, response = request(
            f"/api/places/{place_id}/memory/image",
            method="POST",
            body=body,
            content_type=multipart_type,
        )
        return status, (json.loads(response) if response else {})

    def get_image(self, place_id: int) -> tuple:
        return request(f"/api/places/{place_id}/memory/image")

    def delete_image(self, place_id: int) -> tuple:
        status, _headers, body = request(
            f"/api/places/{place_id}/memory/image", method="DELETE"
        )
        return status, (json.loads(body) if body else {})

    def memory_row(self, place_id: int):
        with self.SessionLocal() as session:
            return session.get(PlaceMemory, place_id)

    def files(self) -> list:
        return sorted(
            path for path in self.storage.rglob("*") if path.is_file()
        )

    # ---------- upload / get / delete ----------

    def test_upload_get_and_delete_png(self) -> None:
        place = self.add_place()
        content = _image_bytes("PNG")
        status, body = self.upload(place, "souvenir.png", content)
        self.assertEqual(status, 200)
        self.assertIsNotNone(body["custom_image_url"])
        self.assertTrue(
            body["custom_image_url"].startswith(
                f"/api/places/{place}/memory/image?v="
            )
        )
        self.assertEqual(
            json.loads(
                self._json_body(f"/api/places/{place}/memory")
            )["custom_image_url"],
            body["custom_image_url"],
        )

        row = self.memory_row(place)
        self.assertTrue(row.image_filename.endswith(".png"))
        stored = self.storage / str(place) / row.image_filename
        self.assertTrue(stored.is_file())
        self.assertEqual(stored.read_bytes(), content)

        status, headers, served = self.get_image(place)
        self.assertEqual(status, 200)
        self.assertEqual(headers["content-type"], "image/png")
        self.assertEqual(served, content)

        status, deleted = self.delete_image(place)
        self.assertEqual(status, 200)
        self.assertIsNone(deleted["custom_image_url"])
        self.assertIsNone(self.memory_row(place).image_filename)
        self.assertFalse(stored.exists())
        self.assertEqual(self.get_image(place)[0], 404)

        status, second = self.delete_image(place)
        self.assertEqual(status, 200)
        self.assertIsNone(second["custom_image_url"])

    def test_jpeg_upload_and_replacement_removes_old_file(self) -> None:
        place = self.add_place()
        first = _image_bytes("JPEG")
        status, body = self.upload(
            place, "souvenir.jpeg", first, content_type="image/jpeg"
        )
        self.assertEqual(status, 200)
        old_name = self.memory_row(place).image_filename
        self.assertTrue(old_name.endswith(".jpeg"))
        old_path = self.storage / str(place) / old_name
        self.assertTrue(old_path.is_file())
        self.assertEqual(self.get_image(place)[2], first)
        self.assertIn("?v=", body["custom_image_url"])

        second = _image_bytes("PNG", color=(200, 40, 20))
        status, body = self.upload(place, "new.png", second)
        self.assertEqual(status, 200)
        new_name = self.memory_row(place).image_filename
        self.assertNotEqual(new_name, old_name)
        self.assertTrue((self.storage / str(place) / new_name).is_file())
        self.assertFalse(old_path.exists())
        self.assertEqual(self.get_image(place)[2], second)
        self.assertEqual(len(self.files()), 1)

    # ---------- validation ----------

    def test_invalid_content_extension_size_and_place(self) -> None:
        place = self.add_place()

        status, body = self.upload(place, "bad.png", b"not an image")
        self.assertEqual(status, 422)
        self.assertIn("无法识别图片内容", body["detail"])
        self.assertEqual(self.files(), [])
        self.assertIsNone(self.memory_row(place))

        status, body = self.upload(place, "bad.gif", _image_bytes("PNG"))
        self.assertEqual(status, 422)
        self.assertIn("仅支持", body["detail"])
        self.assertEqual(self.files(), [])

        oversize = b"x" * (10 * 1024 * 1024 + 1)
        status, body = self.upload(place, "huge.png", oversize)
        self.assertEqual(status, 413)
        self.assertIn("10MB", body["detail"])
        self.assertEqual(self.files(), [])

        status, body = self.upload(999999, "photo.png", _image_bytes("PNG"))
        self.assertEqual(status, 404)
        self.assertEqual(body["detail"], "Place 不存在")
        self.assertEqual(self.get_image(999999)[0], 404)
        self.assertEqual(self.delete_image(999999)[0], 404)

    def test_put_cannot_set_image_filename_and_missing_file_is_404(
        self,
    ) -> None:
        place = self.add_place()
        status, body = self._put(
            place, {"emoji": "🏯", "image_filename": "evil.png"}
        )
        self.assertEqual(status, 200)
        self.assertIsNone(body["custom_image_url"])
        self.assertIsNone(self.memory_row(place).image_filename)

        content = _image_bytes("PNG")
        self.assertEqual(self.upload(place, "good.png", content)[0], 200)
        row = self.memory_row(place)
        stored = self.storage / str(place) / row.image_filename
        stored.unlink()
        self.assertEqual(self.get_image(place)[0], 404)
        # A PUT carrying image_filename still must not touch the stored field.
        status, body = self._put(place, {"image_filename": "evil.png"})
        self.assertEqual(status, 200)
        self.assertEqual(self.memory_row(place).image_filename, row.image_filename)
        self.assertFalse(
            (self.storage / str(place) / "evil.png").exists()
        )

        self.assertEqual(self.delete_image(place)[0], 200)
        self.assertIsNone(self.memory_row(place).image_filename)
        self.assertEqual(self.get_image(place)[0], 404)

    def test_bulk_memories_include_custom_image_url(self) -> None:
        first = self.add_place("Kyoto")
        second = self.add_place("Osaka")
        self.assertEqual(self.upload(first, "cover.png", _image_bytes("PNG"))[0], 200)
        self._put(second, {"note": "no custom image"})
        status, body = get_json(
            f"/api/place-memories?place_ids={first},{second}"
        )
        self.assertEqual(status, 200)
        items = {item["place_id"]: item for item in body["items"]}
        self.assertTrue(
            items[first]["custom_image_url"].startswith(
                f"/api/places/{first}/memory/image?v="
            )
        )
        self.assertIsNone(items[second]["custom_image_url"])

    # ---------- helpers using GET/PUT ----------

    def _json_body(self, path: str) -> bytes:
        status, _headers, body = request(path)
        self.assertEqual(status, 200)
        return body

    def _put(self, place_id: int, payload: dict) -> tuple:
        status, _headers, body = request(
            f"/api/places/{place_id}/memory",
            method="PUT",
            body=json.dumps(payload).encode("utf-8"),
        )
        return status, (json.loads(body) if body else {})


if __name__ == "__main__":
    unittest.main()
