"""Tag CRUD, assignment, filtering and detail API behavior on an isolated DB."""

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.main import app
from app.models import (
    LogicalPhoto,
    LogicalPhotoLocation,
    LogicalPhotoMember,
    LogicalPhotoTag,
    Photo,
    Place,
    Tag,
)
from test_photos_api import get_json, request


TAG_ITEM_KEYS = {"id", "name", "photo_count", "created_at"}
TAG_SUMMARY_KEYS = {"id", "name", "photo_count"}
ASSIGN_KEYS = {"tag", "added", "already", "missing_ids"}
REMOVE_KEYS = {"removed", "missing_ids"}


def send_json(method: str, path: str, payload=None) -> tuple:
    body = json.dumps(payload).encode("utf-8") if payload is not None else b""
    status, _headers, response_body = request(path, method=method, body=body)
    return status, (json.loads(response_body) if response_body else {})


class TagsApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        database_path = Path(self.temporary_dir.name) / "标签 api.db"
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

    # ---------- helpers ----------

    def add_logical_photo(self, name: str = None, capture_time=None) -> int:
        self.serial += 1
        file_name = name or f"照片-{self.serial}.JPG"
        with self.SessionLocal() as session:
            photo = Photo(
                file_path=f"C:\\test-sources\\{self.serial}-{file_name}",
                file_name=file_name,
                extension=Path(file_name).suffix.casefold(),
                file_size=1,
                capture_time=capture_time,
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

    def create_tag(self, name: str) -> int:
        status, body = send_json("POST", "/api/tags", {"name": name})
        self.assertEqual(status, 200)
        return body["tag"]["id"]

    def assign(self, logical_photo_ids: list, *, tag_id: int = None, name: str = None):
        payload = {"logical_photo_ids": logical_photo_ids}
        if tag_id is not None:
            payload["tag_id"] = tag_id
        if name is not None:
            payload["name"] = name
        return send_json("POST", "/api/logical-photos/tags", payload)

    def add_assignment(self, logical_photo_id: int, place_id: int) -> None:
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

    def create_place(self) -> int:
        with self.SessionLocal() as session:
            place = Place(name="Kyoto", country="Japan", city="Kyoto")
            session.add(place)
            session.commit()
            return place.id

    def count(self, model) -> int:
        with self.SessionLocal() as session:
            return session.scalar(select(func.count()).select_from(model)) or 0

    # ---------- CRUD ----------

    def test_empty_tag_list(self) -> None:
        status, body = get_json("/api/tags")
        self.assertEqual(status, 200)
        self.assertEqual(body, {"items": [], "total": 0})

    def test_create_tag_trims_and_returns_summary(self) -> None:
        status, body = send_json("POST", "/api/tags", {"name": "  旅行  "})
        self.assertEqual(status, 200)
        self.assertEqual(set(body), {"tag", "created"})
        self.assertTrue(body["created"])
        self.assertEqual(set(body["tag"]), TAG_SUMMARY_KEYS)
        self.assertEqual(body["tag"]["name"], "旅行")
        self.assertEqual(body["tag"]["photo_count"], 0)

        status, listing = get_json("/api/tags")
        self.assertEqual(status, 200)
        self.assertEqual(listing["total"], 1)
        item = listing["items"][0]
        self.assertEqual(set(item), TAG_ITEM_KEYS)
        self.assertEqual(item["name"], "旅行")
        self.assertEqual(item["photo_count"], 0)

    def test_create_duplicate_is_case_insensitive(self) -> None:
        first = send_json("POST", "/api/tags", {"name": "Travel"})[1]
        second = send_json("POST", "/api/tags", {"name": "  travel  "})[1]
        third = send_json("POST", "/api/tags", {"name": "TRAVEL"})[1]
        self.assertTrue(first["created"])
        self.assertFalse(second["created"])
        self.assertFalse(third["created"])
        self.assertEqual(first["tag"]["id"], second["tag"]["id"])
        self.assertEqual(first["tag"]["id"], third["tag"]["id"])
        self.assertEqual(get_json("/api/tags")[1]["total"], 1)
        self.assertEqual(self.count(Tag), 1)

    def test_create_tag_validation(self) -> None:
        for payload in (
            {},
            {"name": ""},
            {"name": "   "},
            {"name": "x" * 41},
            {"name": None},
            {"name": 123},
        ):
            with self.subTest(payload=str(payload)[:40]):
                self.assertEqual(
                    send_json("POST", "/api/tags", payload)[0], 422
                )
        self.assertEqual(get_json("/api/tags")[1]["total"], 0)

    def test_rename_tag_and_conflicts(self) -> None:
        first = self.create_tag("Alpha")
        second = self.create_tag("Beta")

        status, body = send_json(
            "PATCH", f"/api/tags/{first}", {"name": "  Gamma  "}
        )
        self.assertEqual(status, 200)
        self.assertEqual(set(body), TAG_SUMMARY_KEYS)
        self.assertEqual(body["name"], "Gamma")

        for payload in ({"name": "beta"}, {"name": "BETA "}):
            with self.subTest(payload=payload):
                status, conflict = send_json(
                    "PATCH", f"/api/tags/{first}", payload
                )
                self.assertEqual(status, 409)
                self.assertIn("detail", conflict)
        self.assertEqual(
            send_json("PATCH", "/api/tags/999999", {"name": "X"})[0], 404
        )
        for payload in ({"name": ""}, {"name": "   "}, {"name": "x" * 41}, {}):
            with self.subTest(payload=str(payload)[:40]):
                self.assertEqual(
                    send_json("PATCH", f"/api/tags/{first}", payload)[0],
                    422,
                )
        # Renaming to its own name with different case is allowed.
        status, body = send_json(
            "PATCH", f"/api/tags/{first}", {"name": "GAMMA"}
        )
        self.assertEqual((status, body["name"]), (200, "GAMMA"))
        names = [item["name"] for item in get_json("/api/tags")[1]["items"]]
        self.assertIn("GAMMA", names)
        self.assertIn("Beta", names)
        self.assertEqual(self.count(Tag), 2)
        self.assertTrue(second)

    def test_delete_tag_unlinks_photos(self) -> None:
        tag_id = self.create_tag("删除标签")
        first = self.add_logical_photo()
        second = self.add_logical_photo()
        self.assertEqual(
            self.assign([first, second], tag_id=tag_id)[1]["added"], 2
        )

        status, body = send_json("DELETE", f"/api/tags/{tag_id}")
        self.assertEqual(status, 200)
        self.assertEqual(body, {"deleted": True, "unlinked": 2})
        self.assertEqual(get_json("/api/tags")[1]["total"], 0)
        self.assertEqual(self.count(Tag), 0)
        self.assertEqual(
            get_json(f"/api/logical-photos/{first}/tags")[1]["items"], []
        )
        self.assertEqual(
            send_json("DELETE", f"/api/tags/{tag_id}")[0], 404
        )

    def test_list_sorting_filtering_and_limits(self) -> None:
        alpha = self.create_tag("alpha")
        beta = self.create_tag("Beta")
        gamma = self.create_tag("Gamma")
        delta = self.create_tag("Delta")
        photos = [self.add_logical_photo() for _ in range(2)]
        self.assign(photos, tag_id=alpha)
        self.assign(photos, tag_id=beta)
        self.assign([photos[0]], tag_id=gamma)
        self.assertTrue(delta)

        default_order = get_json("/api/tags")[1]
        self.assertEqual(
            [item["name"] for item in default_order["items"]],
            ["alpha", "Beta", "Gamma", "Delta"],
        )
        self.assertEqual(
            [item["photo_count"] for item in default_order["items"]],
            [2, 2, 1, 0],
        )
        named = get_json("/api/tags?sort=name")[1]
        self.assertEqual(
            [item["name"] for item in named["items"]],
            ["alpha", "Beta", "Delta", "Gamma"],
        )
        filtered = get_json("/api/tags?q=AMM")[1]
        self.assertEqual(
            (filtered["total"], [item["name"] for item in filtered["items"]]),
            (1, ["Gamma"]),
        )
        self.assertEqual(get_json("/api/tags?q=alpha")[1]["total"], 1)
        limited = get_json("/api/tags?limit=2")[1]
        self.assertEqual((limited["total"], len(limited["items"])), (4, 2))
        self.assertEqual(
            send_json("GET", "/api/tags?sort=size")[0], 422
        )
        for query in ("limit=0", "limit=201", "limit=abc"):
            with self.subTest(query=query):
                self.assertEqual(get_json(f"/api/tags?{query}")[0], 422)

    # ---------- assignment ----------

    def test_assign_by_tag_id_and_idempotent(self) -> None:
        tag_id = self.create_tag("Travel")
        first = self.add_logical_photo()
        second = self.add_logical_photo()
        third = self.add_logical_photo()

        status, body = self.assign([first, second, third], tag_id=tag_id)
        self.assertEqual(status, 200)
        self.assertEqual(set(body), ASSIGN_KEYS)
        self.assertEqual(body["added"], 3)
        self.assertEqual(body["already"], 0)
        self.assertEqual(body["missing_ids"], [])
        self.assertEqual(body["tag"]["photo_count"], 3)

        status, repeated = self.assign([first, second], tag_id=tag_id)
        self.assertEqual(status, 200)
        self.assertEqual(repeated["added"], 0)
        self.assertEqual(repeated["already"], 2)
        self.assertEqual(repeated["tag"]["photo_count"], 3)
        self.assertEqual(self.count(LogicalPhotoTag), 3)
        listing = get_json("/api/tags")[1]
        self.assertEqual(listing["items"][0]["photo_count"], 3)

    def test_assign_by_name_creates_or_reuses_tag(self) -> None:
        first = self.add_logical_photo()
        second = self.add_logical_photo()
        status, body = self.assign([first], name="  精选  ")
        self.assertEqual(status, 200)
        self.assertTrue(
            [item["name"] for item in get_json("/api/tags")[1]["items"]]
            == ["精选"]
        )
        tag_id = body["tag"]["id"]
        self.assertEqual(body["tag"]["name"], "精选")
        self.assertEqual(body["added"], 1)

        status, repeated = self.assign([second], name="精选")
        self.assertEqual(status, 200)
        self.assertEqual(repeated["tag"]["id"], tag_id)
        self.assertEqual(repeated["added"], 1)
        self.assertEqual(repeated["tag"]["photo_count"], 2)
        self.assertEqual(get_json("/api/tags")[1]["total"], 1)

    def test_assign_reports_missing_logical_photos(self) -> None:
        tag_id = self.create_tag("Tag")
        existing = self.add_logical_photo()
        status, body = self.assign([existing, 999999], tag_id=tag_id)
        self.assertEqual(status, 200)
        self.assertEqual(body["added"], 1)
        self.assertEqual(body["already"], 0)
        self.assertEqual(body["missing_ids"], [999999])
        self.assertEqual(body["tag"]["photo_count"], 1)

        status, none_found = self.assign([888888, 777777], tag_id=tag_id)
        self.assertEqual(status, 200)
        self.assertEqual(none_found["added"], 0)
        self.assertEqual(none_found["missing_ids"], [777777, 888888])
        self.assertEqual(none_found["tag"]["photo_count"], 1)

    def test_assign_validation(self) -> None:
        tag_id = self.create_tag("Tag")
        photo = self.add_logical_photo()
        payloads = (
            {"logical_photo_ids": []},
            {"logical_photo_ids": [photo]},
            {"logical_photo_ids": [photo], "tag_id": tag_id, "name": "X"},
            {"logical_photo_ids": [0]},
            {"logical_photo_ids": "nope", "tag_id": tag_id},
            {"logical_photo_ids": [photo] * 201, "tag_id": tag_id},
            {"logical_photo_ids": [photo], "name": "   "},
            {"logical_photo_ids": [photo], "name": "x" * 41},
        )
        for payload in payloads:
            with self.subTest(payload=str(payload)[:60]):
                self.assertEqual(
                    send_json("POST", "/api/logical-photos/tags", payload)[0],
                    422,
                )
        self.assertEqual(
            self.assign([photo], tag_id=999999)[0], 404
        )

    def test_remove_endpoint(self) -> None:
        tag_id = self.create_tag("Tag")
        first = self.add_logical_photo()
        second = self.add_logical_photo()
        third = self.add_logical_photo()
        self.assign([first, second, third], tag_id=tag_id)

        status, body = send_json(
            "POST",
            "/api/logical-photos/tags/remove",
            {
                "logical_photo_ids": [first, third, 999999],
                "tag_id": tag_id,
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(set(body), REMOVE_KEYS)
        self.assertEqual(body["removed"], 2)
        self.assertEqual(body["missing_ids"], [999999])
        self.assertEqual(
            get_json("/api/tags")[1]["items"][0]["photo_count"], 1
        )

        status, repeated = send_json(
            "POST",
            "/api/logical-photos/tags/remove",
            {"logical_photo_ids": [first], "tag_id": tag_id},
        )
        self.assertEqual((status, repeated["removed"]), (200, 0))
        self.assertEqual(
            send_json(
                "POST",
                "/api/logical-photos/tags/remove",
                {"logical_photo_ids": [first], "tag_id": 999999},
            )[0],
            404,
        )
        self.assertEqual(
            send_json(
                "POST",
                "/api/logical-photos/tags/remove",
                {"logical_photo_ids": [], "tag_id": tag_id},
            )[0],
            422,
        )

    # ---------- filtering, detail ----------

    def test_tag_filter_on_logical_photo_list(self) -> None:
        first = self.add_logical_photo(
            "first.jpg", datetime(2026, 9, 5, 10, 0, 0)
        )
        second = self.add_logical_photo(
            "second.jpg", datetime(2026, 10, 1, 10, 0, 0)
        )
        third = self.add_logical_photo("third.jpg", datetime(2025, 1, 1, 10, 0, 0))
        tag_a = self.create_tag("A")
        tag_b = self.create_tag("B")
        self.assign([first, second], tag_id=tag_a)
        self.assign([second, third], tag_id=tag_b)
        send_json(
            "PUT", f"/api/logical-photos/{first}/favorite", {"favorite": True}
        )
        place = self.create_place()
        self.add_assignment(second, place)

        filtered_a = get_json(f"/api/logical-photos?tag_id={tag_a}")[1]
        self.assertEqual(
            (filtered_a["total"], {item["id"] for item in filtered_a["items"]}),
            (2, {first, second}),
        )
        filtered_b = get_json(f"/api/logical-photos?tag_id={tag_b}")[1]
        self.assertEqual(
            (filtered_b["total"], {item["id"] for item in filtered_b["items"]}),
            (2, {second, third}),
        )
        self.assertEqual(
            get_json(f"/api/logical-photos?tag_id={tag_a}&favorite=true")[1][
                "total"
            ],
            1,
        )
        self.assertEqual(
            get_json(f"/api/logical-photos?tag_id={tag_a}&month=9&year=2026")[1][
                "total"
            ],
            1,
        )
        self.assertEqual(
            get_json(f"/api/logical-photos?tag_id={tag_a}&year=2026")[1]["total"],
            2,
        )
        self.assertEqual(
            get_json(f"/api/logical-photos?tag_id={tag_a}&location=located")[1][
                "total"
            ],
            1,
        )
        self.assertEqual(
            get_json(f"/api/logical-photos?tag_id={tag_a}&location=missing")[1][
                "total"
            ],
            1,
        )
        first_page = get_json(
            f"/api/logical-photos?tag_id={tag_a}&page_size=1"
        )[1]
        second_page = get_json(
            f"/api/logical-photos?tag_id={tag_a}&page=2&page_size=1"
        )[1]
        self.assertEqual(
            (first_page["total"], first_page["pages"], len(first_page["items"])),
            (2, 2, 1),
        )
        self.assertEqual(len(second_page["items"]), 1)
        self.assertEqual(
            get_json("/api/logical-photos?tag_id=999999")[1]["total"], 0
        )

    def test_logical_photo_tags_endpoint(self) -> None:
        photo_id = self.add_logical_photo()
        tag_b = self.create_tag("Beta")
        tag_a = self.create_tag("Alpha")
        self.assign([photo_id], tag_id=tag_b)
        self.assign([photo_id], tag_id=tag_a)

        status, body = get_json(f"/api/logical-photos/{photo_id}/tags")
        self.assertEqual(status, 200)
        self.assertEqual(set(body), {"items"})
        self.assertEqual(
            [item["name"] for item in body["items"]], ["Alpha", "Beta"]
        )
        for item in body["items"]:
            self.assertEqual(set(item), TAG_ITEM_KEYS)
            self.assertEqual(item["photo_count"], 1)
        self.assertEqual(
            get_json("/api/logical-photos/999999/tags")[0], 404
        )

    def test_logical_photo_detail_includes_tags(self) -> None:
        photo_id = self.add_logical_photo()
        tag_id = self.create_tag("精选")
        self.assign([photo_id], tag_id=tag_id)

        status, detail = get_json(f"/api/logical-photos/{photo_id}")
        self.assertEqual(status, 200)
        self.assertEqual(len(detail["tags"]), 1)
        self.assertEqual(detail["tags"][0]["id"], tag_id)
        self.assertEqual(detail["tags"][0]["name"], "精选")
        self.assertEqual(set(detail["tags"][0]), TAG_ITEM_KEYS)

        untagged = self.add_logical_photo()
        detail = get_json(f"/api/logical-photos/{untagged}")[1]
        self.assertEqual(detail["tags"], [])


if __name__ == "__main__":
    unittest.main()
