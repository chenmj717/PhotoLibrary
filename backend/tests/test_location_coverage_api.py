"""Location coverage and guarded auto-run API behavior on an isolated database.

No test performs a network request: reverse geocoding is either disabled or
uses an injected fake client, and the time-context service is fully offline.
"""

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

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
from app.services.geocoding import GeocodedPlace, GeocodingConfig
from test_photos_api import get_json, request


COVERAGE_KEYS = {
    "logical_photos",
    "photos",
    "photos_with_gps",
    "logical_photos_with_gps",
    "located_logical_photos",
    "without_location",
    "cleared_logical_photos",
    "suggested_unconfirmed",
    "manual_locations",
    "auto_locations",
}
AUTO_RUN_KEYS = {
    "geocoding_enabled",
    "geocoded",
    "geocoding_skipped",
    "suggested",
    "remaining_without_location",
    "notes",
}


def send_json(method: str, path: str, payload=None) -> tuple:
    body = json.dumps(payload).encode("utf-8") if payload is not None else b""
    status, _headers, response_body = request(path, method=method, body=body)
    return status, (json.loads(response_body) if response_body else {})


def disabled_geocoding():
    return patch(
        "app.api.locations.load_geocoding_config",
        return_value=GeocodingConfig(),
    )


def enabled_geocoding():
    return patch(
        "app.api.locations.load_geocoding_config",
        return_value=GeocodingConfig(
            enabled=True,
            endpoint="https://example.test/reverse",
            min_interval_seconds=0.0,
        ),
    )


class FakeGeocodingClient:
    """Deterministic stand-in for GeocodingClient; records requested positions."""

    instances = []
    fail_with = None

    def __init__(self, config) -> None:
        self.config = config
        self.calls = []
        FakeGeocodingClient.instances.append(self)

    def reverse(self, latitude: float, longitude: float):
        self.calls.append((latitude, longitude))
        if FakeGeocodingClient.fail_with is not None:
            raise FakeGeocodingClient.fail_with
        return GeocodedPlace(
            name="Tokyo",
            country="Japan",
            region="Tokyo",
            city="Tokyo",
            latitude=latitude,
            longitude=longitude,
        )


class LocationCoverageApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        database_path = Path(self.temporary_dir.name) / "覆盖 api.db"
        self.engine = create_engine(
            URL.create("sqlite+pysqlite", database=str(database_path))
        )
        Base.metadata.create_all(bind=self.engine)
        self.SessionLocal = sessionmaker(bind=self.engine)
        self.serial = 0
        FakeGeocodingClient.instances = []
        FakeGeocodingClient.fail_with = None

        def isolated_db():
            with self.SessionLocal() as session:
                yield session

        app.dependency_overrides[get_db] = isolated_db

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        self.engine.dispose()
        self.temporary_dir.cleanup()

    # ---------- fixtures ----------

    def add_photo(
        self,
        *,
        latitude: float = None,
        longitude: float = None,
        capture_time: datetime = None,
    ) -> int:
        self.serial += 1
        name = f"照片-{self.serial}.JPG"
        with self.SessionLocal() as session:
            photo = Photo(
                file_path=f"C:\\test-sources\\{name}",
                file_name=name,
                extension=".jpg",
                file_size=1,
                latitude=latitude,
                longitude=longitude,
                capture_time=capture_time,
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
        self,
        *,
        latitude: float = None,
        longitude: float = None,
        capture_time: datetime = None,
    ) -> int:
        photo_id = self.add_photo(
            latitude=latitude,
            longitude=longitude,
            capture_time=capture_time,
        )
        return self.add_group(photo_id, [photo_id])

    def add_place(self, **fields: object) -> int:
        fields.setdefault("name", "Tokyo")
        with self.SessionLocal() as session:
            place = Place(**fields)
            session.add(place)
            session.commit()
            return place.id

    def add_assignment(
        self, logical_photo_id: int, place_id: int, **fields: object
    ) -> None:
        fields.setdefault("source", "reverse_geocode")
        fields.setdefault("confidence", 0.8)
        with self.SessionLocal() as session:
            session.add(
                LogicalPhotoLocation(
                    logical_photo_id=logical_photo_id,
                    place_id=place_id,
                    **fields,
                )
            )
            session.commit()

    def add_clear_marker(self, logical_photo_id: int) -> None:
        with self.SessionLocal() as session:
            session.add(LogicalPhotoLocationClear(logical_photo_id=logical_photo_id))
            session.commit()

    def count(self, model) -> int:
        with self.SessionLocal() as session:
            return session.scalar(select(func.count()).select_from(model)) or 0

    def assignment(self, logical_photo_id: int):
        with self.SessionLocal() as session:
            return session.scalar(
                select(LogicalPhotoLocation).where(
                    LogicalPhotoLocation.logical_photo_id == logical_photo_id
                )
            )

    def snapshot_counts(self) -> tuple:
        return (
            self.count(Photo),
            self.count(LogicalPhoto),
            self.count(Place),
            self.count(LogicalPhotoLocation),
            self.count(LogicalPhotoLocationClear),
        )

    # ---------- coverage ----------

    def test_empty_coverage_shape(self) -> None:
        status, body = get_json("/api/locations/coverage")
        self.assertEqual(status, 200)
        self.assertEqual(set(body), COVERAGE_KEYS)
        self.assertEqual(body, {key: 0 for key in COVERAGE_KEYS})

    def test_coverage_counts_follow_every_definition(self) -> None:
        auto_photo = self.add_photo(latitude=35.0, longitude=139.0)
        pair_jpg = self.add_photo(latitude=34.0, longitude=135.0)
        pair_raw = self.add_photo()
        plain_photo = self.add_photo()
        partial_photo = self.add_photo(latitude=40.0)

        auto_group = self.add_group(auto_photo, [auto_photo])
        pair_group = self.add_group(pair_jpg, [pair_jpg, pair_raw])
        plain_group = self.add_group(plain_photo, [plain_photo])
        partial_group = self.add_group(partial_photo, [partial_photo])

        place_id = self.add_place()
        self.add_assignment(auto_group, place_id)  # auto, unconfirmed
        self.add_assignment(
            pair_group,
            place_id,
            source="manual",
            confidence=1.0,
            confirmed=True,
            manual_override=True,
        )
        self.add_assignment(
            plain_group,
            place_id,
            source="gps",
            confidence=1.0,
            confirmed=True,
            manual_override=False,
        )
        self.add_clear_marker(partial_group)

        status, body = get_json("/api/locations/coverage")
        self.assertEqual(status, 200)
        self.assertEqual(
            body,
            {
                "logical_photos": 4,
                "photos": 5,
                "photos_with_gps": 2,
                "logical_photos_with_gps": 2,
                "located_logical_photos": 3,
                "without_location": 1,
                "cleared_logical_photos": 1,
                "suggested_unconfirmed": 1,
                "manual_locations": 1,
                "auto_locations": 2,
            },
        )

    def test_coverage_counts_gps_on_any_member(self) -> None:
        jpg = self.add_photo()
        raw_with_gps = self.add_photo(latitude=48.8566, longitude=2.3522)
        pair = self.add_group(jpg, [jpg, raw_with_gps])
        self.add_place()

        coverage = get_json("/api/locations/coverage")[1]
        self.assertEqual(coverage["logical_photos"], 1)
        self.assertEqual(coverage["photos"], 2)
        self.assertEqual(coverage["photos_with_gps"], 1)
        self.assertEqual(coverage["logical_photos_with_gps"], 1)
        self.assertEqual(coverage["located_logical_photos"], 0)
        self.assertEqual(coverage["without_location"], 1)

    def test_coverage_endpoint_is_read_only(self) -> None:
        logical_photo_id = self.add_logical_photo(latitude=35.0, longitude=139.0)
        place_id = self.add_place()
        self.add_assignment(logical_photo_id, place_id)
        before = self.snapshot_counts()
        writes = []

        def record_sql(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
                writes.append(statement)

        event.listen(self.engine, "before_cursor_execute", record_sql)
        try:
            for _ in range(3):
                self.assertEqual(get_json("/api/locations/coverage")[0], 200)
        finally:
            event.remove(self.engine, "before_cursor_execute", record_sql)
        self.assertEqual(writes, [])
        self.assertEqual(self.snapshot_counts(), before)

    # ---------- auto-run: validation and disabled geocoding ----------

    def test_auto_run_without_body_is_offline_and_reports_summary(self) -> None:
        self.add_logical_photo()
        self.add_logical_photo()
        apply_mock = Mock(
            side_effect=AssertionError("network geocoding must not run")
        )
        client_mock = Mock(
            side_effect=AssertionError("geocoding client must not be constructed")
        )
        with disabled_geocoding(), patch(
            "app.api.locations.apply_gps_geocoding", apply_mock
        ), patch("app.api.locations.GeocodingClient", client_mock):
            status, body = send_json("POST", "/api/locations/auto-run")
        self.assertEqual(status, 200)
        self.assertEqual(set(body), AUTO_RUN_KEYS)
        self.assertEqual(body["geocoding_enabled"], False)
        self.assertEqual(body["geocoded"], 0)
        self.assertEqual(body["geocoding_skipped"], 0)
        self.assertEqual(body["suggested"], 0)
        self.assertEqual(body["remaining_without_location"], 2)
        self.assertIsInstance(body["notes"], str)
        self.assertIn("剩余", body["notes"])
        self.assertIn("时间邻近建议", body["notes"])
        apply_mock.assert_not_called()
        client_mock.assert_not_called()

    def test_auto_run_limit_validation(self) -> None:
        invalid_payloads = (
            {"limit": 0},
            {"limit": 201},
            {"limit": -1},
            {"limit": 1.5},
            {"limit": "x"},
            {"limit": None},
        )
        for payload in invalid_payloads:
            with self.subTest(payload=str(payload)):
                self.assertEqual(
                    send_json("POST", "/api/locations/auto-run", payload)[0],
                    422,
                )
        with disabled_geocoding():
            for payload in ({}, {"limit": 1}, {"limit": 200}):
                with self.subTest(payload=str(payload)):
                    self.assertEqual(
                        send_json("POST", "/api/locations/auto-run", payload)[0],
                        200,
                    )

    def test_auto_run_invalid_geocoding_config_is_skipped_safely(self) -> None:
        self.add_logical_photo()
        with patch(
            "app.api.locations.load_geocoding_config",
            side_effect=ValueError("bad config"),
        ):
            status, body = send_json("POST", "/api/locations/auto-run")
        self.assertEqual(status, 200)
        self.assertFalse(body["geocoding_enabled"])
        self.assertEqual(body["geocoded"], 0)
        self.assertIn("配置无效", body["notes"])
        self.assertEqual(body["remaining_without_location"], 1)

    # ---------- auto-run: geocoding path ----------

    def test_auto_run_enabled_geocoding_uses_injected_client(self) -> None:
        logical_photo_id = self.add_logical_photo(
            latitude=35.6812, longitude=139.7671
        )
        with enabled_geocoding(), patch(
            "app.api.locations.GeocodingClient", FakeGeocodingClient
        ):
            status, body = send_json(
                "POST", "/api/locations/auto-run", {"limit": 10}
            )
        self.assertEqual(status, 200)
        self.assertTrue(body["geocoding_enabled"])
        self.assertEqual(body["geocoded"], 1)
        self.assertEqual(body["geocoding_skipped"], 0)
        self.assertEqual(body["remaining_without_location"], 0)
        self.assertIn("逆地理编码", body["notes"])

        self.assertEqual(len(FakeGeocodingClient.instances), 1)
        self.assertEqual(
            FakeGeocodingClient.instances[0].calls, [(35.6812, 139.7671)]
        )
        stored = self.assignment(logical_photo_id)
        self.assertIsNotNone(stored)
        self.assertEqual(stored.source, "reverse_geocode")
        self.assertFalse(stored.confirmed)
        self.assertFalse(stored.manual_override)
        self.assertEqual(self.count(Place), 1)

    def test_auto_run_geocoding_respects_limit_and_counts_skipped(self) -> None:
        self.add_logical_photo(latitude=1.0, longitude=2.0)
        self.add_logical_photo(latitude=3.0, longitude=4.0)
        with enabled_geocoding(), patch(
            "app.api.locations.GeocodingClient", FakeGeocodingClient
        ):
            status, body = send_json(
                "POST", "/api/locations/auto-run", {"limit": 1}
            )
        self.assertEqual(status, 200)
        self.assertTrue(body["geocoding_enabled"])
        self.assertEqual(body["geocoded"], 1)
        self.assertEqual(body["geocoding_skipped"], 1)
        self.assertEqual(body["remaining_without_location"], 1)
        self.assertEqual(len(FakeGeocodingClient.instances[0].calls), 1)

    def test_auto_run_geocoding_errors_are_reported_in_notes(self) -> None:
        self.add_logical_photo(latitude=1.0, longitude=2.0)
        FakeGeocodingClient.fail_with = RuntimeError("simulated network error")
        with enabled_geocoding(), patch(
            "app.api.locations.GeocodingClient", FakeGeocodingClient
        ):
            status, body = send_json("POST", "/api/locations/auto-run")
        self.assertEqual(status, 200)
        self.assertTrue(body["geocoding_enabled"])
        self.assertEqual(body["geocoded"], 0)
        self.assertEqual(body["geocoding_skipped"], 0)
        self.assertIn("失败", body["notes"])
        self.assertEqual(self.count(LogicalPhotoLocation), 0)

    # ---------- auto-run: time-context path ----------

    def test_auto_run_applies_time_context_suggestion(self) -> None:
        place_id = self.add_place()
        anchor = self.add_logical_photo(capture_time=datetime(2026, 9, 5, 10, 0, 0))
        self.add_assignment(
            anchor,
            place_id,
            source="manual",
            confidence=1.0,
            confirmed=True,
            manual_override=True,
        )
        target = self.add_logical_photo(capture_time=datetime(2026, 9, 5, 10, 10, 0))

        with disabled_geocoding():
            status, body = send_json("POST", "/api/locations/auto-run")
        self.assertEqual(status, 200)
        self.assertFalse(body["geocoding_enabled"])
        self.assertEqual(body["suggested"], 1)
        self.assertEqual(body["remaining_without_location"], 0)

        stored = self.assignment(target)
        self.assertIsNotNone(stored)
        self.assertEqual(stored.source, "time_context")
        self.assertEqual(stored.place_id, place_id)
        self.assertFalse(stored.confirmed)
        self.assertFalse(stored.manual_override)

        coverage = get_json("/api/locations/coverage")[1]
        self.assertEqual(coverage["located_logical_photos"], 2)
        self.assertEqual(coverage["without_location"], 0)
        self.assertEqual(coverage["suggested_unconfirmed"], 1)
        self.assertEqual(coverage["auto_locations"], 1)
        self.assertEqual(coverage["manual_locations"], 1)

    def test_auto_run_time_context_respects_limit_and_is_idempotent(self) -> None:
        place_id = self.add_place()
        anchor = self.add_logical_photo(capture_time=datetime(2026, 9, 5, 10, 0, 0))
        self.add_assignment(anchor, place_id)
        first_target = self.add_logical_photo(
            capture_time=datetime(2026, 9, 5, 10, 5, 0)
        )
        second_target = self.add_logical_photo(
            capture_time=datetime(2026, 9, 5, 10, 10, 0)
        )
        with disabled_geocoding():
            first_status, first = send_json(
                "POST", "/api/locations/auto-run", {"limit": 1}
            )
            second_status, second = send_json(
                "POST", "/api/locations/auto-run", {"limit": 1}
            )
            third_status, third = send_json("POST", "/api/locations/auto-run")
        self.assertEqual(
            (first_status, second_status, third_status), (200, 200, 200)
        )
        self.assertEqual((first["suggested"], first["remaining_without_location"]), (1, 1))
        self.assertEqual(
            (second["suggested"], second["remaining_without_location"]), (1, 0)
        )
        self.assertEqual((third["suggested"], third["remaining_without_location"]), (0, 0))
        self.assertEqual(self.count(LogicalPhotoLocation), 3)
        self.assertEqual(self.assignment(first_target).source, "time_context")
        self.assertEqual(self.assignment(second_target).source, "time_context")

    def test_auto_run_never_touches_manual_or_cleared_rows(self) -> None:
        manual_place = self.add_place(name="Manual place")
        anchor = self.add_logical_photo(capture_time=datetime(2026, 9, 5, 10, 0, 0))
        self.add_assignment(anchor, manual_place)
        manual = self.add_logical_photo(capture_time=datetime(2026, 9, 5, 10, 5, 0))
        self.add_assignment(
            manual,
            manual_place,
            source="manual",
            confidence=1.0,
            confirmed=True,
            manual_override=True,
        )
        cleared = self.add_logical_photo(
            capture_time=datetime(2026, 9, 5, 10, 10, 0)
        )
        self.add_clear_marker(cleared)
        target = self.add_logical_photo(capture_time=datetime(2026, 9, 5, 10, 15, 0))

        with disabled_geocoding():
            status, body = send_json("POST", "/api/locations/auto-run")
        self.assertEqual(status, 200)
        self.assertEqual(body["suggested"], 1)
        self.assertEqual(body["remaining_without_location"], 1)

        manual_row = self.assignment(manual)
        self.assertEqual(manual_row.place_id, manual_place)
        self.assertEqual(manual_row.source, "manual")
        self.assertTrue(manual_row.confirmed)
        self.assertTrue(manual_row.manual_override)
        self.assertIsNone(self.assignment(cleared))
        with self.SessionLocal() as session:
            marker = session.scalar(select(LogicalPhotoLocationClear))
        self.assertEqual(marker.logical_photo_id, cleared)
        self.assertEqual(self.assignment(target).source, "time_context")


if __name__ == "__main__":
    unittest.main()
