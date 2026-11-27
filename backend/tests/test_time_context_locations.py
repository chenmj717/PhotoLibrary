"""Time-context place suggestions for GPS-less Logical Photos."""

import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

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
from app.services.time_context_locations import (
    TIME_CONTEXT_SOURCE,
    TimeContextAnalysis,
    TimeContextSuggestion,
    analyze_time_context_suggestions,
    apply_time_context_suggestions,
)

BASE_TIME = datetime(2026, 9, 5, 9, 0, 0)


class TimeContextLocationsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        database_path = Path(self.temporary_dir.name) / "时间邻近.db"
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

    def at(self, minutes: float) -> datetime:
        return BASE_TIME + timedelta(minutes=minutes)

    def add_logical_photo(
        self,
        capture_time,
        *,
        latitude: float = None,
        longitude: float = None,
    ) -> int:
        self.serial += 1
        name = f"照片-{self.serial}.JPG"
        with self.SessionLocal() as session:
            photo = Photo(
                file_path=f"C:\\synthetic\\{name}",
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

    def add_place(self, name: str = "Fushimi Inari Taisha") -> int:
        with self.SessionLocal() as session:
            place = Place(name=name, country="Japan", city="Kyoto")
            session.add(place)
            session.flush()
            place_id = place.id
            session.commit()
            return place_id

    def locate(
        self,
        logical_photo_id: int,
        place_id: int,
        *,
        source: str = "reverse_geocode",
        confirmed: bool = False,
        manual_override: bool = False,
        confidence: float = 0.8,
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

    def analyze(self, *, window_minutes: int = 30) -> TimeContextAnalysis:
        with self.SessionLocal() as session:
            return analyze_time_context_suggestions(
                session, window_minutes=window_minutes
            )

    def suggestion_for(self, logical_photo_id: int, place_id: int, place_name: str = "Place") -> TimeContextSuggestion:
        return TimeContextSuggestion(
            logical_photo_id=logical_photo_id,
            capture_time=self.at(10),
            place_id=place_id,
            place_name=place_name,
            confidence=0.6,
            nearest_seconds=300,
            anchors_before=1,
            anchors_after=0,
        )

    def manual_analysis(self, suggestions):
        return TimeContextAnalysis(
            logical_photos=0,
            targets_without_location=len(suggestions),
            located_anchors=0,
            suggestions=suggestions,
            ambiguous=0,
            no_anchor_in_window=0,
            ignored_with_gps=0,
            ignored_without_capture_time=0,
        )

    # ---------- analysis ----------

    def test_two_sided_same_place_is_a_suggestion(self) -> None:
        place_id = self.add_place()
        self.locate(self.add_logical_photo(self.at(0)), place_id)
        self.locate(self.add_logical_photo(self.at(20)), place_id)
        target = self.add_logical_photo(self.at(10))
        analysis = self.analyze()
        self.assertEqual(analysis.located_anchors, 2)
        self.assertEqual(analysis.targets_without_location, 1)
        self.assertEqual(analysis.ambiguous, 0)
        self.assertEqual(len(analysis.suggestions), 1)
        suggestion = analysis.suggestions[0]
        self.assertEqual(suggestion.logical_photo_id, target)
        self.assertEqual(suggestion.place_id, place_id)
        self.assertEqual((suggestion.anchors_before, suggestion.anchors_after), (1, 1))
        self.assertEqual(suggestion.nearest_seconds, 600)
        self.assertGreater(suggestion.confidence, 0.7)
        self.assertLessEqual(suggestion.confidence, 0.9)

    def test_single_side_has_lower_confidence_than_two_sided(self) -> None:
        place_id = self.add_place()
        anchor = self.add_logical_photo(self.at(0))
        self.locate(anchor, place_id)
        target = self.add_logical_photo(self.at(10))

        single = self.analyze()
        self.assertEqual(len(single.suggestions), 1)
        single_confidence = single.suggestions[0].confidence
        self.assertEqual(single.suggestions[0].anchors_after, 0)

        second_anchor = self.add_logical_photo(self.at(20))
        self.locate(second_anchor, place_id)
        two_sided = self.analyze()
        target_suggestion = next(
            suggestion for suggestion in two_sided.suggestions
            if suggestion.logical_photo_id == target
        )
        self.assertEqual(target_suggestion.anchors_after, 1)
        self.assertGreater(target_suggestion.confidence, single_confidence)

    def test_different_places_are_ambiguous_and_skipped(self) -> None:
        first_place = self.add_place("A place")
        second_place = self.add_place("B place")
        self.locate(self.add_logical_photo(self.at(0)), first_place)
        self.locate(self.add_logical_photo(self.at(20)), second_place)
        self.add_logical_photo(self.at(10))
        analysis = self.analyze()
        self.assertEqual(analysis.ambiguous, 1)
        self.assertEqual(analysis.suggestions, [])

    def test_window_boundary_and_outside_window(self) -> None:
        place_id = self.add_place()
        self.locate(self.add_logical_photo(self.at(0)), place_id)
        self.add_logical_photo(self.at(30))
        self.add_logical_photo(self.at(31))
        analysis = self.analyze(window_minutes=30)
        self.assertEqual(len(analysis.suggestions), 1)
        self.assertEqual(analysis.suggestions[0].nearest_seconds, 1800)
        self.assertEqual(analysis.no_anchor_in_window, 1)

    def test_nearest_anchor_wins(self) -> None:
        place_id = self.add_place()
        self.locate(self.add_logical_photo(self.at(0)), place_id)
        self.locate(self.add_logical_photo(self.at(5)), place_id)
        self.add_logical_photo(self.at(10))
        analysis = self.analyze()
        self.assertEqual(analysis.suggestions[0].nearest_seconds, 300)

    def test_equal_capture_time_is_not_evidence(self) -> None:
        place_id = self.add_place()
        self.locate(self.add_logical_photo(self.at(10)), place_id)
        self.add_logical_photo(self.at(10))
        analysis = self.analyze()
        self.assertEqual(analysis.suggestions, [])
        self.assertEqual(analysis.no_anchor_in_window, 1)

    def test_confirmed_time_context_row_can_anchor(self) -> None:
        place_id = self.add_place()
        confirmed = self.add_logical_photo(self.at(0))
        self.locate(
            confirmed,
            place_id,
            source=TIME_CONTEXT_SOURCE,
            confirmed=True,
        )
        self.add_logical_photo(self.at(10))
        analysis = self.analyze()
        self.assertEqual(analysis.located_anchors, 1)
        self.assertEqual(len(analysis.suggestions), 1)

    def test_target_and_anchor_selection_rules(self) -> None:
        place_id = self.add_place()
        auto_anchor = self.add_logical_photo(self.at(0))
        self.locate(auto_anchor, place_id, source="reverse_geocode")
        user_anchor = self.add_logical_photo(self.at(1))
        self.locate(user_anchor, place_id, source="manual", confirmed=True, manual_override=True)
        time_context_photo = self.add_logical_photo(self.at(2))
        self.locate(time_context_photo, place_id, source=TIME_CONTEXT_SOURCE)
        self.add_logical_photo(self.at(3), latitude=35.0, longitude=135.0)
        self.add_logical_photo(None)
        self.add_logical_photo(self.at(120))
        analysis = self.analyze()
        self.assertEqual(analysis.logical_photos, 6)
        self.assertEqual(analysis.located_anchors, 2)
        self.assertEqual(analysis.ignored_with_gps, 1)
        self.assertEqual(analysis.ignored_without_capture_time, 1)
        self.assertEqual(analysis.targets_without_location, 1)
        self.assertEqual(analysis.suggestions, [])
        self.assertEqual(analysis.no_anchor_in_window, 1)

    def test_time_context_rows_are_not_anchors(self) -> None:
        place_id = self.add_place()
        self.locate(
            self.add_logical_photo(self.at(0)),
            place_id,
            source=TIME_CONTEXT_SOURCE,
            confidence=0.5,
        )
        analysis = self.analyze()
        self.assertEqual(analysis.located_anchors, 0)
        self.assertEqual(analysis.targets_without_location, 0)

    def test_analysis_is_read_only(self) -> None:
        place_id = self.add_place()
        self.locate(self.add_logical_photo(self.at(0)), place_id)
        self.add_logical_photo(self.at(10))
        with self.SessionLocal() as session:
            before = (
                session.scalar(select(func.count()).select_from(Place)),
                session.scalar(select(func.count()).select_from(LogicalPhotoLocation)),
            )
        self.analyze()
        with self.SessionLocal() as session:
            after = (
                session.scalar(select(func.count()).select_from(Place)),
                session.scalar(select(func.count()).select_from(LogicalPhotoLocation)),
            )
        self.assertEqual(before, after)

    def test_invalid_window_is_rejected(self) -> None:
        with self.SessionLocal() as session:
            for window in (0, -5):
                with self.subTest(window=window):
                    with self.assertRaises(ValueError):
                        analyze_time_context_suggestions(session, window_minutes=window)

    def test_confidence_is_monotonic_with_distance(self) -> None:
        place_id = self.add_place()
        self.locate(self.add_logical_photo(self.at(0)), place_id)
        self.add_logical_photo(self.at(2))
        self.add_logical_photo(self.at(25))
        analysis = self.analyze()
        by_target = {suggestion.logical_photo_id: suggestion for suggestion in analysis.suggestions}
        near = by_target[[s.logical_photo_id for s in analysis.suggestions if s.nearest_seconds == 120][0]]
        far = by_target[[s.logical_photo_id for s in analysis.suggestions if s.nearest_seconds == 1500][0]]
        self.assertGreater(near.confidence, far.confidence)
        self.assertGreaterEqual(far.confidence, 0.35)

    # ---------- apply ----------

    def test_apply_creates_time_context_assignment(self) -> None:
        place_id = self.add_place()
        self.locate(self.add_logical_photo(self.at(0)), place_id)
        target = self.add_logical_photo(self.at(10))
        analysis = self.analyze()
        with self.SessionLocal() as session:
            result = apply_time_context_suggestions(session, analysis)
        self.assertEqual((result.created, result.errors), (1, []))
        with self.SessionLocal() as session:
            assignment = session.scalar(select(LogicalPhotoLocation).where(LogicalPhotoLocation.logical_photo_id == target))
            self.assertEqual(assignment.place_id, place_id)
            self.assertEqual(assignment.source, TIME_CONTEXT_SOURCE)
            self.assertEqual(assignment.confidence, analysis.suggestions[0].confidence)
            self.assertFalse(assignment.confirmed)
            self.assertFalse(assignment.manual_override)

    def test_apply_is_idempotent_and_does_not_propagate(self) -> None:
        place_id = self.add_place()
        self.locate(self.add_logical_photo(self.at(0)), place_id)
        self.add_logical_photo(self.at(10))
        analysis = self.analyze()
        with self.SessionLocal() as session:
            apply_time_context_suggestions(session, analysis)
        repeated = self.analyze()
        self.assertEqual(repeated.suggestions, [])
        self.assertEqual(repeated.targets_without_location, 0)
        self.assertEqual(repeated.located_anchors, analysis.located_anchors)

    def test_apply_limit_bounds_writes(self) -> None:
        place_id = self.add_place()
        self.locate(self.add_logical_photo(self.at(0)), place_id)
        targets = [self.add_logical_photo(self.at(5)), self.add_logical_photo(self.at(10))]
        analysis = self.analyze()
        self.assertEqual(len(analysis.suggestions), 2)
        with self.SessionLocal() as session:
            result = apply_time_context_suggestions(session, analysis, limit=1)
        self.assertEqual((result.created, result.suggestions), (1, 2))
        with self.SessionLocal() as session:
            assigned = {
                assignment.logical_photo_id
                for assignment in session.scalars(select(LogicalPhotoLocation))
            }
        self.assertEqual(len(assigned & set(targets)), 1)

    def test_apply_protects_human_rows(self) -> None:
        user_place = self.add_place("User place")
        automatic_place = self.add_place("Automatic place")
        logical_photo_id = self.add_logical_photo(self.at(10))
        self.locate(
            logical_photo_id,
            user_place,
            source="manual",
            confirmed=True,
            manual_override=True,
        )
        analysis = TimeContextAnalysis(
            logical_photos=1,
            targets_without_location=1,
            located_anchors=0,
            suggestions=[self.suggestion_for(logical_photo_id, automatic_place)],
            ambiguous=0,
            no_anchor_in_window=0,
            ignored_with_gps=0,
            ignored_without_capture_time=0,
        )
        with self.SessionLocal() as session:
            result = apply_time_context_suggestions(session, analysis)
        self.assertEqual(result.protected, 1)
        with self.SessionLocal() as session:
            assignment = session.scalar(select(LogicalPhotoLocation))
            self.assertEqual(assignment.place_id, user_place)
            self.assertTrue(assignment.confirmed)
            self.assertTrue(assignment.manual_override)

    def test_apply_records_errors_and_continues(self) -> None:
        place_id = self.add_place()
        self.locate(self.add_logical_photo(self.at(0)), place_id)
        working_target = self.add_logical_photo(self.at(10))
        broken_target = self.add_logical_photo(self.at(10))
        analysis = TimeContextAnalysis(
            logical_photos=2,
            targets_without_location=2,
            located_anchors=1,
            suggestions=[
                self.suggestion_for(broken_target, 999999, "Missing place"),
                self.suggestion_for(working_target, place_id, "Fushimi Inari Taisha"),
            ],
            ambiguous=0,
            no_anchor_in_window=0,
            ignored_with_gps=0,
            ignored_without_capture_time=0,
        )
        with self.SessionLocal() as session:
            result = apply_time_context_suggestions(session, analysis)
        self.assertEqual(result.created, 1)
        self.assertEqual(len(result.errors), 1)
        self.assertEqual(result.errors[0].logical_photo_id, broken_target)
        self.assertEqual(result.errors[0].error_type, "LocationIntegrityError")
        with self.SessionLocal() as session:
            assigned = {
                assignment.logical_photo_id
                for assignment in session.scalars(select(LogicalPhotoLocation))
            }
        self.assertIn(working_target, assigned)
        self.assertNotIn(broken_target, assigned)

    def test_apply_skips_target_that_gained_stronger_assignment(self) -> None:
        reverse_place = self.add_place("Reverse place")
        time_place = self.add_place("Time place")
        target = self.add_logical_photo(self.at(10))
        analysis = self.manual_analysis(
            [self.suggestion_for(target, time_place, "Time place")]
        )
        self.locate(target, reverse_place, source="reverse_geocode", confidence=0.9)

        with self.SessionLocal() as session:
            result = apply_time_context_suggestions(session, analysis)
        self.assertEqual((result.created, result.skipped, result.protected), (0, 1, 0))
        with self.SessionLocal() as session:
            assignment = session.scalar(select(LogicalPhotoLocation))
            self.assertEqual(assignment.place_id, reverse_place)
            self.assertEqual(assignment.source, "reverse_geocode")
            self.assertEqual(assignment.confidence, 0.9)

    def test_apply_skips_target_that_gained_raw_gps(self) -> None:
        place_id = self.add_place()
        target = self.add_logical_photo(self.at(10))
        analysis = self.manual_analysis(
            [self.suggestion_for(target, place_id)]
        )
        with self.SessionLocal() as session:
            logical_photo = session.get(LogicalPhoto, target)
            photo = session.get(Photo, logical_photo.representative_photo_id)
            photo.latitude = 35.0
            photo.longitude = 135.0
            session.commit()

        with self.SessionLocal() as session:
            result = apply_time_context_suggestions(session, analysis)
        self.assertEqual((result.created, result.skipped), (0, 1))
        with self.SessionLocal() as session:
            self.assertIsNone(session.scalar(select(LogicalPhotoLocation)))

    def test_apply_invalid_limit_is_rejected(self) -> None:
        analysis = TimeContextAnalysis(
            logical_photos=0,
            targets_without_location=0,
            located_anchors=0,
            suggestions=[],
            ambiguous=0,
            no_anchor_in_window=0,
            ignored_with_gps=0,
            ignored_without_capture_time=0,
        )
        with self.SessionLocal() as session:
            with self.assertRaises(ValueError):
                apply_time_context_suggestions(session, analysis, limit=0)