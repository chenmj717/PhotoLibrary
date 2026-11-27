"""Guarded place assignment behavior for Logical Photos."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine, event, func, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, _enable_sqlite_foreign_keys
from app.models import (
    LogicalPhoto,
    LogicalPhotoLocation,
    LogicalPhotoMember,
    Photo,
    Place,
)
from app.services.geocoding import GeocodedPlace, GeocodingError
from app.services.location_assignments import (
    LOCATION_LAYER_AUTO,
    LOCATION_LAYER_USER,
    analyze_gps_locations,
    apply_gps_geocoding,
    find_or_create_place,
    get_effective_location,
    raw_gps,
    save_auto_location,
)


class LocationAssignmentsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        database_path = Path(self.temporary_dir.name) / "地点 service.db"
        self.engine = create_engine(
            URL.create("sqlite+pysqlite", database=str(database_path))
        )
        event.listen(self.engine, "connect", _enable_sqlite_foreign_keys)
        Base.metadata.create_all(bind=self.engine)
        self.SessionLocal = sessionmaker(bind=self.engine)
        self.serial = 0

    def tearDown(self) -> None:
        self.engine.dispose()
        self.temporary_dir.cleanup()

    def add_photo(
        self,
        *,
        file_name: str = "",
        latitude: float = None,
        longitude: float = None,
    ) -> int:
        self.serial += 1
        name = file_name or f"photo-{self.serial}.JPG"
        with self.SessionLocal() as session:
            photo = Photo(
                file_path=f"C:\\synthetic\\{self.serial}-{name}",
                file_name=name,
                extension=Path(name).suffix.casefold(),
                file_size=1,
                latitude=latitude,
                longitude=longitude,
            )
            session.add(photo)
            session.flush()
            photo_id = photo.id
            session.commit()
            return photo_id

    def add_logical_photo(self, members, representative: int = None) -> int:
        representative_id = representative if representative is not None else members[0][0]
        with self.SessionLocal() as session:
            logical_photo = LogicalPhoto(
                representative_photo_id=representative_id,
                grouping_method="singleton",
            )
            session.add(logical_photo)
            session.flush()
            logical_photo_id = logical_photo.id
            for photo_id, role in members:
                session.add(
                    LogicalPhotoMember(
                        logical_photo_id=logical_photo_id,
                        photo_id=photo_id,
                        role=role,
                        match_method="singleton",
                        confidence=1.0,
                    )
                )
            session.commit()
            return logical_photo_id

    def add_gps_logical_photo(
        self, latitude: float = 34.9671402, longitude: float = 135.7726717
    ) -> int:
        photo_id = self.add_photo(latitude=latitude, longitude=longitude)
        return self.add_logical_photo([(photo_id, "standard_image")])

    def add_place(self, **fields: object) -> int:
        fields.setdefault("name", "Fushimi Inari Taisha")
        with self.SessionLocal() as session:
            place = Place(**fields)
            session.add(place)
            session.flush()
            place_id = place.id
            session.commit()
            return place_id

    def add_placeholder_assignment(
        self,
        logical_photo_id: int,
        place_id: int,
        *,
        confirmed: bool = True,
        manual_override: bool = True,
        source: str = "manual",
    ) -> None:
        with self.SessionLocal() as session:
            session.add(
                LogicalPhotoLocation(
                    logical_photo_id=logical_photo_id,
                    place_id=place_id,
                    source=source,
                    confidence=1.0,
                    confirmed=confirmed,
                    manual_override=manual_override,
                )
            )
            session.commit()

    def geocoded(self, **fields: object) -> GeocodedPlace:
        values = dict(
            name="Fushimi Inari Taisha",
            country="Japan",
            region="Kyoto",
            city="Kyoto",
            district="Fushimi-ku",
            latitude=34.9671402,
            longitude=135.7726717,
        )
        values.update(fields)
        return GeocodedPlace(**values)

    # ---------- raw GPS ----------

    def test_raw_gps_prefers_representative(self) -> None:
        no_gps = self.add_photo()
        with_gps = self.add_photo(latitude=10.0, longitude=20.0)
        logical_photo_id = self.add_logical_photo(
            [(no_gps, "raw_original"), (with_gps, "standard_image")],
            representative=with_gps,
        )
        with self.SessionLocal() as session:
            position = raw_gps(session, logical_photo_id)
        self.assertEqual((position.latitude, position.longitude), (10.0, 20.0))

    def test_raw_gps_falls_back_to_any_member(self) -> None:
        no_gps = self.add_photo()
        with_gps = self.add_photo(latitude=1.5, longitude=-2.5)
        logical_photo_id = self.add_logical_photo(
            [(no_gps, "standard_image"), (with_gps, "raw_original")],
            representative=no_gps,
        )
        with self.SessionLocal() as session:
            position = raw_gps(session, logical_photo_id)
        self.assertEqual((position.latitude, position.longitude), (1.5, -2.5))

    def test_raw_gps_absent_or_unknown(self) -> None:
        no_gps = self.add_photo()
        logical_photo_id = self.add_logical_photo([(no_gps, "standard_image")])
        with self.SessionLocal() as session:
            self.assertIsNone(raw_gps(session, logical_photo_id))
            self.assertIsNone(raw_gps(session, 999999))

    def test_raw_gps_requires_both_coordinates(self) -> None:
        only_latitude = self.add_photo(latitude=10.0)
        logical_photo_id = self.add_logical_photo([(only_latitude, "standard_image")])
        with self.SessionLocal() as session:
            self.assertIsNone(raw_gps(session, logical_photo_id))

    # ---------- effective location ----------

    def test_effective_location_without_assignment(self) -> None:
        logical_photo_id = self.add_gps_logical_photo()
        with self.SessionLocal() as session:
            effective = get_effective_location(session, logical_photo_id)
        self.assertIsNotNone(effective.raw)
        self.assertIsNone(effective.assignment)
        self.assertIsNone(effective.place)
        self.assertIsNone(effective.layer)
        self.assertFalse(effective.is_user_decision)

    def test_effective_location_auto_layer(self) -> None:
        logical_photo_id = self.add_gps_logical_photo()
        place_id = self.add_place()
        with self.SessionLocal() as session:
            save_auto_location(session, logical_photo_id, session.get(Place, place_id))
            session.commit()
        with self.SessionLocal() as session:
            effective = get_effective_location(session, logical_photo_id)
        self.assertEqual(effective.layer, LOCATION_LAYER_AUTO)
        self.assertEqual(effective.place.id, place_id)
        self.assertEqual(effective.assignment.source, "reverse_geocode")
        self.assertIsNotNone(effective.raw)

    def test_effective_location_user_layers(self) -> None:
        for confirmed, manual_override in ((True, False), (True, True)):
            with self.subTest(confirmed=confirmed, manual_override=manual_override):
                logical_photo_id = self.add_gps_logical_photo()
                place_id = self.add_place(name=f"User place {confirmed}-{manual_override}")
                self.add_placeholder_assignment(
                    logical_photo_id,
                    place_id,
                    confirmed=confirmed,
                    manual_override=manual_override,
                )
                with self.SessionLocal() as session:
                    effective = get_effective_location(session, logical_photo_id)
                self.assertEqual(effective.layer, LOCATION_LAYER_USER)
                self.assertTrue(effective.is_user_decision)

    def test_effective_location_unknown_logical_photo(self) -> None:
        with self.SessionLocal() as session:
            self.assertIsNone(get_effective_location(session, 424242))

    # ---------- place identity ----------

    def test_find_or_create_place_reuses_identical_place(self) -> None:
        with self.SessionLocal() as session:
            first, created_first = find_or_create_place(session, self.geocoded())
            second, created_second = find_or_create_place(session, self.geocoded())
            session.commit()
            self.assertEqual(first.id, second.id)
        self.assertTrue(created_first)
        self.assertFalse(created_second)
        with self.SessionLocal() as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(Place)), 1)

    def test_find_or_create_place_is_null_safe_and_level_aware(self) -> None:
        minimal = self.geocoded(
            name="Somewhere", country=None, region=None, city=None, district=None,
            latitude=None, longitude=None,
        )
        with self.SessionLocal() as session:
            first, _ = find_or_create_place(session, minimal)
            same, _ = find_or_create_place(session, minimal)
            different, _ = find_or_create_place(session, self.geocoded(name="Elsewhere"))
            session.commit()
            self.assertEqual(first.id, same.id)
            self.assertNotEqual(first.id, different.id)
        with self.SessionLocal() as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(Place)), 2)

    def test_find_or_create_place_fills_missing_coordinates_only(self) -> None:
        place_id = self.add_place(name="Fushimi Inari Taisha", country="Japan",
                                  region="Kyoto", city="Kyoto", district="Fushimi-ku")
        with self.SessionLocal() as session:
            place, created = find_or_create_place(
                session,
                self.geocoded(latitude=34.9671402, longitude=135.7726717),
            )
            returned_place_id = place.id
            session.commit()
        self.assertFalse(created)
        self.assertEqual(returned_place_id, place_id)
        with self.SessionLocal() as session:
            stored = session.get(Place, place_id)
            self.assertAlmostEqual(stored.latitude, 34.9671402)
            self.assertAlmostEqual(stored.longitude, 135.7726717)
            find_or_create_place(
                session,
                self.geocoded(latitude=1.0, longitude=2.0),
            )
            session.commit()
            self.assertAlmostEqual(stored.latitude, 34.9671402)

    # ---------- guarded automatic writes ----------

    def test_save_auto_location_creates_reverse_geocode_suggestion(self) -> None:
        logical_photo_id = self.add_gps_logical_photo()
        place_id = self.add_place()
        with self.SessionLocal() as session:
            result = save_auto_location(
                session, logical_photo_id, session.get(Place, place_id)
            )
            session.commit()
        self.assertEqual(result.status, "created")
        with self.SessionLocal() as session:
            assignment = session.scalar(select(LogicalPhotoLocation))
            self.assertEqual(assignment.place_id, place_id)
            self.assertEqual(assignment.source, "reverse_geocode")
            self.assertEqual(assignment.confidence, 0.8)
            self.assertFalse(assignment.confirmed)
            self.assertFalse(assignment.manual_override)

    def test_save_auto_location_is_idempotent(self) -> None:
        logical_photo_id = self.add_gps_logical_photo()
        place_id = self.add_place()
        with self.SessionLocal() as session:
            place = session.get(Place, place_id)
            save_auto_location(session, logical_photo_id, place)
            result = save_auto_location(session, logical_photo_id, place)
            session.commit()
        self.assertEqual(result.status, "unchanged")

    def test_save_auto_location_updates_its_own_suggestion(self) -> None:
        logical_photo_id = self.add_gps_logical_photo()
        first_place = self.add_place(name="Old suggestion")
        second_place = self.add_place(name="New suggestion")
        with self.SessionLocal() as session:
            save_auto_location(session, logical_photo_id, session.get(Place, first_place))
            result = save_auto_location(
                session, logical_photo_id, session.get(Place, second_place)
            )
            session.commit()
        self.assertEqual(result.status, "updated")
        with self.SessionLocal() as session:
            assignments = session.scalars(select(LogicalPhotoLocation)).all()
            self.assertEqual(len(assignments), 1)
            self.assertEqual(assignments[0].place_id, second_place)

    def test_save_auto_location_never_overwrites_user_decisions(self) -> None:
        cases = (
            {"confirmed": True, "manual_override": False, "source": "gps"},
            {"confirmed": True, "manual_override": True, "source": "manual"},
        )
        for index, case in enumerate(cases):
            with self.subTest(case=case):
                logical_photo_id = self.add_gps_logical_photo(
                    latitude=30.0 + index, longitude=130.0 + index
                )
                user_place = self.add_place(name=f"User place {index}")
                automatic_place = self.add_place(name=f"Automatic place {index}")
                self.add_placeholder_assignment(
                    logical_photo_id,
                    user_place,
                    confirmed=case["confirmed"],
                    manual_override=case["manual_override"],
                    source=case["source"],
                )
                with self.SessionLocal() as session:
                    result = save_auto_location(
                        session, logical_photo_id, session.get(Place, automatic_place)
                    )
                    session.commit()
                self.assertEqual(result.status, "protected")
                with self.SessionLocal() as session:
                    assignment = session.scalar(
                        select(LogicalPhotoLocation).where(
                            LogicalPhotoLocation.logical_photo_id == logical_photo_id
                        )
                    )
                    self.assertEqual(assignment.place_id, user_place)
                    self.assertEqual(assignment.source, case["source"])
                    self.assertEqual(assignment.confidence, 1.0)

    def test_save_auto_location_validates_input(self) -> None:
        logical_photo_id = self.add_gps_logical_photo()
        place_id = self.add_place()
        with self.SessionLocal() as session:
            place = session.get(Place, place_id)
            for source in ("manual", "unknown", "folder_import"):
                with self.subTest(source=source):
                    with self.assertRaises(ValueError):
                        save_auto_location(session, logical_photo_id, place, source=source)
            for confidence in (-0.01, 1.01):
                with self.subTest(confidence=confidence):
                    with self.assertRaises(ValueError):
                        save_auto_location(
                            session, logical_photo_id, place, confidence=confidence
                        )
            with self.assertRaises(ValueError):
                save_auto_location(session, 999999, place)
            with self.assertRaises(ValueError):
                save_auto_location(session, logical_photo_id, Place(name="unsaved"))

    # ---------- read-only analysis ----------

    def test_analyze_gps_locations_counts(self) -> None:
        needs = self.add_gps_logical_photo(latitude=1.0, longitude=1.0)
        auto = self.add_gps_logical_photo(latitude=2.0, longitude=2.0)
        protected = self.add_gps_logical_photo(latitude=3.0, longitude=3.0)
        no_gps = self.add_photo()
        self.add_logical_photo([(no_gps, "standard_image")])
        auto_place = self.add_place(name="Auto place")
        protected_place = self.add_place(name="User place")
        with self.SessionLocal() as session:
            save_auto_location(session, auto, session.get(Place, auto_place))
            session.commit()
        self.add_placeholder_assignment(protected, protected_place)

        with self.SessionLocal() as session:
            analysis = analyze_gps_locations(session)
        self.assertEqual(analysis.logical_photos, 4)
        self.assertEqual(analysis.with_gps, 3)
        self.assertEqual(analysis.user_protected, 1)
        self.assertEqual(analysis.auto_assigned, 1)
        self.assertEqual(analysis.needs_geocoding, 1)
        self.assertEqual(analysis.missing_gps, 1)
        with self.SessionLocal() as session:
            self.assertEqual(
                session.scalar(select(func.count()).select_from(LogicalPhotoLocation)), 2
            )

    # ---------- batch runner ----------

    def make_geocoder(self, calls: list, failing_latitudes=()):
        def geocode(latitude: float, longitude: float) -> GeocodedPlace:
            calls.append((latitude, longitude))
            if any(abs(latitude - value) < 1e-9 for value in failing_latitudes):
                raise GeocodingError("simulated provider failure")
            return GeocodedPlace(
                name="Kyoto",
                country="Japan",
                region="Kyoto",
                city="Kyoto",
                latitude=35.0,
                longitude=135.0,
            )

        return geocode

    def test_batch_creates_places_and_skips_protected(self) -> None:
        first = self.add_gps_logical_photo(latitude=1.0, longitude=1.0)
        second = self.add_gps_logical_photo(latitude=2.0, longitude=2.0)
        protected = self.add_gps_logical_photo(latitude=3.0, longitude=3.0)
        no_gps = self.add_photo()
        self.add_logical_photo([(no_gps, "standard_image")])
        self.add_placeholder_assignment(protected, self.add_place(name="User place"))
        calls: list = []
        with self.SessionLocal() as session:
            result = apply_gps_geocoding(session, self.make_geocoder(calls))
        self.assertEqual(
            (result.logical_photos, result.with_gps, result.protected_skipped),
            (4, 3, 1),
        )
        self.assertEqual((result.geocoded, result.created, result.updated), (2, 2, 0))
        self.assertEqual(result.places_created, 1)
        self.assertEqual(result.errors, [])
        with self.SessionLocal() as session:
            assignments = session.scalars(select(LogicalPhotoLocation)).all()
            self.assertEqual(len(assignments), 3)
            self.assertEqual(
                session.scalar(select(func.count()).select_from(Place)), 2
            )
            sources = {assignment.source for assignment in assignments}
            self.assertEqual(sources, {"manual", "reverse_geocode"})
        self.assertEqual(len(calls), 2)

    def test_batch_skips_existing_auto_unless_refresh(self) -> None:
        logical_photo_id = self.add_gps_logical_photo()
        with self.SessionLocal() as session:
            result = apply_gps_geocoding(session, self.make_geocoder([]))
        self.assertEqual((result.geocoded, result.created), (1, 1))

        calls: list = []
        with self.SessionLocal() as session:
            skipped = apply_gps_geocoding(session, self.make_geocoder(calls))
            refreshed = apply_gps_geocoding(
                session, self.make_geocoder(calls), refresh_auto=True
            )
        self.assertEqual((skipped.geocoded, skipped.already_auto_skipped), (0, 1))
        self.assertEqual((refreshed.geocoded, refreshed.unchanged), (1, 1))
        self.assertEqual(len(calls), 1)

    def test_batch_continues_after_a_single_photo_error(self) -> None:
        failing = self.add_gps_logical_photo(latitude=1.0, longitude=1.0)
        working = self.add_gps_logical_photo(latitude=2.0, longitude=2.0)
        calls: list = []
        geocoder = self.make_geocoder(calls, failing_latitudes=(1.0,))
        with self.SessionLocal() as session:
            result = apply_gps_geocoding(session, geocoder)
        self.assertEqual(result.geocoded, 1)
        self.assertEqual(len(result.errors), 1)
        self.assertEqual(result.errors[0].logical_photo_id, failing)
        self.assertIn("simulated", result.errors[0].message)
        with self.SessionLocal() as session:
            assignments = session.scalars(select(LogicalPhotoLocation)).all()
            self.assertEqual([assignment.logical_photo_id for assignment in assignments], [working])

    def test_batch_contains_unexpected_geocoder_errors(self) -> None:
        failing = self.add_gps_logical_photo(latitude=1.0, longitude=1.0)
        working = self.add_gps_logical_photo(latitude=2.0, longitude=2.0)

        def geocoder(latitude: float, longitude: float) -> GeocodedPlace:
            if latitude == 1.0:
                raise RuntimeError("unexpected geocoder bug")
            return GeocodedPlace(
                name="Kyoto", country="Japan", region="Kyoto", city="Kyoto",
                latitude=35.0, longitude=135.0,
            )

        with self.SessionLocal() as session:
            result = apply_gps_geocoding(session, geocoder)
        self.assertEqual(result.geocoded, 1)
        self.assertEqual(len(result.errors), 1)
        self.assertEqual(result.errors[0].logical_photo_id, failing)
        self.assertEqual(result.errors[0].error_type, "RuntimeError")
        self.assertIn("unexpected geocoder bug", result.errors[0].message)
        with self.SessionLocal() as session:
            assignments = session.scalars(select(LogicalPhotoLocation)).all()
            self.assertEqual(
                [assignment.logical_photo_id for assignment in assignments], [working]
            )

    def test_batch_late_protection_rolls_back_candidate_place(self) -> None:
        logical_photo_id = self.add_gps_logical_photo()
        user_place = self.add_place(name="User place")
        self.add_placeholder_assignment(logical_photo_id, user_place, source="manual")

        def geocoder(latitude: float, longitude: float) -> GeocodedPlace:
            return GeocodedPlace(name="Candidate place", country="Japan")

        # Simulate a row that still looked automatic to the batch snapshot and
        # then failed the guarded UPDATE because it is now a human decision.
        with patch(
            "app.services.location_assignments.is_user_decision",
            side_effect=[False, False],
        ):
            with self.SessionLocal() as session:
                result = apply_gps_geocoding(session, geocoder, refresh_auto=True)

        self.assertEqual(result.protected_skipped, 1)
        self.assertEqual((result.geocoded, result.created, result.places_created), (0, 0, 0))
        with self.SessionLocal() as session:
            self.assertEqual(
                session.scalar(select(func.count()).select_from(Place)), 1
            )
            names = {place.name for place in session.scalars(select(Place))}
            self.assertNotIn("Candidate place", names)
            assignment = session.scalar(select(LogicalPhotoLocation))
            self.assertEqual(assignment.place_id, user_place)
            self.assertTrue(assignment.confirmed)
            self.assertTrue(assignment.manual_override)

    def test_batch_limit_bounds_processed_photos(self) -> None:
        for index in range(3):
            self.add_gps_logical_photo(
                latitude=float(index + 1), longitude=float(index + 1)
            )
        calls: list = []
        with self.SessionLocal() as session:
            result = apply_gps_geocoding(
                session, self.make_geocoder(calls), limit=2
            )
        self.assertEqual((result.geocoded, result.created), (2, 2))
        self.assertEqual(result.with_gps, 3)
        self.assertEqual(len(calls), 2)
        with self.SessionLocal() as session:
            self.assertEqual(
                session.scalar(select(func.count()).select_from(LogicalPhotoLocation)), 2
            )