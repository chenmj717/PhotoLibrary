"""Timeline day locations API behavior against an isolated database."""

import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine, event, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.main import app
from app.models import (
    LogicalPhoto,
    LogicalPhotoLocation,
    LogicalPhotoMember,
    Photo,
    Place,
)
from test_photos_api import get_json


DAY_KEYS = {"key", "photo_count", "covers", "locations"}
LOCATION_KEYS = {"place_id", "name", "photo_count"}


class TimelineApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        database_path = Path(self.temporary_dir.name) / "timeline api.db"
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

    # ---------- fixtures ----------

    def add_logical_photo(self, capture_time=None, thumbnail: bool = False) -> int:
        self.serial += 1
        name = f"照片-{self.serial}.JPG"
        with self.SessionLocal() as session:
            photo = Photo(
                file_path=f"C:\\test-sources\\{name}",
                file_name=name,
                extension=".jpg",
                file_size=1,
                capture_time=capture_time,
                thumbnail_path=(
                    "data/thumbnails/test.webp" if thumbnail else None
                ),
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

    def create_place(self, name: str) -> int:
        with self.SessionLocal() as session:
            place = Place(name=name)
            session.add(place)
            session.commit()
            return place.id

    def assign(
        self, logical_photo_id: int, place_id: int, source: str = "manual"
    ) -> None:
        with self.SessionLocal() as session:
            session.add(
                LogicalPhotoLocation(
                    logical_photo_id=logical_photo_id,
                    place_id=place_id,
                    source=source,
                    confidence=0.8,
                    confirmed=source == "manual",
                    manual_override=source == "manual",
                )
            )
            session.commit()

    def day(self, key: str):
        body = get_json("/api/timeline/summary")[1]
        for year in body["years"]:
            for month in year["months"]:
                for day in month["days"]:
                    if day["key"] == key:
                        return day
        return None

    # ---------- tests ----------

    def test_empty_timeline_has_no_locations(self) -> None:
        status, body = get_json("/api/timeline/summary")
        self.assertEqual(status, 200)
        self.assertEqual(
            body,
            {"years": [], "unknown": {"photo_count": 0, "covers": []}, "total": 0},
        )

    def test_day_locations_counts_and_ordering(self) -> None:
        alpha = self.create_place("Alpha")
        beta = self.create_place("Beta")
        photo_day = datetime(2026, 9, 5, 10, 0, 0)
        first = self.add_logical_photo(photo_day)
        second = self.add_logical_photo(photo_day)
        third = self.add_logical_photo(photo_day)
        self.add_logical_photo(photo_day)  # no location
        self.assign(first, alpha)
        self.assign(second, alpha, source="reverse_geocode")
        self.assign(third, beta)

        other_day = datetime(2026, 9, 6, 9, 0, 0)
        gamma = self.create_place("Gamma")
        self.assign(self.add_logical_photo(other_day), gamma)

        day = self.day("2026-09-05")
        self.assertIsNotNone(day)
        self.assertEqual(set(day), DAY_KEYS)
        self.assertEqual(day["photo_count"], 4)
        self.assertEqual(
            [
                (location["place_id"], location["name"], location["photo_count"])
                for location in day["locations"]
            ],
            [(alpha, "Alpha", 2), (beta, "Beta", 1)],
        )
        for location in day["locations"]:
            self.assertEqual(set(location), LOCATION_KEYS)

        next_day = self.day("2026-09-06")
        self.assertEqual(
            [
                (item["place_id"], item["photo_count"])
                for item in next_day["locations"]
            ],
            [(gamma, 1)],
        )

    def test_day_locations_are_limited_to_five(self) -> None:
        day_time = datetime(2026, 9, 5, 12, 0, 0)
        place_ids = []
        for index in range(6):
            place_id = self.create_place(f"P{index}")
            place_ids.append(place_id)
            self.assign(self.add_logical_photo(day_time), place_id)

        day = self.day("2026-09-05")
        self.assertEqual(len(day["locations"]), 5)
        self.assertEqual(
            [item["name"] for item in day["locations"]],
            ["P0", "P1", "P2", "P3", "P4"],
        )
        self.assertNotIn(place_ids[5], [item["place_id"] for item in day["locations"]])

    def test_place_counts_win_over_name_order(self) -> None:
        crowded = self.create_place("Zeta")
        quiet = self.create_place("Alpha")
        day_time = datetime(2026, 9, 5, 8, 0, 0)
        self.assign(self.add_logical_photo(day_time), crowded)
        self.assign(self.add_logical_photo(day_time), crowded)
        self.assign(self.add_logical_photo(day_time), quiet)
        day = self.day("2026-09-05")
        self.assertEqual(
            [(item["name"], item["photo_count"]) for item in day["locations"]],
            [("Zeta", 2), ("Alpha", 1)],
        )

    def test_unknown_dates_and_unlocated_photos_add_no_locations(self) -> None:
        place = self.create_place("Somewhere")
        located = self.add_logical_photo(datetime(2026, 9, 5, 10, 0, 0))
        self.assign(located, place)
        self.add_logical_photo(datetime(2026, 9, 5, 11, 0, 0))  # unlocated
        unknown = self.add_logical_photo(capture_time=None)
        self.assign(unknown, place)

        body = get_json("/api/timeline/summary")[1]
        self.assertEqual(body["unknown"]["photo_count"], 1)
        day = self.day("2026-09-05")
        self.assertEqual(day["photo_count"], 2)
        self.assertEqual(
            [(item["place_id"], item["photo_count"]) for item in day["locations"]],
            [(place, 1)],
        )

    def test_existing_timeline_fields_and_covers_stay_unchanged(self) -> None:
        day_time = datetime(2026, 9, 5, 10, 0, 0)
        plos = [self.add_logical_photo(day_time, thumbnail=True) for _ in range(4)]
        self.add_logical_photo(datetime(2026, 9, 4, 9, 0, 0))
        self.add_logical_photo(datetime(2026, 7, 1, 9, 0, 0))
        place = self.create_place("Kyoto")
        for logical_photo_id in plos[:2]:
            self.assign(logical_photo_id, place)
        self.add_logical_photo(capture_time=None)

        body = get_json("/api/timeline/summary")[1]
        self.assertEqual(body["total"], 7)
        self.assertEqual(body["unknown"]["photo_count"], 1)
        year = body["years"][0]
        self.assertEqual(set(year), {"key", "photo_count", "months"})
        self.assertEqual(year["photo_count"], 6)
        months = {month["key"]: month for month in year["months"]}
        self.assertEqual(set(months["2026-09"]), {"key", "photo_count", "days"})
        days = {day["key"]: day for day in months["2026-09"]["days"]}
        self.assertEqual(set(days["2026-09-05"]), DAY_KEYS)
        self.assertEqual(days["2026-09-05"]["photo_count"], 4)
        self.assertEqual(len(days["2026-09-05"]["covers"]), 3)
        self.assertEqual(days["2026-09-05"]["locations"][0]["place_id"], place)
        self.assertEqual(days["2026-09-05"]["locations"][0]["photo_count"], 2)
        self.assertEqual(days["2026-09-04"]["locations"], [])
        self.assertEqual(months["2026-07"]["days"][0]["locations"], [])

    def test_summary_uses_two_grouped_queries_without_n_plus_one(self) -> None:
        place = self.create_place("Kyoto")
        for index in range(3):
            self.assign(
                self.add_logical_photo(datetime(2026, 9, 5, 10 + index, 0, 0)),
                place,
            )
        statements = []

        def record_sql(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.lstrip().upper().startswith("SELECT"):
                statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", record_sql)
        try:
            status, _body = get_json("/api/timeline/summary")
        finally:
            event.remove(self.engine, "before_cursor_execute", record_sql)
        self.assertEqual(status, 200)
        self.assertEqual(len(statements), 2)
        self.assertTrue(
            any("GROUP BY" in statement.upper() for statement in statements)
        )


if __name__ == "__main__":
    unittest.main()
