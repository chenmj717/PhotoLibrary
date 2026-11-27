"""Album CRUD, cover and membership API behavior against an isolated database."""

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
from app.models.album import Album, AlbumPhoto
from app.models.logical_photo import LogicalPhoto, LogicalPhotoMember
from app.models.photo import Photo
from test_photos_api import get_json, request


ALBUM_ITEM_KEYS = {
    "id",
    "name",
    "description",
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


class AlbumsApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        database_path = Path(self.temporary_dir.name) / "相册 api.db"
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

    def create_album(self, payload: dict) -> tuple:
        return send_json("POST", "/api/albums", payload)

    def add_photos(self, album_id: int, ids: list) -> tuple:
        return send_json(
            "POST", f"/api/albums/{album_id}/photos", {"logical_photo_ids": ids}
        )

    def album_row(self, album_id: int):
        with self.SessionLocal() as session:
            return session.get(Album, album_id)

    def membership_count(self) -> int:
        with self.SessionLocal() as session:
            return session.scalar(select(func.count()).select_from(AlbumPhoto)) or 0

    def count(self, model) -> int:
        with self.SessionLocal() as session:
            return session.scalar(select(func.count()).select_from(model)) or 0

    def snapshot_counts(self) -> tuple:
        return (
            self.count(Album),
            self.count(AlbumPhoto),
            self.count(Photo),
            self.count(LogicalPhoto),
            self.count(LogicalPhotoMember),
        )

    # ---------- list / create ----------

    def test_empty_list_has_page_shape(self) -> None:
        status, body = get_json("/api/albums")
        self.assertEqual(status, 200)
        self.assertEqual(
            body,
            {"items": [], "page": 1, "page_size": 50, "total": 0, "pages": 0},
        )

    def test_create_album_returns_item_with_null_cover(self) -> None:
        status, body = self.create_album({"name": "  京都精选  "})
        self.assertEqual(status, 200)
        self.assertEqual(set(body), ALBUM_ITEM_KEYS)
        self.assertIsInstance(body["id"], int)
        self.assertEqual(
            (body["name"], body["description"], body["photo_count"], body["cover"]),
            ("京都精选", None, 0, None),
        )
        self.assertIn("T", body["created_at"])
        self.assertIn("T", body["updated_at"])
        stored = self.album_row(body["id"])
        self.assertEqual(stored.name, "京都精选")

    def test_create_allows_duplicate_names_and_descriptions(self) -> None:
        first = self.create_album(
            {"name": "Meine Fotos", "description": "  Night shots  "}
        )[1]
        second = self.create_album(
            {"name": "Meine Fotos", "description": None}
        )[1]
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual((first["name"], second["name"]), ("Meine Fotos", "Meine Fotos"))
        self.assertEqual(first["description"], "Night shots")
        self.assertIsNone(second["description"])
        listed = get_json("/api/albums")[1]
        self.assertEqual((listed["total"], len(listed["items"])), (2, 2))

    def test_create_validation_is_422_and_writes_nothing(self) -> None:
        invalid_payloads = (
            {},
            {"name": ""},
            {"name": "   "},
            {"name": None},
            {"name": "x" * 201},
            {"name": 123},
            {"name": "Okay", "description": 42},
        )
        for payload in invalid_payloads:
            with self.subTest(payload=str(payload)[:60]):
                self.assertEqual(self.create_album(payload)[0], 422)
        self.assertEqual(self.count(Album), 0)

    def test_name_limit_is_measured_after_trimming(self) -> None:
        accepted = self.create_album({"name": "  " + "x" * 200 + "  "})[0]
        self.assertEqual(accepted, 200)
        rejected = self.create_album({"name": "  " + "x" * 201 + "  "})[0]
        self.assertEqual(rejected, 422)

    def test_list_order_is_created_at_desc_then_id_desc(self) -> None:
        ids = [self.create_album({"name": name})[1]["id"] for name in ("A", "B", "C")]
        with self.SessionLocal() as session:
            session.get(Album, ids[0]).created_at = datetime(2026, 1, 1)
            session.get(Album, ids[1]).created_at = datetime(2026, 3, 1)
            session.get(Album, ids[2]).created_at = datetime(2026, 3, 1)
            session.commit()
        listed = get_json("/api/albums")[1]
        self.assertEqual(
            [item["id"] for item in listed["items"]], [ids[2], ids[1], ids[0]]
        )

    def test_list_pagination_and_validation(self) -> None:
        for name in ("一", "二", "三"):
            self.create_album({"name": name})
        first = get_json("/api/albums?page_size=2")[1]
        second = get_json("/api/albums?page=2&page_size=2")[1]
        beyond = get_json("/api/albums?page=9&page_size=2")[1]
        self.assertEqual((first["total"], first["pages"], len(first["items"])), (3, 2, 2))
        self.assertEqual((second["page"], len(second["items"])), (2, 1))
        self.assertEqual((beyond["items"], beyond["total"], beyond["pages"]), ([], 3, 2))
        self.assertTrue(
            set(item["id"] for item in first["items"]).isdisjoint(
                item["id"] for item in second["items"]
            )
        )
        for query in ("page=0", "page_size=0", "page_size=201"):
            with self.subTest(query=query):
                self.assertEqual(get_json(f"/api/albums?{query}")[0], 422)

    # ---------- detail / patch ----------

    def test_get_detail_and_unknown_album_404(self) -> None:
        created = self.create_album({"name": "Album"})[1]
        status, body = get_json(f"/api/albums/{created['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(body["id"], created["id"])
        self.assertEqual(set(body), ALBUM_ITEM_KEYS)
        status, body = get_json("/api/albums/999999")
        self.assertEqual(status, 404)
        self.assertIn("detail", body)

    def test_patch_partial_updates_and_empty_body(self) -> None:
        created = self.create_album(
            {"name": "Old name", "description": "Old description"}
        )[1]
        status, body = send_json(
            "PATCH", f"/api/albums/{created['id']}", {"name": "  New name  "}
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            (body["name"], body["description"]), ("New name", "Old description")
        )
        status, body = send_json(
            "PATCH", f"/api/albums/{created['id']}", {"description": None}
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["name"], "New name")
        self.assertIsNone(body["description"])
        status, body = send_json("PATCH", f"/api/albums/{created['id']}", {})
        self.assertEqual(status, 200)
        self.assertEqual((body["name"], body["description"]), ("New name", None))
        self.assertEqual(
            send_json("PATCH", "/api/albums/999999", {"name": "x"})[0], 404
        )

    def test_patch_validation_is_422(self) -> None:
        created = self.create_album({"name": "Album"})[1]
        for payload in (
            {"name": None},
            {"name": "   "},
            {"name": ""},
            {"name": "x" * 201},
            {"description": 42},
            {"cover_logical_photo_id": 0},
            {"cover_logical_photo_id": -1},
            {"cover_logical_photo_id": "abc"},
        ):
            with self.subTest(payload=str(payload)[:60]):
                self.assertEqual(
                    send_json(
                        "PATCH", f"/api/albums/{created['id']}", payload
                    )[0],
                    422,
                )
        still = get_json(f"/api/albums/{created['id']}")[1]
        self.assertEqual(still["name"], "Album")

    # ---------- cover ----------

    def test_cover_falls_back_to_first_photo_in_shared_order(self) -> None:
        old = self.add_logical_photo(capture_time=datetime(2020, 1, 1))
        latest = self.add_logical_photo(capture_time=datetime(2026, 1, 1))
        undated = self.add_logical_photo()
        album = self.create_album({"name": "Covers"})[1]
        self.add_photos(album["id"], [old, latest, undated])

        listed = get_json(f"/api/albums/{album['id']}")[1]
        self.assertIsNotNone(listed["cover"])
        self.assertEqual(listed["cover"]["id"], latest)
        self.assertEqual(set(listed["cover"]), LOGICAL_ITEM_KEYS)
        global_first = get_json("/api/logical-photos")[1]["items"][0]
        self.assertEqual(listed["cover"], global_first)

        ordered = get_json(f"/api/albums/{album['id']}/logical-photos")[1]["items"]
        self.assertEqual(listed["cover"], ordered[0])

    def test_explicit_cover_must_be_a_current_member(self) -> None:
        first = self.add_logical_photo(capture_time=datetime(2026, 2, 1))
        second = self.add_logical_photo(capture_time=datetime(2026, 1, 1))
        outsider = self.add_logical_photo()
        album = self.create_album({"name": "Cover album"})[1]
        self.add_photos(album["id"], [first, second])

        status, body = send_json(
            "PATCH",
            f"/api/albums/{album['id']}",
            {"cover_logical_photo_id": second},
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["cover"]["id"], second)
        self.assertEqual(get_json(f"/api/albums/{album['id']}")[1]["cover"]["id"], second)

        for cover_id in (outsider, 999999):
            with self.subTest(cover_id=cover_id):
                status, body = send_json(
                    "PATCH",
                    f"/api/albums/{album['id']}",
                    {"cover_logical_photo_id": cover_id},
                )
                self.assertEqual(status, 422)
                self.assertIn("detail", body)
        self.assertEqual(get_json(f"/api/albums/{album['id']}")[1]["cover"]["id"], second)

        status, body = send_json(
            "PATCH", f"/api/albums/{album['id']}", {"cover_logical_photo_id": None}
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["cover"]["id"], first)

    def test_cover_falls_back_after_cover_photo_is_removed(self) -> None:
        newest = self.add_logical_photo(capture_time=datetime(2026, 5, 1))
        older = self.add_logical_photo(capture_time=datetime(2025, 5, 1))
        album = self.create_album({"name": "Removable cover"})[1]
        self.add_photos(album["id"], [newest, older])
        send_json(
            "PATCH",
            f"/api/albums/{album['id']}",
            {"cover_logical_photo_id": newest},
        )
        status, body = send_json(
            "DELETE", f"/api/albums/{album['id']}/photos/{newest}"
        )
        self.assertEqual((status, body), (200, {"removed": True}))
        self.assertEqual(
            self.album_row(album["id"]).cover_logical_photo_id, newest
        )
        detail = get_json(f"/api/albums/{album['id']}")[1]
        self.assertEqual(detail["cover"]["id"], older)
        self.assertEqual(detail["photo_count"], 1)

    # ---------- membership ----------

    def test_add_photos_is_idempotent_and_dedupes(self) -> None:
        ids = [self.add_logical_photo() for _ in range(3)]
        album = self.create_album({"name": "Members"})[1]
        status, body = self.add_photos(album["id"], [ids[0], ids[1], ids[0], ids[0]])
        self.assertEqual(status, 200)
        self.assertEqual(body, {"added": 2, "already_present": 0})
        status, body = self.add_photos(album["id"], [ids[0], ids[1], ids[2]])
        self.assertEqual(status, 200)
        self.assertEqual(body, {"added": 1, "already_present": 2})
        detail = get_json(f"/api/albums/{album['id']}")[1]
        self.assertEqual(detail["photo_count"], 3)
        self.assertEqual(self.membership_count(), 3)

    def test_add_photos_unknown_photo_is_404_without_partial_writes(self) -> None:
        valid = self.add_logical_photo()
        album = self.create_album({"name": "Atomic add"})[1]
        status, body = self.add_photos(album["id"], [valid, 999999])
        self.assertEqual(status, 404)
        self.assertIn("detail", body)
        self.assertEqual(self.membership_count(), 0)
        self.assertEqual(get_json(f"/api/albums/{album['id']}")[1]["photo_count"], 0)
        self.assertEqual(self.add_photos(album["id"], [valid])[1], {"added": 1, "already_present": 0})

    def test_add_photos_validation_and_unknown_album(self) -> None:
        album = self.create_album({"name": "Validated add"})[1]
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
                        "POST", f"/api/albums/{album['id']}/photos", payload
                    )[0],
                    422,
                )
        self.assertEqual(self.membership_count(), 0)
        self.assertEqual(
            send_json(
                "POST", "/api/albums/999999/photos",
                {"logical_photo_ids": [1]},
            )[0],
            404,
        )

    def test_remove_photo_is_idempotent_and_album_checked(self) -> None:
        member = self.add_logical_photo()
        outsider = self.add_logical_photo()
        album = self.create_album({"name": "Removals"})[1]
        self.add_photos(album["id"], [member])
        self.assertEqual(
            send_json("DELETE", f"/api/albums/{album['id']}/photos/{member}"),
            (200, {"removed": True}),
        )
        self.assertEqual(
            send_json("DELETE", f"/api/albums/{album['id']}/photos/{member}"),
            (200, {"removed": False}),
        )
        self.assertEqual(
            send_json("DELETE", f"/api/albums/{album['id']}/photos/{outsider}"),
            (200, {"removed": False}),
        )
        self.assertEqual(
            send_json("DELETE", "/api/albums/999999/photos/1")[0], 404
        )

    # ---------- album logical photos ----------

    def test_album_logical_photos_page_shape_order_and_pagination(self) -> None:
        times = [datetime(2025, 1, 1), None, datetime(2026, 1, 1), datetime(2026, 1, 1)]
        ids = []
        for capture_time in times:
            logical_photo_id = self.add_logical_photo(capture_time=capture_time)
            ids.append(logical_photo_id)
        album = self.create_album({"name": "Ordered"})[1]
        self.add_photos(album["id"], ids)

        first = get_json(f"/api/albums/{album['id']}/logical-photos?page_size=2")[1]
        second = get_json(
            f"/api/albums/{album['id']}/logical-photos?page=2&page_size=2"
        )[1]
        beyond = get_json(
            f"/api/albums/{album['id']}/logical-photos?page=9&page_size=2"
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

    def test_album_logical_photos_unknown_album_and_validation(self) -> None:
        self.assertEqual(
            get_json("/api/albums/999999/logical-photos")[0], 404
        )
        album = self.create_album({"name": "Empty"})[1]
        status, body = get_json(f"/api/albums/{album['id']}/logical-photos")
        self.assertEqual(status, 200)
        self.assertEqual(
            body,
            {"items": [], "page": 1, "page_size": 50, "total": 0, "pages": 0},
        )
        for query in ("page=0", "page_size=0", "page_size=201"):
            with self.subTest(query=query):
                self.assertEqual(
                    get_json(
                        f"/api/albums/{album['id']}/logical-photos?{query}"
                    )[0],
                    422,
                )

    # ---------- delete ----------

    def test_delete_album_removes_memberships_and_404_after(self) -> None:
        photos = [self.add_logical_photo() for _ in range(2)]
        doomed = self.create_album({"name": "Doomed"})[1]
        survivor = self.create_album({"name": "Survivor"})[1]
        self.add_photos(doomed["id"], photos)
        self.add_photos(survivor["id"], [photos[0]])

        status, body = send_json("DELETE", f"/api/albums/{doomed['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(body, {"deleted": True, "id": doomed["id"]})
        self.assertEqual(get_json(f"/api/albums/{doomed['id']}")[0], 404)
        self.assertEqual(
            send_json("DELETE", f"/api/albums/{doomed['id']}")[0], 404
        )
        self.assertEqual(self.count(Album), 1)
        self.assertEqual(self.membership_count(), 1)
        survivor_detail = get_json(f"/api/albums/{survivor['id']}")[1]
        self.assertEqual(survivor_detail["photo_count"], 1)
        self.assertEqual(survivor_detail["cover"]["id"], photos[0])
        listed = get_json("/api/albums")[1]
        self.assertEqual((listed["total"], len(listed["items"])), (1, 1))

    def test_delete_photos_stay_in_library(self) -> None:
        logical_photo_id = self.add_logical_photo()
        album = self.create_album({"name": "Doomed"})[1]
        self.add_photos(album["id"], [logical_photo_id])
        send_json("DELETE", f"/api/albums/{album['id']}")
        self.assertEqual(self.count(LogicalPhoto), 1)
        self.assertEqual(self.count(Photo), 1)
        self.assertEqual(get_json(f"/api/logical-photos/{logical_photo_id}")[0], 200)

    # ---------- dev CORS ----------

    def test_frontend_patch_preflight_allows_patch(self) -> None:
        status, headers, _body = request(
            "/api/albums/1",
            method="OPTIONS",
            origin="http://localhost:5173",
            extra_headers=((b"access-control-request-method", b"PATCH"),),
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            headers.get("access-control-allow-origin"), "http://localhost:5173"
        )
        self.assertIn("PATCH", headers.get("access-control-allow-methods", ""))

    # ---------- read-only listing ----------

    def test_listing_is_read_only(self) -> None:
        logical_photo_id = self.add_logical_photo()
        album = self.create_album({"name": "Read only"})[1]
        self.add_photos(album["id"], [logical_photo_id])
        before = self.snapshot_counts()
        writes = []

        def record_sql(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
                writes.append(statement)

        event.listen(self.engine, "before_cursor_execute", record_sql)
        try:
            for path in (
                "/api/albums",
                f"/api/albums/{album['id']}",
                f"/api/albums/{album['id']}/logical-photos",
            ):
                self.assertEqual(get_json(path)[0], 200)
        finally:
            event.remove(self.engine, "before_cursor_execute", record_sql)
        self.assertEqual(writes, [])
        self.assertEqual(self.snapshot_counts(), before)


if __name__ == "__main__":
    unittest.main()
