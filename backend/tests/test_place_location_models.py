"""Constraints and additive migration behavior of the place location models."""

import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine, event, func, inspect, select
from sqlalchemy.engine import URL
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, _enable_sqlite_foreign_keys
from app.models import (
    LOCATION_SOURCES,
    LogicalPhoto,
    LogicalPhotoLocation,
    Photo,
    Place,
)


PLACE_COLUMNS = {
    "id",
    "name",
    "country",
    "region",
    "city",
    "district",
    "latitude",
    "longitude",
    "created_at",
    "updated_at",
}
LOCATION_COLUMNS = {
    "id",
    "logical_photo_id",
    "place_id",
    "source",
    "confidence",
    "confirmed",
    "manual_override",
    "created_at",
    "updated_at",
}
PHOTO_COLUMNS = {
    "id",
    "file_path",
    "file_name",
    "extension",
    "file_size",
    "file_mtime_ns",
    "capture_time",
    "width",
    "height",
    "orientation",
    "camera_make",
    "camera_model",
    "lens_model",
    "focal_length",
    "aperture",
    "shutter_speed",
    "iso",
    "latitude",
    "longitude",
    "country",
    "region",
    "city",
    "district",
    "place_name",
    "location_source",
    "rating",
    "favorite",
    "thumbnail_path",
    "is_missing",
    "created_at",
    "updated_at",
    "last_seen_at",
}
LOGICAL_PHOTO_COLUMNS = {"id", "representative_photo_id", "grouping_method", "created_at", "updated_at"}
LOGICAL_PHOTO_MEMBER_COLUMNS = {
    "id",
    "logical_photo_id",
    "photo_id",
    "role",
    "match_method",
    "confidence",
    "created_at",
}


class PlaceLocationModelsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        database_path = Path(self.temporary_dir.name) / "地点 模型.db"
        self.engine = create_engine(URL.create("sqlite+pysqlite", database=str(database_path)))
        event.listen(self.engine, "connect", _enable_sqlite_foreign_keys)
        Base.metadata.create_all(bind=self.engine)
        self.SessionLocal = sessionmaker(bind=self.engine)

    def tearDown(self) -> None:
        self.engine.dispose()
        self.temporary_dir.cleanup()

    def add_place(self, **fields: object) -> int:
        fields.setdefault("name", "Fushimi Inari Taisha")
        with self.SessionLocal() as session:
            place = Place(**fields)
            session.add(place)
            session.flush()
            place_id = place.id
            session.commit()
            return place_id

    def add_logical_photo(self, file_name: str = "旅行照.JPG") -> int:
        with self.SessionLocal() as session:
            photo = Photo(
                file_path=str(Path("C:/Synthetic Photos") / file_name),
                file_name=file_name,
                extension=Path(file_name).suffix,
                file_size=1,
                capture_time=datetime(2026, 9, 5, 13, 43, 21),
            )
            session.add(photo)
            session.flush()
            logical_photo = LogicalPhoto(
                representative_photo_id=photo.id,
                grouping_method="singleton",
            )
            session.add(logical_photo)
            session.flush()
            logical_photo_id = logical_photo.id
            session.commit()
            return logical_photo_id

    def add_assignment(self, logical_photo_id: int, place_id: int, **fields: object) -> int:
        fields.setdefault("source", "time_context")
        with self.SessionLocal() as session:
            assignment = LogicalPhotoLocation(
                logical_photo_id=logical_photo_id,
                place_id=place_id,
                **fields,
            )
            session.add(assignment)
            session.flush()
            assignment_id = assignment.id
            session.commit()
            return assignment_id

    def assert_insert_rejected(self, model, **fields: object) -> None:
        with self.assertRaises(IntegrityError):
            with self.SessionLocal() as session:
                session.add(model(**fields))
                session.commit()

    def test_tables_columns_nullability_and_constraints(self) -> None:
        inspector = inspect(self.engine)
        self.assertIn("places", inspector.get_table_names())
        self.assertIn("logical_photo_locations", inspector.get_table_names())

        places = {column["name"]: column for column in inspector.get_columns("places")}
        self.assertEqual(set(places), PLACE_COLUMNS)
        self.assertFalse(places["name"]["nullable"])
        for optional in ("country", "region", "city", "district", "latitude", "longitude"):
            self.assertTrue(places[optional]["nullable"], optional)
        self.assertFalse(places["created_at"]["nullable"])
        self.assertFalse(places["updated_at"]["nullable"])

        locations = {
            column["name"]: column
            for column in inspector.get_columns("logical_photo_locations")
        }
        self.assertEqual(set(locations), LOCATION_COLUMNS)
        for required in (
            "logical_photo_id",
            "place_id",
            "source",
            "confidence",
            "confirmed",
            "manual_override",
            "created_at",
            "updated_at",
        ):
            self.assertFalse(locations[required]["nullable"], required)

        self.assertIn(
            ("logical_photo_id",),
            {
                tuple(constraint["column_names"])
                for constraint in inspector.get_unique_constraints("logical_photo_locations")
            },
        )
        foreign_keys = {
            constraint["constrained_columns"][0]: constraint["referred_table"]
            for constraint in inspector.get_foreign_keys("logical_photo_locations")
        }
        self.assertEqual(
            foreign_keys,
            {"logical_photo_id": "logical_photos", "place_id": "places"},
        )

        place_checks = {
            constraint["name"] for constraint in inspector.get_check_constraints("places")
        }
        self.assertIn("ck_places_latitude", place_checks)
        self.assertIn("ck_places_longitude", place_checks)
        location_checks = {
            constraint["name"]
            for constraint in inspector.get_check_constraints("logical_photo_locations")
        }
        self.assertIn("ck_logical_photo_locations_confidence", location_checks)
        self.assertIn(
            "ck_logical_photo_locations_manual_override_confirmed", location_checks
        )

        self.assertIn(
            "ix_places_name",
            {index["name"] for index in inspector.get_indexes("places")},
        )
        self.assertIn(
            "ix_logical_photo_locations_place_id",
            {
                index["name"]
                for index in inspector.get_indexes("logical_photo_locations")
            },
        )

    def test_existing_tables_are_unchanged(self) -> None:
        inspector = inspect(self.engine)
        self.assertEqual(
            {column["name"] for column in inspector.get_columns("photos")},
            PHOTO_COLUMNS,
        )
        self.assertEqual(
            {column["name"] for column in inspector.get_columns("logical_photos")},
            LOGICAL_PHOTO_COLUMNS,
        )
        self.assertEqual(
            {
                column["name"]
                for column in inspector.get_columns("logical_photo_members")
            },
            LOGICAL_PHOTO_MEMBER_COLUMNS,
        )

    def test_place_levels_and_coordinates_round_trip(self) -> None:
        place_id = self.add_place(
            name="清水寺",
            country="Japan",
            region="Kyoto",
            city="Kyoto",
            district="Higashiyama",
            latitude=34.9949,
            longitude=135.7850,
        )
        with self.SessionLocal() as session:
            place = session.get(Place, place_id)
            self.assertEqual(
                (place.name, place.country, place.region, place.city, place.district),
                ("清水寺", "Japan", "Kyoto", "Kyoto", "Higashiyama"),
            )
            self.assertAlmostEqual(place.latitude, 34.9949)
            self.assertAlmostEqual(place.longitude, 135.7850)
            self.assertIsNotNone(place.created_at)
            self.assertIsNotNone(place.updated_at)

        minimal_id = self.add_place(name="Unknown temple")
        with self.SessionLocal() as session:
            minimal = session.get(Place, minimal_id)
            self.assertIsNone(minimal.country)
            self.assertIsNone(minimal.region)
            self.assertIsNone(minimal.city)
            self.assertIsNone(minimal.district)
            self.assertIsNone(minimal.latitude)
            self.assertIsNone(minimal.longitude)
            self.assertIsNotNone(minimal.created_at)

    def test_place_name_is_required(self) -> None:
        self.assert_insert_rejected(Place, name=None)

    def test_place_coordinate_bounds(self) -> None:
        for latitude in (-90, 90):
            self.add_place(name=f"lat {latitude}", latitude=latitude)
        for longitude in (-180, 180):
            self.add_place(name=f"lon {longitude}", longitude=longitude)
        for latitude in (-90.0001, 90.0001):
            with self.subTest(latitude=latitude):
                self.assert_insert_rejected(Place, name="bad", latitude=latitude)
        for longitude in (-180.0001, 180.0001):
            with self.subTest(longitude=longitude):
                self.assert_insert_rejected(Place, name="bad", longitude=longitude)

    def test_assignment_defaults_and_place_link(self) -> None:
        logical_photo_id = self.add_logical_photo()
        place_id = self.add_place(name="伏见稻荷大社", country="Japan", city="Kyoto")
        assignment_id = self.add_assignment(logical_photo_id, place_id, confidence=0.6)
        with self.SessionLocal() as session:
            assignment = session.get(LogicalPhotoLocation, assignment_id)
            self.assertEqual(assignment.logical_photo_id, logical_photo_id)
            self.assertEqual(assignment.place_id, place_id)
            self.assertEqual(assignment.source, "time_context")
            self.assertEqual(assignment.confidence, 0.6)
            self.assertFalse(assignment.confirmed)
            self.assertFalse(assignment.manual_override)
            self.assertIsNotNone(assignment.created_at)
            self.assertIsNotNone(assignment.updated_at)

    def test_confidence_defaults_to_one(self) -> None:
        assignment_id = self.add_assignment(self.add_logical_photo(), self.add_place())
        with self.SessionLocal() as session:
            self.assertEqual(
                session.get(LogicalPhotoLocation, assignment_id).confidence, 1.0
            )

    def test_assignment_requires_existing_logical_photo_and_place(self) -> None:
        place_id = self.add_place()
        logical_photo_id = self.add_logical_photo()
        self.assert_insert_rejected(
            LogicalPhotoLocation,
            logical_photo_id=999999,
            place_id=place_id,
            source="manual",
        )
        self.assert_insert_rejected(
            LogicalPhotoLocation,
            logical_photo_id=logical_photo_id,
            place_id=999999,
            source="manual",
        )

    def test_one_assignment_per_logical_photo(self) -> None:
        logical_photo_id = self.add_logical_photo()
        first_place = self.add_place(name="清水寺")
        second_place = self.add_place(name="金阁寺")
        self.add_assignment(logical_photo_id, first_place)
        self.assert_insert_rejected(
            LogicalPhotoLocation,
            logical_photo_id=logical_photo_id,
            place_id=second_place,
            source="manual",
            confirmed=True,
            manual_override=True,
        )
        with self.SessionLocal() as session:
            self.assertEqual(
                session.scalar(select(func.count()).select_from(LogicalPhotoLocation)), 1
            )

    def test_place_can_be_shared_by_multiple_logical_photos(self) -> None:
        place_id = self.add_place()
        for index in range(2):
            self.add_assignment(
                self.add_logical_photo(file_name=f"shared-{index}.JPG"), place_id
            )
        with self.SessionLocal() as session:
            self.assertEqual(
                session.scalar(select(func.count()).select_from(LogicalPhotoLocation)), 2
            )

    def test_confidence_bounds(self) -> None:
        place_id = self.add_place()
        for confidence in (0, 1):
            self.add_assignment(
                self.add_logical_photo(file_name=f"ok-{confidence}.JPG"),
                place_id,
                confidence=confidence,
            )
        for confidence in (-0.01, 1.01):
            with self.subTest(confidence=confidence):
                self.assert_insert_rejected(
                    LogicalPhotoLocation,
                    logical_photo_id=self.add_logical_photo(
                        file_name=f"bad-{confidence}.JPG"
                    ),
                    place_id=place_id,
                    source="time_context",
                    confidence=confidence,
                )

    def test_manual_override_requires_confirmed(self) -> None:
        place_id = self.add_place()
        rejected_logical_photo = self.add_logical_photo(file_name="override-bad.JPG")
        self.assert_insert_rejected(
            LogicalPhotoLocation,
            logical_photo_id=rejected_logical_photo,
            place_id=place_id,
            source="manual",
            confirmed=False,
            manual_override=True,
        )
        self.add_assignment(
            self.add_logical_photo(file_name="override-ok.JPG"),
            place_id,
            source="manual",
            confirmed=True,
            manual_override=True,
        )
        self.add_assignment(
            self.add_logical_photo(file_name="confirmed-only.JPG"),
            place_id,
            source="gps",
            confirmed=True,
        )
        with self.SessionLocal() as session:
            flags = {
                (assignment.confirmed, assignment.manual_override, assignment.source)
                for assignment in session.scalars(select(LogicalPhotoLocation))
            }
        self.assertEqual(flags, {(True, True, "manual"), (True, False, "gps")})

    def test_documented_sources_and_open_ended_source_string(self) -> None:
        self.assertEqual(
            LOCATION_SOURCES,
            ("gps", "reverse_geocode", "time_context", "trip", "visual_ai", "manual"),
        )
        place_id = self.add_place()
        for index, source in enumerate(LOCATION_SOURCES):
            self.add_assignment(
                self.add_logical_photo(file_name=f"source-{index}.JPG"),
                place_id,
                source=source,
            )
        self.add_assignment(
            self.add_logical_photo(file_name="custom-source.JPG"),
            place_id,
            source="folder_import",
        )
        with self.SessionLocal() as session:
            stored = {
                assignment.source
                for assignment in session.scalars(select(LogicalPhotoLocation))
            }
        self.assertEqual(stored, set(LOCATION_SOURCES) | {"folder_import"})

    def test_human_override_replaces_suggestion_on_the_same_row(self) -> None:
        logical_photo_id = self.add_logical_photo()
        suggested_place = self.add_place(name="Auto suggestion")
        override_place = self.add_place(name="金阁寺", country="Japan", city="Kyoto")
        assignment_id = self.add_assignment(
            logical_photo_id, suggested_place, source="time_context", confidence=0.5
        )
        with self.SessionLocal() as session:
            assignment = session.get(LogicalPhotoLocation, assignment_id)
            assignment.place_id = override_place
            assignment.source = "manual"
            assignment.confirmed = True
            assignment.manual_override = True
            session.commit()
        with self.SessionLocal() as session:
            assignments = session.scalars(select(LogicalPhotoLocation)).all()
            self.assertEqual(len(assignments), 1)
            assignment = assignments[0]
            self.assertEqual(
                (assignment.place_id, assignment.source), (override_place, "manual")
            )
            self.assertTrue(assignment.confirmed)
            self.assertTrue(assignment.manual_override)

    def test_create_all_is_idempotent(self) -> None:
        place_id = self.add_place()
        Base.metadata.create_all(bind=self.engine)
        Base.metadata.create_all(bind=self.engine)
        with self.SessionLocal() as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(Place)), 1)
            self.assertIsNotNone(session.get(Place, place_id))
