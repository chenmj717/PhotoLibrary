"""RAW metadata sync, same-name merging and the backfill script core."""

import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine, event, func, select, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, PROJECT_ROOT, _enable_sqlite_foreign_keys
from app.models import (
    Album,
    AlbumPhoto,
    AutoTagProcessed,
    LogicalPhoto,
    LogicalPhotoLocation,
    LogicalPhotoMember,
    Photo,
    PhotoEmbedding,
    PhotoTagSuggestion,
    Place,
    Tag,
    Trip,
    TripPhoto,
)
from app.models.tag import LogicalPhotoTag
from app.services.logical_grouping import (
    analyze_logical_groups,
    apply_logical_groups,
)
from app.services.metadata_sync import (
    foreign_key_violations,
    merge_raw_standard_name_pairs,
    refresh_raw_photo_metadata,
    sync_logical_member_metadata,
)
from test_exif_reader import make_test_raw_tiff


CAPTURE_TIME = datetime(2026, 10, 3, 12, 34, 56)


class MetadataSyncTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_dir.name)
        database_path = self.root / "metadata-sync.db"
        self.engine = create_engine(
            URL.create("sqlite+pysqlite", database=str(database_path))
        )
        event.listen(self.engine, "connect", _enable_sqlite_foreign_keys)
        Base.metadata.create_all(bind=self.engine)
        self.SessionLocal = sessionmaker(bind=self.engine)

    def tearDown(self) -> None:
        self.engine.dispose()
        self.temporary_dir.cleanup()

    # ---------- helpers ----------

    def add_photo(self, name: str, directory: str = "同一目录", **fields: object) -> int:
        with self.SessionLocal() as session:
            photo = Photo(
                file_path=str(
                    Path("C:/Synthetic Photos") / directory / name
                ),
                file_name=name,
                extension=Path(name).suffix.casefold(),
                file_size=1,
                **fields,
            )
            session.add(photo)
            session.commit()
            return photo.id

    def add_group(self, representative: int, members: list) -> int:
        with self.SessionLocal() as session:
            group = LogicalPhoto(
                representative_photo_id=representative,
                grouping_method="singleton",
            )
            session.add(group)
            session.flush()
            for photo_id in members:
                session.add(
                    LogicalPhotoMember(
                        logical_photo_id=group.id,
                        photo_id=photo_id,
                        role="standard_image",
                        match_method="singleton",
                        confidence=1.0,
                    )
                )
            session.commit()
            return group.id

    def add_singleton(self, name: str, directory: str = "同一目录", **fields: object):
        photo_id = self.add_photo(name, directory, **fields)
        logical_id = self.add_group(photo_id, [photo_id])
        return logical_id, photo_id

    def create_place(self, name: str = "Kyoto") -> int:
        with self.SessionLocal() as session:
            place = Place(name=name)
            session.add(place)
            session.commit()
            return place.id

    def add_location(self, logical_photo_id: int, place_id: int) -> None:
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

    def photo(self, photo_id: int) -> Photo:
        with self.SessionLocal() as session:
            return session.get(Photo, photo_id)

    def count(self, model) -> int:
        with self.SessionLocal() as session:
            return session.scalar(select(func.count()).select_from(model)) or 0

    # ---------- metadata sharing ----------

    def test_sync_fills_missing_time_and_gps(self) -> None:
        raw = self.add_photo(
            "PAIR.NEF",
            capture_time=CAPTURE_TIME,
            latitude=35.0,
            longitude=135.0,
            camera_model="ILCE-7M3",
        )
        jpg = self.add_photo("PAIR.JPG")
        self.add_group(jpg, [raw, jpg])

        with self.SessionLocal() as session:
            result = sync_logical_member_metadata(session)
        self.assertEqual(
            (result.multi_member_groups, result.photos_updated), (1, 1)
        )
        self.assertGreaterEqual(result.fields_filled, 3)
        with self.SessionLocal() as session:
            raw_photo = session.get(Photo, raw)
            jpg_photo = session.get(Photo, jpg)
            self.assertEqual(jpg_photo.capture_time, CAPTURE_TIME)
            self.assertAlmostEqual(jpg_photo.latitude, 35.0)
            self.assertAlmostEqual(jpg_photo.longitude, 135.0)
            self.assertEqual(jpg_photo.camera_model, "ILCE-7M3")
            self.assertEqual(raw_photo.capture_time, CAPTURE_TIME)

    def test_sync_sources_from_either_member_and_never_overwrites(self) -> None:
        first = self.add_photo(
            "A.JPG",
            capture_time=datetime(2026, 1, 1),
            latitude=10.0,
            longitude=20.0,
        )
        second = self.add_photo(
            "B.NEF",
            capture_time=datetime(2026, 2, 2),
            latitude=30.0,
            longitude=40.0,
            camera_model="SharedCamera",
        )
        self.add_group(first, [first, second])

        with self.SessionLocal() as session:
            sync_logical_member_metadata(session)
        with self.SessionLocal() as session:
            first_photo = session.get(Photo, first)
            second_photo = session.get(Photo, second)
            self.assertEqual(first_photo.capture_time, datetime(2026, 1, 1))
            self.assertEqual(second_photo.capture_time, datetime(2026, 2, 2))
            self.assertAlmostEqual(first_photo.latitude, 10.0)
            self.assertAlmostEqual(second_photo.latitude, 30.0)
            self.assertEqual(first_photo.camera_model, "SharedCamera")
            self.assertEqual(second_photo.camera_model, "SharedCamera")

    def test_apply_grouping_shares_member_metadata(self) -> None:
        raw = self.add_photo(
            "SYNC.NEF",
            capture_time=CAPTURE_TIME,
            latitude=35.0,
            longitude=135.0,
        )
        jpg = self.add_photo("SYNC.JPG")
        with self.SessionLocal() as session:
            analysis = analyze_logical_groups(session)
        with self.SessionLocal() as session:
            apply_logical_groups(session, analysis)
        with self.SessionLocal() as session:
            jpg_photo = session.get(Photo, jpg)
            self.assertEqual(jpg_photo.capture_time, CAPTURE_TIME)
            self.assertAlmostEqual(jpg_photo.longitude, 135.0)
            group = session.scalar(select(LogicalPhoto))
            self.assertEqual(group.grouping_method, "raw_standard_name")
            self.assertTrue(raw)

    # ---------- RAW refresh ----------

    def test_refresh_raw_metadata_dry_run_and_apply(self) -> None:
        raw_path = self.root / "photo.ARW"
        raw_path.write_bytes(make_test_raw_tiff())
        with self.SessionLocal() as session:
            photo = Photo(
                file_path=str(raw_path),
                file_name=raw_path.name,
                extension=".arw",
                file_size=raw_path.stat().st_size,
            )
            session.add(photo)
            session.commit()
            photo_id = photo.id

        with self.SessionLocal() as session:
            dry = refresh_raw_photo_metadata(session, apply=False)
        self.assertEqual((dry.candidates, dry.updated), (1, 1))
        self.assertGreaterEqual(dry.fields_updated, 4)
        with self.SessionLocal() as session:
            self.assertIsNone(session.get(Photo, photo_id).capture_time)

        with self.SessionLocal() as session:
            applied = refresh_raw_photo_metadata(session, apply=True)
        self.assertEqual((applied.candidates, applied.updated), (1, 1))
        with self.SessionLocal() as session:
            photo = session.get(Photo, photo_id)
            self.assertEqual(photo.capture_time, CAPTURE_TIME)
            self.assertAlmostEqual(photo.latitude, 35.0)
            self.assertAlmostEqual(photo.longitude, 135.0)
            self.assertEqual(photo.camera_model, "ILCE-7M3")

    def test_refresh_counts_missing_and_broken_files(self) -> None:
        broken = self.root / "broken.ARW"
        broken.write_bytes(b"not a tiff")
        with self.SessionLocal() as session:
            session.add(
                Photo(
                    file_path=str(broken),
                    file_name=broken.name,
                    extension=".arw",
                    file_size=broken.stat().st_size,
                )
            )
            session.add(
                Photo(
                    file_path=str(self.root / "missing.NEF"),
                    file_name="missing.NEF",
                    extension=".nef",
                    file_size=1,
                )
            )
            session.commit()
        with self.SessionLocal() as session:
            result = refresh_raw_photo_metadata(session, apply=True)
        self.assertEqual(
            (result.candidates, result.errors, result.missing_files),
            (2, 1, 1),
        )

    # ---------- merging ----------

    def test_merge_moves_dependencies_and_deletes_source_group(self) -> None:
        target_logical, target_photo = self.add_singleton(
            "PAIR.JPG", capture_time=CAPTURE_TIME
        )
        source_logical, source_photo = self.add_singleton(
            "PAIR.NEF", capture_time=CAPTURE_TIME
        )
        place = self.create_place()
        self.add_location(source_logical, place)

        with self.SessionLocal() as session:
            tag_one = Tag(name="one")
            tag_two = Tag(name="two")
            tag_three = Tag(name="three")
            session.add_all((tag_one, tag_two, tag_three))
            session.flush()
            session.add_all(
                (
                    LogicalPhotoTag(logical_photo_id=target_logical, tag_id=tag_one.id),
                    LogicalPhotoTag(logical_photo_id=target_logical, tag_id=tag_two.id),
                    LogicalPhotoTag(logical_photo_id=source_logical, tag_id=tag_one.id),
                    LogicalPhotoTag(logical_photo_id=source_logical, tag_id=tag_three.id),
                )
            )
            album_both = Album(name="both", cover_logical_photo_id=source_logical)
            album_source = Album(name="source", cover_logical_photo_id=source_logical)
            trip_both = Trip(name="trip", cover_logical_photo_id=source_logical)
            session.add_all((album_both, album_source, trip_both))
            session.flush()
            session.add_all(
                (
                    AlbumPhoto(album_id=album_both.id, logical_photo_id=target_logical),
                    AlbumPhoto(album_id=album_both.id, logical_photo_id=source_logical),
                    AlbumPhoto(album_id=album_source.id, logical_photo_id=source_logical),
                    TripPhoto(trip_id=trip_both.id, logical_photo_id=target_logical),
                    TripPhoto(trip_id=trip_both.id, logical_photo_id=source_logical),
                )
            )
            session.add(
                PhotoTagSuggestion(
                    logical_photo_id=source_logical,
                    name="风景",
                    confidence=0.9,
                    batch_id="batch",
                )
            )
            session.add(
                AutoTagProcessed(logical_photo_id=source_logical, batch_id="batch")
            )
            session.add(
                PhotoEmbedding(
                    logical_photo_id=source_logical,
                    vector=b"x" * 8,
                    dim=2,
                )
            )
            session.commit()
            tag_ids = {tag_one.id, tag_two.id, tag_three.id}

        with self.SessionLocal() as session:
            preview = merge_raw_standard_name_pairs(session, apply=False)
        self.assertEqual((preview.candidates, preview.merged), (1, 0))
        self.assertEqual(self.count(LogicalPhoto), 2)

        with self.SessionLocal() as session:
            result = merge_raw_standard_name_pairs(session, apply=True)
        self.assertEqual((result.candidates, result.merged, result.errors), (1, 1, 0))

        with self.SessionLocal() as session:
            group = session.get(LogicalPhoto, target_logical)
            self.assertIsNotNone(group)
            self.assertIsNone(session.get(LogicalPhoto, source_logical))
            self.assertEqual(group.grouping_method, "raw_standard_exact")
            self.assertEqual(group.representative_photo_id, target_photo)
            members = session.scalars(
                select(LogicalPhotoMember).where(
                    LogicalPhotoMember.logical_photo_id == target_logical
                )
            ).all()
            self.assertEqual(
                {member.photo_id for member in members},
                {target_photo, source_photo},
            )
            self.assertEqual(
                {member.role for member in members},
                {"standard_image", "raw_original"},
            )
            self.assertTrue(
                all(
                    member.match_method == "raw_standard_exact"
                    for member in members
                )
            )
            location = session.scalar(
                select(LogicalPhotoLocation).where(
                    LogicalPhotoLocation.logical_photo_id == target_logical
                )
            )
            self.assertIsNotNone(location)
            self.assertEqual(location.place_id, place)
            self.assertIsNone(
                session.scalar(
                    select(LogicalPhotoLocation).where(
                        LogicalPhotoLocation.logical_photo_id == source_logical
                    )
                )
            )
            target_tags = set(
                session.scalars(
                    select(LogicalPhotoTag.tag_id).where(
                        LogicalPhotoTag.logical_photo_id == target_logical
                    )
                )
            )
            self.assertEqual(target_tags, tag_ids)
            self.assertEqual(
                session.scalar(
                    select(func.count())
                    .select_from(LogicalPhotoTag)
                    .where(LogicalPhotoTag.logical_photo_id == source_logical)
                ),
                0,
            )
            albums = {
                album.name: album
                for album in session.scalars(select(Album)).all()
            }
            self.assertEqual(albums["both"].cover_logical_photo_id, target_logical)
            self.assertEqual(
                albums["source"].cover_logical_photo_id, target_logical
            )
            for name in ("both", "source"):
                links = session.scalars(
                    select(AlbumPhoto).where(
                        AlbumPhoto.album_id == albums[name].id
                    )
                ).all()
                self.assertEqual(
                    {link.logical_photo_id for link in links}, {target_logical}
                )
            trip = session.scalar(select(Trip))
            self.assertEqual(trip.cover_logical_photo_id, target_logical)
            trip_links = session.scalars(
                select(TripPhoto).where(TripPhoto.trip_id == trip.id)
            ).all()
            self.assertEqual(
                {link.logical_photo_id for link in trip_links}, {target_logical}
            )
            for model in (PhotoTagSuggestion, AutoTagProcessed, PhotoEmbedding):
                self.assertEqual(
                    session.scalar(
                        select(func.count())
                        .select_from(model)
                        .where(model.logical_photo_id == source_logical)
                    ),
                    0,
                )
            self.assertEqual(
                session.scalars(select(Photo.id).order_by(Photo.id)).all(),
                [target_photo, source_photo],
            )
            self.assertEqual(foreign_key_violations(session), [])

    def test_merge_uses_name_method_when_metadata_differs(self) -> None:
        target_logical, _target_photo = self.add_singleton(
            "DIFF.JPG", capture_time=CAPTURE_TIME
        )
        self.add_singleton("DIFF.NEF", capture_time=None)
        with self.SessionLocal() as session:
            result = merge_raw_standard_name_pairs(session, apply=True)
        self.assertEqual((result.candidates, result.merged), (1, 1))
        with self.SessionLocal() as session:
            group = session.get(LogicalPhoto, target_logical)
            self.assertEqual(group.grouping_method, "raw_standard_name")
            members = session.scalars(
                select(LogicalPhotoMember).where(
                    LogicalPhotoMember.logical_photo_id == target_logical
                )
            ).all()
            self.assertTrue(
                all(
                    member.match_method == "raw_standard_name"
                    and member.confidence == 0.8
                    for member in members
                )
            )

    def test_merge_skips_ambiguous_buckets(self) -> None:
        self.add_singleton("AMBIG.NEF")
        self.add_singleton("AMBIG.JPG")
        self.add_singleton("AMBIG.JPEG")
        with self.SessionLocal() as session:
            preview = merge_raw_standard_name_pairs(session, apply=False)
        self.assertEqual(preview.candidates, 0)
        self.assertEqual(self.count(LogicalPhoto), 3)

    # ---------- CLI smoke (temp data dir, never the real DB) ----------

    def test_script_dry_run_and_apply_on_temp_data_dir(self) -> None:
        data_dir = self.root / "temp-data"
        data_dir.mkdir()
        database_path = data_dir / "photolibrary.db"
        engine = create_engine(
            URL.create("sqlite+pysqlite", database=str(database_path))
        )
        Base.metadata.create_all(bind=engine)
        engine.dispose()
        environment = dict(os.environ)
        environment["PHOTOLIBRARY_DATA_DIR"] = str(data_dir)
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        script = PROJECT_ROOT / "scripts" / "backfill_raw_metadata.py"

        dry = subprocess.run(
            [sys.executable, str(script)],
            cwd=str(PROJECT_ROOT),
            env=environment,
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertIn("dry-run", dry.stdout)
        self.assertFalse((data_dir / "backups").exists())

        apply = subprocess.run(
            [sys.executable, str(script), "--apply"],
            cwd=str(PROJECT_ROOT),
            env=environment,
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(apply.returncode, 0, apply.stderr)
        backups = list((data_dir / "backups").glob("*-before-raw-backfill.db"))
        self.assertEqual(len(backups), 1)


if __name__ == "__main__":
    unittest.main()
