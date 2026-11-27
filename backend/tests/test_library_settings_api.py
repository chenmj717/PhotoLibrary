"""Library Root settings API behavior against an isolated database."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.main import app
from app.models.app_settings import AppSetting
from app.models.photo import Photo
from test_photos_api import get_json, request


SETTINGS_KEYS = {"library_root", "exists", "is_directory", "photo_count"}
UPDATE_KEYS = SETTINGS_KEYS | {"remapped", "previous_root"}


def send_json(method: str, path: str, payload=None) -> tuple:
    body = json.dumps(payload).encode("utf-8") if payload is not None else b""
    status, _headers, response_body = request(path, method=method, body=body)
    return status, (json.loads(response_body) if response_body else {})


class LibrarySettingsApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_dir.name)
        self.project_root = self.root / "project"
        (self.project_root / "data").mkdir(parents=True)
        self.library = self.root / "图库 文件夹"
        self.library.mkdir()
        self.new_library = self.root / "新的 图库"
        self.new_library.mkdir()

        database_path = self.root / "settings api.db"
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
            patch("app.services.library_settings.PROJECT_ROOT", self.project_root),
            patch("app.api.library.PROJECT_ROOT", self.project_root),
        ]
        for started in self._patches:
            started.start()
        self.serial = 0

    def tearDown(self) -> None:
        for started in self._patches:
            started.stop()
        app.dependency_overrides.clear()
        self.engine.dispose()
        self.temporary_dir.cleanup()

    # ---------- helpers ----------

    def add_photo(
        self, file_path: str, *, thumbnail_path: str = None, name: str = None
    ) -> int:
        self.serial += 1
        file_name = name or Path(file_path).name or f"photo-{self.serial}.JPG"
        with self.SessionLocal() as session:
            photo = Photo(
                file_path=file_path,
                file_name=file_name,
                extension=".jpg",
                file_size=1,
                thumbnail_path=thumbnail_path,
            )
            session.add(photo)
            session.commit()
            return photo.id

    def photo(self, photo_id: int):
        with self.SessionLocal() as session:
            return session.get(Photo, photo_id)

    def setting_rows(self) -> list:
        with self.SessionLocal() as session:
            return session.scalars(select(AppSetting)).all()

    # ---------- tests ----------

    def test_default_settings_are_empty(self) -> None:
        status, body = get_json("/api/library/settings")
        self.assertEqual(status, 200)
        self.assertEqual(set(body), SETTINGS_KEYS)
        self.assertEqual(
            body,
            {
                "library_root": None,
                "exists": False,
                "is_directory": False,
                "photo_count": 0,
            },
        )

    def test_set_valid_root_and_count_photos_inside(self) -> None:
        self.add_photo(str(self.library / "a.jpg"), thumbnail_path="data/thumbnails/a.webp")
        self.add_photo(str(self.library / "子目录" / "b.jpg"))
        self.add_photo(str(self.root / "outside.jpg"))

        status, body = send_json(
            "PUT", "/api/library/settings", {"library_root": str(self.library)}
        )
        self.assertEqual(status, 200)
        self.assertEqual(set(body), UPDATE_KEYS)
        self.assertEqual(body["library_root"], str(self.library.resolve()))
        self.assertTrue(body["exists"])
        self.assertTrue(body["is_directory"])
        self.assertEqual(body["photo_count"], 2)
        self.assertEqual(body["remapped"], 0)
        self.assertIsNone(body["previous_root"])

        status, stored = get_json("/api/library/settings")
        self.assertEqual(status, 200)
        self.assertEqual(stored["library_root"], str(self.library.resolve()))
        self.assertEqual(stored["photo_count"], 2)
        self.assertEqual(len(self.setting_rows()), 1)

    def test_invalid_roots_are_rejected(self) -> None:
        plain_file = self.root / "not-a-folder.jpg"
        plain_file.write_bytes(b"x")
        invalid_roots = (
            str(self.root / "does not exist"),
            str(plain_file),
            "",
            "   ",
            str(self.project_root / "data"),
            str(self.project_root / "data" / "thumbnails"),
        )
        for root in invalid_roots:
            with self.subTest(root=root):
                status, body = send_json(
                    "PUT", "/api/library/settings", {"library_root": root}
                )
                self.assertEqual(status, 422)
                self.assertIn("detail", body)
        self.assertEqual(get_json("/api/library/settings")[1]["library_root"], None)
        self.assertEqual(self.setting_rows(), [])

        status, body = send_json(
            "PUT",
            "/api/library/settings",
            {"library_root": str(self.project_root / "data")},
        )
        self.assertEqual(status, 422)
        self.assertEqual(body["detail"], "不能使用 PhotoLibrary 数据目录作为图库文件夹")

    def test_remap_existing_updates_only_old_prefix_paths(self) -> None:
        old_root = self.library
        self.add_photo(
            str(old_root / "one.jpg"), thumbnail_path="data/thumbnails/one.webp"
        )
        upper_prefix = str(old_root).upper()
        self.add_photo(
            upper_prefix + "\\子目录\\two.jpg",
            thumbnail_path="data/thumbnails/two.webp",
        )
        outside = self.add_photo(
            str(self.root / "elsewhere" / "three.jpg"),
            thumbnail_path="data/thumbnails/three.webp",
        )
        status, first = send_json(
            "PUT", "/api/library/settings", {"library_root": str(old_root)}
        )
        self.assertEqual((status, first["remapped"]), (200, 0))

        status, body = send_json(
            "PUT",
            "/api/library/settings",
            {"library_root": str(self.new_library), "remap_existing": True},
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["remapped"], 2)
        self.assertEqual(body["previous_root"], str(old_root.resolve()))
        self.assertEqual(body["library_root"], str(self.new_library.resolve()))
        self.assertEqual(body["photo_count"], 2)

        with self.SessionLocal() as session:
            photos = session.scalars(select(Photo).order_by(Photo.id)).all()
        self.assertEqual(photos[0].id, 1)
        self.assertEqual(photos[0].file_path, str(self.new_library.resolve() / "one.jpg"))
        self.assertIsNone(photos[0].thumbnail_path)
        self.assertEqual(
            photos[1].file_path,
            str(self.new_library.resolve()) + "\\子目录\\two.jpg",
        )
        self.assertIsNone(photos[1].thumbnail_path)
        self.assertEqual(
            photos[2].file_path, str(self.root / "elsewhere" / "three.jpg")
        )
        self.assertEqual(photos[2].thumbnail_path, "data/thumbnails/three.webp")
        self.assertEqual(photos[2].id, outside)

        status, repeated = send_json(
            "PUT",
            "/api/library/settings",
            {"library_root": str(self.new_library), "remap_existing": True},
        )
        self.assertEqual((status, repeated["remapped"]), (200, 0))

    def test_invalid_update_keeps_previous_setting(self) -> None:
        send_json(
            "PUT", "/api/library/settings", {"library_root": str(self.library)}
        )
        status, _body = send_json(
            "PUT", "/api/library/settings", {"library_root": str(self.root / "nope")}
        )
        self.assertEqual(status, 422)
        stored = get_json("/api/library/settings")[1]
        self.assertEqual(stored["library_root"], str(self.library.resolve()))
        self.assertTrue(stored["exists"])


if __name__ == "__main__":
    unittest.main()
