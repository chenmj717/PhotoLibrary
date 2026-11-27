"""Trip CRUD, date validation, cover and membership API behavior."""

import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from sqlalchemy import create_engine, event, func, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.main import app
from app.models.logical_photo import LogicalPhoto, LogicalPhotoMember
from app.models.photo import Photo
from app.models.place import LogicalPhotoLocation, Place
from app.models.trip import Trip, TripPhoto
from test_photos_api import get_json, request


TRIP_ITEM_KEYS = {
    "id",
    "name",
    "description",
    "start_date",
    "end_date",
    "photo_count",
    "cover",
    "created_at",
    "updated_at",
}
LOGICAL_ITEM_KEYS = {
    "id",
    "grouping_method",
    "member_count",
    "representative",
    "created_at",
    "updated_at",
}


def send_json(method: str, path: str, payload=None) -> tuple:
    body = json.dumps(payload).encode("utf-8") if payload is not None else b""
    status, _headers, response_body = request(path, method=method, body=body)
    return status, (json.loads(response_body) if response_body else {})


class TripsApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        database_path = Path(self.temporary_dir.name) / "trip api.db"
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

    def add_logical_photo(self, *, capture_time=None, thumbnail: bool = False) -> int:
        self.serial += 1
        name = f"照片-{self.serial}.JPG"
        with self.SessionLocal() as session:
            photo = Photo(
                file_path=f"C:\\test-sources\\{name}",
                file_name=name,
                extension=".jpg",
                file_size=1,
                capture_time=capture_time,
                thumbnail_path=("data/thumbnails/test.webp" if thumbnail else None),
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

    def create_place(self, name: str = "Kyoto", **fields: object) -> int:
        with self.SessionLocal() as session:
            place = Place(name=name, **fields)
            session.add(place)
            session.commit()
            return place.id

    def assign(self, logical_photo_id: int, place_id: int) -> None:
        with self.SessionLocal() as session:
            session.add(
                LogicalPhotoLocation(
                    logical_photo_id=logical_photo_id,
                    place_id=place_id,
                    source="manual",
                    confidence=1.0,
                    confirmed=True,
                    manual_override=True,
                )
            )
            session.commit()

    def trip_photo_ids(self, trip_id: int) -> set:
        with self.SessionLocal() as session:
            return set(
                session.scalars(
                    select(TripPhoto.logical_photo_id).where(
                        TripPhoto.trip_id == trip_id
                    )
                )
            )

    def create_trip(self, payload: dict) -> tuple:
        return send_json("POST", "/api/trips", payload)

    def add_photos(self, trip_id: int, ids: list) -> tuple:
        return send_json(
            "POST", f"/api/trips/{trip_id}/photos", {"logical_photo_ids": ids}
        )

    def trip_row(self, trip_id: int):
        with self.SessionLocal() as session:
            return session.get(Trip, trip_id)

    def membership_count(self) -> int:
        with self.SessionLocal() as session:
            return session.scalar(select(func.count()).select_from(TripPhoto)) or 0

    def count(self, model) -> int:
        with self.SessionLocal() as session:
            return session.scalar(select(func.count()).select_from(model)) or 0

    def snapshot_counts(self) -> tuple:
        return (
            self.count(Trip),
            self.count(TripPhoto),
            self.count(Photo),
            self.count(LogicalPhoto),
            self.count(LogicalPhotoMember),
        )

    # ---------- list / create ----------

    def test_empty_list_has_page_shape(self) -> None:
        status, body = get_json("/api/trips")
        self.assertEqual(status, 200)
        self.assertEqual(
            body,
            {"items": [], "page": 1, "page_size": 50, "total": 0, "pages": 0},
        )

    def test_create_trip_serializes_dates_and_trims_name(self) -> None:
        status, body = self.create_trip(
            {
                "name": "  2026 日本关西旅行  ",
                "description": "  Kyoto + Osaka  ",
                "start_date": "2026-10-01",
                "end_date": "2026-10-08",
            }
        )
        self.assertEqual(status, 200)
        self.assertEqual(set(body), TRIP_ITEM_KEYS)
        self.assertEqual(body["name"], "2026 日本关西旅行")
        self.assertEqual(body["description"], "Kyoto + Osaka")
        self.assertEqual((body["start_date"], body["end_date"]), ("2026-10-01", "2026-10-08"))
        self.assertEqual((body["photo_count"], body["cover"]), (0, None))
        stored = self.trip_row(body["id"])
        self.assertEqual((stored.start_date, stored.end_date), (date(2026, 10, 1), date(2026, 10, 8)))

    def test_create_allows_open_ended_and_undated_trips(self) -> None:
        start_only = self.create_trip({"name": "Start only", "start_date": "2026-01-01"})[1]
        end_only = self.create_trip({"name": "End only", "end_date": "2026-02-01"})[1]
        undated = self.create_trip({"name": "Undated"})[1]
        self.assertEqual((start_only["start_date"], start_only["end_date"]), ("2026-01-01", None))
        self.assertEqual((end_only["start_date"], end_only["end_date"]), (None, "2026-02-01"))
        self.assertEqual((undated["start_date"], undated["end_date"]), (None, None))

    def test_create_allows_duplicate_names(self) -> None:
        first = self.create_trip({"name": "Same name"})[1]
        second = self.create_trip({"name": "Same name"})[1]
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(get_json("/api/trips")[1]["total"], 2)

    def test_create_validation_is_422_and_writes_nothing(self) -> None:
        invalid_payloads = (
            {},
            {"name": ""},
            {"name": "   "},
            {"name": None},
            {"name": "x" * 201},
            {"name": 123},
            {"name": "Trip", "description": 42},
            {"name": "Trip", "start_date": "not-a-date"},
            {"name": "Trip", "end_date": "2026-13-01"},
            {"name": "Trip", "start_date": "2026-10-02", "end_date": "2026-10-01"},
            {"name": "Trip", "start_date": "2026-10-01T10:00:00"},
        )
        for payload in invalid_payloads:
            with self.subTest(payload=str(payload)[:60]):
                self.assertEqual(self.create_trip(payload)[0], 422)
        self.assertEqual(self.count(Trip), 0)

    def test_list_order_start_date_desc_null_last_then_id_desc(self) -> None:
        first = self.create_trip({"name": "A", "start_date": "2026-10-01"})[1]["id"]
        undated = self.create_trip({"name": "B"})[1]["id"]
        middle = self.create_trip({"name": "C", "start_date": "2026-05-01"})[1]["id"]
        tie = self.create_trip({"name": "D", "start_date": "2026-10-01"})[1]["id"]
        listed = get_json("/api/trips")[1]
        self.assertEqual(
            [item["id"] for item in listed["items"]],
            [tie, first, middle, undated],
        )

    def test_list_pagination_and_validation(self) -> None:
        for name in ("一", "二", "三"):
            self.create_trip({"name": name})
        first = get_json("/api/trips?page_size=2")[1]
        second = get_json("/api/trips?page=2&page_size=2")[1]
        beyond = get_json("/api/trips?page=9&page_size=2")[1]
        self.assertEqual((first["total"], first["pages"], len(first["items"])), (3, 2, 2))
        self.assertEqual((second["page"], len(second["items"])), (2, 1))
        self.assertEqual((beyond["items"], beyond["total"], beyond["pages"]), ([], 3, 2))
        for query in ("page=0", "page_size=0", "page_size=201"):
            with self.subTest(query=query):
                self.assertEqual(get_json(f"/api/trips?{query}")[0], 422)

    # ---------- detail / patch ----------

    def test_get_detail_and_unknown_trip_404(self) -> None:
        created = self.create_trip({"name": "Trip"})[1]
        status, body = get_json(f"/api/trips/{created['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(body["id"], created["id"])
        self.assertEqual(set(body), TRIP_ITEM_KEYS)
        self.assertEqual(get_json("/api/trips/999999")[0], 404)

    def test_patch_partial_updates_dates_and_null(self) -> None:
        created = self.create_trip(
            {
                "name": "Old",
                "description": "old",
                "start_date": "2026-10-01",
                "end_date": "2026-10-08",
            }
        )[1]
        status, body = send_json(
            "PATCH", f"/api/trips/{created['id']}", {"name": "  New  "}
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            (body["name"], body["description"], body["start_date"], body["end_date"]),
            ("New", "old", "2026-10-01", "2026-10-08"),
        )
        status, body = send_json(
            "PATCH",
            f"/api/trips/{created['id']}",
            {"start_date": "2026-10-10", "end_date": "2026-10-12"},
        )
        self.assertEqual(status, 200)
        self.assertEqual((body["start_date"], body["end_date"]), ("2026-10-10", "2026-10-12"))
        status, body = send_json(
            "PATCH", f"/api/trips/{created['id']}", {"end_date": None}
        )
        self.assertEqual(status, 200)
        self.assertEqual((body["start_date"], body["end_date"]), ("2026-10-10", None))
        status, body = send_json("PATCH", f"/api/trips/{created['id']}", {})
        self.assertEqual(status, 200)
        self.assertEqual(body["name"], "New")
        self.assertEqual(send_json("PATCH", "/api/trips/999999", {"name": "x"})[0], 404)

    def test_patch_date_range_is_validated_against_effective_values(self) -> None:
        created = self.create_trip(
            {"name": "Trip", "start_date": "2026-10-01", "end_date": "2026-10-10"}
        )[1]
        for payload in (
            {"start_date": "2026-10-11"},
            {"end_date": "2026-09-30"},
            {"start_date": "2026-10-20", "end_date": "2026-10-01"},
        ):
            with self.subTest(payload=payload):
                status, _body = send_json(
                    "PATCH", f"/api/trips/{created['id']}", payload
                )
                self.assertEqual(status, 422)
        unchanged = get_json(f"/api/trips/{created['id']}")[1]
        self.assertEqual(
            (unchanged["start_date"], unchanged["end_date"]),
            ("2026-10-01", "2026-10-10"),
        )
        status, body = send_json(
            "PATCH", f"/api/trips/{created['id']}", {"start_date": "2026-10-10"}
        )
        self.assertEqual(status, 200)
        self.assertEqual((body["start_date"], body["end_date"]), ("2026-10-10", "2026-10-10"))

    def test_patch_validation_is_422(self) -> None:
        created = self.create_trip({"name": "Trip"})[1]
        for payload in (
            {"name": None},
            {"name": "   "},
            {"name": "x" * 201},
            {"description": 42},
            {"start_date": "oops"},
            {"cover_logical_photo_id": 0},
            {"cover_logical_photo_id": -1},
        ):
            with self.subTest(payload=str(payload)[:60]):
                self.assertEqual(
                    send_json("PATCH", f"/api/trips/{created['id']}", payload)[0],
                    422,
                )

    # ---------- cover ----------

    def test_cover_falls_back_to_first_photo_in_shared_order(self) -> None:
        old = self.add_logical_photo(capture_time=datetime(2020, 1, 1))
        latest = self.add_logical_photo(capture_time=datetime(2026, 1, 1))
        undated = self.add_logical_photo()
        trip = self.create_trip({"name": "Cover trip"})[1]
        self.add_photos(trip["id"], [old, latest, undated])
        detail = get_json(f"/api/trips/{trip['id']}")[1]
        self.assertEqual(detail["cover"]["id"], latest)
        self.assertEqual(set(detail["cover"]), LOGICAL_ITEM_KEYS)
        global_first = get_json("/api/logical-photos")[1]["items"][0]
        self.assertEqual(detail["cover"], global_first)

    def test_explicit_cover_must_be_a_current_member(self) -> None:
        first = self.add_logical_photo(capture_time=datetime(2026, 2, 1))
        second = self.add_logical_photo(capture_time=datetime(2026, 1, 1))
        outsider = self.add_logical_photo()
        trip = self.create_trip({"name": "Cover trip"})[1]
        self.add_photos(trip["id"], [first, second])

        status, body = send_json(
            "PATCH",
            f"/api/trips/{trip['id']}",
            {"cover_logical_photo_id": second},
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["cover"]["id"], second)
        for cover_id in (outsider, 999999):
            with self.subTest(cover_id=cover_id):
                self.assertEqual(
                    send_json(
                        "PATCH",
                        f"/api/trips/{trip['id']}",
                        {"cover_logical_photo_id": cover_id},
                    )[0],
                    422,
                )
        status, body = send_json(
            "PATCH", f"/api/trips/{trip['id']}", {"cover_logical_photo_id": None}
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["cover"]["id"], first)

    def test_cover_falls_back_after_cover_photo_is_removed(self) -> None:
        newest = self.add_logical_photo(capture_time=datetime(2026, 5, 1))
        older = self.add_logical_photo(capture_time=datetime(2025, 5, 1))
        trip = self.create_trip({"name": "Trip"})[1]
        self.add_photos(trip["id"], [newest, older])
        send_json(
            "PATCH", f"/api/trips/{trip['id']}", {"cover_logical_photo_id": newest}
        )
        self.assertEqual(
            send_json("DELETE", f"/api/trips/{trip['id']}/photos/{newest}"),
            (200, {"removed": True}),
        )
        detail = get_json(f"/api/trips/{trip['id']}")[1]
        self.assertEqual(detail["cover"]["id"], older)
        self.assertEqual(detail["photo_count"], 1)

    # ---------- membership ----------

    def test_add_photos_is_idempotent_and_dedupes(self) -> None:
        ids = [self.add_logical_photo() for _ in range(3)]
        trip = self.create_trip({"name": "Members"})[1]
        self.assertEqual(
            self.add_photos(trip["id"], [ids[0], ids[1], ids[0], ids[0]]),
            (200, {"added": 2, "already_present": 0}),
        )
        self.assertEqual(
            self.add_photos(trip["id"], [ids[0], ids[1], ids[2]]),
            (200, {"added": 1, "already_present": 2}),
        )
        self.assertEqual(get_json(f"/api/trips/{trip['id']}")[1]["photo_count"], 3)
        self.assertEqual(self.membership_count(), 3)

    def test_add_photos_unknown_photo_is_404_without_partial_writes(self) -> None:
        valid = self.add_logical_photo()
        trip = self.create_trip({"name": "Atomic"})[1]
        status, body = self.add_photos(trip["id"], [valid, 999999])
        self.assertEqual(status, 404)
        self.assertIn("detail", body)
        self.assertEqual(self.membership_count(), 0)
        self.assertEqual(
            self.add_photos(trip["id"], [valid]),
            (200, {"added": 1, "already_present": 0}),
        )

    def test_add_photos_validation_and_unknown_trip(self) -> None:
        trip = self.create_trip({"name": "Validated"})[1]
        for payload in (
            {},
            {"logical_photo_ids": []},
            {"logical_photo_ids": [0]},
            {"logical_photo_ids": [-1]},
            {"logical_photo_ids": "not-a-list"},
            {"logical_photo_ids": ["abc"]},
            {"logical_photo_ids": [1] * 201},
        ):
            with self.subTest(payload=str(payload)[:60]):
                self.assertEqual(
                    send_json(
                        "POST", f"/api/trips/{trip['id']}/photos", payload
                    )[0],
                    422,
                )
        self.assertEqual(self.membership_count(), 0)
        self.assertEqual(
            send_json(
                "POST", "/api/trips/999999/photos", {"logical_photo_ids": [1]}
            )[0],
            404,
        )

    def test_remove_photo_is_idempotent_and_trip_checked(self) -> None:
        member = self.add_logical_photo()
        outsider = self.add_logical_photo()
        trip = self.create_trip({"name": "Removals"})[1]
        self.add_photos(trip["id"], [member])
        self.assertEqual(
            send_json("DELETE", f"/api/trips/{trip['id']}/photos/{member}"),
            (200, {"removed": True}),
        )
        self.assertEqual(
            send_json("DELETE", f"/api/trips/{trip['id']}/photos/{member}"),
            (200, {"removed": False}),
        )
        self.assertEqual(
            send_json("DELETE", f"/api/trips/{trip['id']}/photos/{outsider}"),
            (200, {"removed": False}),
        )
        self.assertEqual(send_json("DELETE", "/api/trips/999999/photos/1")[0], 404)

    # ---------- trip logical photos ----------

    def test_trip_logical_photos_page_shape_order_and_pagination(self) -> None:
        times = [datetime(2025, 1, 1), None, datetime(2026, 1, 1), datetime(2026, 1, 1)]
        ids = []
        for capture_time in times:
            ids.append(self.add_logical_photo(capture_time=capture_time))
        trip = self.create_trip({"name": "Ordered"})[1]
        self.add_photos(trip["id"], ids)
        first = get_json(f"/api/trips/{trip['id']}/logical-photos?page_size=2")[1]
        second = get_json(
            f"/api/trips/{trip['id']}/logical-photos?page=2&page_size=2"
        )[1]
        beyond = get_json(
            f"/api/trips/{trip['id']}/logical-photos?page=9&page_size=2"
        )[1]
        expected = [ids[3], ids[2], ids[0], ids[1]]
        self.assertEqual([item["id"] for item in first["items"]], expected[:2])
        self.assertEqual([item["id"] for item in second["items"]], expected[2:])
        self.assertEqual(
            (first["total"], first["pages"], first["page_size"]), (4, 2, 2)
        )
        self.assertEqual((beyond["items"], beyond["total"], beyond["pages"]), ([], 4, 2))
        self.assertEqual(set(first["items"][0]), LOGICAL_ITEM_KEYS)
        global_items = {
            item["id"]: item for item in get_json("/api/logical-photos")[1]["items"]
        }
        self.assertEqual(first["items"][0], global_items[ids[3]])

    def test_trip_logical_photos_unknown_trip_and_validation(self) -> None:
        self.assertEqual(get_json("/api/trips/999999/logical-photos")[0], 404)
        trip = self.create_trip({"name": "Empty"})[1]
        status, body = get_json(f"/api/trips/{trip['id']}/logical-photos")
        self.assertEqual(status, 200)
        self.assertEqual(
            body,
            {"items": [], "page": 1, "page_size": 50, "total": 0, "pages": 0},
        )
        for query in ("page=0", "page_size=0", "page_size=201"):
            with self.subTest(query=query):
                self.assertEqual(
                    get_json(f"/api/trips/{trip['id']}/logical-photos?{query}")[0],
                    422,
                )

    # ---------- delete ----------

    def test_delete_trip_removes_memberships_and_404_after(self) -> None:
        photos = [self.add_logical_photo() for _ in range(2)]
        doomed = self.create_trip({"name": "Doomed"})[1]
        survivor = self.create_trip({"name": "Survivor"})[1]
        self.add_photos(doomed["id"], photos)
        self.add_photos(survivor["id"], [photos[0]])

        status, body = send_json("DELETE", f"/api/trips/{doomed['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(body, {"deleted": True, "id": doomed["id"]})
        self.assertEqual(get_json(f"/api/trips/{doomed['id']}")[0], 404)
        self.assertEqual(send_json("DELETE", f"/api/trips/{doomed['id']}")[0], 404)
        self.assertEqual(self.count(Trip), 1)
        self.assertEqual(self.membership_count(), 1)
        self.assertEqual(
            get_json(f"/api/trips/{survivor['id']}")[1]["photo_count"], 1
        )
        self.assertEqual(self.count(LogicalPhoto), 2)

    def test_listing_is_read_only(self) -> None:
        logical_photo_id = self.add_logical_photo()
        trip = self.create_trip(
            {"name": "Read only", "start_date": "2026-01-01"}
        )[1]
        self.add_photos(trip["id"], [logical_photo_id])
        before = self.snapshot_counts()
        writes = []

        def record_sql(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
                writes.append(statement)

        event.listen(self.engine, "before_cursor_execute", record_sql)
        try:
            for path in (
                "/api/trips",
                f"/api/trips/{trip['id']}",
                f"/api/trips/{trip['id']}/logical-photos",
            ):
                self.assertEqual(get_json(path)[0], 200)
        finally:
            event.remove(self.engine, "before_cursor_execute", record_sql)
        self.assertEqual(writes, [])
        self.assertEqual(self.snapshot_counts(), before)


    # ---------- auto-fill from date + place range ----------

    def test_create_with_dates_and_place_autofills_inclusive_range(self) -> None:
        place = self.create_place("Kyoto")
        other_place = self.create_place("Osaka")
        before = self.add_logical_photo(
            capture_time=datetime(2026, 9, 30, 23, 59, 59)
        )
        start_day = self.add_logical_photo(
            capture_time=datetime(2026, 10, 1, 0, 0, 0)
        )
        middle = self.add_logical_photo(
            capture_time=datetime(2026, 10, 3, 12, 0, 0)
        )
        end_day = self.add_logical_photo(
            capture_time=datetime(2026, 10, 8, 23, 59, 59)
        )
        after = self.add_logical_photo(
            capture_time=datetime(2026, 10, 9, 0, 0, 0)
        )
        other_place_photo = self.add_logical_photo(
            capture_time=datetime(2026, 10, 3, 9, 0, 0)
        )
        unassigned = self.add_logical_photo(
            capture_time=datetime(2026, 10, 4, 9, 0, 0)
        )
        undated = self.add_logical_photo(capture_time=None)
        for logical_photo_id in (before, start_day, middle, end_day, after, undated):
            self.assign(logical_photo_id, place)
        self.assign(other_place_photo, other_place)

        status, body = self.create_trip(
            {
                "name": "Autumn trip",
                "start_date": "2026-10-01",
                "end_date": "2026-10-08",
                "place_ids": [place],
            }
        )
        self.assertEqual(status, 200)
        self.assertEqual(set(body), TRIP_ITEM_KEYS)
        self.assertEqual(body["photo_count"], 3)
        self.assertIsNotNone(body["cover"])
        self.assertEqual(
            self.trip_photo_ids(body["id"]),
            {start_day, middle, end_day},
        )
        detail = get_json(f"/api/trips/{body['id']}")[1]
        self.assertEqual(detail["photo_count"], 3)
        listed = get_json("/api/trips")[1]
        self.assertEqual(listed["items"][0]["photo_count"], 3)
        self.assertNotIn(before, self.trip_photo_ids(body["id"]))
        self.assertNotIn(after, self.trip_photo_ids(body["id"]))
        self.assertNotIn(other_place_photo, self.trip_photo_ids(body["id"]))
        self.assertNotIn(unassigned, self.trip_photo_ids(body["id"]))
        self.assertNotIn(undated, self.trip_photo_ids(body["id"]))

    def test_multiple_places_and_duplicate_place_ids(self) -> None:
        first_place = self.create_place("Kyoto")
        second_place = self.create_place("Osaka")
        third_place = self.create_place("Nara")
        first = self.add_logical_photo(
            capture_time=datetime(2026, 5, 2, 10, 0, 0)
        )
        second = self.add_logical_photo(
            capture_time=datetime(2026, 5, 3, 10, 0, 0)
        )
        excluded = self.add_logical_photo(
            capture_time=datetime(2026, 5, 4, 10, 0, 0)
        )
        outside = self.add_logical_photo(
            capture_time=datetime(2026, 6, 1, 10, 0, 0)
        )
        self.assign(first, first_place)
        self.assign(second, second_place)
        self.assign(excluded, third_place)
        self.assign(outside, first_place)

        status, body = self.create_trip(
            {
                "name": "Kansai",
                "start_date": "2026-05-01",
                "end_date": "2026-05-05",
                "place_ids": [first_place, first_place, second_place],
            }
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["photo_count"], 2)
        self.assertEqual(self.trip_photo_ids(body["id"]), {first, second})

    def test_no_dates_or_no_places_skips_autofill(self) -> None:
        place = self.create_place()
        photo_id = self.add_logical_photo(
            capture_time=datetime(2026, 10, 3, 12, 0, 0)
        )
        self.assign(photo_id, place)

        cases = (
            {
                "name": "No places",
                "start_date": "2026-10-01",
                "end_date": "2026-10-08",
            },
            {
                "name": "No dates",
                "place_ids": [place],
            },
            {
                "name": "Start only",
                "start_date": "2026-10-01",
                "place_ids": [place],
            },
            {
                "name": "Empty places",
                "start_date": "2026-10-01",
                "end_date": "2026-10-08",
                "place_ids": [],
            },
        )
        for payload in cases:
            with self.subTest(payload=payload["name"]):
                status, body = self.create_trip(payload)
                self.assertEqual(status, 200)
                self.assertEqual(body["photo_count"], 0)
                self.assertEqual(self.trip_photo_ids(body["id"]), set())

    def test_unknown_places_are_422_without_creating_the_trip(self) -> None:
        place = self.create_place()
        photo_id = self.add_logical_photo(
            capture_time=datetime(2026, 10, 3, 12, 0, 0)
        )
        self.assign(photo_id, place)

        status, body = self.create_trip(
            {
                "name": "Broken trip",
                "start_date": "2026-10-01",
                "end_date": "2026-10-08",
                "place_ids": [place, 999999],
            }
        )
        self.assertEqual(status, 422)
        self.assertIn("Place 不存在", body["detail"])
        self.assertEqual(self.count(Trip), 0)
        self.assertEqual(self.membership_count(), 0)

        status, body = self.create_trip(
            {
                "name": "Broken without dates",
                "place_ids": [999999],
            }
        )
        self.assertEqual(status, 422)
        self.assertEqual(self.count(Trip), 0)

    def test_duplicate_creates_are_independent_trips(self) -> None:
        place = self.create_place()
        first_photo = self.add_logical_photo(
            capture_time=datetime(2026, 10, 2, 9, 0, 0)
        )
        second_photo = self.add_logical_photo(
            capture_time=datetime(2026, 10, 5, 9, 0, 0)
        )
        self.assign(first_photo, place)
        self.assign(second_photo, place)
        payload = {
            "name": "Same trip",
            "start_date": "2026-10-01",
            "end_date": "2026-10-08",
            "place_ids": [place],
        }
        first = self.create_trip(payload)[1]
        second = self.create_trip(payload)[1]
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(first["photo_count"], 2)
        self.assertEqual(second["photo_count"], 2)
        self.assertEqual(
            self.trip_photo_ids(first["id"]), {first_photo, second_photo}
        )
        self.assertEqual(
            self.trip_photo_ids(second["id"]), {first_photo, second_photo}
        )
        self.assertEqual(self.count(Trip), 2)
        self.assertEqual(self.membership_count(), 4)

    def test_place_ids_validation(self) -> None:
        place = self.create_place()
        photo_id = self.add_logical_photo(
            capture_time=datetime(2026, 10, 3, 12, 0, 0)
        )
        self.assign(photo_id, place)
        invalid_payloads = (
            {"name": "Too many", "start_date": "2026-10-01", "end_date": "2026-10-08", "place_ids": [place] * 101},
            {"name": "Zero", "start_date": "2026-10-01", "end_date": "2026-10-08", "place_ids": [0]},
            {"name": "Negative", "start_date": "2026-10-01", "end_date": "2026-10-08", "place_ids": [-1]},
            {"name": "String", "start_date": "2026-10-01", "end_date": "2026-10-08", "place_ids": ["abc"]},
            {"name": "Not list", "start_date": "2026-10-01", "end_date": "2026-10-08", "place_ids": place},
        )
        for payload in invalid_payloads:
            with self.subTest(payload=payload["name"]):
                self.assertEqual(self.create_trip(payload)[0], 422)
        self.assertEqual(self.count(Trip), 0)

if __name__ == "__main__":
    unittest.main()