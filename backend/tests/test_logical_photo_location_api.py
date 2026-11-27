"""Read-only location API behavior against an isolated SQLite database."""

import tempfile
import unittest
from pathlib import Path

from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.main import app
from app.models import LogicalPhoto, LogicalPhotoLocation, LogicalPhotoMember, Photo, Place
from test_photos_api import get_json


class LogicalPhotoLocationApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        database_path = Path(self.temporary_dir.name) / "隔离 地点 api.db"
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

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        self.engine.dispose()
        self.temporary_dir.cleanup()

    def add_photo(self, latitude: float = None, longitude: float = None) -> int:
        self.serial += 1
        name = f"照片-{self.serial}.JPG"
        with self.SessionLocal() as session:
            photo = Photo(
                file_path=f"C:\\test-sources\\{name}",
                file_name=name,
                extension=".jpg",
                file_size=1,
                latitude=latitude,
                longitude=longitude,
            )
            session.add(photo)
            session.flush()
            photo_id = photo.id
            session.commit()
            return photo_id

    def add_logical_photo(self, latitude: float = None, longitude: float = None) -> int:
        photo_id = self.add_photo(latitude=latitude, longitude=longitude)
        with self.SessionLocal() as session:
            logical_photo = LogicalPhoto(
                representative_photo_id=photo_id, grouping_method="singleton"
            )
            session.add(logical_photo)
            session.flush()
            session.add(
                LogicalPhotoMember(
                    logical_photo_id=logical_photo.id,
                    photo_id=photo_id,
                    role="standard_image",
                    match_method="singleton",
                    confidence=1.0,
                )
            )
            session.commit()
            return logical_photo.id

    def add_place(self, **fields: object) -> int:
        fields.setdefault("name", "Fushimi Inari Taisha")
        with self.SessionLocal() as session:
            place = Place(**fields)
            session.add(place)
            session.flush()
            place_id = place.id
            session.commit()
            return place_id

    def add_assignment(self, logical_photo_id: int, place_id: int, **fields: object) -> None:
        fields.setdefault("source", "reverse_geocode")
        fields.setdefault("confidence", 0.8)
        with self.SessionLocal() as session:
            session.add(
                LogicalPhotoLocation(
                    logical_photo_id=logical_photo_id,
                    place_id=place_id,
                    **fields,
                )
            )
            session.commit()

    def test_unknown_logical_photo_is_404(self) -> None:
        status, body = get_json("/api/logical-photos/999999/location")
        self.assertEqual(status, 404)
        self.assertIn("detail", body)

    def test_location_shape_without_gps_or_assignment(self) -> None:
        logical_photo_id = self.add_logical_photo()
        status, body = get_json(f"/api/logical-photos/{logical_photo_id}/location")
        self.assertEqual(status, 200)
        self.assertEqual(
            body,
            {
                "logical_photo_id": logical_photo_id,
                "raw": None,
                "auto": None,
                "user": None,
                "effective": None,
                "cleared": False,
            },
        )

    def test_raw_gps_is_exposed_without_assignment(self) -> None:
        logical_photo_id = self.add_logical_photo(latitude=34.9671402, longitude=135.7726717)
        status, body = get_json(f"/api/logical-photos/{logical_photo_id}/location")
        self.assertEqual(status, 200)
        self.assertEqual(
            body["raw"], {"latitude": 34.9671402, "longitude": 135.7726717}
        )
        self.assertIsNone(body["auto"])
        self.assertIsNone(body["user"])
        self.assertIsNone(body["effective"])

    def test_auto_assignment_is_visible(self) -> None:
        logical_photo_id = self.add_logical_photo(latitude=34.9671402, longitude=135.7726717)
        place_id = self.add_place(
            country="Japan", region="Kyoto", city="Kyoto", district="Fushimi-ku",
            latitude=34.9671402, longitude=135.7726717,
        )
        self.add_assignment(logical_photo_id, place_id, confidence=0.7)
        status, body = get_json(f"/api/logical-photos/{logical_photo_id}/location")
        self.assertEqual(status, 200)
        self.assertIsNone(body["user"])
        self.assertIsNotNone(body["auto"])
        auto = body["auto"]
        self.assertEqual(auto["layer"], "auto")
        self.assertEqual(auto["source"], "reverse_geocode")
        self.assertEqual(auto["confidence"], 0.7)
        self.assertFalse(auto["confirmed"])
        self.assertFalse(auto["manual_override"])
        self.assertEqual(auto["place"]["id"], place_id)
        self.assertEqual(auto["place"]["city"], "Kyoto")
        self.assertEqual(body["effective"], auto)

    def test_user_confirmed_assignment_takes_precedence(self) -> None:
        logical_photo_id = self.add_logical_photo(latitude=34.9671402, longitude=135.7726717)
        place_id = self.add_place(name="金阁寺", country="Japan", city="Kyoto")
        self.add_assignment(
            logical_photo_id, place_id, source="gps", confidence=1.0, confirmed=True
        )
        status, body = get_json(f"/api/logical-photos/{logical_photo_id}/location")
        self.assertEqual(status, 200)
        self.assertIsNone(body["auto"])
        self.assertIsNotNone(body["user"])
        self.assertEqual(body["user"]["layer"], "user")
        self.assertTrue(body["user"]["confirmed"])
        self.assertEqual(body["effective"], body["user"])

    def test_manual_override_assignment_is_user_layer(self) -> None:
        logical_photo_id = self.add_logical_photo()
        place_id = self.add_place(name="伏见稻荷大社", country="Japan", city="Kyoto")
        self.add_assignment(
            logical_photo_id,
            place_id,
            source="manual",
            confidence=1.0,
            confirmed=True,
            manual_override=True,
        )
        status, body = get_json(f"/api/logical-photos/{logical_photo_id}/location")
        self.assertEqual(status, 200)
        self.assertEqual(body["user"]["layer"], "user")
        self.assertTrue(body["user"]["manual_override"])

    def test_get_location_is_read_only(self) -> None:
        logical_photo_id = self.add_logical_photo(latitude=34.9671402, longitude=135.7726717)
        place_id = self.add_place()
        self.add_assignment(logical_photo_id, place_id)
        with self.SessionLocal() as session:
            before = {
                "places": session.scalar(select(func.count()).select_from(Place)),
                "assignments": session.scalar(
                    select(func.count()).select_from(LogicalPhotoLocation)
                ),
                "updated_at": session.scalar(
                    select(LogicalPhotoLocation.updated_at)
                ),
            }
        for _ in range(3):
            status, _body = get_json(f"/api/logical-photos/{logical_photo_id}/location")
            self.assertEqual(status, 200)
        with self.SessionLocal() as session:
            after = {
                "places": session.scalar(select(func.count()).select_from(Place)),
                "assignments": session.scalar(
                    select(func.count()).select_from(LogicalPhotoLocation)
                ),
                "updated_at": session.scalar(
                    select(LogicalPhotoLocation.updated_at)
                ),
            }
        self.assertEqual(before, after)

    def test_broken_place_reference_is_500(self) -> None:
        logical_photo_id = self.add_logical_photo()
        with self.SessionLocal() as session:
            session.add(
                LogicalPhotoLocation(
                    logical_photo_id=logical_photo_id,
                    place_id=999999,
                    source="gps",
                    confidence=1.0,
                )
            )
            session.commit()
        status, body = get_json(f"/api/logical-photos/{logical_photo_id}/location")
        self.assertEqual(status, 500)
        self.assertIn("detail", body)