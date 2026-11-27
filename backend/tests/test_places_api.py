"""Place creation and listing API behavior against an isolated database."""

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine, event, func, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.main import app
from app.models import (
    LogicalPhoto,
    LogicalPhotoLocation,
    LogicalPhotoLocationClear,
    LogicalPhotoMember,
    Photo,
    Place,
)
from test_photos_api import get_json, request


PLACE_KEYS = {
    "id",
    "name",
    "country",
    "region",
    "city",
    "district",
    "latitude",
    "longitude",
}


def send_json(method: str, path: str, payload: dict) -> tuple:
    return request_json(method, path, payload)


def request_json(method: str, path: str, payload: dict) -> tuple:
    status, _headers, body = request(
        path, method=method, body=json.dumps(payload).encode("utf-8")
    )
    return status, (json.loads(body) if body else {})


class PlacesApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        database_path = Path(self.temporary_dir.name) / "地点 api.db"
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

    def create_place(self, payload: dict) -> tuple:
        return send_json("POST", "/api/places", payload)

    def add_photo(
        self, *, capture_time=None, thumbnail: bool = False
    ) -> int:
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
            session.commit()
            return photo.id

    def add_group(self, representative_photo_id: int, member_photo_ids: list) -> int:
        with self.SessionLocal() as session:
            logical_photo = LogicalPhoto(
                representative_photo_id=representative_photo_id,
                grouping_method="singleton",
            )
            session.add(logical_photo)
            session.flush()
            for photo_id in member_photo_ids:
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

    def add_logical_photo(
        self, *, capture_time=None, thumbnail: bool = False
    ) -> int:
        photo_id = self.add_photo(capture_time=capture_time, thumbnail=thumbnail)
        return self.add_group(photo_id, [photo_id])

    def representative_photo_id(self, logical_photo_id: int) -> int:
        with self.SessionLocal() as session:
            return session.scalar(
                select(LogicalPhoto.representative_photo_id).where(
                    LogicalPhoto.id == logical_photo_id
                )
            )

    def assign(
        self,
        logical_photo_id: int,
        place_id: int,
        *,
        source: str = "manual",
        confidence: float = 1.0,
        confirmed: bool = True,
        manual_override: bool = True,
    ) -> None:
        with self.SessionLocal() as session:
            session.add(
                LogicalPhotoLocation(
                    logical_photo_id=logical_photo_id,
                    place_id=place_id,
                    source=source,
                    confidence=confidence,
                    confirmed=confirmed,
                    manual_override=manual_override,
                )
            )
            session.commit()

    def count(self, model) -> int:
        with self.SessionLocal() as session:
            return session.scalar(select(func.count()).select_from(model))

    def test_create_place_and_reuse_identical_identity(self) -> None:
        payload = {
            "name": "  Fushimi Inari Taisha  ",
            "country": "Japan",
            "region": "Kyoto",
            "city": "Kyoto",
            "district": "Fushimi-ku",
            "latitude": 34.9671,
            "longitude": 135.7726,
        }
        status, body = self.create_place(payload)
        self.assertEqual(status, 200)
        self.assertTrue(body["created"])
        self.assertEqual(set(body["place"]), PLACE_KEYS)
        self.assertEqual(body["place"]["name"], "Fushimi Inari Taisha")
        self.assertAlmostEqual(body["place"]["latitude"], 34.9671)

        status, repeated = self.create_place(payload)
        self.assertEqual(status, 200)
        self.assertFalse(repeated["created"])
        self.assertEqual(repeated["place"]["id"], body["place"]["id"])
        self.assertEqual(self.count(Place), 1)

    def test_create_place_is_null_safe_and_level_aware(self) -> None:
        first = self.create_place({"name": "Somewhere"})[1]["place"]
        same = self.create_place({"name": "Somewhere"})[1]["place"]
        self.assertEqual(first["id"], same["id"])

        different = self.create_place({"name": "Somewhere", "city": "Kyoto"})[1]
        self.assertTrue(different["created"])
        self.assertNotEqual(different["place"]["id"], first["id"])
        self.assertEqual(self.count(Place), 2)

    def test_create_place_validation(self) -> None:
        invalid_payloads = (
            {"name": "   "},
            {},
            {"name": "Okay", "latitude": 91},
            {"name": "Okay", "latitude": -91},
            {"name": "Okay", "longitude": 181},
            {"name": "Okay", "longitude": -181},
            {"name": "x" * 201},
        )
        for payload in invalid_payloads:
            with self.subTest(payload=payload):
                status, _ = self.create_place(payload)
                self.assertEqual(status, 422)
        self.assertEqual(self.count(Place), 0)

    def test_create_place_trims_optional_levels(self) -> None:
        _status, body = self.create_place(
            {"name": "Place", "country": "  ", "city": "  Kyoto  "}
        )
        self.assertIsNone(body["place"]["country"])
        self.assertEqual(body["place"]["city"], "Kyoto")

    def test_create_place_fills_missing_coordinates_only(self) -> None:
        created = self.create_place({"name": "Place"})[1]["place"]
        self.assertIsNone(created["latitude"])
        with self.SessionLocal() as session:
            place_id = created["id"]
        filled = self.create_place(
            {"name": "Place", "latitude": 35.0, "longitude": 135.0}
        )[1]
        self.assertFalse(filled["created"])
        self.assertAlmostEqual(filled["place"]["latitude"], 35.0)
        kept = self.create_place(
            {"name": "Place", "latitude": 1.0, "longitude": 2.0}
        )[1]
        self.assertAlmostEqual(kept["place"]["latitude"], 35.0)
        self.assertAlmostEqual(kept["place"]["longitude"], 135.0)
        with self.SessionLocal() as session:
            self.assertIsNotNone(session.get(Place, place_id))

    def test_list_places_empty_shape(self) -> None:
        status, body = get_json("/api/places")
        self.assertEqual(status, 200)
        self.assertEqual(
            body,
            {"items": [], "page": 1, "page_size": 50, "total": 0, "pages": 0},
        )

    def test_list_places_usage_counts(self) -> None:
        first = self.create_place({"name": "A place", "city": "Kyoto"})[1]["place"]
        second = self.create_place({"name": "B place", "city": "Osaka"})[1]["place"]
        self.assign(self.add_logical_photo(), first["id"])
        self.assign(self.add_logical_photo(), first["id"])

        status, body = get_json("/api/places")
        self.assertEqual(status, 200)
        self.assertEqual((body["total"], body["pages"], len(body["items"])), (2, 1, 2))
        by_id = {item["id"]: item for item in body["items"]}
        self.assertEqual(by_id[first["id"]]["photo_count"], 2)
        self.assertEqual(by_id[second["id"]]["photo_count"], 0)
        self.assertEqual(
            set(by_id[first["id"]]), PLACE_KEYS | {"photo_count", "covers"}
        )

    def test_list_places_include_covers_in_display_order(self) -> None:
        place = self.create_place({"name": "Cover place"})[1]["place"]
        times = [
            datetime(2020, 1, 1),
            datetime(2026, 1, 1, 10, 0),
            datetime(2026, 1, 1, 12, 0),
            None,
        ]
        logical_ids = []
        for capture_time in times:
            logical_photo_id = self.add_logical_photo(
                capture_time=capture_time, thumbnail=True
            )
            self.assign(logical_photo_id, place["id"])
            logical_ids.append(logical_photo_id)
        no_thumbnail = self.add_logical_photo(capture_time=datetime(2027, 1, 1))
        self.assign(no_thumbnail, place["id"])

        status, body = get_json("/api/places")
        self.assertEqual(status, 200)
        item = body["items"][0]
        self.assertEqual(set(item), PLACE_KEYS | {"photo_count", "covers"})
        self.assertEqual(item["photo_count"], 5)
        covers = item["covers"]
        self.assertEqual(len(covers), 3)
        expected = [logical_ids[2], logical_ids[1], logical_ids[0]]
        self.assertEqual(
            [cover["logical_photo_id"] for cover in covers], expected
        )
        for cover, logical_photo_id in zip(covers, expected):
            self.assertEqual(set(cover), {"logical_photo_id", "thumbnail_url"})
            self.assertEqual(
                cover["thumbnail_url"],
                f"/api/photos/{self.representative_photo_id(logical_photo_id)}/thumbnail",
            )

    def test_place_detail_covers_include_only_thumbnails(self) -> None:
        empty = self.create_place({"name": "Empty place"})[1]["place"]
        status, body = get_json(f"/api/places/{empty['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(body["covers"], [])

        place = self.create_place({"name": "Detail covers"})[1]["place"]
        with_thumb = self.add_logical_photo(
            capture_time=datetime(2026, 1, 1), thumbnail=True
        )
        without_thumb = self.add_logical_photo(capture_time=datetime(2027, 1, 1))
        self.assign(with_thumb, place["id"])
        self.assign(without_thumb, place["id"])
        detail = get_json(f"/api/places/{place['id']}")[1]
        expected_covers = [
            {
                "logical_photo_id": with_thumb,
                "thumbnail_url": (
                    f"/api/photos/{self.representative_photo_id(with_thumb)}"
                    "/thumbnail"
                ),
            }
        ]
        self.assertEqual(detail["covers"], expected_covers)

        status, patched = request_json(
            "PATCH", f"/api/places/{place['id']}", {"name": "Renamed"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(patched["covers"], expected_covers)
        self.assertEqual(patched["photo_count"], 2)

    def test_list_places_search_is_case_insensitive(self) -> None:
        self.create_place({"name": "Kyoto Station", "city": "Kyoto"})
        self.create_place({"name": "Fushimi Inari Taisha", "city": "Kyoto"})
        self.create_place({"name": "Osaka Castle", "country": "Japan"})

        self.assertEqual(get_json("/api/places?q=kyoto")[1]["total"], 2)
        self.assertEqual(get_json("/api/places?q=INARI")[1]["total"], 1)
        self.assertEqual(get_json("/api/places?q=JAPAN")[1]["total"], 1)
        self.assertEqual(get_json("/api/places?q=nowhere")[1]["total"], 0)
        self.assertEqual(get_json("/api/places?q=")[1]["total"], 3)

    def test_list_places_search_treats_wildcards_literally(self) -> None:
        self.create_place({"name": "100% Cafe"})
        self.create_place({"name": "100X Cafe"})
        self.create_place({"name": "A_B Place"})
        self.create_place({"name": "AXB Place"})

        percent = get_json("/api/places?q=100%25")[1]
        self.assertEqual(percent["total"], 1)
        self.assertEqual(percent["items"][0]["name"], "100% Cafe")

        underscore = get_json("/api/places?q=A_B")[1]
        self.assertEqual(underscore["total"], 1)
        self.assertEqual(underscore["items"][0]["name"], "A_B Place")

        backslash = get_json("/api/places?q=%5C")[1]
        self.assertEqual(backslash["total"], 0)

    def test_list_places_pagination(self) -> None:
        for name in ("A", "B", "C"):
            self.create_place({"name": f"Place {name}"})
        first = get_json("/api/places?page_size=2")[1]
        second = get_json("/api/places?page=2&page_size=2")[1]
        self.assertEqual((first["total"], first["pages"], len(first["items"])), (3, 2, 2))
        self.assertEqual((second["page"], len(second["items"])), (2, 1))
        self.assertTrue(
            set(item["id"] for item in first["items"]).isdisjoint(
                item["id"] for item in second["items"]
            )
        )

    def test_list_places_validation(self) -> None:
        for query in ("page=0", "page_size=0", "page_size=201", "q=" + "x" * 201):
            with self.subTest(query=query):
                self.assertEqual(get_json(f"/api/places?{query}")[0], 422)

    def test_get_place_detail(self) -> None:
        created = self.create_place(
            {
                "name": "Kiyomizu-dera",
                "country": "Japan",
                "region": "Kyoto",
                "city": "Kyoto",
                "district": "Higashiyama",
                "latitude": 34.9949,
                "longitude": 135.785,
            }
        )[1]["place"]
        self.assign(self.add_logical_photo(), created["id"])
        status, body = get_json(f"/api/places/{created['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(body["id"], created["id"])
        self.assertEqual(body["name"], "Kiyomizu-dera")
        self.assertEqual(body["photo_count"], 1)
        self.assertEqual(set(body), PLACE_KEYS | {"photo_count", "covers"})
        self.assertEqual(get_json("/api/places/999999")[0], 404)

    def test_get_place_detail_is_read_only(self) -> None:
        created = self.create_place({"name": "Place"})[1]["place"]
        self.assign(self.add_logical_photo(), created["id"])
        with self.SessionLocal() as session:
            before = (
                session.scalar(select(func.count()).select_from(Place)),
                session.scalar(
                    select(func.count()).select_from(LogicalPhotoLocation)
                ),
            )
        for _ in range(3):
            self.assertEqual(get_json(f"/api/places/{created['id']}")[0], 200)
        with self.SessionLocal() as session:
            after = (
                session.scalar(select(func.count()).select_from(Place)),
                session.scalar(
                    select(func.count()).select_from(LogicalPhotoLocation)
                ),
            )
        self.assertEqual(before, after)

    def test_patch_place_partial_updates(self) -> None:
        created = self.create_place(
            {"name": "Old name", "country": "Japan", "city": "Kyoto"}
        )[1]["place"]
        status, body = request_json(
            "PATCH", f"/api/places/{created['id']}", {"name": "  New name  "}
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["name"], "New name")
        self.assertEqual(body["country"], "Japan")
        self.assertEqual(body["city"], "Kyoto")

        status, body = request_json("PATCH", f"/api/places/{created['id']}", {"city": None})
        self.assertEqual(status, 200)
        self.assertIsNone(body["city"])
        self.assertEqual(body["country"], "Japan")

        status, body = request_json(
            "PATCH",
            f"/api/places/{created['id']}",
            {"latitude": 35.0, "longitude": 135.0},
        )
        self.assertEqual(status, 200)
        self.assertAlmostEqual(body["latitude"], 35.0)
        self.assertAlmostEqual(body["longitude"], 135.0)

        status, body = request_json(
            "PATCH", f"/api/places/{created['id']}", {"latitude": None}
        )
        self.assertEqual(status, 200)
        self.assertIsNone(body["latitude"])
        self.assertAlmostEqual(body["longitude"], 135.0)

        detail = get_json(f"/api/places/{created['id']}")[1]
        self.assertEqual(detail["name"], "New name")
        self.assertIsNone(detail["city"])

    def test_patch_place_empty_body_and_unknown_keys(self) -> None:
        created = self.create_place({"name": "Place", "city": "Kyoto"})[1]["place"]
        status, body = request_json("PATCH", f"/api/places/{created['id']}", {})
        self.assertEqual(status, 200)
        self.assertEqual((body["name"], body["city"]), ("Place", "Kyoto"))
        status, body = request_json(
            "PATCH", f"/api/places/{created['id']}", {"unknown": "ignored"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["name"], "Place")

    def test_patch_place_validation(self) -> None:
        created = self.create_place({"name": "Place"})[1]["place"]
        invalid_payloads = (
            {"name": "   "},
            {"name": None},
            {"name": "x" * 201},
            {"latitude": 91},
            {"longitude": -181},
        )
        for payload in invalid_payloads:
            with self.subTest(payload=str(payload)[:50]):
                self.assertEqual(
                    request_json("PATCH", f"/api/places/{created['id']}", payload)[0],
                    422,
                )
        self.assertEqual(
            request_json("PATCH", "/api/places/999999", {"name": "New"})[0], 404
        )

    def test_patch_place_keeps_assignments(self) -> None:
        created = self.create_place({"name": "Place"})[1]["place"]
        logical_photo_id = self.add_logical_photo()
        self.assign(logical_photo_id, created["id"])
        status, body = request_json(
            "PATCH", f"/api/places/{created['id']}", {"name": "Renamed place"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["name"], "Renamed place")
        self.assertEqual(body["photo_count"], 1)
        location = get_json(f"/api/logical-photos/{logical_photo_id}/location")[1]
        self.assertEqual(location["user"]["place"]["id"], created["id"])
        self.assertEqual(location["user"]["place"]["name"], "Renamed place")

    def test_get_places_is_read_only(self) -> None:
        created = self.create_place({"name": "Place"})[1]["place"]
        self.assign(self.add_logical_photo(), created["id"])
        with self.SessionLocal() as session:
            before = (
                session.scalar(select(func.count()).select_from(Place)),
                session.scalar(
                    select(func.count()).select_from(LogicalPhotoLocation)
                ),
            )
        for _ in range(3):
            self.assertEqual(get_json("/api/places?q=Place")[0], 200)
        with self.SessionLocal() as session:
            after = (
                session.scalar(select(func.count()).select_from(Place)),
                session.scalar(
                    select(func.count()).select_from(LogicalPhotoLocation)
                ),
            )
        self.assertEqual(before, after)

    # ---------- place logical photos (Task 21) ----------

    def snapshot_counts(self) -> dict:
        models = (
            Photo,
            LogicalPhoto,
            LogicalPhotoMember,
            Place,
            LogicalPhotoLocation,
            LogicalPhotoLocationClear,
        )
        with self.SessionLocal() as session:
            return {
                model.__name__: session.scalar(
                    select(func.count()).select_from(model)
                )
                for model in models
            }

    def test_place_logical_photos_unknown_place_is_404(self) -> None:
        status, body = get_json("/api/places/999999/logical-photos")
        self.assertEqual(status, 404)
        self.assertIn("detail", body)

    def test_place_logical_photos_empty_place(self) -> None:
        created = self.create_place({"name": "Empty place"})[1]["place"]
        status, body = get_json(f"/api/places/{created['id']}/logical-photos")
        self.assertEqual(status, 200)
        self.assertEqual(
            body,
            {"items": [], "page": 1, "page_size": 50, "total": 0, "pages": 0},
        )

    def test_place_logical_photos_include_manual_and_automatic_assignments(
        self,
    ) -> None:
        target = self.create_place({"name": "Target place"})[1]["place"]
        other = self.create_place({"name": "Other place"})[1]["place"]
        manual = self.add_logical_photo()
        automatic = self.add_logical_photo()
        elsewhere = self.add_logical_photo()
        unassigned = self.add_logical_photo()
        self.assign(manual, target["id"])
        self.assign(
            automatic,
            target["id"],
            source="reverse_geocode",
            confidence=0.8,
            confirmed=False,
            manual_override=False,
        )
        self.assign(
            elsewhere,
            other["id"],
            source="reverse_geocode",
            confidence=0.7,
            confirmed=False,
            manual_override=False,
        )

        status, body = get_json(f"/api/places/{target['id']}/logical-photos")
        self.assertEqual(status, 200)
        self.assertEqual(
            (body["total"], body["pages"], len(body["items"])), (2, 1, 2)
        )
        self.assertEqual(
            {item["id"] for item in body["items"]}, {manual, automatic}
        )
        self.assertNotIn(elsewhere, {item["id"] for item in body["items"]})
        self.assertNotIn(unassigned, {item["id"] for item in body["items"]})

        other_body = get_json(f"/api/places/{other['id']}/logical-photos")[1]
        self.assertEqual(other_body["total"], 1)
        self.assertEqual([item["id"] for item in other_body["items"]], [elsewhere])

    def test_place_logical_photos_item_is_identical_to_global_list(self) -> None:
        place = self.create_place({"name": "Kyoto"})[1]["place"]
        logical_photo_id = self.add_logical_photo(thumbnail=True)
        self.assign(logical_photo_id, place["id"])

        status, body = get_json(f"/api/places/{place['id']}/logical-photos")
        self.assertEqual(status, 200)
        item = body["items"][0]
        self.assertEqual(
            set(item),
            {
                "id",
                "grouping_method",
                "member_count",
                "representative",
                "created_at",
                "updated_at",
            },
        )
        self.assertEqual(item["id"], logical_photo_id)
        self.assertEqual(item["grouping_method"], "singleton")
        self.assertEqual(item["member_count"], 1)

        representative = item["representative"]
        self.assertNotIn("file_path", representative)
        self.assertEqual(representative["media_type"], "STANDARD_IMAGE")
        self.assertEqual(representative["extension"], ".jpg")
        self.assertEqual(
            representative["thumbnail_url"],
            f"/api/photos/{representative['id']}/thumbnail",
        )

        global_items = {
            entry["id"]: entry for entry in get_json("/api/logical-photos")[1]["items"]
        }
        self.assertIn(logical_photo_id, global_items)
        self.assertEqual(item, global_items[logical_photo_id])
        self.assertEqual(
            set(representative), set(global_items[logical_photo_id]["representative"])
        )

    def test_place_logical_photos_order_capture_time_desc_null_last_id_ties(
        self,
    ) -> None:
        place = self.create_place({"name": "Ordered place"})[1]["place"]
        times = [
            datetime(2025, 1, 1),
            None,
            datetime(2026, 1, 1),
            datetime(2026, 1, 1),
        ]
        ids = []
        for capture_time in times:
            logical_photo_id = self.add_logical_photo(capture_time=capture_time)
            self.assign(logical_photo_id, place["id"])
            ids.append(logical_photo_id)

        actual = [
            item["id"]
            for item in get_json(
                f"/api/places/{place['id']}/logical-photos"
            )[1]["items"]
        ]
        self.assertEqual(actual, [ids[3], ids[2], ids[0], ids[1]])
        global_ids = [
            item["id"] for item in get_json("/api/logical-photos")[1]["items"]
        ]
        self.assertEqual(actual, global_ids)

    def test_place_logical_photos_pagination_total_and_beyond_range(
        self,
    ) -> None:
        place = self.create_place({"name": "Paged place"})[1]["place"]
        other = self.create_place({"name": "Another place"})[1]["place"]
        assigned = []
        for _ in range(3):
            logical_photo_id = self.add_logical_photo()
            self.assign(logical_photo_id, place["id"])
            assigned.append(logical_photo_id)
        for _ in range(2):
            self.assign(self.add_logical_photo(), other["id"])

        first = get_json(f"/api/places/{place['id']}/logical-photos?page_size=2")[1]
        second = get_json(
            f"/api/places/{place['id']}/logical-photos?page=2&page_size=2"
        )[1]
        beyond = get_json(
            f"/api/places/{place['id']}/logical-photos?page=9&page_size=2"
        )[1]

        self.assertEqual(
            (first["total"], first["pages"], len(first["items"])), (3, 2, 2)
        )
        self.assertEqual(
            (second["page"], second["page_size"], len(second["items"])), (2, 2, 1)
        )
        self.assertEqual(
            (beyond["items"], beyond["total"], beyond["pages"]), ([], 3, 2)
        )
        first_ids = {item["id"] for item in first["items"]}
        second_ids = {item["id"] for item in second["items"]}
        self.assertTrue(first_ids.isdisjoint(second_ids))
        self.assertEqual(first_ids | second_ids, set(assigned))

    def test_place_logical_photos_page_validation(self) -> None:
        place = self.create_place({"name": "Validated place"})[1]["place"]
        for query in ("page=0", "page_size=0", "page_size=201"):
            with self.subTest(query=query):
                status, _body = get_json(
                    f"/api/places/{place['id']}/logical-photos?{query}"
                )
                self.assertEqual(status, 422)

    def test_place_logical_photos_is_read_only(self) -> None:
        place = self.create_place({"name": "Read only place"})[1]["place"]
        self.assign(self.add_logical_photo(), place["id"])
        self.assign(
            self.add_logical_photo(),
            place["id"],
            source="reverse_geocode",
            confidence=0.6,
            confirmed=False,
            manual_override=False,
        )
        before = self.snapshot_counts()
        with self.SessionLocal() as session:
            before_place = session.get(Place, place["id"]).updated_at

        writes = []

        def record_sql(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
                writes.append(statement)

        event.listen(self.engine, "before_cursor_execute", record_sql)
        try:
            for suffix in ("", "?page_size=1", "?page=2&page_size=1", "?page=9"):
                self.assertEqual(
                    get_json(
                        f"/api/places/{place['id']}/logical-photos{suffix}"
                    )[0],
                    200,
                )
        finally:
            event.remove(self.engine, "before_cursor_execute", record_sql)

        self.assertEqual(writes, [])
        self.assertEqual(self.snapshot_counts(), before)
        with self.SessionLocal() as session:
            self.assertEqual(session.get(Place, place["id"]).updated_at, before_place)