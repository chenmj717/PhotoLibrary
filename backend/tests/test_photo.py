import tempfile
import unittest
from datetime import datetime
from pathlib import Path, PureWindowsPath

from sqlalchemy import create_engine, inspect, select
from sqlalchemy.engine import URL
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models import Photo


class PhotoModelTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        database_path = Path(self.temporary_dir.name) / "photos-test.db"
        self.engine = create_engine(URL.create("sqlite+pysqlite", database=str(database_path)))
        Base.metadata.create_all(bind=self.engine)
        self.SessionLocal = sessionmaker(bind=self.engine)

    def tearDown(self) -> None:
        self.engine.dispose()
        self.temporary_dir.cleanup()

    def test_photos_table_and_capture_time_index(self) -> None:
        inspector = inspect(self.engine)
        self.assertIn("photos", inspector.get_table_names())
        self.assertIn(
            "ix_photos_capture_time",
            {index["name"] for index in inspector.get_indexes("photos")},
        )
        columns = {column["name"]: column for column in inspector.get_columns("photos")}
        for name in ("capture_time", "latitude", "longitude", "country", "last_seen_at"):
            self.assertTrue(columns[name]["nullable"])

    def test_minimal_photo_round_trip_and_defaults(self) -> None:
        file_path = r"C:\Test Photos\旅行\IMG_0001.JPG"
        with self.SessionLocal() as session:
            session.add(
                Photo(
                    file_path=file_path,
                    file_name="IMG_0001.JPG",
                    extension=".JPG",
                    file_size=5 * 1024**3,
                )
            )
            session.commit()

        with self.SessionLocal() as session:
            photo = session.scalar(select(Photo).where(Photo.file_path == file_path))
            self.assertIsNotNone(photo)
            self.assertGreater(photo.id, 0)
            self.assertEqual(photo.file_name, "IMG_0001.JPG")
            self.assertEqual(photo.extension, ".JPG")
            self.assertEqual(photo.file_size, 5 * 1024**3)
            self.assertIsNone(photo.file_mtime_ns)
            self.assertIsNone(photo.capture_time)
            self.assertEqual(photo.rating, 0)
            self.assertFalse(photo.favorite)
            self.assertFalse(photo.is_missing)
            self.assertIsNone(photo.last_seen_at)
            self.assertIsInstance(photo.created_at, datetime)
            self.assertIsInstance(photo.updated_at, datetime)
            self.assertIsNone(photo.created_at.tzinfo)

    def test_unicode_path_gps_and_metadata_round_trip(self) -> None:
        file_path = r"C:\照片\日本旅行\京都\DSC0001.JPG"
        capture_time = datetime(2026, 10, 5, 14, 23, 0)
        with self.SessionLocal() as session:
            session.add(
                Photo(
                    file_path=file_path,
                    file_name="DSC0001.JPG",
                    extension=".JPG",
                    file_size=7 * 1024**3,
                    file_mtime_ns=1_700_000_000_000_000_000,
                    capture_time=capture_time,
                    width=6000,
                    height=4000,
                    orientation=1,
                    camera_make="Sony",
                    camera_model="A7",
                    lens_model="35mm F1.8",
                    focal_length=35.0,
                    aperture=1.8,
                    shutter_speed=0.008,
                    iso=800,
                    latitude=35.0116,
                    longitude=135.7681,
                    country="Japan",
                    region="Kyoto",
                    city="Kyoto",
                    district="Higashiyama",
                    place_name="Kiyomizu-dera",
                    location_source="manual",
                    rating=5,
                    favorite=True,
                    is_missing=True,
                )
            )
            session.commit()

        with self.SessionLocal() as session:
            photo = session.scalar(select(Photo).where(Photo.file_path == file_path))
            self.assertIsNotNone(photo)
            self.assertEqual(photo.file_path, file_path)
            self.assertEqual(photo.file_size, 7 * 1024**3)
            self.assertEqual(photo.file_mtime_ns, 1_700_000_000_000_000_000)
            self.assertEqual(photo.capture_time, capture_time)
            self.assertIsNone(photo.capture_time.tzinfo)
            self.assertEqual((photo.width, photo.height, photo.orientation), (6000, 4000, 1))
            self.assertEqual(
                (photo.focal_length, photo.aperture, photo.shutter_speed, photo.iso),
                (35.0, 1.8, 0.008, 800),
            )
            self.assertAlmostEqual(photo.latitude, 35.0116)
            self.assertAlmostEqual(photo.longitude, 135.7681)
            self.assertEqual((photo.country, photo.region, photo.city), ("Japan", "Kyoto", "Kyoto"))
            self.assertEqual(photo.location_source, "manual")
            self.assertEqual(photo.rating, 5)
            self.assertTrue(photo.favorite)
            self.assertTrue(photo.is_missing)

    def test_long_windows_path_round_trip(self) -> None:
        file_path = str(
            PureWindowsPath("C:/照片") / ("旅行" * 80) / ("京都" * 80) / "IMG_0004.JPG"
        )
        self.assertGreater(len(file_path), 260)
        with self.SessionLocal() as session:
            session.add(
                Photo(
                    file_path=file_path,
                    file_name="IMG_0004.JPG",
                    extension=".JPG",
                    file_size=1,
                )
            )
            session.commit()

        with self.SessionLocal() as session:
            photo = session.scalar(select(Photo).where(Photo.file_path == file_path))
            self.assertIsNotNone(photo)
            self.assertEqual(photo.file_path, file_path)

    def test_path_uniqueness_and_session_rollback(self) -> None:
        path = r"C:\照片\重复\DSC0002.JPG"
        with self.SessionLocal() as session:
            session.add(Photo(file_path=path, file_name="DSC0002.JPG", extension=".JPG", file_size=1))
            session.commit()

            session.add(Photo(file_path=path, file_name="copy.JPG", extension=".JPG", file_size=2))
            with self.assertRaises(IntegrityError):
                session.commit()
            session.rollback()

            session.add(
                Photo(
                    file_path=r"C:\照片\重复\DSC0003.JPG",
                    file_name="DSC0003.JPG",
                    extension=".JPG",
                    file_size=3,
                )
            )
            session.commit()
            self.assertEqual(len(session.scalars(select(Photo)).all()), 2)

    def test_rating_check_and_session_rollback(self) -> None:
        with self.SessionLocal() as session:
            for rating in (-1, 6):
                session.add(
                    Photo(
                        file_path=f"C:/virtual/rating-{rating}.JPG",
                        file_name=f"rating-{rating}.JPG",
                        extension=".JPG",
                        file_size=1,
                        rating=rating,
                    )
                )
                with self.assertRaises(IntegrityError):
                    session.commit()
                session.rollback()

            session.add(
                Photo(
                    file_path="C:/virtual/rating-5.JPG",
                    file_name="rating-5.JPG",
                    extension=".JPG",
                    file_size=1,
                    rating=5,
                )
            )
            session.commit()
            self.assertEqual(session.scalar(select(Photo)).rating, 5)

    def test_gps_bounds_and_location_without_coordinates(self) -> None:
        with self.SessionLocal() as session:
            for name, latitude, longitude in (("latitude", 91.0, 0.0), ("longitude", 0.0, 181.0)):
                session.add(
                    Photo(
                        file_path=f"C:/virtual/{name}.JPG",
                        file_name=f"{name}.JPG",
                        extension=".JPG",
                        file_size=1,
                        latitude=latitude,
                        longitude=longitude,
                    )
                )
                with self.assertRaises(IntegrityError):
                    session.commit()
                session.rollback()

            session.add(
                Photo(
                    file_path="C:/virtual/no-gps.JPG",
                    file_name="no-gps.JPG",
                    extension=".JPG",
                    file_size=1,
                    country="Japan",
                    city="Kyoto",
                    location_source="manual",
                )
            )
            session.commit()
            photo = session.scalar(select(Photo))
            self.assertIsNone(photo.latitude)
            self.assertIsNone(photo.longitude)
            self.assertEqual((photo.country, photo.city), ("Japan", "Kyoto"))


if __name__ == "__main__":
    unittest.main()
