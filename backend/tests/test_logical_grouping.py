import tempfile
import unittest
from datetime import datetime
from pathlib import Path, PureWindowsPath

from sqlalchemy import create_engine, event, func, inspect, select, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, _enable_sqlite_foreign_keys
from app.models import LogicalPhoto, LogicalPhotoMember, Photo
from app.services.logical_grouping import (
    ExistingGroupingConflict,
    analyze_incremental_groups,
    analyze_logical_groups,
    apply_incremental_groups,
    apply_logical_groups,
)


CAPTURE_TIME = datetime(2026, 9, 5, 13, 43, 21)


class LogicalGroupingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        database_path = Path(self.temporary_dir.name) / "logical-test.db"
        self.engine = create_engine(URL.create("sqlite+pysqlite", database=str(database_path)))
        event.listen(self.engine, "connect", _enable_sqlite_foreign_keys)
        Base.metadata.create_all(bind=self.engine)
        self.SessionLocal = sessionmaker(bind=self.engine)

    def tearDown(self) -> None:
        self.engine.dispose()
        self.temporary_dir.cleanup()

    def photo(self, file_name: str, directory: str = "同一目录", **changes: object) -> Photo:
        fields = dict(
            file_path=str(PureWindowsPath("C:/Synthetic Photos") / directory / file_name),
            file_name=file_name,
            extension=Path(file_name).suffix,
            file_size=1,
            capture_time=CAPTURE_TIME,
            camera_model="NIKON D750",
            iso=200,
            focal_length=35.0,
            aperture=2.8,
            shutter_speed=0.008,
        )
        fields.update(changes)
        return Photo(**fields)

    def insert(self, *photos: Photo) -> list[int]:
        with self.SessionLocal() as session:
            session.add_all(photos)
            session.commit()
            return [photo.id for photo in photos]

    def analyze(self):
        with self.SessionLocal() as session:
            return analyze_logical_groups(session)

    def apply(self, analysis):
        with self.SessionLocal() as session:
            return apply_logical_groups(session, analysis)

    def analyze_incremental(self):
        with self.SessionLocal() as session:
            return analyze_incremental_groups(session)

    def apply_incremental(self):
        with self.SessionLocal() as session:
            return apply_incremental_groups(session)

    def snapshots(self) -> tuple:
        with self.SessionLocal() as session:
            groups = [
                (
                    group.id,
                    group.representative_photo_id,
                    group.grouping_method,
                    group.created_at,
                    group.updated_at,
                )
                for group in session.scalars(
                    select(LogicalPhoto).order_by(LogicalPhoto.id)
                )
            ]
            members = [
                (
                    member.id,
                    member.logical_photo_id,
                    member.photo_id,
                    member.role,
                    member.match_method,
                    member.confidence,
                    member.created_at,
                )
                for member in session.scalars(
                    select(LogicalPhotoMember).order_by(LogicalPhotoMember.id)
                )
            ]
        return groups, members

    def test_tables_fields_and_unique_constraint(self) -> None:
        inspector = inspect(self.engine)
        self.assertIn("logical_photos", inspector.get_table_names())
        self.assertIn("logical_photo_members", inspector.get_table_names())
        self.assertEqual(
            {column["name"] for column in inspector.get_columns("logical_photos")},
            {"id", "representative_photo_id", "grouping_method", "created_at", "updated_at"},
        )
        self.assertEqual(
            {column["name"] for column in inspector.get_columns("logical_photo_members")},
            {"id", "logical_photo_id", "photo_id", "role", "match_method", "confidence", "created_at"},
        )
        self.assertIn(
            ("photo_id",),
            {tuple(constraint["column_names"]) for constraint in inspector.get_unique_constraints("logical_photo_members")},
        )

    def test_exact_raw_jpg_pair_and_jpg_representative(self) -> None:
        raw_id, jpg_id = self.insert(self.photo("IMG_0001.NEF"), self.photo("img_0001.JPG"))
        analysis = self.analyze()
        self.assertEqual((analysis.physical_assets, analysis.pair_candidates, analysis.strict_matches), (2, 1, 1))
        self.assertEqual((analysis.candidate_conflicts, analysis.singletons, analysis.expected_logical_photos), (0, 0, 1))
        result = self.apply(analysis)
        self.assertFalse(result.unchanged)
        with self.SessionLocal() as session:
            group = session.scalar(select(LogicalPhoto))
            members = session.scalars(select(LogicalPhotoMember).order_by(LogicalPhotoMember.photo_id)).all()
            self.assertEqual(group.representative_photo_id, jpg_id)
            self.assertEqual(group.grouping_method, "raw_standard_exact")
            self.assertEqual({member.photo_id for member in members}, {raw_id, jpg_id})
            self.assertEqual({member.role for member in members}, {"raw_original", "standard_image"})
            self.assertTrue(all(member.match_method == "raw_standard_exact" and member.confidence == 1.0 for member in members))

    def test_different_directories_never_pair(self) -> None:
        self.insert(self.photo("IMG_0001.NEF", "TripA"), self.photo("IMG_0001.JPG", "TripB"))
        analysis = self.analyze()
        self.assertEqual((analysis.pair_candidates, analysis.strict_matches, analysis.singletons), (0, 0, 2))

    def test_capture_time_conflict_falls_back_to_name_pair(self) -> None:
        raw_id, jpg_id = self.insert(
            self.photo("IMG_0001.NEF"),
            self.photo("IMG_0001.JPG", capture_time=datetime(2026, 9, 5, 13, 43, 22)),
        )
        analysis = self.analyze()
        self.assertEqual(
            (
                analysis.pair_candidates,
                analysis.strict_matches,
                analysis.name_matches,
                analysis.candidate_conflicts,
                analysis.singletons,
            ),
            (1, 0, 1, 1, 0),
        )
        self.assertEqual(analysis.conflict_reasons, {"capture_time": 1})
        plan = analysis.groups[0]
        self.assertEqual(plan.grouping_method, "raw_standard_name")
        self.assertEqual(plan.representative_photo_id, jpg_id)
        self.assertEqual(
            [
                (member.photo_id, member.role, member.match_method, member.confidence)
                for member in plan.members
            ],
            [
                (raw_id, "raw_original", "raw_standard_name", 0.8),
                (jpg_id, "standard_image", "raw_standard_name", 0.8),
            ],
        )
        result = self.apply(analysis)
        self.assertEqual((result.logical_photos, result.members, result.two_member_groups), (1, 2, 1))
        with self.SessionLocal() as session:
            group = session.scalar(select(LogicalPhoto))
            self.assertEqual(group.grouping_method, "raw_standard_name")
            self.assertEqual(group.representative_photo_id, jpg_id)
            self.assertEqual(
                session.scalar(select(func.count()).select_from(LogicalPhotoMember)), 2
            )

    def test_missing_capture_time_falls_back_to_name_pair(self) -> None:
        self.insert(self.photo("IMG_0001.NEF", capture_time=None), self.photo("IMG_0001.JPG"))
        analysis = self.analyze()
        self.assertEqual(analysis.conflict_reasons, {"missing_capture_time": 1})
        self.assertEqual(analysis.name_matches, 1)
        self.assertEqual(analysis.expected_logical_photos, 1)

    def test_iso_and_shutter_conflicts_use_name_fallback(self) -> None:
        expected_pairs = 0
        for field, value in (("iso", 400), ("shutter_speed", 0.016)):
            with self.subTest(field=field):
                # A fresh stem avoids a uniqueness collision between subtests.
                expected_pairs += 1
                stem = f"IMG_{field}"
                self.insert(self.photo(f"{stem}.NEF"), self.photo(f"{stem}.JPG", **{field: value}))
                analysis = self.analyze()
                self.assertEqual(analysis.conflict_reasons.get(field), 1)
                self.assertEqual(analysis.name_matches, expected_pairs)
                self.assertEqual(
                    analysis.groups[0].grouping_method, "raw_standard_name"
                )

    def test_camera_focal_and_aperture_conflicts_use_name_fallback(self) -> None:
        expected_pairs = 0
        for field, value in (("camera_model", "Different camera"), ("focal_length", 50.0), ("aperture", 4.0)):
            expected_pairs += 1
            stem = f"IMG_{field}"
            self.insert(self.photo(f"{stem}.NEF"), self.photo(f"{stem}.JPG", **{field: value}))
            analysis = self.analyze()
            self.assertEqual(analysis.conflict_reasons.get(field), 1)
            self.assertEqual(analysis.name_matches, expected_pairs)
            self.assertEqual(analysis.strict_matches, 0)

    def test_small_float_rounding_is_accepted(self) -> None:
        self.insert(
            self.photo("IMG_0001.NEF"),
            self.photo("IMG_0001.JPG", focal_length=35.0005, aperture=2.8005, shutter_speed=0.008002),
        )
        self.assertEqual(self.analyze().strict_matches, 1)

    def test_capture_time_is_compared_to_the_second(self) -> None:
        self.insert(
            self.photo("IMG_0001.NEF"),
            self.photo("IMG_0001.JPG", capture_time=CAPTURE_TIME.replace(microsecond=400)),
        )
        self.assertEqual(self.analyze().strict_matches, 1)

    def test_multiple_standard_candidates_are_all_singletons(self) -> None:
        self.insert(self.photo("IMG_0001.NEF"), self.photo("IMG_0001.JPG"), self.photo("IMG_0001.JPEG"))
        analysis = self.analyze()
        self.assertEqual((analysis.pair_candidates, analysis.strict_matches, analysis.candidate_conflicts, analysis.singletons), (1, 0, 1, 3))
        self.assertEqual(analysis.conflict_reasons, {"ambiguous_candidates": 1})

    def test_raw_only_jpg_only_and_edited_media_are_singletons(self) -> None:
        self.insert(self.photo("RAW_ONLY.NEF"), self.photo("JPG_ONLY.JPG"), self.photo("EDIT_ONLY.PSD"))
        analysis = self.analyze()
        self.assertEqual((analysis.pair_candidates, analysis.strict_matches, analysis.singletons), (0, 0, 3))
        self.apply(analysis)
        with self.SessionLocal() as session:
            groups = session.scalars(select(LogicalPhoto)).all()
            members = session.scalars(select(LogicalPhotoMember)).all()
            self.assertTrue(all(group.grouping_method == "singleton" for group in groups))
            self.assertEqual({member.role for member in members}, {"raw_original", "standard_image", "edited_media"})
            self.assertTrue(all(member.match_method == "singleton" for member in members))

    def test_analysis_is_read_only(self) -> None:
        self.insert(self.photo("IMG_0001.NEF"), self.photo("IMG_0001.JPG"))
        self.assertEqual(self.analyze().strict_matches, 1)
        with self.SessionLocal() as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(LogicalPhoto)), 0)
            self.assertEqual(session.scalar(select(func.count()).select_from(LogicalPhotoMember)), 0)

    def test_photo_id_unique_constraint_rejects_second_membership(self) -> None:
        photo_id = self.insert(self.photo("IMG_0001.JPG"))[0]
        with self.SessionLocal() as session:
            first = LogicalPhoto(representative_photo_id=photo_id, grouping_method="singleton")
            second = LogicalPhoto(representative_photo_id=photo_id, grouping_method="singleton")
            session.add_all((first, second))
            session.flush()
            session.add(LogicalPhotoMember(logical_photo_id=first.id, photo_id=photo_id, role="standard_image", match_method="singleton", confidence=1.0))
            session.commit()
            session.add(LogicalPhotoMember(logical_photo_id=second.id, photo_id=photo_id, role="standard_image", match_method="singleton", confidence=1.0))
            with self.assertRaises(IntegrityError):
                session.commit()
            session.rollback()

    def test_sqlite_foreign_keys_reject_orphan_references(self) -> None:
        photo_id = self.insert(self.photo("IMG_0001.JPG"))[0]
        with self.SessionLocal() as session:
            self.assertEqual(session.execute(text("PRAGMA foreign_keys")).scalar_one(), 1)
            session.add(LogicalPhoto(representative_photo_id=999999, grouping_method="singleton"))
            with self.assertRaises(IntegrityError):
                session.commit()
            session.rollback()

            group = LogicalPhoto(representative_photo_id=photo_id, grouping_method="singleton")
            session.add(group)
            session.commit()
            session.add(
                LogicalPhotoMember(
                    logical_photo_id=group.id,
                    photo_id=999999,
                    role="standard_image",
                    match_method="singleton",
                    confidence=1.0,
                )
            )
            with self.assertRaises(IntegrityError):
                session.commit()
            session.rollback()

    def test_second_apply_is_a_true_no_op(self) -> None:
        self.insert(self.photo("IMG_0001.NEF"), self.photo("IMG_0001.JPG"), self.photo("ONLY.JPG"))
        analysis = self.analyze()
        self.apply(analysis)
        with self.SessionLocal() as session:
            group_ids_before = session.scalars(select(LogicalPhoto.id).order_by(LogicalPhoto.id)).all()
            member_ids_before = session.scalars(select(LogicalPhotoMember.id).order_by(LogicalPhotoMember.id)).all()
        result = self.apply(self.analyze())
        self.assertTrue(result.unchanged)
        self.assertEqual((result.logical_photos, result.members), (2, 3))
        with self.SessionLocal() as session:
            self.assertEqual(session.scalars(select(LogicalPhoto.id).order_by(LogicalPhoto.id)).all(), group_ids_before)
            self.assertEqual(session.scalars(select(LogicalPhotoMember.id).order_by(LogicalPhotoMember.id)).all(), member_ids_before)

    def test_existing_manual_group_is_not_rebuilt(self) -> None:
        self.insert(self.photo("IMG_0001.NEF"), self.photo("IMG_0001.JPG"))
        analysis = self.analyze()
        self.apply(analysis)
        with self.SessionLocal() as session:
            group = session.scalar(select(LogicalPhoto))
            group.grouping_method = "manual"
            session.commit()
        with self.assertRaises(ExistingGroupingConflict):
            self.apply(analysis)
        with self.SessionLocal() as session:
            self.assertEqual(session.scalar(select(LogicalPhoto)).grouping_method, "manual")
            self.assertEqual(session.scalar(select(func.count()).select_from(LogicalPhotoMember)), 2)

    def test_changed_physical_assets_block_stale_apply(self) -> None:
        self.insert(self.photo("IMG_0001.JPG"))
        analysis = self.analyze()
        self.insert(self.photo("IMG_0002.JPG"))
        with self.assertRaises(ExistingGroupingConflict):
            self.apply(analysis)
        with self.SessionLocal() as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(LogicalPhoto)), 0)

    def test_indexed_sidecar_is_rejected_instead_of_becoming_a_member(self) -> None:
        self.insert(self.photo("IMG_0001.XMP"))
        with self.assertRaises(ValueError):
            self.analyze()


    # ---------- Incremental grouping (in-app imports) ----------

    def test_incremental_on_empty_database_is_a_noop(self) -> None:
        analysis = self.analyze_incremental()
        self.assertEqual(
            (
                analysis.physical_assets,
                analysis.expected_logical_photos,
                analysis.groups,
            ),
            (0, 0, ()),
        )
        result = self.apply_incremental()
        self.assertEqual(
            (
                result.logical_photos_added,
                result.members_added,
                result.groups_after,
                result.members_after,
            ),
            (0, 0, 0, 0),
        )

    def test_incremental_on_empty_db_matches_full_apply(self) -> None:
        self.insert(
            self.photo("IMG_0001.NEF"),
            self.photo("img_0001.JPG"),
            self.photo("ONLY.JPG"),
        )
        full = self.analyze()
        incremental = self.analyze_incremental()
        self.assertEqual(
            (
                incremental.physical_assets,
                incremental.pair_candidates,
                incremental.strict_matches,
                incremental.singletons,
                incremental.expected_logical_photos,
            ),
            (
                full.physical_assets,
                full.pair_candidates,
                full.strict_matches,
                full.singletons,
                full.expected_logical_photos,
            ),
        )
        self.assertEqual(incremental.groups, full.groups)
        result = self.apply_incremental()
        self.assertEqual(
            (
                result.logical_photos_added,
                result.members_added,
                result.groups_after,
                result.members_after,
            ),
            (2, 3, 2, 3),
        )
        with self.SessionLocal() as session:
            groups = session.scalars(select(LogicalPhoto)).all()
            members = session.scalars(select(LogicalPhotoMember)).all()
            self.assertEqual(len(groups), 2)
            self.assertEqual(len(members), 3)
            self.assertEqual(
                {group.grouping_method for group in groups},
                {"raw_standard_exact", "singleton"},
            )
            pair_group = next(
                group for group in groups if group.grouping_method == "raw_standard_exact"
            )
            pair_members = [
                member
                for member in members
                if member.logical_photo_id == pair_group.id
            ]
            self.assertEqual(
                {member.role for member in pair_members},
                {"raw_original", "standard_image"},
            )

    def test_incremental_adds_only_new_groups_and_keeps_existing(self) -> None:
        self.insert(self.photo("OLD_0001.NEF"), self.photo("old_0001.JPG"))
        self.insert(self.photo("OLD_ONLY.JPG"))
        self.apply(self.analyze())
        before_groups, before_members = self.snapshots()
        self.assertEqual((len(before_groups), len(before_members)), (2, 3))

        new_raw, new_jpg, new_single = self.insert(
            self.photo("NEW_0001.NEF", "新目录"),
            self.photo("new_0001.JPG", "新目录"),
            self.photo("NEW_ONLY.JPG", "新目录"),
        )
        analysis = self.analyze_incremental()
        self.assertEqual(
            (
                analysis.physical_assets,
                analysis.strict_matches,
                analysis.singletons,
                analysis.expected_logical_photos,
            ),
            (3, 1, 1, 2),
        )
        result = self.apply_incremental()
        self.assertEqual(
            (result.logical_photos_added, result.members_added),
            (2, 3),
        )
        self.assertEqual((result.groups_after, result.members_after), (4, 6))

        after_groups, after_members = self.snapshots()
        self.assertEqual(after_groups[: len(before_groups)], before_groups)
        self.assertEqual(after_members[: len(before_members)], before_members)
        new_members = [
            member
            for member in after_members
            if member[2] in {new_raw, new_jpg, new_single}
        ]
        self.assertEqual({member[2] for member in new_members}, {new_raw, new_jpg, new_single})
        pair_members = [member for member in new_members if member[4] == "raw_standard_exact"]
        self.assertEqual({member[3] for member in pair_members}, {"raw_original", "standard_image"})
        singleton_members = [
            member for member in new_members if member[4] == "singleton"
        ]
        self.assertEqual([member[2] for member in singleton_members], [new_single])

        repeated = self.apply_incremental()
        self.assertEqual(
            (
                repeated.logical_photos_added,
                repeated.members_added,
                repeated.groups_after,
                repeated.members_after,
            ),
            (0, 0, 4, 6),
        )
        self.assertEqual(self.snapshots(), (after_groups, after_members))

    def test_incremental_ignores_existing_manual_groups(self) -> None:
        photo_id = self.insert(self.photo("MANUAL.JPG"))[0]
        with self.SessionLocal() as session:
            group = LogicalPhoto(
                representative_photo_id=photo_id, grouping_method="manual"
            )
            session.add(group)
            session.flush()
            session.add(
                LogicalPhotoMember(
                    logical_photo_id=group.id,
                    photo_id=photo_id,
                    role="standard_image",
                    match_method="manual",
                    confidence=0.5,
                )
            )
            session.commit()
        before_groups, before_members = self.snapshots()

        new_ids = self.insert(
            self.photo("NEW_A.JPG", "另一个目录"),
            self.photo("NEW_B.JPG", "另一个目录"),
        )
        analysis = self.analyze_incremental()
        self.assertEqual(
            (analysis.physical_assets, analysis.expected_logical_photos), (2, 2)
        )
        result = self.apply_incremental()
        self.assertEqual(
            (result.logical_photos_added, result.members_added),
            (2, 2),
        )
        self.assertEqual((result.groups_after, result.members_after), (3, 3))
        after_groups, after_members = self.snapshots()
        self.assertEqual(after_groups[:1], before_groups)
        self.assertEqual(after_members[:1], before_members)
        manual_group, manual_member = after_groups[0], after_members[0]
        self.assertEqual(
            (manual_group[1], manual_group[2]), (photo_id, "manual")
        )
        self.assertEqual((manual_member[2], manual_member[3], manual_member[4]), (photo_id, "standard_image", "manual"))
        self.assertEqual(
            {member[2] for member in after_members[1:]}, set(new_ids)
        )

    def test_incremental_never_merges_into_existing_groups(self) -> None:
        jpg_id = self.insert(self.photo("IMG_0001.JPG"))[0]
        self.apply(self.analyze())
        before_groups, before_members = self.snapshots()
        raw_id = self.insert(self.photo("IMG_0001.NEF"))[0]

        analysis = self.analyze_incremental()
        self.assertEqual(
            (analysis.strict_matches, analysis.singletons, analysis.expected_logical_photos),
            (0, 1, 1),
        )
        result = self.apply_incremental()
        self.assertEqual(
            (result.logical_photos_added, result.members_added, result.groups_after, result.members_after),
            (1, 1, 2, 2),
        )
        after_groups, after_members = self.snapshots()
        self.assertEqual(after_groups[:1], before_groups)
        self.assertEqual(after_members[:1], before_members)
        self.assertEqual(
            {group[1] for group in after_groups}, {jpg_id, raw_id}
        )

    def test_incremental_analysis_is_read_only(self) -> None:
        self.insert(self.photo("IMG_0001.NEF"), self.photo("IMG_0001.JPG"))
        self.assertEqual(self.analyze_incremental().strict_matches, 1)
        with self.SessionLocal() as session:
            self.assertEqual(
                session.scalar(select(func.count()).select_from(LogicalPhoto)), 0
            )
            self.assertEqual(
                session.scalar(select(func.count()).select_from(LogicalPhotoMember)),
                0,
            )

    def test_incremental_rejects_indexed_sidecar(self) -> None:
        self.insert(self.photo("IMG_0001.XMP"))
        with self.assertRaises(ValueError):
            self.analyze_incremental()

    def test_incremental_apply_requires_clean_session(self) -> None:
        with self.SessionLocal() as session:
            session.add(self.photo("PENDING.JPG"))
            with self.assertRaises(ValueError):
                apply_incremental_groups(session)

    # ---------- Apple Live Photo pairing ----------

    def test_live_photo_pair_and_representative(self) -> None:
        image_id, video_id = self.insert(
            self.photo("IMG_0001.HEIC"), self.photo("IMG_0001.MOV")
        )
        analysis = self.analyze()
        self.assertEqual(
            (
                analysis.physical_assets,
                analysis.live_photo_pairs,
                analysis.strict_matches,
                analysis.singletons,
                analysis.expected_logical_photos,
            ),
            (2, 1, 0, 0, 1),
        )
        plan = analysis.groups[0]
        self.assertEqual(plan.grouping_method, "live_photo_exact")
        self.assertEqual(plan.representative_photo_id, image_id)
        self.assertEqual(
            [(member.photo_id, member.role, member.match_method) for member in plan.members],
            [
                (image_id, "standard_image", "live_photo_exact"),
                (video_id, "live_video", "live_photo_exact"),
            ],
        )

        result = self.apply(analysis)
        self.assertEqual(
            (
                result.logical_photos,
                result.members,
                result.two_member_groups,
                result.singletons,
            ),
            (1, 2, 1, 0),
        )
        with self.SessionLocal() as session:
            group = session.scalar(select(LogicalPhoto))
            members = session.scalars(
                select(LogicalPhotoMember).order_by(LogicalPhotoMember.photo_id)
            ).all()
            self.assertEqual(group.grouping_method, "live_photo_exact")
            self.assertEqual(group.representative_photo_id, image_id)
            self.assertEqual(
                [member.role for member in members],
                ["standard_image", "live_video"],
            )
            self.assertTrue(
                all(
                    member.match_method == "live_photo_exact"
                    for member in members
                )
            )

    def test_live_photo_requires_exactly_one_image_and_video(self) -> None:
        # Different stems never pair.
        self.insert(self.photo("A.HEIC"), self.photo("B.MOV"))
        # Same stem in different directories never pairs.
        self.insert(
            self.photo("C.HEIC", "目录一"), self.photo("C.MOV", "目录二")
        )
        # RAW/JPG exact pairing stays untouched; the MOV becomes a singleton.
        raw_id, jpg_id, mov_id = self.insert(
            self.photo("D.NEF"), self.photo("D.JPG"), self.photo("D.MOV")
        )
        analysis = self.analyze()
        self.assertEqual(
            (
                analysis.live_photo_pairs,
                analysis.strict_matches,
                analysis.singletons,
                analysis.expected_logical_photos,
            ),
            (0, 1, 5, 6),
        )
        pair_plans = [
            plan for plan in analysis.groups if plan.grouping_method == "raw_standard_exact"
        ]
        self.assertEqual(len(pair_plans), 1)
        video_plan = next(
            plan
            for plan in analysis.groups
            if plan.members[0].photo_id == mov_id
        )
        self.assertEqual(video_plan.members[0].role, "video")
        self.assertTrue(raw_id and jpg_id)

    def test_incremental_live_photo_pairing(self) -> None:
        existing = self.insert(self.photo("EXISTING.JPG"))[0]
        self.apply(self.analyze())
        before_groups, before_members = self.snapshots()

        image_id, video_id = self.insert(
            self.photo("LIVE.HEIC", "新目录"),
            self.photo("LIVE.MOV", "新目录"),
        )
        analysis = self.analyze_incremental()
        self.assertEqual(
            (
                analysis.physical_assets,
                analysis.live_photo_pairs,
                analysis.expected_logical_photos,
            ),
            (2, 1, 1),
        )
        result = self.apply_incremental()
        self.assertEqual(
            (
                result.logical_photos_added,
                result.members_added,
                result.groups_after,
                result.members_after,
            ),
            (1, 2, 2, 3),
        )
        after_groups, after_members = self.snapshots()
        self.assertEqual(after_groups[:1], before_groups)
        self.assertEqual(after_members[:1], before_members)
        new_group = after_groups[1]
        self.assertEqual(new_group[1], image_id)
        self.assertEqual(new_group[2], "live_photo_exact")
        new_roles = [
            member[3]
            for member in after_members
            if member[1] == new_group[0]
        ]
        self.assertEqual(sorted(new_roles), ["live_video", "standard_image"])
        self.assertEqual(
            {member[2] for member in after_members if member[1] == new_group[0]},
            {image_id, video_id},
        )

        repeated = self.apply_incremental()
        self.assertEqual(
            (repeated.logical_photos_added, repeated.members_added), (0, 0)
        )
        self.assertEqual(self.snapshots(), (after_groups, after_members))

    def test_exact_pair_precedes_name_fallback(self) -> None:
        self.insert(
            self.photo("EXACT.NEF"),
            self.photo("EXACT.JPG"),
            self.photo("FALLBACK.NEF", capture_time=None),
            self.photo("FALLBACK.JPG"),
        )
        analysis = self.analyze()
        self.assertEqual(
            (analysis.strict_matches, analysis.name_matches, analysis.singletons),
            (1, 1, 0),
        )
        methods = {plan.grouping_method for plan in analysis.groups}
        self.assertEqual(methods, {"raw_standard_exact", "raw_standard_name"})

    def test_incremental_name_fallback_for_ungrouped_pair(self) -> None:
        self.insert(self.photo("EXISTING.JPG"))
        self.apply(self.analyze())
        raw_id, jpg_id = self.insert(
            self.photo("NEW_PAIR.NEF", "新目录", capture_time=None),
            self.photo("NEW_PAIR.JPG", "新目录"),
        )
        analysis = self.analyze_incremental()
        self.assertEqual(
            (analysis.name_matches, analysis.expected_logical_photos), (1, 1)
        )
        result = self.apply_incremental()
        self.assertEqual(
            (result.logical_photos_added, result.members_added), (1, 2)
        )
        with self.SessionLocal() as session:
            group = session.scalar(
                select(LogicalPhoto).order_by(LogicalPhoto.id.desc())
            )
            self.assertEqual(group.grouping_method, "raw_standard_name")
            self.assertEqual(
                {member.photo_id for member in session.scalars(
                    select(LogicalPhotoMember).where(
                        LogicalPhotoMember.logical_photo_id == group.id
                    )
                )},
                {raw_id, jpg_id},
            )

if __name__ == "__main__":
    unittest.main()