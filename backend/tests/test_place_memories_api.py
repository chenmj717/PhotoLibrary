"""Place memories and favorite filtering for place photo lists."""

import json
import tempfile
import unittest
from pathlib import Path

from sqlalchemy import create_engine, delete, event, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, _enable_sqlite_foreign_keys, get_db
from app.main import app
from app.models import (
    LogicalPhoto,
    LogicalPhotoLocation,
    LogicalPhotoMember,
    Photo,
    Place,
    PlaceMemory,
)
from test_photos_api import get_json, request


MEMORY_KEYS = {
    "place_id",
    "emoji",
    "note",
    "cover_logical_photo_id",
    "cover_thumbnail_url",
    "representative_photo_ids",
    "representative_photos",
    "custom_image_url",
    "updated_at",
}


def send_json(method: str, path: str, payload=None) -> tuple:
    body = json.dumps(payload).encode("utf-8") if payload is not None else b""
    status, _headers, response_body = request(path, method=method, body=body)
    return status, (json.loads(response_body) if response_body else {})


class PlaceMemoryApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        database_path = Path(self.temporary_dir.name) / "place memory.db"
        self.engine = create_engine(
            URL.create("sqlite+pysqlite", database=str(database_path))
        )
        event.listen(self.engine, "connect", _enable_sqlite_foreign_keys)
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

    def add_place(self, name: str) -> int:
        with self.SessionLocal() as session:
            place = Place(name=name)
            session.add(place)
            session.commit()
            return place.id

    def add_logical(
        self,
        place_id=None,
        favorite: bool = False,
        thumbnail: bool = False,
    ) -> tuple:
        self.serial += 1
        name = f"照片-{self.serial}.JPG"
        with self.SessionLocal() as session:
            photo = Photo(
                file_path=f"C:\\test-sources\\{name}",
                file_name=name,
                extension=".jpg",
                file_size=1,
                favorite=favorite,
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
            if place_id is not None:
                session.add(
                    LogicalPhotoLocation(
                        logical_photo_id=logical_photo.id,
                        place_id=place_id,
                        source="manual",
                        confidence=1.0,
                        confirmed=True,
                        manual_override=True,
                    )
                )
            session.commit()
            return logical_photo.id, photo.id

    def get_memory(self, place_id: int) -> tuple:
        return get_json(f"/api/places/{place_id}/memory")

    def put_memory(self, place_id: int, payload: dict) -> tuple:
        return send_json("PUT", f"/api/places/{place_id}/memory", payload)

    # ---------- memory CRUD ----------

    def test_memory_defaults_upsert_and_clear(self) -> None:
        place = self.add_place("Kyoto")
        cover, _photo = self.add_logical(place, thumbnail=True)
        status, body = self.get_memory(place)
        self.assertEqual(status, 200)
        self.assertEqual(set(body), MEMORY_KEYS)
        self.assertEqual(
            body,
            {
                "place_id": place,
                "emoji": None,
                "note": None,
                "cover_logical_photo_id": None,
                "cover_thumbnail_url": None,
                "representative_photo_ids": [],
                "representative_photos": [],
                "custom_image_url": None,
                "updated_at": None,
            },
        )

        status, body = self.put_memory(
            place,
            {"emoji": "🏯", "note": "清水寺的秋天", "cover_logical_photo_id": cover},
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["emoji"], "🏯")
        self.assertEqual(body["note"], "清水寺的秋天")
        self.assertEqual(body["cover_logical_photo_id"], cover)
        self.assertEqual(
            body["cover_thumbnail_url"],
            f"/api/photos/{_photo}/thumbnail",
        )
        self.assertIsNotNone(body["updated_at"])
        self.assertEqual(self.get_memory(place)[1], body)

        status, body = self.put_memory(place, {"note": None})
        self.assertEqual(status, 200)
        self.assertIsNone(body["note"])
        self.assertEqual(body["emoji"], "🏯")
        self.assertEqual(body["cover_logical_photo_id"], cover)

        status, body = self.put_memory(
            place, {"emoji": None, "cover_logical_photo_id": None}
        )
        self.assertEqual(status, 200)
        self.assertIsNone(body["emoji"])
        self.assertIsNone(body["cover_logical_photo_id"])
        self.assertIsNone(body["cover_thumbnail_url"])

    def test_missing_thumbnail_still_returns_cover_id(self) -> None:
        place = self.add_place("Nara")
        cover, _photo = self.add_logical(place, thumbnail=False)
        status, body = self.put_memory(
            place, {"cover_logical_photo_id": cover}
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["cover_logical_photo_id"], cover)
        self.assertIsNone(body["cover_thumbnail_url"])

    def test_invalid_place_and_invalid_cover(self) -> None:
        status, body = self.get_memory(999999)
        self.assertEqual(status, 404)
        self.assertEqual(body["detail"], "Place 不存在")
        status, _body = self.put_memory(999999, {"emoji": "X"})
        self.assertEqual(status, 404)

        place = self.add_place("Kyoto")
        other = self.add_place("Osaka")
        other_cover, _ = self.add_logical(other)
        unassigned, _ = self.add_logical()
        for cover_id in (other_cover, unassigned, 999999):
            with self.subTest(cover_id=cover_id):
                status, body = self.put_memory(
                    place, {"cover_logical_photo_id": cover_id}
                )
                self.assertEqual(status, 422)
                self.assertIn("不属于该地点", body["detail"])
        self.assertEqual(self.get_memory(place)[1]["cover_logical_photo_id"], None)

    def test_memory_field_lengths_are_validated(self) -> None:
        place = self.add_place("Kyoto")
        self.assertEqual(
            self.put_memory(place, {"emoji": "x" * 17})[0], 422
        )
        self.assertEqual(
            self.put_memory(place, {"note": "x" * 501})[0], 422
        )
        self.assertEqual(
            self.put_memory(place, {"cover_logical_photo_id": 0})[0], 422
        )

    def test_bulk_memories_returns_existing_in_request_order(self) -> None:
        first = self.add_place("Kyoto")
        missing = self.add_place("Nara")  # exists, but has no memory row
        third = self.add_place("Osaka")
        cover, photo_id = self.add_logical(first, thumbnail=True)
        self.put_memory(
            first, {"emoji": "⛩️", "note": "first", "cover_logical_photo_id": cover}
        )
        self.put_memory(third, {"note": "third"})

        status, body = get_json(
            f"/api/place-memories?place_ids={third},{missing},{first}"
        )
        self.assertEqual(status, 200)
        self.assertEqual([item["place_id"] for item in body["items"]], [third, first])
        self.assertEqual(set(body["items"][0]), MEMORY_KEYS)
        self.assertEqual(body["items"][0]["note"], "third")
        self.assertEqual(body["items"][1]["emoji"], "⛩️")
        self.assertEqual(
            body["items"][1]["cover_thumbnail_url"],
            f"/api/photos/{photo_id}/thumbnail",
        )

        status, body = get_json("/api/place-memories?place_ids=999999")
        self.assertEqual((status, body), (200, {"items": []}))

    def test_bulk_memories_validation_and_limit(self) -> None:
        for query in (
            "/api/place-memories",
            "/api/place-memories?place_ids=",
            "/api/place-memories?place_ids=abc",
            "/api/place-memories?place_ids=0",
            "/api/place-memories?place_ids=-1",
            "/api/place-memories?place_ids=1,x",
        ):
            with self.subTest(query=query):
                self.assertEqual(get_json(query)[0], 422)

        place = self.add_place("Kyoto")
        self.put_memory(place, {"note": "kept"})
        too_many = ",".join(str(index + 1) for index in range(101))
        self.assertEqual(
            get_json(f"/api/place-memories?place_ids={too_many}")[0], 422
        )
        exactly_100 = ",".join(str(index + 1) for index in range(100))
        status, body = get_json(
            f"/api/place-memories?place_ids={exactly_100}"
        )
        self.assertEqual(status, 200)
        self.assertEqual([item["place_id"] for item in body["items"]], [place])

    def test_place_and_cover_cascades_remove_memories(self) -> None:
        place = self.add_place("Kyoto")
        cover, _photo = self.add_logical(place, thumbnail=True)
        self.put_memory(place, {"note": "x", "cover_logical_photo_id": cover})
        with self.SessionLocal() as session:
            location = session.scalar(
                select(LogicalPhotoLocation).where(
                    LogicalPhotoLocation.place_id == place
                )
            )
            session.delete(location)
            session.commit()
            session.delete(session.get(Place, place))
            session.commit()
        with self.SessionLocal() as session:
            self.assertIsNone(session.get(PlaceMemory, place))

        second_place = self.add_place("Osaka")
        cover_two, _ = self.add_logical(second_place, thumbnail=True)
        self.put_memory(
            second_place, {"cover_logical_photo_id": cover_two}
        )
        with self.SessionLocal() as session:
            session.execute(
                delete(LogicalPhotoLocation).where(
                    LogicalPhotoLocation.place_id == second_place
                )
            )
            session.execute(
                delete(LogicalPhotoMember).where(
                    LogicalPhotoMember.logical_photo_id == cover_two
                )
            )
            session.delete(session.get(LogicalPhoto, cover_two))
            session.commit()
        with self.SessionLocal() as session:
            self.assertIsNone(session.get(PlaceMemory, second_place))
            self.assertIsNone(session.get(LogicalPhoto, cover_two))
            self.assertIsNotNone(session.get(Photo, cover_two))

    # ---------- favorite filtering on place photos ----------

    def test_place_photos_favorite_filter_keeps_pagination_and_counts(self) -> None:
        place = self.add_place("Kyoto")
        other = self.add_place("Osaka")
        first, _ = self.add_logical(place, favorite=True)
        second, _ = self.add_logical(place, favorite=False)
        third, _ = self.add_logical(place, favorite=True)
        self.add_logical(other, favorite=True)

        status, body = get_json(f"/api/places/{place}/logical-photos")
        self.assertEqual(status, 200)
        self.assertEqual(body["total"], 3)
        self.assertEqual(
            {item["id"] for item in body["items"]}, {first, second, third}
        )

        status, body = get_json(
            f"/api/places/{place}/logical-photos?favorite=true"
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["total"], 2)
        self.assertEqual({item["id"] for item in body["items"]}, {first, third})
        self.assertTrue(
            all(item["representative"]["favorite"] for item in body["items"])
        )

        status, body = get_json(
            f"/api/places/{place}/logical-photos?favorite=false"
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["total"], 1)
        self.assertEqual([item["id"] for item in body["items"]], [second])

        status, body = get_json(
            f"/api/places/{place}/logical-photos?favorite=true"
            "&page_size=1&page=2"
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            (body["total"], body["page"], body["page_size"], body["pages"]),
            (2, 2, 1, 2),
        )
        self.assertEqual(len(body["items"]), 1)

        self.assertEqual(
            get_json(
                f"/api/places/{place}/logical-photos?favorite=notabool"
            )[0],
            422,
        )


if __name__ == "__main__":
    unittest.main()
