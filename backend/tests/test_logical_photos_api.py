"""Logical API behavior against a synthetic, isolated SQLite database."""

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from sqlalchemy import create_engine, event, func, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.main import app
from app.models.album import Album, AlbumPhoto
from app.models.logical_photo import LogicalPhoto, LogicalPhotoMember
from app.models.photo import Photo
from app.models.place import LogicalPhotoLocation, LogicalPhotoLocationClear, Place
from app.models.trip import Trip, TripPhoto
from test_photos_api import get_json, request


def send_json(method: str, path: str, payload: dict = None) -> tuple:
    body = json.dumps(payload).encode("utf-8") if payload is not None else b""
    status, _headers, response_body = request(path, method=method, body=body)
    return status, (json.loads(response_body) if response_body else {})


class LogicalPhotosApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = Path(self.temp_dir.name) / "隔离 database.db"
        self.engine = create_engine(URL.create("sqlite+pysqlite", database=str(db_path)))
        Base.metadata.create_all(self.engine)
        self.SessionLocal = sessionmaker(bind=self.engine)
        self.photo_serial = 0

        def isolated_db():
            with self.SessionLocal() as session:
                yield session

        app.dependency_overrides[get_db] = isolated_db

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        self.engine.dispose()
        self.temp_dir.cleanup()

    def add_photo(
        self,
        name: str,
        capture_time=None,
        thumbnail=False,
        camera_model: str = "Z 8",
    ) -> int:
        self.photo_serial += 1
        with self.SessionLocal() as session:
            photo = Photo(
                file_path=f"C:\\test-sources\\中文 空格\\{self.photo_serial}-{name}",
                file_name=name,
                extension=Path(name).suffix.casefold(),
                file_size=123 + self.photo_serial,
                file_mtime_ns=456,
                capture_time=capture_time,
                camera_make="Nikon",
                camera_model=camera_model,
                lens_model="35mm",
                focal_length=35.0,
                aperture=2.8,
                shutter_speed=0.008,
                iso=200,
                thumbnail_path=("data/thumbnails/test.webp" if thumbnail else None),
            )
            session.add(photo)
            session.commit()
            return photo.id

    def add_group(self, representative_id: int, members: list[tuple[int, str]],
                  method: str = "matched_raw_jpg") -> int:
        with self.SessionLocal() as session:
            group = LogicalPhoto(
                representative_photo_id=representative_id,
                grouping_method=method,
            )
            session.add(group)
            session.flush()
            for photo_id, role in members:
                session.add(LogicalPhotoMember(
                    logical_photo_id=group.id,
                    photo_id=photo_id,
                    role=role,
                    match_method=method,
                    confidence=0.95 if role == "raw_original" else 1.0,
                ))
            session.commit()
            return group.id

    def make_pair(self, capture_time=None) -> tuple[int, int, int]:
        jpg = self.add_photo("旅行照.JPG", capture_time, thumbnail=True)
        nef = self.add_photo("旅行照.NEF", capture_time)
        group = self.add_group(jpg, [(nef, "raw_original"), (jpg, "standard_image")])
        return group, jpg, nef

    def add_singleton(
        self, name: str, capture_time=None, camera_model: str = "Z 8"
    ) -> tuple:
        photo_id = self.add_photo(
            name, capture_time, camera_model=camera_model
        )
        group_id = self.add_group(
            photo_id, [(photo_id, "standard_image")], "singleton"
        )
        return group_id, photo_id

    def counts(self) -> tuple[int, int, int]:
        with self.SessionLocal() as session:
            return tuple(session.scalar(select(func.count()).select_from(model))
                         for model in (Photo, LogicalPhoto, LogicalPhotoMember))

    def create_place(self, name: str = "Kyoto", **fields: object) -> int:
        with self.SessionLocal() as session:
            place = Place(name=name, **fields)
            session.add(place)
            session.commit()
            return place.id

    def add_assignment(
        self,
        logical_photo_id: int,
        place_id: int,
        *,
        source: str = "reverse_geocode",
        confidence: float = 0.8,
        confirmed: bool = False,
        manual_override: bool = False,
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

    def assignment(self, logical_photo_id: int):
        with self.SessionLocal() as session:
            return session.scalar(
                select(LogicalPhotoLocation).where(
                    LogicalPhotoLocation.logical_photo_id == logical_photo_id
                )
            )

    def add_clear_marker(self, logical_photo_id: int) -> None:
        with self.SessionLocal() as session:
            session.add(LogicalPhotoLocationClear(logical_photo_id=logical_photo_id))
            session.commit()

    def create_tag(self, name: str) -> int:
        status, body = send_json("POST", "/api/tags", {"name": name})
        self.assertEqual(status, 200)
        return body["tag"]["id"]

    def link_tag(self, logical_photo_id: int, tag_id: int) -> None:
        status, body = send_json(
            "POST",
            "/api/logical-photos/tags",
            {"logical_photo_ids": [logical_photo_id], "tag_id": tag_id},
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["added"], 1)

    def create_album(self, name: str, logical_photo_ids=()) -> int:
        with self.SessionLocal() as session:
            album = Album(name=name)
            session.add(album)
            session.flush()
            for logical_photo_id in logical_photo_ids:
                session.add(
                    AlbumPhoto(
                        album_id=album.id, logical_photo_id=logical_photo_id
                    )
                )
            session.commit()
            return album.id

    def create_trip(self, name: str, logical_photo_ids=()) -> int:
        with self.SessionLocal() as session:
            trip = Trip(name=name)
            session.add(trip)
            session.flush()
            for logical_photo_id in logical_photo_ids:
                session.add(
                    TripPhoto(trip_id=trip.id, logical_photo_id=logical_photo_id)
                )
            session.commit()
            return trip.id

    def photo_flags(self, photo_ids: list) -> dict:
        with self.SessionLocal() as session:
            photos = session.scalars(select(Photo).where(Photo.id.in_(photo_ids)))
            return {photo.id: (photo.favorite, photo.rating) for photo in photos}

    def count(self, model) -> int:
        with self.SessionLocal() as session:
            return session.scalar(select(func.count()).select_from(model)) or 0

    def test_list_empty_page_shape(self):
        status, body = get_json("/api/logical-photos")
        self.assertEqual(status, 200)
        self.assertEqual(body, {"items": [], "page": 1, "page_size": 50,
                                "total": 0, "pages": 0})

    def test_pair_is_one_logical_item_and_two_physical_items(self):
        self.make_pair()
        status, logical = get_json("/api/logical-photos")
        physical_status, physical = get_json("/api/photos")
        self.assertEqual((status, logical["total"], len(logical["items"])), (200, 1, 1))
        self.assertEqual((physical_status, physical["total"], len(physical["items"])), (200, 2, 2))

    def test_pair_member_count_and_jpg_representative(self):
        _, jpg, _ = self.make_pair()
        item = get_json("/api/logical-photos")[1]["items"][0]
        self.assertEqual(item["member_count"], 2)
        self.assertEqual(item["representative"]["id"], jpg)
        self.assertEqual(item["representative"]["extension"], ".jpg")
        self.assertEqual(item["representative"]["media_type"], "STANDARD_IMAGE")

    def test_representative_thumbnail_uses_existing_physical_url(self):
        _, jpg, _ = self.make_pair()
        representative = get_json("/api/logical-photos")[1]["items"][0]["representative"]
        self.assertEqual(representative["thumbnail_url"], f"/api/photos/{jpg}/thumbnail")

    def test_list_reuses_photo_item_fields_without_disk_path(self):
        self.make_pair()
        item = get_json("/api/logical-photos")[1]["items"][0]
        self.assertEqual(set(item), {"id", "grouping_method", "member_count",
                                      "representative", "created_at", "updated_at"})
        self.assertNotIn("file_path", item["representative"])
        self.assertEqual(item["representative"]["camera_model"], "Z 8")
        self.assertIn("country", item["representative"])

    def test_singleton_count(self):
        jpg = self.add_photo("单张.jpg")
        group = self.add_group(jpg, [(jpg, "standard_image")], "singleton")
        item = get_json("/api/logical-photos")[1]["items"][0]
        self.assertEqual((item["id"], item["member_count"], item["representative"]["id"]),
                         (group, 1, jpg))

    def test_page_size_is_applied_and_pages_calculated(self):
        for name in ("甲.jpg", "乙.jpg", "丙.jpg"):
            photo_id = self.add_photo(name)
            self.add_group(photo_id, [(photo_id, "standard_image")], "singleton")
        first = get_json("/api/logical-photos?page_size=2")[1]
        second = get_json("/api/logical-photos?page=2&page_size=2")[1]
        self.assertEqual((first["total"], first["pages"], len(first["items"])), (3, 2, 2))
        self.assertEqual((second["page"], len(second["items"])), (2, 1))
        self.assertTrue(set(x["id"] for x in first["items"]).isdisjoint(
            x["id"] for x in second["items"]))

    def test_out_of_range_page_is_empty_with_real_total(self):
        self.make_pair()
        body = get_json("/api/logical-photos?page=9&page_size=2")[1]
        self.assertEqual((body["items"], body["total"], body["pages"]), ([], 1, 1))

    def test_page_zero_is_422(self):
        self.assertEqual(get_json("/api/logical-photos?page=0")[0], 422)

    def test_page_size_over_200_is_422(self):
        self.assertEqual(get_json("/api/logical-photos?page_size=201")[0], 422)

    def test_page_size_zero_is_422(self):
        self.assertEqual(get_json("/api/logical-photos?page_size=0")[0], 422)

    def test_capture_time_descending_null_last_and_id_ties(self):
        times = [datetime(2025, 1, 1), None, datetime(2026, 1, 1),
                 datetime(2026, 1, 1)]
        ids = []
        for index, capture_time in enumerate(times):
            photo_id = self.add_photo(f"{index}.jpg", capture_time)
            ids.append(self.add_group(photo_id, [(photo_id, "standard_image")], "singleton"))
        actual = [item["id"] for item in get_json("/api/logical-photos")[1]["items"]]
        self.assertEqual(actual, [ids[3], ids[2], ids[0], ids[1]])

    def test_list_queries_are_bounded_and_page_limited_in_sql(self):
        for index in range(8):
            photo_id = self.add_photo(f"{index}.jpg")
            self.add_group(photo_id, [(photo_id, "standard_image")], "singleton")
        statements = []

        def record_sql(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.lstrip().upper().startswith("SELECT"):
                statements.append(statement.upper())

        event.listen(self.engine, "before_cursor_execute", record_sql)
        try:
            response = get_json("/api/logical-photos?page=2&page_size=3")[1]
        finally:
            event.remove(self.engine, "before_cursor_execute", record_sql)
        self.assertEqual(len(response["items"]), 3)
        self.assertEqual(len(statements), 2)
        self.assertTrue(any("LIMIT" in statement and "OFFSET" in statement
                            for statement in statements))

    def test_detail_contains_both_versions_and_group_metadata(self):
        group, jpg, nef = self.make_pair()
        status, body = get_json(f"/api/logical-photos/{group}")
        self.assertEqual(status, 200)
        self.assertEqual((body["id"], body["representative_photo_id"],
                          body["representative"]["id"]), (group, jpg, jpg))
        self.assertEqual({item["photo_id"] for item in body["members"]}, {jpg, nef})
        self.assertIn("created_at", body)
        self.assertIn("updated_at", body)

    def test_detail_orders_jpg_representative_before_raw(self):
        group, jpg, nef = self.make_pair()
        members = get_json(f"/api/logical-photos/{group}")[1]["members"]
        self.assertEqual([member["photo_id"] for member in members], [jpg, nef])
        self.assertEqual([member["media_type"] for member in members],
                         ["STANDARD_IMAGE", "RAW_IMAGE"])

    def test_detail_members_have_role_match_confidence_and_file_path(self):
        group, _, _ = self.make_pair()
        members = get_json(f"/api/logical-photos/{group}")[1]["members"]
        self.assertEqual([member["role"] for member in members],
                         ["standard_image", "raw_original"])
        self.assertEqual([member["match_method"] for member in members],
                         ["matched_raw_jpg", "matched_raw_jpg"])
        self.assertEqual([member["confidence"] for member in members], [1.0, 0.95])
        self.assertTrue(all("file_path" in member and "location_source" in member
                            and "lens_model" in member for member in members))

    def test_detail_singleton_representative_is_only_member(self):
        photo_id = self.add_photo("single.jpg")
        group = self.add_group(photo_id, [(photo_id, "standard_image")], "singleton")
        body = get_json(f"/api/logical-photos/{group}")[1]
        self.assertEqual([member["photo_id"] for member in body["members"]], [photo_id])

    def test_missing_detail_is_404(self):
        self.assertEqual(get_json("/api/logical-photos/999999")[0], 404)

    def test_status_complete_counts_distinct_members(self):
        self.make_pair()
        body = get_json("/api/logical-photos/status")[1]
        self.assertEqual(body, {"physical_photos": 2, "grouped_photos": 2,
                                "ungrouped_photos": 0, "logical_photos": 1,
                                "grouping_complete": True})

    def test_status_reports_ungrouped_without_auto_grouping(self):
        self.make_pair()
        self.add_photo("newly synced.jpg")
        before = self.counts()
        status, body = get_json("/api/logical-photos/status")
        self.assertEqual((status, body["ungrouped_photos"], body["grouping_complete"]),
                         (200, 1, False))
        self.assertEqual((body["physical_photos"], body["grouped_photos"],
                          body["logical_photos"]), (3, 2, 1))
        self.assertEqual(self.counts(), before)
        self.assertEqual(get_json("/api/logical-photos")[1]["total"], 1)

    def test_api_requests_do_not_write_any_table(self):
        group, _, _ = self.make_pair()
        before = self.counts()
        writes = []

        def record_sql(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
                writes.append(statement)

        event.listen(self.engine, "before_cursor_execute", record_sql)
        try:
            for path in ("/api/logical-photos", f"/api/logical-photos/{group}",
                         "/api/logical-photos/status"):
                self.assertEqual(get_json(path)[0], 200)
        finally:
            event.remove(self.engine, "before_cursor_execute", record_sql)
        self.assertEqual(writes, [])
        self.assertEqual(self.counts(), before)

    def test_invalid_representative_not_in_members_is_500_without_repair(self):
        outsider = self.add_photo("outsider.jpg")
        actual = self.add_photo("member.jpg")
        group = self.add_group(outsider, [(actual, "standard_image")])
        before = self.counts()
        self.assertEqual(get_json("/api/logical-photos")[0], 500)
        self.assertEqual(get_json(f"/api/logical-photos/{group}")[0], 500)
        self.assertEqual(self.counts(), before)

    def test_sidecar_member_is_rejected_as_corrupt_group(self):
        jpg = self.add_photo("photo.jpg")
        xmp = self.add_photo("photo.xmp")
        group = self.add_group(jpg, [(jpg, "standard_image"), (xmp, "sidecar")])
        self.assertEqual(get_json(f"/api/logical-photos/{group}")[0], 500)


    # ---------- Favorite / rating / filter (preset features) ----------

    def test_favorite_updates_all_member_photos(self) -> None:
        group, jpg, nef = self.make_pair()
        other_jpg = self.add_photo("other.jpg")
        self.add_group(other_jpg, [(other_jpg, "standard_image")], "singleton")

        status, body = send_json(
            "PUT", f"/api/logical-photos/{group}/favorite", {"favorite": True}
        )
        self.assertEqual(status, 200)
        self.assertEqual(body, {"logical_photo_id": group, "favorite": True})
        self.assertEqual(
            self.photo_flags([jpg, nef]), {jpg: (True, 0), nef: (True, 0)}
        )
        self.assertEqual(self.photo_flags([other_jpg]), {other_jpg: (False, 0)})
        detail = get_json(f"/api/logical-photos/{group}")[1]
        self.assertTrue(detail["representative"]["favorite"])

        status, body = send_json(
            "PUT", f"/api/logical-photos/{group}/favorite", {"favorite": False}
        )
        self.assertEqual(
            (status, body), (200, {"logical_photo_id": group, "favorite": False})
        )
        for favorite, _rating in self.photo_flags([jpg, nef]).values():
            self.assertFalse(favorite)

    def test_favorite_unknown_id_is_404_and_invalid_body_is_422(self) -> None:
        group, _jpg, _nef = self.make_pair()
        self.assertEqual(
            send_json(
                "PUT", "/api/logical-photos/999999/favorite", {"favorite": True}
            )[0],
            404,
        )
        for payload in ({}, {"favorite": None}, {"favorite": "nope"}, []):
            with self.subTest(payload=str(payload)):
                self.assertEqual(
                    send_json(
                        "PUT", f"/api/logical-photos/{group}/favorite", payload
                    )[0],
                    422,
                )

    def test_rating_updates_all_member_photos(self) -> None:
        group, jpg, nef = self.make_pair()
        for rating in (0, 3, 5):
            status, body = send_json(
                "PUT", f"/api/logical-photos/{group}/rating", {"rating": rating}
            )
            self.assertEqual(status, 200)
            self.assertEqual(body, {"logical_photo_id": group, "rating": rating})
            self.assertEqual(
                self.photo_flags([jpg, nef]),
                {jpg: (False, rating), nef: (False, rating)},
            )
        detail = get_json(f"/api/logical-photos/{group}")[1]
        self.assertEqual(detail["representative"]["rating"], 5)

    def test_rating_validation_and_unknown_id(self) -> None:
        group, _jpg, _nef = self.make_pair()
        self.assertEqual(
            send_json(
                "PUT", "/api/logical-photos/999999/rating", {"rating": 3}
            )[0],
            404,
        )
        for payload in ({}, {"rating": -1}, {"rating": 6}, {"rating": 1.5},
                        {"rating": "high"}):
            with self.subTest(payload=str(payload)):
                self.assertEqual(
                    send_json(
                        "PUT", f"/api/logical-photos/{group}/rating", payload
                    )[0],
                    422,
                )

    def test_favorite_filter_limits_total_items_and_pages(self) -> None:
        favorite_photo = self.add_photo("favorite.jpg")
        favorite_group = self.add_group(
            favorite_photo, [(favorite_photo, "standard_image")], "singleton"
        )
        other_ids = []
        for name in ("other-1.jpg", "other-2.jpg"):
            photo_id = self.add_photo(name)
            other_ids.append(
                self.add_group(photo_id, [(photo_id, "standard_image")], "singleton")
            )
        send_json(
            "PUT", f"/api/logical-photos/{favorite_group}/favorite",
            {"favorite": True},
        )

        status, filtered = get_json("/api/logical-photos?favorite=true")
        self.assertEqual(status, 200)
        self.assertEqual(
            (filtered["total"], filtered["pages"], len(filtered["items"])),
            (1, 1, 1),
        )
        self.assertEqual(filtered["items"][0]["id"], favorite_group)
        self.assertTrue(filtered["items"][0]["representative"]["favorite"])

        status, unfiltered = get_json("/api/logical-photos?favorite=false")
        self.assertEqual(status, 200)
        self.assertEqual(
            (unfiltered["total"], len(unfiltered["items"])), (2, 2)
        )
        self.assertEqual(
            {item["id"] for item in unfiltered["items"]}, set(other_ids)
        )

        beyond = get_json("/api/logical-photos?favorite=true&page=2&page_size=1")[1]
        self.assertEqual(
            (beyond["items"], beyond["total"], beyond["pages"]), ([], 1, 1)
        )
        self.assertEqual(get_json("/api/logical-photos")[1]["total"], 3)

    def test_favorite_filter_invalid_value_is_422(self) -> None:
        for query in ("favorite=maybe", "favorite=2", "favorite="):
            with self.subTest(query=query):
                self.assertEqual(
                    get_json(f"/api/logical-photos?{query}")[0], 422
                )

    def test_favorite_filter_uses_representative_flag(self) -> None:
        group, jpg, nef = self.make_pair()
        with self.SessionLocal() as session:
            session.get(Photo, jpg).favorite = True
            session.commit()
        filtered = get_json("/api/logical-photos?favorite=true")[1]
        self.assertEqual((filtered["total"], filtered["items"][0]["id"]), (1, group))
        self.assertFalse(self.photo_flags([nef])[nef][0])

    # ---------- Batch confirm location suggestions (preset features) ----------

    def test_batch_confirm_mixed_cases_and_idempotent(self) -> None:
        place_id = self.create_place()
        no_assignment_photo = self.add_photo("no-assignment.jpg")
        no_assignment = self.add_group(
            no_assignment_photo, [(no_assignment_photo, "standard_image")],
            "singleton",
        )
        manual_photo = self.add_photo("manual.jpg")
        manual = self.add_group(
            manual_photo, [(manual_photo, "standard_image")], "singleton"
        )
        self.add_assignment(
            manual, place_id, source="manual", confidence=1.0,
            confirmed=True, manual_override=True,
        )
        confirmed_photo = self.add_photo("confirmed.jpg")
        auto_confirmed = self.add_group(
            confirmed_photo, [(confirmed_photo, "standard_image")], "singleton"
        )
        self.add_assignment(auto_confirmed, place_id, confirmed=True)
        suggested_photo = self.add_photo("suggested.jpg")
        auto_unconfirmed = self.add_group(
            suggested_photo, [(suggested_photo, "standard_image")], "singleton"
        )
        self.add_assignment(auto_unconfirmed, place_id, confirmed=False)

        payload = {"logical_photo_ids": [
            no_assignment, manual, auto_confirmed, auto_unconfirmed
        ]}
        status, body = send_json(
            "POST", "/api/logical-photos/location-batch-confirm", payload
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            body,
            {
                "confirmed": 1,
                "unchanged": 1,
                "skipped_manual": 1,
                "skipped_no_assignment": 1,
            },
        )
        self.assertTrue(self.assignment(auto_unconfirmed).confirmed)
        self.assertTrue(self.assignment(auto_confirmed).confirmed)
        manual_row = self.assignment(manual)
        self.assertEqual(
            (manual_row.source, manual_row.manual_override, manual_row.confirmed),
            ("manual", True, True),
        )
        self.assertIsNone(self.assignment(no_assignment))
        self.assertEqual(self.count(LogicalPhotoLocationClear), 0)

        status, repeated = send_json(
            "POST", "/api/logical-photos/location-batch-confirm", payload
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            repeated,
            {
                "confirmed": 0,
                "unchanged": 2,
                "skipped_manual": 1,
                "skipped_no_assignment": 1,
            },
        )
        self.assertEqual(self.count(LogicalPhotoLocation), 3)

    def test_batch_confirm_unknown_id_is_404_without_partial_writes(self) -> None:
        place_id = self.create_place()
        photo_id = self.add_photo("suggested.jpg")
        group = self.add_group(
            photo_id, [(photo_id, "standard_image")], "singleton"
        )
        self.add_assignment(group, place_id, confirmed=False)

        status, body = send_json(
            "POST",
            "/api/logical-photos/location-batch-confirm",
            {"logical_photo_ids": [group, 999999]},
        )
        self.assertEqual(status, 404)
        self.assertIn("detail", body)
        self.assertFalse(self.assignment(group).confirmed)

    def test_batch_confirm_body_validation_and_duplicates(self) -> None:
        place_id = self.create_place()
        photo_id = self.add_photo("suggested.jpg")
        group = self.add_group(
            photo_id, [(photo_id, "standard_image")], "singleton"
        )
        self.add_assignment(group, place_id, confirmed=False)

        for payload in (
            {},
            {"logical_photo_ids": []},
            {"logical_photo_ids": [0]},
            {"logical_photo_ids": [-1]},
            {"logical_photo_ids": "not-a-list"},
            {"logical_photo_ids": [group] * 201},
        ):
            with self.subTest(payload=str(payload)[:60]):
                self.assertEqual(
                    send_json(
                        "POST",
                        "/api/logical-photos/location-batch-confirm",
                        payload,
                    )[0],
                    422,
                )
        self.assertFalse(self.assignment(group).confirmed)

        status, body = send_json(
            "POST",
            "/api/logical-photos/location-batch-confirm",
            {"logical_photo_ids": [group, group, group]},
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            body,
            {
                "confirmed": 1,
                "unchanged": 0,
                "skipped_manual": 0,
                "skipped_no_assignment": 0,
            },
        )
        self.assertTrue(self.assignment(group).confirmed)

    def test_batch_confirm_skips_every_manual_marker(self) -> None:
        place_id = self.create_place()
        manual_source_photo = self.add_photo("manual-source.jpg")
        manual_source = self.add_group(
            manual_source_photo, [(manual_source_photo, "standard_image")],
            "singleton",
        )
        self.add_assignment(
            manual_source, place_id, source="manual", confidence=0.6,
            confirmed=False, manual_override=False,
        )
        override_photo = self.add_photo("override.jpg")
        override = self.add_group(
            override_photo, [(override_photo, "standard_image")], "singleton"
        )
        self.add_assignment(
            override, place_id, source="reverse_geocode", confidence=0.8,
            confirmed=True, manual_override=True,
        )

        status, body = send_json(
            "POST",
            "/api/logical-photos/location-batch-confirm",
            {"logical_photo_ids": [manual_source, override]},
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            body,
            {
                "confirmed": 0,
                "unchanged": 0,
                "skipped_manual": 2,
                "skipped_no_assignment": 0,
            },
        )
        self.assertFalse(self.assignment(manual_source).confirmed)
        self.assertTrue(self.assignment(override).confirmed)

    def test_batch_confirm_leaves_clear_markers_untouched(self) -> None:
        place_id = self.create_place()
        cleared_photo = self.add_photo("cleared.jpg")
        cleared = self.add_group(
            cleared_photo, [(cleared_photo, "standard_image")], "singleton"
        )
        self.add_clear_marker(cleared)
        suggested_photo = self.add_photo("suggested.jpg")
        suggested = self.add_group(
            suggested_photo, [(suggested_photo, "standard_image")], "singleton"
        )
        self.add_assignment(suggested, place_id, confirmed=False)

        status, body = send_json(
            "POST",
            "/api/logical-photos/location-batch-confirm",
            {"logical_photo_ids": [cleared, suggested]},
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            body,
            {
                "confirmed": 1,
                "unchanged": 0,
                "skipped_manual": 0,
                "skipped_no_assignment": 1,
            },
        )
        self.assertEqual(self.count(LogicalPhotoLocationClear), 1)
        with self.SessionLocal() as session:
            marker = session.scalar(select(LogicalPhotoLocationClear))
        self.assertEqual(marker.logical_photo_id, cleared)
        self.assertIsNone(self.assignment(cleared))
        self.assertTrue(self.assignment(suggested).confirmed)

    def test_favorite_rating_and_confirm_keep_existing_endpoints_working(self) -> None:
        group, _jpg, _nef = self.make_pair()
        self.assertEqual(
            send_json(
                "PUT", f"/api/logical-photos/{group}/favorite", {"favorite": True}
            )[0],
            200,
        )
        self.assertEqual(
            send_json(
                "PUT", f"/api/logical-photos/{group}/rating", {"rating": 4}
            )[0],
            200,
        )
        self.assertEqual(get_json("/api/logical-photos")[0], 200)
        self.assertEqual(get_json(f"/api/logical-photos/{group}")[0], 200)
        self.assertEqual(get_json("/api/logical-photos/status")[0], 200)
        self.assertEqual(get_json("/api/logical-photos?favorite=true")[1]["total"], 1)

    # ---------- Date filter (YYYY-MM-DD wall clock) ----------

    def test_date_filter_matches_exact_wall_clock_day(self) -> None:
        early_photo = self.add_photo("early.jpg", datetime(2026, 9, 5, 0, 0, 0))
        early = self.add_group(
            early_photo, [(early_photo, "standard_image")], "singleton"
        )
        late_photo = self.add_photo("late.jpg", datetime(2026, 9, 5, 23, 59, 59))
        late = self.add_group(
            late_photo, [(late_photo, "standard_image")], "singleton"
        )
        tie_one_photo = self.add_photo("tie-1.jpg", datetime(2026, 9, 5, 12, 0, 0))
        tie_one = self.add_group(
            tie_one_photo, [(tie_one_photo, "standard_image")], "singleton"
        )
        tie_two_photo = self.add_photo("tie-2.jpg", datetime(2026, 9, 5, 12, 0, 0))
        tie_two = self.add_group(
            tie_two_photo, [(tie_two_photo, "standard_image")], "singleton"
        )
        next_photo = self.add_photo("next.jpg", datetime(2026, 9, 6, 0, 0, 0))
        next_day = self.add_group(
            next_photo, [(next_photo, "standard_image")], "singleton"
        )
        previous_photo = self.add_photo(
            "previous.jpg", datetime(2026, 9, 4, 23, 59, 59)
        )
        self.add_group(
            previous_photo, [(previous_photo, "standard_image")], "singleton"
        )
        undated_photo = self.add_photo("undated.jpg")
        self.add_group(
            undated_photo, [(undated_photo, "standard_image")], "singleton"
        )

        status, body = get_json("/api/logical-photos?date=2026-09-05")
        self.assertEqual(status, 200)
        self.assertEqual(set(body), {"items", "page", "page_size", "total", "pages"})
        self.assertEqual(body["total"], 4)
        self.assertEqual(body["pages"], 1)
        self.assertEqual(
            [item["id"] for item in body["items"]],
            [late, tie_two, tie_one, early],
        )
        self.assertNotIn(next_day, [item["id"] for item in body["items"]])

    def test_date_filter_empty_day_keeps_page_shape(self) -> None:
        photo_id = self.add_photo("only.jpg", datetime(2026, 9, 5, 10, 0, 0))
        self.add_group(photo_id, [(photo_id, "standard_image")], "singleton")
        status, body = get_json("/api/logical-photos?date=2026-09-06")
        self.assertEqual(status, 200)
        self.assertEqual(
            body,
            {"items": [], "page": 1, "page_size": 50, "total": 0, "pages": 0},
        )
        self.assertEqual(get_json("/api/logical-photos")[1]["total"], 1)

    def test_date_filter_invalid_values_are_422(self) -> None:
        for value in (
            "2026-9-5",
            "20260905",
            "2026-13-01",
            "2026-02-31",
            "05-09-2026",
            "not-a-date",
            "2026-09-05T00:00:00",
            "",
        ):
            with self.subTest(value=value):
                status, _body = get_json(f"/api/logical-photos?date={value}")
                self.assertEqual(status, 422)

    def test_date_filter_combines_with_favorite_and_pagination(self) -> None:
        groups = []
        for index in range(4):
            photo_id = self.add_photo(
                f"day-{index}.jpg", datetime(2026, 9, 5, 10, index, 0)
            )
            groups.append(
                self.add_group(
                    photo_id, [(photo_id, "standard_image")], "singleton"
                )
            )
        send_json(
            "PUT", f"/api/logical-photos/{groups[2]}/favorite", {"favorite": True}
        )

        favored = get_json(
            "/api/logical-photos?date=2026-09-05&favorite=true"
        )[1]
        self.assertEqual(
            (favored["total"], [item["id"] for item in favored["items"]]),
            (1, [groups[2]]),
        )
        not_favored = get_json(
            "/api/logical-photos?date=2026-09-05&favorite=false"
        )[1]
        self.assertEqual(not_favored["total"], 3)
        self.assertEqual(
            {item["id"] for item in not_favored["items"]},
            {groups[0], groups[1], groups[3]},
        )

        first_page = get_json(
            "/api/logical-photos?date=2026-09-05&page_size=2"
        )[1]
        second_page = get_json(
            "/api/logical-photos?date=2026-09-05&page=2&page_size=2"
        )[1]
        beyond = get_json(
            "/api/logical-photos?date=2026-09-05&page=3&page_size=2"
        )[1]
        self.assertEqual(
            (first_page["total"], first_page["pages"], len(first_page["items"])),
            (4, 2, 2),
        )
        self.assertEqual((second_page["page"], len(second_page["items"])), (2, 2))
        self.assertEqual((beyond["items"], beyond["total"], beyond["pages"]), ([], 4, 2))
        self.assertTrue(
            set(item["id"] for item in first_page["items"]).isdisjoint(
                item["id"] for item in second_page["items"]
            )
        )
        self.assertEqual(get_json("/api/logical-photos")[1]["total"], 4)

    def test_date_filter_uses_representative_capture_time(self) -> None:
        representative_photo = self.add_photo(
            "representative.JPG", datetime(2026, 9, 5, 10, 0, 0)
        )
        raw_photo = self.add_photo("raw.NEF", datetime(2026, 9, 7, 10, 0, 0))
        group = self.add_group(
            representative_photo,
            [(raw_photo, "raw_original"), (representative_photo, "standard_image")],
        )
        representative_day = get_json("/api/logical-photos?date=2026-09-05")[1]
        self.assertEqual(
            (representative_day["total"], representative_day["items"][0]["id"]),
            (1, group),
        )
        member_day = get_json("/api/logical-photos?date=2026-09-07")[1]
        self.assertEqual((member_day["total"], member_day["items"]), (0, []))

    # ---------- Location filter (missing / located) ----------

    def test_location_filter_missing_and_located(self) -> None:
        located_group, _jpg, _nef = self.make_pair()
        place_id = self.create_place()
        self.add_assignment(located_group, place_id)
        missing_photo = self.add_photo("missing.jpg")
        missing_group = self.add_group(
            missing_photo, [(missing_photo, "standard_image")], "singleton"
        )
        cleared_photo = self.add_photo("cleared.jpg")
        cleared_group = self.add_group(
            cleared_photo, [(cleared_photo, "standard_image")], "singleton"
        )
        self.add_clear_marker(cleared_group)

        status, missing = get_json("/api/logical-photos?location=missing")
        self.assertEqual(status, 200)
        self.assertEqual((missing["total"], missing["pages"]), (2, 1))
        self.assertEqual(
            {item["id"] for item in missing["items"]},
            {missing_group, cleared_group},
        )

        status, located = get_json("/api/logical-photos?location=located")
        self.assertEqual(status, 200)
        self.assertEqual(
            (located["total"], located["pages"], [item["id"] for item in located["items"]]),
            (1, 1, [located_group]),
        )

        self.assertEqual(get_json("/api/logical-photos")[1]["total"], 3)
        beyond = get_json("/api/logical-photos?location=located&page=2&page_size=1")[1]
        self.assertEqual(
            (beyond["items"], beyond["total"], beyond["pages"]), ([], 1, 1)
        )

    def test_location_filter_invalid_values_are_422(self) -> None:
        for value in ("unknown", "Missing", "LOCATED", "all", "missingx", ""):
            with self.subTest(value=value):
                self.assertEqual(
                    get_json(f"/api/logical-photos?location={value}")[0],
                    422,
                )

    def test_location_filter_combines_with_favorite_and_date(self) -> None:
        place_id = self.create_place()
        located_favorite_photo = self.add_photo(
            "located-favorite.jpg", datetime(2026, 9, 5, 10, 0, 0)
        )
        located_favorite = self.add_group(
            located_favorite_photo,
            [(located_favorite_photo, "standard_image")],
            "singleton",
        )
        located_photo = self.add_photo(
            "located.jpg", datetime(2026, 9, 5, 11, 0, 0)
        )
        located = self.add_group(
            located_photo, [(located_photo, "standard_image")], "singleton"
        )
        missing_ids = []
        for index in range(2):
            photo_id = self.add_photo(
                f"missing-{index}.jpg", datetime(2026, 9, 5, 12 + index, 0, 0)
            )
            missing_ids.append(
                self.add_group(
                    photo_id, [(photo_id, "standard_image")], "singleton"
                )
            )
        self.add_assignment(located_favorite, place_id)
        self.add_assignment(located, place_id)
        send_json(
            "PUT",
            f"/api/logical-photos/{located_favorite}/favorite",
            {"favorite": True},
        )

        missing_day = get_json(
            "/api/logical-photos?date=2026-09-05&location=missing"
        )[1]
        self.assertEqual(missing_day["total"], 2)
        self.assertEqual(
            {item["id"] for item in missing_day["items"]}, set(missing_ids)
        )
        favored_located = get_json(
            "/api/logical-photos?favorite=true&location=located"
        )[1]
        self.assertEqual(
            (favored_located["total"], favored_located["items"][0]["id"]),
            (1, located_favorite),
        )
        not_favored_located = get_json(
            "/api/logical-photos?favorite=false&location=located"
        )[1]
        self.assertEqual(
            (not_favored_located["total"], not_favored_located["items"][0]["id"]),
            (1, located),
        )
        impossible = get_json(
            "/api/logical-photos?date=2026-09-05&favorite=true&location=missing"
        )[1]
        self.assertEqual(
            (impossible["total"], impossible["items"], impossible["pages"]),
            (0, [], 0),
        )
        self.assertEqual(get_json("/api/logical-photos?location=located")[1]["total"], 2)

    def test_location_filter_pagination_and_is_read_only(self) -> None:
        place_id = self.create_place()
        missing_ids = []
        for index in range(5):
            photo_id = self.add_photo(f"missing-page-{index}.jpg")
            missing_ids.append(
                self.add_group(
                    photo_id, [(photo_id, "standard_image")], "singleton"
                )
            )
        for index in range(2):
            photo_id = self.add_photo(f"located-page-{index}.jpg")
            group = self.add_group(
                photo_id, [(photo_id, "standard_image")], "singleton"
            )
            self.add_assignment(group, place_id)

        before = self.counts()
        writes = []

        def record_sql(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
                writes.append(statement)

        event.listen(self.engine, "before_cursor_execute", record_sql)
        try:
            first = get_json("/api/logical-photos?location=missing&page_size=2")[1]
            second = get_json(
                "/api/logical-photos?location=missing&page=2&page_size=2"
            )[1]
            third = get_json(
                "/api/logical-photos?location=missing&page=3&page_size=2"
            )[1]
            located = get_json("/api/logical-photos?location=located")[1]
        finally:
            event.remove(self.engine, "before_cursor_execute", record_sql)
        self.assertEqual(
            (first["total"], first["pages"], len(first["items"])), (5, 3, 2)
        )
        self.assertEqual((len(second["items"]), second["page"]), (2, 2))
        self.assertEqual((len(third["items"]), third["page"]), (1, 3))
        self.assertTrue(
            set(item["id"] for item in first["items"]).isdisjoint(
                item["id"] for item in second["items"]
            )
        )
        self.assertEqual(located["total"], 2)
        self.assertEqual(writes, [])
        self.assertEqual(self.counts(), before)

    # ---------- Search (q) and year/month filters ----------

    def test_search_matches_representative_filename_case_insensitively(self) -> None:
        dsc_group, _dsc_photo = self.add_singleton("DSC_4601.JPG")
        self.add_singleton("holiday.jpg")
        self.make_pair()

        for query in ("dsc_46", "DSC_46", "Dsc_4601"):
            with self.subTest(query=query):
                status, body = get_json(
                    f"/api/logical-photos?q={query}"
                )
                self.assertEqual(status, 200)
                self.assertEqual(body["total"], 1)
                self.assertEqual(
                    [item["id"] for item in body["items"]], [dsc_group]
                )

    def test_search_matches_camera_model_and_place_fields(self) -> None:
        camera_group, _camera_photo = self.add_singleton(
            "camera.jpg", camera_model="Fujifilm X100V"
        )
        place = self.create_place(
            "八达岭长城",
            country="中国",
            region="北京",
            city="北京",
            district="延庆",
        )
        place_group, _place_photo = self.add_singleton("great-wall.jpg")
        self.add_assignment(place_group, place)

        cases = (
            ("x100v", {camera_group}),
            ("FUJIFILM", {camera_group}),
            ("八达岭", {place_group}),
            ("北京", {place_group}),
            ("中国", {place_group}),
        )
        for query, expected in cases:
            with self.subTest(query=query):
                body = get_json(
                    "/api/logical-photos?q=" + quote(query)
                )[1]
                self.assertEqual(body["total"], len(expected))
                self.assertEqual(
                    {item["id"] for item in body["items"]}, expected
                )

        # A photo matching filename and place must not be duplicated.
        both_place = self.create_place("DSC place", city="北京")
        self.add_assignment(camera_group, both_place)
        body = get_json("/api/logical-photos?q=DSC")[1]
        self.assertEqual(body["total"], 1)
        self.assertEqual(len(body["items"]), 1)

    def test_search_no_match_whitespace_limits_and_wildcards(self) -> None:
        self.add_singleton("DSC_4601.JPG")
        status, body = get_json("/api/logical-photos?q=does-not-exist")
        self.assertEqual(status, 200)
        self.assertEqual(
            (body["total"], body["items"], body["pages"]), (0, [], 0)
        )
        whitespace = get_json("/api/logical-photos?q=%20%20%20")[1]
        self.assertEqual(whitespace["total"], 1)
        empty = get_json("/api/logical-photos?q=")[1]
        self.assertEqual(empty["total"], 1)
        self.assertEqual(
            get_json("/api/logical-photos?q=" + "x" * 101)[0], 422
        )
        self.assertEqual(
            get_json("/api/logical-photos?q=" + "x" * 100)[0], 200
        )

        percent_group, _photo = self.add_singleton("100% photo.jpg")
        percent = get_json("/api/logical-photos?q=100%25")[1]
        self.assertEqual(
            (percent["total"], percent["items"][0]["id"]),
            (1, percent_group),
        )
        underscore_group, _photo = self.add_singleton("A_B photo.jpg")
        underscore = get_json("/api/logical-photos?q=A_B")[1]
        self.assertEqual(
            (underscore["total"], underscore["items"][0]["id"]),
            (1, underscore_group),
        )

    def test_year_and_month_filters(self) -> None:
        september, _a = self.add_singleton(
            "sep-1.jpg", datetime(2026, 9, 5, 10, 0, 0)
        )
        september_late, _b = self.add_singleton(
            "sep-2.jpg", datetime(2026, 9, 5, 15, 0, 0)
        )
        october, _c = self.add_singleton(
            "oct.jpg", datetime(2026, 10, 1, 9, 0, 0)
        )
        old_year, _d = self.add_singleton(
            "old.jpg", datetime(2025, 12, 31, 23, 59, 59)
        )
        self.add_singleton("undated.jpg")

        year_2026 = get_json("/api/logical-photos?year=2026")[1]
        self.assertEqual(year_2026["total"], 3)
        self.assertEqual(
            {item["id"] for item in year_2026["items"]},
            {september, september_late, october},
        )
        year_2025 = get_json("/api/logical-photos?year=2025")[1]
        self.assertEqual(
            (year_2025["total"], year_2025["items"][0]["id"]),
            (1, old_year),
        )
        september_only = get_json(
            "/api/logical-photos?year=2026&month=9"
        )[1]
        self.assertEqual(september_only["total"], 2)
        self.assertEqual(
            {item["id"] for item in september_only["items"]},
            {september, september_late},
        )
        october_only = get_json(
            "/api/logical-photos?year=2026&month=10"
        )[1]
        self.assertEqual(
            (october_only["total"], october_only["items"][0]["id"]),
            (1, october),
        )
        first_page = get_json(
            "/api/logical-photos?year=2026&page_size=2"
        )[1]
        second_page = get_json(
            "/api/logical-photos?year=2026&page=2&page_size=2"
        )[1]
        self.assertEqual(
            (first_page["total"], first_page["pages"], len(first_page["items"])),
            (3, 2, 2),
        )
        self.assertEqual(len(second_page["items"]), 1)

        status, body = get_json("/api/logical-photos?month=9")
        self.assertEqual(status, 422)
        self.assertEqual(body["detail"], "按月份筛选需要同时指定年份")
        for query in (
            "year=1899",
            "year=2201",
            "year=abc",
            "year=2026&month=0",
            "year=2026&month=13",
            "year=2026&month=abc",
        ):
            with self.subTest(query=query):
                self.assertEqual(
                    get_json(f"/api/logical-photos?{query}")[0], 422
                )

    def test_year_month_combines_with_favorite_and_location(self) -> None:
        place = self.create_place()
        favorite_group, _a = self.add_singleton(
            "fav.jpg", datetime(2026, 9, 5, 10, 0, 0)
        )
        located_group, _b = self.add_singleton(
            "located.jpg", datetime(2026, 9, 5, 11, 0, 0)
        )
        missing_group, _c = self.add_singleton(
            "missing.jpg", datetime(2026, 9, 6, 10, 0, 0)
        )
        self.add_singleton("other-year.jpg", datetime(2025, 9, 5, 10, 0, 0))
        self.add_assignment(favorite_group, place)
        self.add_assignment(located_group, place)
        send_json(
            "PUT",
            f"/api/logical-photos/{favorite_group}/favorite",
            {"favorite": True},
        )

        self.assertEqual(
            get_json("/api/logical-photos?year=2026&favorite=true")[1]["total"],
            1,
        )
        missing = get_json(
            "/api/logical-photos?year=2026&month=9&location=missing"
        )[1]
        self.assertEqual(
            (missing["total"], missing["items"][0]["id"]),
            (1, missing_group),
        )
        combined = get_json(
            "/api/logical-photos?year=2026&month=9"
            "&location=located&favorite=true"
        )[1]
        self.assertEqual(
            (combined["total"], combined["items"][0]["id"]),
            (1, favorite_group),
        )
        self.assertEqual(
            get_json(
                "/api/logical-photos?year=2025&location=located"
            )[1]["total"],
            0,
        )

    def test_search_combines_with_year_and_pagination(self) -> None:
        groups = []
        for index in range(3):
            group, _photo = self.add_singleton(
                f"Peking-{index}.JPG", datetime(2026, 9, 5, 10, index, 0)
            )
            groups.append(group)
        self.add_singleton("Peking-old.JPG", datetime(2025, 1, 1, 10, 0, 0))

        filtered = get_json("/api/logical-photos?q=peking&year=2026")[1]
        self.assertEqual(filtered["total"], 3)
        self.assertEqual({item["id"] for item in filtered["items"]}, set(groups))
        first_page = get_json(
            "/api/logical-photos?q=peking&year=2026&page_size=2"
        )[1]
        second_page = get_json(
            "/api/logical-photos?q=peking&year=2026&page=2&page_size=2"
        )[1]
        self.assertEqual(
            (first_page["total"], first_page["pages"], len(first_page["items"])),
            (3, 2, 2),
        )
        self.assertEqual(len(second_page["items"]), 1)

    def test_search_and_date_filters_use_the_representative(self) -> None:
        jpg = self.add_photo("REP_NAME.JPG", datetime(2026, 9, 5, 10, 0, 0))
        raw = self.add_photo("HIDDEN_RAW.NEF", datetime(2025, 1, 1, 10, 0, 0))
        group = self.add_group(
            jpg, [(raw, "raw_original"), (jpg, "standard_image")]
        )
        self.assertEqual(get_json("/api/logical-photos?q=hidden_raw")[1]["total"], 0)
        self.assertEqual(get_json("/api/logical-photos?q=rep_name")[1]["total"], 1)
        self.assertEqual(
            get_json("/api/logical-photos?year=2026")[1]["total"], 1
        )
        self.assertEqual(get_json("/api/logical-photos?year=2025")[1]["total"], 0)
        self.assertEqual(
            get_json("/api/logical-photos?year=2026&month=9")[1]["items"][0]["id"],
            group,
        )

    def test_filtered_requests_are_read_only(self) -> None:
        place = self.create_place(city="北京")
        group, _photo = self.add_singleton(
            "DSC_4601.JPG", datetime(2026, 9, 5, 10, 0, 0)
        )
        self.add_assignment(group, place)
        before = self.counts()
        writes = []

        def record_sql(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
                writes.append(statement)

        event.listen(self.engine, "before_cursor_execute", record_sql)
        try:
            for path in (
                "/api/logical-photos?q=dsc",
                "/api/logical-photos?q=%E5%8C%97%E4%BA%AC",
                "/api/logical-photos?year=2026&month=9",
                "/api/logical-photos/calendar",
            ):
                self.assertEqual(get_json(path)[0], 200)
        finally:
            event.remove(self.engine, "before_cursor_execute", record_sql)
        self.assertEqual(writes, [])
        self.assertEqual(self.counts(), before)

    # ---------- Calendar ----------

    def test_calendar_counts_match_the_filtered_list(self) -> None:
        self.add_singleton("a.jpg", datetime(2026, 9, 5, 10, 0, 0))
        self.add_singleton("b.jpg", datetime(2026, 9, 5, 12, 0, 0))
        self.add_singleton("c.jpg", datetime(2026, 10, 1, 9, 0, 0))
        self.add_singleton("d.jpg", datetime(2025, 12, 31, 23, 0, 0))
        self.add_singleton("e.jpg", datetime(2025, 12, 31, 23, 30, 0))
        self.add_singleton("undated-1.jpg")
        self.add_singleton("undated-2.jpg")

        status, calendar = get_json("/api/logical-photos/calendar")
        self.assertEqual(status, 200)
        self.assertEqual(set(calendar), {"years", "unknown"})
        self.assertEqual(
            [year["year"] for year in calendar["years"]], [2026, 2025]
        )
        self.assertEqual(
            [
                (month["month"], month["count"])
                for month in calendar["years"][0]["months"]
            ],
            [(9, 2), (10, 1)],
        )
        self.assertEqual(calendar["years"][0]["count"], 3)
        self.assertEqual(
            [
                (month["month"], month["count"])
                for month in calendar["years"][1]["months"]
            ],
            [(12, 2)],
        )
        self.assertEqual(calendar["years"][1]["count"], 2)
        self.assertEqual(calendar["unknown"], 2)

        for year_entry in calendar["years"]:
            year_total = get_json(
                f"/api/logical-photos?year={year_entry['year']}"
            )[1]["total"]
            self.assertEqual(year_total, year_entry["count"])
            for month_entry in year_entry["months"]:
                month_total = get_json(
                    "/api/logical-photos"
                    f"?year={year_entry['year']}&month={month_entry['month']}"
                )[1]["total"]
                self.assertEqual(month_total, month_entry["count"])

        all_total = get_json("/api/logical-photos")[1]["total"]
        known_total = sum(
            year["count"] for year in calendar["years"]
        )
        self.assertEqual(all_total, known_total + calendar["unknown"])

    def test_calendar_empty_and_route_does_not_shadow_detail(self) -> None:
        status, calendar = get_json("/api/logical-photos/calendar")
        self.assertEqual(status, 200)
        self.assertEqual(calendar, {"years": [], "unknown": 0})

        status, body = get_json("/api/logical-photos/999")
        self.assertEqual(status, 404)
        self.assertEqual(body["detail"], "Logical Photo 不存在")

    # ---------- Search by album / trip names ----------

    def test_search_matches_album_names(self) -> None:
        album_group, _photo = self.add_singleton("album-photo.jpg")
        other_group, _other_photo = self.add_singleton("other.jpg")
        self.create_album("京都夜景精选", [album_group])
        self.create_album("Night Shots", [album_group])
        self.create_album("Unrelated album", [other_group])

        for query, expected in (
            ("京都夜景", {album_group}),
            ("精选", {album_group}),
            ("Night", {album_group}),
            ("night", {album_group}),
            ("shots", {album_group}),
        ):
            with self.subTest(query=query):
                body = get_json(
                    "/api/logical-photos?q=" + quote(query)
                )[1]
                self.assertEqual(body["total"], len(expected))
                self.assertEqual(
                    {item["id"] for item in body["items"]}, expected
                )

    def test_search_matches_trip_names(self) -> None:
        trip_group, _photo = self.add_singleton("trip-photo.jpg")
        other_group, _other_photo = self.add_singleton("other.jpg")
        self.create_trip("2026 关西旅行", [trip_group])
        self.create_trip("Unrelated trip", [other_group])

        for query, expected in (
            ("关西", {trip_group}),
            ("旅行", {trip_group}),
            ("2026 关西", {trip_group}),
            ("unrelated TRIP", {other_group}),
        ):
            with self.subTest(query=query):
                body = get_json(
                    "/api/logical-photos?q=" + quote(query)
                )[1]
                self.assertEqual(body["total"], len(expected))
                self.assertEqual(
                    {item["id"] for item in body["items"]}, expected
                )

    def test_search_album_and_trip_matches_never_duplicate_rows(self) -> None:
        group, _photo = self.add_singleton("travel-photo.jpg")
        place = self.create_place("Travel place", city="Travel city")
        self.add_assignment(group, place)
        self.create_album("Travel 2026", [group])
        self.create_album("Travel favorites", [group])
        self.create_trip("Travel trip", [group])

        status, body = get_json("/api/logical-photos?q=travel")
        self.assertEqual(status, 200)
        self.assertEqual(body["total"], 1)
        self.assertEqual(len(body["items"]), 1)
        self.assertEqual(body["items"][0]["id"], group)

    def test_search_album_and_trip_combines_with_filters(self) -> None:
        favorite_group, _a = self.add_singleton(
            "selected-1.jpg", datetime(2026, 9, 5, 10, 0, 0)
        )
        missing_group, _b = self.add_singleton(
            "selected-2.jpg", datetime(2026, 9, 6, 10, 0, 0)
        )
        old_group, _c = self.add_singleton(
            "selected-3.jpg", datetime(2025, 12, 31, 10, 0, 0)
        )
        place = self.create_place()
        self.add_assignment(favorite_group, place)
        self.add_assignment(old_group, place)
        send_json(
            "PUT",
            f"/api/logical-photos/{favorite_group}/favorite",
            {"favorite": True},
        )
        self.create_album("精选相册", [favorite_group, missing_group, old_group])
        self.create_trip("精选旅行", [favorite_group])

        query = "q=" + quote("精选")
        self.assertEqual(
            get_json(f"/api/logical-photos?{query}")[1]["total"], 3
        )
        self.assertEqual(
            get_json(f"/api/logical-photos?{query}&year=2026")[1]["total"], 2
        )
        self.assertEqual(
            get_json(
                f"/api/logical-photos?{query}&year=2026&month=9"
            )[1]["total"],
            2,
        )
        self.assertEqual(
            get_json(f"/api/logical-photos?{query}&year=2025")[1]["total"], 1
        )
        self.assertEqual(
            get_json(f"/api/logical-photos?{query}&favorite=true")[1]["total"],
            1,
        )
        self.assertEqual(
            get_json(
                f"/api/logical-photos?{query}&year=2026&month=9&location=missing"
            )[1]["total"],
            1,
        )
        self.assertEqual(
            get_json(
                f"/api/logical-photos?{query}&year=2026&month=9&location=located"
            )[1]["total"],
            1,
        )
        first_page = get_json(
            f"/api/logical-photos?{query}&page_size=2"
        )[1]
        second_page = get_json(
            f"/api/logical-photos?{query}&page=2&page_size=2"
        )[1]
        self.assertEqual(
            (first_page["total"], first_page["pages"], len(first_page["items"])),
            (3, 2, 2),
        )
        self.assertEqual(len(second_page["items"]), 1)

    def test_search_album_and_trip_no_match(self) -> None:
        group, _photo = self.add_singleton("plain.jpg")
        self.create_album("Some album", [group])
        self.create_trip("Some trip", [group])
        for query in ("no-such-name", "不存在的相册"):
            with self.subTest(query=query):
                body = get_json(
                    "/api/logical-photos?q=" + quote(query)
                )[1]
                self.assertEqual(
                    (body["total"], body["items"], body["pages"]),
                    (0, [], 0),
                )

    # ---------- Search by tag names ----------

    def test_search_matches_tag_names(self) -> None:
        tag_group, _photo = self.add_singleton("tagged-photo.jpg")
        _other_group, _other_photo = self.add_singleton("untagged.jpg")
        chinese_tag = self.create_tag("京都旅行")
        ascii_tag = self.create_tag("Travel Shots")
        self.link_tag(tag_group, chinese_tag)
        self.link_tag(tag_group, ascii_tag)

        for query in ("京都", "旅行", "Travel", "travel", "TRAVEL", "shots"):
            with self.subTest(query=query):
                body = get_json(
                    "/api/logical-photos?q=" + quote(query)
                )[1]
                self.assertEqual(body["total"], 1)
                self.assertEqual(
                    {item["id"] for item in body["items"]}, {tag_group}
                )

        self.assertEqual(
            get_json("/api/logical-photos?q=" + quote("没有这个标签"))[1][
                "total"
            ],
            0,
        )

    def test_search_tag_matches_do_not_duplicate_and_combine(self) -> None:
        recent, _a = self.add_singleton(
            "recent-tag.jpg", datetime(2026, 9, 5, 10, 0, 0)
        )
        older, _b = self.add_singleton(
            "older-tag.jpg", datetime(2025, 1, 1, 10, 0, 0)
        )
        shared_tag = self.create_tag("精选")
        extra_tag = self.create_tag("精选旅行")
        self.link_tag(recent, shared_tag)
        self.link_tag(recent, extra_tag)
        self.link_tag(older, shared_tag)

        query = "q=" + quote("精选")
        status, body = get_json(f"/api/logical-photos?{query}")
        self.assertEqual(status, 200)
        self.assertEqual(body["total"], 2)
        self.assertEqual(
            {item["id"] for item in body["items"]}, {recent, older}
        )
        self.assertEqual(len(body["items"]), 2)

        self.assertEqual(
            get_json(f"/api/logical-photos?{query}&year=2026")[1]["total"], 1
        )
        self.assertEqual(
            get_json(
                f"/api/logical-photos?{query}&year=2026&month=9"
            )[1]["total"],
            1,
        )
        self.assertEqual(
            get_json(f"/api/logical-photos?{query}&tag_id={extra_tag}")[1][
                "total"
            ],
            1,
        )
        first_page = get_json(f"/api/logical-photos?{query}&page_size=1")[1]
        second_page = get_json(
            f"/api/logical-photos?{query}&page=2&page_size=1"
        )[1]
        self.assertEqual(
            (first_page["total"], first_page["pages"], len(first_page["items"])),
            (2, 2, 1),
        )
        self.assertEqual(len(second_page["items"]), 1)

if __name__ == "__main__":
    unittest.main()
