"""Explicit user location write API behavior against an isolated database."""

import json
import tempfile
import unittest
from pathlib import Path

from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.main import app
from app.models import LogicalPhoto, LogicalPhotoLocation, LogicalPhotoMember, Photo, Place
from app.services.location_assignments import save_auto_location
from test_photos_api import get_json, request


def send_json(method: str, path: str, payload: dict = None) -> tuple:
    body = json.dumps(payload).encode("utf-8") if payload is not None else b""
    status, _headers, response_body = request(path, method=method, body=body)
    return status, (json.loads(response_body) if response_body else {})


class LocationWriteApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        database_path = Path(self.temporary_dir.name) / "地点写入 api.db"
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

    def add_logical_photo(self) -> int:
        self.serial += 1
        name = f"照片-{self.serial}.JPG"
        with self.SessionLocal() as session:
            photo = Photo(
                file_path=f"C:\\test-sources\\{name}",
                file_name=name,
                extension=".jpg",
                file_size=1,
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

    def create_place(self, name: str = "Fushimi Inari Taisha", **fields: object) -> int:
        _status, body = send_json(
            "POST", "/api/places", {"name": name, **fields}
        )
        return body["place"]["id"]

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

    # ---------- PUT manual assignment ----------

    def test_put_creates_manual_assignment(self) -> None:
        logical_photo_id = self.add_logical_photo()
        place_id = self.create_place()
        status, body = send_json(
            "PUT",
            f"/api/logical-photos/{logical_photo_id}/location",
            {"place_id": place_id},
        )
        self.assertEqual(status, 200)
        self.assertIsNone(body["auto"])
        self.assertIsNotNone(body["user"])
        self.assertEqual(body["user"]["layer"], "user")
        self.assertEqual(body["user"]["source"], "manual")
        self.assertEqual(body["user"]["confidence"], 1.0)
        self.assertTrue(body["user"]["confirmed"])
        self.assertTrue(body["user"]["manual_override"])
        self.assertEqual(body["user"]["place"]["id"], place_id)
        self.assertEqual(body["effective"], body["user"])

        stored = self.assignment(logical_photo_id)
        self.assertEqual(
            (stored.place_id, stored.source, stored.confidence,
             stored.confirmed, stored.manual_override),
            (place_id, "manual", 1.0, True, True),
        )

    def test_put_overrides_automatic_suggestion(self) -> None:
        logical_photo_id = self.add_logical_photo()
        automatic_place = self.create_place("Automatic place")
        manual_place = self.create_place("Manual place")
        self.add_assignment(logical_photo_id, automatic_place)
        status, body = send_json(
            "PUT",
            f"/api/logical-photos/{logical_photo_id}/location",
            {"place_id": manual_place},
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["user"]["place"]["id"], manual_place)
        self.assertEqual(body["user"]["source"], "manual")
        with self.SessionLocal() as session:
            assignments = session.scalars(select(LogicalPhotoLocation)).all()
        self.assertEqual(len(assignments), 1)
        self.assertEqual(assignments[0].place_id, manual_place)

    def test_put_overrides_previous_manual_place(self) -> None:
        logical_photo_id = self.add_logical_photo()
        first = self.create_place("First")
        second = self.create_place("Second")
        for place_id, expected in ((first, first), (second, second)):
            status, body = send_json(
                "PUT",
                f"/api/logical-photos/{logical_photo_id}/location",
                {"place_id": place_id},
            )
            self.assertEqual(status, 200)
            self.assertEqual(body["user"]["place"]["id"], expected)

    def test_put_is_idempotent(self) -> None:
        logical_photo_id = self.add_logical_photo()
        place_id = self.create_place()
        first = send_json(
            "PUT",
            f"/api/logical-photos/{logical_photo_id}/location",
            {"place_id": place_id},
        )
        second = send_json(
            "PUT",
            f"/api/logical-photos/{logical_photo_id}/location",
            {"place_id": place_id},
        )
        self.assertEqual((first[0], second[0]), (200, 200))
        self.assertEqual(first[1], second[1])
        with self.SessionLocal() as session:
            self.assertEqual(
                session.scalar(select(func.count()).select_from(LogicalPhotoLocation)),
                1,
            )

    def test_put_validation_and_missing_entities(self) -> None:
        logical_photo_id = self.add_logical_photo()
        place_id = self.create_place()
        self.assertEqual(
            send_json(
                "PUT", "/api/logical-photos/999999/location", {"place_id": place_id}
            )[0],
            404,
        )
        self.assertEqual(
            send_json(
                "PUT",
                f"/api/logical-photos/{logical_photo_id}/location",
                {"place_id": 999999},
            )[0],
            404,
        )
        for payload in ({}, {"place_id": 0}, {"place_id": -1}, {"place_id": "abc"}):
            with self.subTest(payload=payload):
                self.assertEqual(
                    send_json(
                        "PUT",
                        f"/api/logical-photos/{logical_photo_id}/location",
                        payload,
                    )[0],
                    422,
                )
        self.assertIsNone(self.assignment(logical_photo_id))

    def test_put_is_reflected_by_get_location(self) -> None:
        logical_photo_id = self.add_logical_photo()
        place_id = self.create_place()
        send_json(
            "PUT",
            f"/api/logical-photos/{logical_photo_id}/location",
            {"place_id": place_id},
        )
        status, body = get_json(f"/api/logical-photos/{logical_photo_id}/location")
        self.assertEqual(status, 200)
        self.assertEqual(body["user"]["place"]["id"], place_id)
        self.assertEqual(body["effective"]["layer"], "user")

    # ---------- confirm ----------

    def test_confirm_requires_existing_suggestion(self) -> None:
        logical_photo_id = self.add_logical_photo()
        status, body = send_json(
            "POST", f"/api/logical-photos/{logical_photo_id}/location/confirm"
        )
        self.assertEqual(status, 409)
        self.assertIn("detail", body)
        self.assertIsNone(self.assignment(logical_photo_id))

    def test_confirm_automatic_suggestion(self) -> None:
        logical_photo_id = self.add_logical_photo()
        place_id = self.create_place()
        self.add_assignment(logical_photo_id, place_id, source="reverse_geocode", confidence=0.7)
        status, body = send_json(
            "POST", f"/api/logical-photos/{logical_photo_id}/location/confirm"
        )
        self.assertEqual(status, 200)
        self.assertIsNone(body["auto"])
        self.assertIsNotNone(body["user"])
        self.assertTrue(body["user"]["confirmed"])
        self.assertFalse(body["user"]["manual_override"])
        self.assertEqual(body["user"]["source"], "reverse_geocode")
        self.assertEqual(body["user"]["confidence"], 0.7)
        self.assertEqual(body["user"]["place"]["id"], place_id)

    def test_confirm_time_context_suggestion(self) -> None:
        logical_photo_id = self.add_logical_photo()
        place_id = self.create_place()
        self.add_assignment(
            logical_photo_id, place_id, source="time_context", confidence=0.6
        )
        status, body = send_json(
            "POST", f"/api/logical-photos/{logical_photo_id}/location/confirm"
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["user"]["source"], "time_context")
        self.assertTrue(body["user"]["confirmed"])

    def test_confirm_is_idempotent(self) -> None:
        logical_photo_id = self.add_logical_photo()
        self.add_assignment(logical_photo_id, self.create_place())
        first = send_json(
            "POST", f"/api/logical-photos/{logical_photo_id}/location/confirm"
        )
        second = send_json(
            "POST", f"/api/logical-photos/{logical_photo_id}/location/confirm"
        )
        self.assertEqual((first[0], second[0]), (200, 200))
        self.assertEqual(first[1], second[1])

    def test_confirm_unknown_logical_photo_is_404(self) -> None:
        self.assertEqual(
            send_json("POST", "/api/logical-photos/999999/location/confirm")[0],
            404,
        )

    def test_confirmed_row_blocks_later_automatic_analysis(self) -> None:
        logical_photo_id = self.add_logical_photo()
        confirmed_place = self.create_place("Confirmed place")
        other_place = self.create_place("Other place")
        self.add_assignment(logical_photo_id, confirmed_place)
        send_json(
            "POST", f"/api/logical-photos/{logical_photo_id}/location/confirm"
        )
        with self.SessionLocal() as session:
            result = save_auto_location(
                session, logical_photo_id, session.get(Place, other_place)
            )
            session.commit()
        self.assertEqual(result.status, "protected")
        stored = self.assignment(logical_photo_id)
        self.assertEqual(stored.place_id, confirmed_place)
        self.assertTrue(stored.confirmed)

    # ---------- batch ----------

    def test_batch_assigns_manual_location(self) -> None:
        first = self.add_logical_photo()
        second = self.add_logical_photo()
        place_id = self.create_place()
        status, body = send_json(
            "POST",
            "/api/logical-photos/location-batch",
            {"logical_photo_ids": [first, second], "place_id": place_id},
        )
        self.assertEqual(status, 200)
        self.assertEqual((body["updated"], body["unchanged"]), (2, 0))
        self.assertEqual(body["place"]["id"], place_id)
        for logical_photo_id in (first, second):
            stored = self.assignment(logical_photo_id)
            self.assertEqual(stored.place_id, place_id)
            self.assertEqual(stored.source, "manual")
            self.assertTrue(stored.manual_override)

    def test_batch_is_idempotent_and_dedupes_ids(self) -> None:
        first = self.add_logical_photo()
        second = self.add_logical_photo()
        place_id = self.create_place()
        payload = {
            "logical_photo_ids": [first, first, second],
            "place_id": place_id,
        }
        first_result = send_json("POST", "/api/logical-photos/location-batch", payload)[1]
        self.assertEqual((first_result["updated"], first_result["unchanged"]), (2, 0))
        second_result = send_json("POST", "/api/logical-photos/location-batch", payload)[1]
        self.assertEqual((second_result["updated"], second_result["unchanged"]), (0, 2))

    def test_batch_is_atomic_on_missing_logical_photo(self) -> None:
        first = self.add_logical_photo()
        second = self.add_logical_photo()
        place_id = self.create_place()
        status, body = send_json(
            "POST",
            "/api/logical-photos/location-batch",
            {"logical_photo_ids": [first, second, 999999], "place_id": place_id},
        )
        self.assertEqual(status, 404)
        self.assertIn("detail", body)
        self.assertIsNone(self.assignment(first))
        self.assertIsNone(self.assignment(second))

    def test_batch_validation_and_missing_place(self) -> None:
        logical_photo_id = self.add_logical_photo()
        place_id = self.create_place()
        self.assertEqual(
            send_json(
                "POST",
                "/api/logical-photos/location-batch",
                {"logical_photo_ids": [logical_photo_id], "place_id": 999999},
            )[0],
            404,
        )
        invalid_payloads = (
            {"logical_photo_ids": [], "place_id": place_id},
            {"logical_photo_ids": [logical_photo_id] * 201, "place_id": place_id},
            {"place_id": place_id},
            {"logical_photo_ids": [0], "place_id": place_id},
            {"logical_photo_ids": [logical_photo_id]},
        )
        for payload in invalid_payloads:
            with self.subTest(payload=str(payload)[:60]):
                self.assertEqual(
                    send_json(
                        "POST", "/api/logical-photos/location-batch", payload
                    )[0],
                    422,
                )

    def test_cors_preflight_allows_write_methods(self) -> None:
        status, headers, _body = request(
            "/api/logical-photos/1/location",
            method="OPTIONS",
            origin="http://localhost:5173",
            extra_headers=((b"access-control-request-method", b"PUT"),),
        )
        self.assertEqual(status, 200)
        allowed = headers.get("access-control-allow-methods", "").upper()
        for method in ("GET", "POST", "PUT", "DELETE"):
            self.assertIn(method, allowed)
        self.assertEqual(
            headers.get("access-control-allow-origin"), "http://localhost:5173"
        )
