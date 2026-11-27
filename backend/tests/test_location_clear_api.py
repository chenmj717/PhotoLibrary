"""Clear / unconfirm location API and automatic-analysis guards."""

import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import create_engine, func, select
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
from app.services.location_assignments import (
    analyze_gps_locations,
    apply_gps_geocoding,
    save_auto_location,
)
from app.services.geocoding import GeocodedPlace
from app.services.time_context_locations import (
    TimeContextAnalysis,
    TimeContextSuggestion,
    analyze_time_context_suggestions,
    apply_time_context_suggestions,
)
from test_photos_api import get_json, request


def send_json(method: str, path: str, payload: dict = None) -> tuple:
    body = json.dumps(payload).encode("utf-8") if payload is not None else b""
    status, _headers, response_body = request(path, method=method, body=body)
    return status, (json.loads(response_body) if response_body else {})


BASE_TIME = datetime(2026, 9, 5, 9, 0, 0)


class LocationClearApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        database_path = Path(self.temporary_dir.name) / "清除 api.db"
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

    def add_logical_photo(
        self,
        *,
        capture_time=BASE_TIME,
        latitude: float = None,
        longitude: float = None,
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
                latitude=latitude,
                longitude=longitude,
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

    def create_place(self, name: str = "Fushimi Inari Taisha") -> int:
        _status, body = send_json("POST", "/api/places", {"name": name})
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

    def counts(self) -> tuple:
        with self.SessionLocal() as session:
            return (
                session.scalar(select(func.count()).select_from(LogicalPhotoLocation)),
                session.scalar(
                    select(func.count()).select_from(LogicalPhotoLocationClear)
                ),
            )

    def assignment_state(self, logical_photo_id: int):
        with self.SessionLocal() as session:
            assignment = session.scalar(
                select(LogicalPhotoLocation).where(
                    LogicalPhotoLocation.logical_photo_id == logical_photo_id
                )
            )
            if assignment is None:
                return None
            return (
                assignment.place_id,
                assignment.source,
                assignment.confidence,
                assignment.confirmed,
                assignment.manual_override,
            )

    # ---------- clear ----------

    def test_clear_without_assignment_is_idempotent(self) -> None:
        logical_photo_id = self.add_logical_photo()
        for _ in range(2):
            status, body = send_json(
                "DELETE", f"/api/logical-photos/{logical_photo_id}/location"
            )
            self.assertEqual(status, 200)
            self.assertTrue(body["cleared"])
            self.assertIsNone(body["auto"])
            self.assertIsNone(body["user"])
            self.assertIsNone(body["effective"])
        self.assertEqual(self.counts(), (0, 1))

    def test_clear_removes_automatic_and_manual_assignments(self) -> None:
        automatic_place = self.create_place("Automatic place")
        manual_place = self.create_place("Manual place")
        automatic = self.add_logical_photo()
        manual = self.add_logical_photo()
        self.add_assignment(automatic, automatic_place)
        send_json(
            "PUT", f"/api/logical-photos/{manual}/location", {"place_id": manual_place}
        )
        for logical_photo_id in (automatic, manual):
            status, body = send_json(
                "DELETE", f"/api/logical-photos/{logical_photo_id}/location"
            )
            self.assertEqual(status, 200)
            self.assertTrue(body["cleared"])
        self.assertEqual(self.counts(), (0, 2))

    def test_clear_keeps_raw_gps(self) -> None:
        logical_photo_id = self.add_logical_photo(latitude=34.9671, longitude=135.7726)
        status, body = send_json(
            "DELETE", f"/api/logical-photos/{logical_photo_id}/location"
        )
        self.assertEqual(status, 200)
        self.assertTrue(body["cleared"])
        self.assertEqual(
            body["raw"], {"latitude": 34.9671, "longitude": 135.7726}
        )
        self.assertIsNone(body["effective"])

    def test_get_location_after_clear(self) -> None:
        logical_photo_id = self.add_logical_photo()
        send_json("DELETE", f"/api/logical-photos/{logical_photo_id}/location")
        status, body = get_json(f"/api/logical-photos/{logical_photo_id}/location")
        self.assertEqual(status, 200)
        self.assertTrue(body["cleared"])
        self.assertIsNone(body["effective"])

    def test_clear_unknown_logical_photo_is_404(self) -> None:
        self.assertEqual(
            send_json("DELETE", "/api/logical-photos/999999/location")[0], 404
        )

    def test_manual_put_removes_clear_marker(self) -> None:
        logical_photo_id = self.add_logical_photo()
        place_id = self.create_place()
        send_json("DELETE", f"/api/logical-photos/{logical_photo_id}/location")
        status, body = send_json(
            "PUT",
            f"/api/logical-photos/{logical_photo_id}/location",
            {"place_id": place_id},
        )
        self.assertEqual(status, 200)
        self.assertFalse(body["cleared"])
        self.assertEqual(body["user"]["place"]["id"], place_id)
        self.assertEqual(self.counts(), (1, 0))

    def test_batch_removes_clear_markers(self) -> None:
        first = self.add_logical_photo()
        second = self.add_logical_photo()
        place_id = self.create_place()
        for logical_photo_id in (first, second):
            send_json("DELETE", f"/api/logical-photos/{logical_photo_id}/location")
        status, body = send_json(
            "POST",
            "/api/logical-photos/location-batch",
            {"logical_photo_ids": [first, second], "place_id": place_id},
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["updated"], 2)
        self.assertEqual(self.counts(), (2, 0))

    def test_confirm_after_clear_is_409(self) -> None:
        logical_photo_id = self.add_logical_photo()
        send_json("DELETE", f"/api/logical-photos/{logical_photo_id}/location")
        self.assertEqual(
            send_json(
                "POST", f"/api/logical-photos/{logical_photo_id}/location/confirm"
            )[0],
            409,
        )

    # ---------- unconfirm ----------

    def test_unconfirm_requires_assignment(self) -> None:
        logical_photo_id = self.add_logical_photo()
        status, body = send_json(
            "DELETE", f"/api/logical-photos/{logical_photo_id}/location/confirm"
        )
        self.assertEqual(status, 409)
        self.assertIn("detail", body)

    def test_unconfirm_rejects_manual_rows(self) -> None:
        place_id = self.create_place()
        manual = self.add_logical_photo()
        send_json("PUT", f"/api/logical-photos/{manual}/location", {"place_id": place_id})
        self.assertEqual(
            send_json("DELETE", f"/api/logical-photos/{manual}/location/confirm")[0],
            409,
        )
        with self.SessionLocal() as session:
            assignment = session.scalar(
                select(LogicalPhotoLocation).where(
                    LogicalPhotoLocation.logical_photo_id == manual
                )
            )
            self.assertEqual(assignment.place_id, place_id)
            self.assertTrue(assignment.manual_override)

    def test_unconfirm_automatic_suggestion(self) -> None:
        logical_photo_id = self.add_logical_photo()
        place_id = self.create_place()
        self.add_assignment(logical_photo_id, place_id, source="reverse_geocode", confidence=0.7, confirmed=True)
        status, body = send_json(
            "DELETE", f"/api/logical-photos/{logical_photo_id}/location/confirm"
        )
        self.assertEqual(status, 200)
        self.assertIsNone(body["user"])
        self.assertIsNotNone(body["auto"])
        self.assertEqual(body["auto"]["layer"], "auto")
        self.assertFalse(body["auto"]["confirmed"])
        self.assertEqual(body["auto"]["source"], "reverse_geocode")
        self.assertEqual(body["auto"]["confidence"], 0.7)
        self.assertEqual(body["effective"], body["auto"])
        self.assertFalse(body["cleared"])

    def test_unconfirm_already_unconfirmed_is_idempotent(self) -> None:
        logical_photo_id = self.add_logical_photo()
        self.add_assignment(logical_photo_id, self.create_place())
        first = send_json(
            "DELETE", f"/api/logical-photos/{logical_photo_id}/location/confirm"
        )
        second = send_json(
            "DELETE", f"/api/logical-photos/{logical_photo_id}/location/confirm"
        )
        self.assertEqual((first[0], second[0]), (200, 200))
        self.assertEqual(first[1], second[1])

    def test_unconfirm_unknown_logical_photo_is_404(self) -> None:
        self.assertEqual(
            send_json("DELETE", "/api/logical-photos/999999/location/confirm")[0],
            404,
        )

    def test_unconfirm_allows_automatic_analysis_again(self) -> None:
        logical_photo_id = self.add_logical_photo()
        original_place = self.create_place("Original")
        new_place = self.create_place("New")
        self.add_assignment(
            logical_photo_id, original_place, source="reverse_geocode", confidence=0.7, confirmed=True
        )
        send_json("DELETE", f"/api/logical-photos/{logical_photo_id}/location/confirm")
        with self.SessionLocal() as session:
            result = save_auto_location(
                session, logical_photo_id, session.get(Place, new_place)
            )
            session.commit()
        self.assertEqual(result.status, "updated")
        with self.SessionLocal() as session:
            assignment = session.scalar(select(LogicalPhotoLocation))
            self.assertEqual(assignment.place_id, new_place)
            self.assertFalse(assignment.confirmed)

    # ---------- automatic-analysis guards ----------

    def test_cleared_photo_blocks_automatic_save(self) -> None:
        logical_photo_id = self.add_logical_photo(latitude=34.0, longitude=135.0)
        place_id = self.create_place()
        send_json("DELETE", f"/api/logical-photos/{logical_photo_id}/location")
        with self.SessionLocal() as session:
            result = save_auto_location(
                session, logical_photo_id, session.get(Place, place_id)
            )
            session.commit()
        self.assertEqual(result.status, "cleared")
        self.assertEqual(self.counts(), (0, 1))

    def test_geocoding_batch_skips_cleared_photos(self) -> None:
        logical_photo_id = self.add_logical_photo(latitude=34.0, longitude=135.0)
        send_json("DELETE", f"/api/logical-photos/{logical_photo_id}/location")
        calls = []

        def geocoder(latitude, longitude):
            calls.append((latitude, longitude))
            return GeocodedPlace(name="Kyoto", country="Japan")

        with self.SessionLocal() as session:
            result = apply_gps_geocoding(session, geocoder)
        self.assertEqual((result.geocoded, result.protected_skipped), (0, 1))
        self.assertEqual(calls, [])
        self.assertEqual(self.counts(), (0, 1))

    def test_geocoding_analysis_counts_cleared_as_protected(self) -> None:
        self.add_logical_photo(latitude=34.0, longitude=135.0)
        cleared = self.add_logical_photo(latitude=35.0, longitude=135.0)
        send_json("DELETE", f"/api/logical-photos/{cleared}/location")
        needs = self.add_logical_photo(latitude=36.0, longitude=135.0)
        with self.SessionLocal() as session:
            analysis = analyze_gps_locations(session)
        self.assertEqual(
            (analysis.with_gps, analysis.user_protected, analysis.needs_geocoding),
            (3, 1, 2),
        )
        with self.SessionLocal() as session:
            self.assertIsNotNone(session.get(LogicalPhoto, needs))

    def test_cleared_photo_is_not_a_time_context_target(self) -> None:
        place_id = self.create_place()
        anchor = self.add_logical_photo(capture_time=BASE_TIME)
        self.add_assignment(anchor, place_id)
        cleared = self.add_logical_photo(
            capture_time=BASE_TIME + timedelta(minutes=10)
        )
        send_json("DELETE", f"/api/logical-photos/{cleared}/location")
        with self.SessionLocal() as session:
            analysis = analyze_time_context_suggestions(session)
        self.assertEqual(analysis.targets_without_location, 0)
        self.assertEqual(analysis.suggestions, [])

    def test_time_context_apply_skips_newly_cleared_photo(self) -> None:
        logical_photo_id = self.add_logical_photo(
            capture_time=BASE_TIME + timedelta(minutes=10)
        )
        place_id = self.create_place()
        analysis = TimeContextAnalysis(
            logical_photos=1,
            targets_without_location=1,
            located_anchors=0,
            suggestions=[
                TimeContextSuggestion(
                    logical_photo_id=logical_photo_id,
                    capture_time=BASE_TIME + timedelta(minutes=10),
                    place_id=place_id,
                    place_name="Place",
                    confidence=0.6,
                    nearest_seconds=300,
                    anchors_before=1,
                    anchors_after=0,
                )
            ],
            ambiguous=0,
            no_anchor_in_window=0,
            ignored_with_gps=0,
            ignored_without_capture_time=0,
        )
        send_json("DELETE", f"/api/logical-photos/{logical_photo_id}/location")
        with self.SessionLocal() as session:
            result = apply_time_context_suggestions(session, analysis)
        self.assertEqual((result.created, result.skipped), (0, 1))
        self.assertEqual(self.counts(), (0, 1))

    # ---------- batch clear (Task 21) ----------

    def test_batch_clear_mixed_ids_counts_and_effects(self) -> None:
        place_id = self.create_place()
        automatic = self.add_logical_photo()
        manual = self.add_logical_photo()
        empty = self.add_logical_photo()
        self.add_assignment(automatic, place_id)
        self.add_assignment(
            manual,
            place_id,
            source="manual",
            confidence=1.0,
            confirmed=True,
            manual_override=True,
        )
        status, body = send_json(
            "POST",
            "/api/logical-photos/location-batch-clear",
            {"logical_photo_ids": [automatic, manual, empty]},
        )
        self.assertEqual(status, 200)
        self.assertEqual(body, {"cleared": 3, "unchanged": 0})
        self.assertEqual(self.counts(), (0, 3))
        for logical_photo_id in (automatic, manual, empty):
            location = get_json(f"/api/logical-photos/{logical_photo_id}/location")[1]
            self.assertTrue(location["cleared"])
            self.assertIsNone(location["effective"])
            self.assertIsNone(location["auto"])
            self.assertIsNone(location["user"])

    def test_batch_clear_is_idempotent(self) -> None:
        place_id = self.create_place()
        first = self.add_logical_photo()
        second = self.add_logical_photo()
        self.add_assignment(first, place_id)
        self.add_assignment(second, place_id)
        payload = {"logical_photo_ids": [first, second]}
        first_status, first_body = send_json(
            "POST", "/api/logical-photos/location-batch-clear", payload
        )
        second_status, second_body = send_json(
            "POST", "/api/logical-photos/location-batch-clear", payload
        )
        self.assertEqual((first_status, second_status), (200, 200))
        self.assertEqual(first_body, {"cleared": 2, "unchanged": 0})
        self.assertEqual(second_body, {"cleared": 0, "unchanged": 2})
        self.assertEqual(self.counts(), (0, 2))

    def test_batch_clear_deduplicates_repeated_ids(self) -> None:
        place_id = self.create_place()
        logical_photo_id = self.add_logical_photo()
        self.add_assignment(logical_photo_id, place_id)
        status, body = send_json(
            "POST",
            "/api/logical-photos/location-batch-clear",
            {"logical_photo_ids": [logical_photo_id, logical_photo_id]},
        )
        self.assertEqual(status, 200)
        self.assertEqual(body, {"cleared": 1, "unchanged": 0})
        self.assertEqual(self.counts(), (0, 1))

    def test_batch_clear_unknown_id_is_404_without_partial_writes(self) -> None:
        place_id = self.create_place()
        logical_photo_id = self.add_logical_photo()
        self.add_assignment(logical_photo_id, place_id)
        before = self.counts()
        status, body = send_json(
            "POST",
            "/api/logical-photos/location-batch-clear",
            {"logical_photo_ids": [logical_photo_id, 999999]},
        )
        self.assertEqual(status, 404)
        self.assertIn("detail", body)
        self.assertEqual(self.counts(), before)
        self.assertIsNotNone(self.assignment_state(logical_photo_id))

    def test_batch_clear_validation(self) -> None:
        before = self.counts()
        invalid_payloads = (
            {"logical_photo_ids": []},
            {"logical_photo_ids": [0]},
            {"logical_photo_ids": [-1]},
            {"logical_photo_ids": ["abc"]},
            {"logical_photo_ids": [1] * 201},
            {},
        )
        for payload in invalid_payloads:
            with self.subTest(payload=str(payload)[:60]):
                status, _body = send_json(
                    "POST", "/api/logical-photos/location-batch-clear", payload
                )
                self.assertEqual(status, 422)
        self.assertEqual(self.counts(), before)

    # ---------- batch unconfirm (Task 21) ----------

    def test_batch_unconfirm_mixed_set_counts_and_state(self) -> None:
        place_id = self.create_place()
        auto_confirmed = self.add_logical_photo()
        auto_unconfirmed = self.add_logical_photo()
        manual_source = self.add_logical_photo()
        manual_override = self.add_logical_photo()
        no_assignment = self.add_logical_photo()
        self.add_assignment(
            auto_confirmed,
            place_id,
            source="reverse_geocode",
            confidence=0.7,
            confirmed=True,
        )
        self.add_assignment(
            auto_unconfirmed,
            place_id,
            source="time_context",
            confidence=0.6,
        )
        self.add_assignment(
            manual_source,
            place_id,
            source="manual",
            confidence=1.0,
            confirmed=True,
            manual_override=True,
        )
        self.add_assignment(
            manual_override,
            place_id,
            source="reverse_geocode",
            confidence=0.9,
            confirmed=True,
            manual_override=True,
        )

        status, body = send_json(
            "POST",
            "/api/logical-photos/location-batch-unconfirm",
            {
                "logical_photo_ids": [
                    auto_confirmed,
                    auto_unconfirmed,
                    manual_source,
                    manual_override,
                    no_assignment,
                ]
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            body,
            {
                "unconfirmed": 1,
                "unchanged": 1,
                "skipped_manual": 2,
                "skipped_no_assignment": 1,
            },
        )
        self.assertEqual(self.counts(), (4, 0))
        self.assertEqual(
            self.assignment_state(auto_confirmed),
            (place_id, "reverse_geocode", 0.7, False, False),
        )
        self.assertEqual(
            self.assignment_state(auto_unconfirmed),
            (place_id, "time_context", 0.6, False, False),
        )
        self.assertEqual(
            self.assignment_state(manual_source),
            (place_id, "manual", 1.0, True, True),
        )
        self.assertEqual(
            self.assignment_state(manual_override),
            (place_id, "reverse_geocode", 0.9, True, True),
        )
        self.assertIsNone(self.assignment_state(no_assignment))

    def test_batch_unconfirm_is_idempotent(self) -> None:
        place_id = self.create_place()
        logical_photo_id = self.add_logical_photo()
        self.add_assignment(
            logical_photo_id, place_id, source="reverse_geocode", confirmed=True
        )
        payload = {"logical_photo_ids": [logical_photo_id]}
        first_status, first_body = send_json(
            "POST", "/api/logical-photos/location-batch-unconfirm", payload
        )
        second_status, second_body = send_json(
            "POST", "/api/logical-photos/location-batch-unconfirm", payload
        )
        self.assertEqual((first_status, second_status), (200, 200))
        self.assertEqual(
            first_body,
            {
                "unconfirmed": 1,
                "unchanged": 0,
                "skipped_manual": 0,
                "skipped_no_assignment": 0,
            },
        )
        self.assertEqual(
            second_body,
            {
                "unconfirmed": 0,
                "unchanged": 1,
                "skipped_manual": 0,
                "skipped_no_assignment": 0,
            },
        )
        self.assertEqual(self.assignment_state(logical_photo_id)[3], False)

    def test_batch_unconfirm_unknown_id_is_404_without_partial_writes(self) -> None:
        place_id = self.create_place()
        logical_photo_id = self.add_logical_photo()
        self.add_assignment(
            logical_photo_id, place_id, source="reverse_geocode", confirmed=True
        )
        before = self.assignment_state(logical_photo_id)
        status, body = send_json(
            "POST",
            "/api/logical-photos/location-batch-unconfirm",
            {"logical_photo_ids": [logical_photo_id, 999999]},
        )
        self.assertEqual(status, 404)
        self.assertIn("detail", body)
        self.assertEqual(self.assignment_state(logical_photo_id), before)
        self.assertEqual(self.counts(), (1, 0))

    def test_batch_unconfirm_validation(self) -> None:
        before = self.counts()
        invalid_payloads = (
            {"logical_photo_ids": []},
            {"logical_photo_ids": [0]},
            {"logical_photo_ids": [-1]},
            {"logical_photo_ids": ["abc"]},
            {"logical_photo_ids": [1] * 201},
            {},
        )
        for payload in invalid_payloads:
            with self.subTest(payload=str(payload)[:60]):
                status, _body = send_json(
                    "POST", "/api/logical-photos/location-batch-unconfirm", payload
                )
                self.assertEqual(status, 422)
        self.assertEqual(self.counts(), before)

    def test_batch_unconfirm_leaves_cleared_and_other_photos_alone(self) -> None:
        place_id = self.create_place()
        cleared = self.add_logical_photo()
        other = self.add_logical_photo()
        self.add_assignment(other, place_id, source="reverse_geocode")
        send_json("DELETE", f"/api/logical-photos/{cleared}/location")
        status, body = send_json(
            "POST",
            "/api/logical-photos/location-batch-unconfirm",
            {"logical_photo_ids": [cleared]},
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            body,
            {
                "unconfirmed": 0,
                "unchanged": 0,
                "skipped_manual": 0,
                "skipped_no_assignment": 1,
            },
        )
        self.assertEqual(self.counts(), (1, 1))
        self.assertEqual(
            self.assignment_state(other),
            (place_id, "reverse_geocode", 0.8, False, False),
        )