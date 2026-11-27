import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models.photo import Photo
from app.services.exif_reader import MetadataStatus, PhotoMetadata
from app.services.library_sync import sync_library
from app.services.media_types import MediaType, classify_media
from app.services.scanner import ScanError, ScanRootError, scan_library
from test_exif_reader import make_test_raw_tiff


class LibrarySyncTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        self.container = Path(self.temporary_dir.name)
        self.root = self.container / "测试 照片"
        self.root.mkdir()
        db_path = self.container / "sync-test.db"
        self.engine = create_engine(URL.create("sqlite+pysqlite", database=str(db_path)))
        Base.metadata.create_all(bind=self.engine)
        self.SessionLocal = sessionmaker(bind=self.engine)

    def tearDown(self) -> None:
        self.engine.dispose()
        self.temporary_dir.cleanup()

    def _sync(self, root: Path = None):
        with self.SessionLocal() as session:
            return sync_library(root or self.root, session)

    def _photos(self):
        with self.SessionLocal() as session:
            return session.scalars(select(Photo).order_by(Photo.file_path)).all()

    @staticmethod
    def _metadata(path: Path, camera_model: str = "Fixture Camera") -> PhotoMetadata:
        return PhotoMetadata(
            media_type=classify_media(path),
            metadata_status=MetadataStatus.SUCCESS,
            capture_time=datetime(2026, 9, 5, 14, 23, 1),
            camera_model=camera_model,
            focal_length=35.0,
            aperture=1.8,
            shutter_speed=0.008,
            iso=800,
        )

    def test_first_sync_then_unchanged_skips_exif_and_repeated_sync(self) -> None:
        asset = self.root / "京都 旅拍.JPG"
        asset.write_bytes(b"virtual jpeg")
        with patch("app.services.library_sync.read_metadata", side_effect=self._metadata) as reader:
            first = self._sync()
            second = self._sync()
            third = self._sync()

        self.assertEqual((first.new, first.updated, first.unchanged), (1, 0, 0))
        self.assertEqual((second.new, second.updated, second.unchanged), (0, 0, 1))
        self.assertEqual((third.new, third.updated, third.unchanged), (0, 0, 1))
        self.assertEqual(reader.call_count, 1)
        photos = self._photos()
        self.assertEqual(len(photos), 1)
        self.assertEqual(photos[0].file_path, str(asset.resolve()))
        self.assertEqual(photos[0].camera_model, "Fixture Camera")
        self.assertEqual(photos[0].capture_time, datetime(2026, 9, 5, 14, 23, 1))
        self.assertEqual((photos[0].focal_length, photos[0].aperture, photos[0].shutter_speed, photos[0].iso), (35.0, 1.8, 0.008, 800))
        self.assertIsNotNone(photos[0].last_seen_at)
        self.assertFalse(photos[0].is_missing)

    def test_changed_size_updates_metadata_and_reopens_exif(self) -> None:
        asset = self.root / "changed.jpg"
        asset.write_bytes(b"first")
        with patch("app.services.library_sync.read_metadata", return_value=self._metadata(asset, "Before")):
            self._sync()
        asset.write_bytes(b"new and longer")
        with patch("app.services.library_sync.read_metadata", return_value=self._metadata(asset, "After")) as reader:
            result = self._sync()

        self.assertEqual((result.new, result.updated, result.unchanged), (0, 1, 0))
        self.assertEqual(reader.call_count, 1)
        photo = self._photos()[0]
        self.assertEqual(photo.file_size, len(b"new and longer"))
        self.assertEqual(photo.file_mtime_ns, asset.stat().st_mtime_ns)
        self.assertEqual(photo.camera_model, "After")

    def test_changed_mtime_with_same_size_updates_metadata(self) -> None:
        asset = self.root / "mtime.jpg"
        asset.write_bytes(b"same bytes")
        with patch("app.services.library_sync.read_metadata", return_value=self._metadata(asset, "Before")):
            self._sync()
        original = asset.stat()
        os.utime(asset, ns=(original.st_atime_ns, original.st_mtime_ns + 1_000_000_000))
        with patch("app.services.library_sync.read_metadata", return_value=self._metadata(asset, "After")) as reader:
            result = self._sync()

        self.assertEqual((result.new, result.updated, result.unchanged), (0, 1, 0))
        self.assertEqual(reader.call_count, 1)
        photo = self._photos()[0]
        self.assertEqual(photo.file_size, len(b"same bytes"))
        self.assertEqual(photo.file_mtime_ns, asset.stat().st_mtime_ns)
        self.assertEqual(photo.camera_model, "After")

    def test_missing_keeps_record_and_reappearing_file_clears_flag(self) -> None:
        first = self.root / "A.jpg"
        second = self.root / "B.jpg"
        first.write_bytes(b"A")
        second.write_bytes(b"B")
        with patch("app.services.library_sync.read_metadata", side_effect=self._metadata):
            self._sync()
            second.unlink()  # Only a generated tempfile fixture is removed.
            result = self._sync()

        photos = {photo.file_name: photo for photo in self._photos()}
        self.assertEqual(result.missing_marked, 1)
        self.assertEqual(len(photos), 2)
        self.assertFalse(photos["A.jpg"].is_missing)
        self.assertTrue(photos["B.jpg"].is_missing)

        second.write_bytes(b"B")
        with patch("app.services.library_sync.read_metadata", side_effect=self._metadata):
            result = self._sync()
        self.assertEqual(result.new, 0)
        self.assertEqual(len(self._photos()), 2)
        self.assertFalse({photo.file_name: photo for photo in self._photos()}["B.jpg"].is_missing)

    def test_scan_error_prevents_missing_mark(self) -> None:
        first = self.root / "A.jpg"
        second = self.root / "B.jpg"
        first.write_bytes(b"A")
        second.write_bytes(b"B")
        with patch("app.services.library_sync.read_metadata", side_effect=self._metadata):
            self._sync()
            second.unlink()
            partial_scan = scan_library(self.root)
            partial_scan.error_details.append(
                ScanError(path=str(second), message="PermissionError: simulated scan failure")
            )
            with patch("app.services.library_sync.scan_library", return_value=partial_scan):
                result = self._sync()

        self.assertEqual(result.scan_errors, 1)
        self.assertTrue(result.missing_deferred)
        self.assertEqual(result.missing_marked, 0)
        self.assertFalse({photo.file_name: photo for photo in self._photos()}["B.jpg"].is_missing)

    def test_missing_is_limited_to_exact_root_boundary(self) -> None:
        sibling = self.container / "测试 照片-extra"
        sibling.mkdir()
        inside = self.root / "inside.jpg"
        outside = sibling / "outside.jpg"
        inside.write_bytes(b"inside")
        outside.write_bytes(b"outside")
        with patch("app.services.library_sync.read_metadata", side_effect=self._metadata):
            self._sync()
            self._sync(sibling)
            inside.unlink()
            result = self._sync()

        self.assertEqual(result.missing_marked, 1)
        photos = {photo.file_name: photo for photo in self._photos()}
        self.assertTrue(photos["inside.jpg"].is_missing)
        self.assertFalse(photos["outside.jpg"].is_missing)

    def test_sidecars_excluded_and_edited_media_is_indexed_without_exif(self) -> None:
        for name in ("IMG_0001.NEF", "IMG_0001.XMP", "IMG_0001.ACR", "master.PSD", "notes.txt"):
            (self.root / name).write_bytes(b"virtual media")
        with patch("app.services.library_sync.read_metadata", side_effect=self._metadata) as reader:
            result = self._sync()

        self.assertEqual((result.media_assets, result.new, result.sidecars, result.other_files), (2, 2, 2, 1))
        self.assertEqual((result.raw_images, result.edited_media), (1, 1))
        self.assertEqual(reader.call_count, 1)
        photos = {photo.file_name: photo for photo in self._photos()}
        self.assertEqual(set(photos), {"IMG_0001.NEF", "master.PSD"})
        self.assertIsNone(photos["master.PSD"].capture_time)
        self.assertIsNone(photos["master.PSD"].camera_model)

    def test_raw_and_jpg_with_same_stem_are_two_physical_records(self) -> None:
        for name in ("DSC0001.NEF", "DSC0001.JPG"):
            (self.root / name).write_bytes(b"virtual media")
        with patch("app.services.library_sync.read_metadata", side_effect=self._metadata):
            result = self._sync()
        photos = self._photos()
        self.assertEqual(result.new, 2)
        self.assertEqual(len(photos), 2)
        self.assertEqual({photo.extension for photo in photos}, {".nef", ".jpg"})
        self.assertEqual(len({photo.file_path for photo in photos}), 2)

    def test_tiff_based_raw_is_parsed_and_indexed(self) -> None:
        raw = self.root / "camera.ARW"
        raw.write_bytes(make_test_raw_tiff())
        result = self._sync()

        self.assertEqual((result.media_assets, result.raw_images, result.new, result.metadata_errors), (1, 1, 1, 0))
        photo = self._photos()[0]
        self.assertEqual(photo.file_path, str(raw.resolve()))
        self.assertEqual(photo.extension, ".arw")
        self.assertEqual(photo.capture_time, datetime(2026, 10, 3, 12, 34, 56))
        self.assertEqual(photo.camera_model, "ILCE-7M3")
        self.assertAlmostEqual(photo.latitude, 35.0)
        self.assertAlmostEqual(photo.longitude, 135.0)

    def test_metadata_error_still_indexes_file_fields(self) -> None:
        bad = self.root / "broken.jpg"
        bad.write_bytes(b"not a valid JPEG")
        result = self._sync()
        self.assertEqual(result.new, 1)
        self.assertEqual(result.metadata_errors, 1)
        self.assertIn("invalid JPEG header", result.metadata_error_details[0].message)
        photo = self._photos()[0]
        self.assertEqual(photo.file_path, str(bad.resolve()))
        self.assertEqual(photo.file_size, bad.stat().st_size)
        self.assertIsNone(photo.capture_time)

        with patch("app.services.library_sync.read_metadata", side_effect=AssertionError("unchanged file must not be opened")):
            second = self._sync()
        self.assertEqual((second.unchanged, second.metadata_errors), (1, 0))

    def test_unexpected_reader_exception_is_recorded_and_other_asset_survives(self) -> None:
        for name in ("bad.jpg", "good.jpg"):
            (self.root / name).write_bytes(b"fixture")
        def reader(path: Path):
            if path.name == "bad.jpg":
                raise RuntimeError("simulated backend error")
            return self._metadata(path)
        with patch("app.services.library_sync.read_metadata", side_effect=reader):
            result = self._sync()
        self.assertEqual((result.new, result.metadata_errors), (2, 1))
        self.assertEqual(len(self._photos()), 2)
        self.assertEqual({photo.file_name: photo.camera_model for photo in self._photos()}["good.jpg"], "Fixture Camera")

    def test_unavailable_root_does_not_change_database(self) -> None:
        asset = self.root / "safe.jpg"
        asset.write_bytes(b"fixture")
        with patch("app.services.library_sync.read_metadata", side_effect=self._metadata):
            self._sync()
        with self.assertRaises(ScanRootError):
            self._sync(self.root / "missing")
        self.assertEqual(len(self._photos()), 1)
        self.assertFalse(self._photos()[0].is_missing)

    def test_transaction_rolls_back_on_unexpected_database_failure(self) -> None:
        (self.root / "A.jpg").write_bytes(b"fixture")
        (self.root / "B.jpg").write_bytes(b"fixture")
        with self.SessionLocal() as session:
            original_add = session.add
            added = 0

            def add_then_fail(photo):
                nonlocal added
                added += 1
                if added == 2:
                    raise RuntimeError("simulated DB failure")
                return original_add(photo)

            with patch("app.services.library_sync.read_metadata", side_effect=self._metadata), patch.object(
                session, "add", side_effect=add_then_fail
            ):
                with self.assertRaisesRegex(RuntimeError, "simulated DB failure"):
                    sync_library(self.root, session)
            self.assertEqual(session.scalars(select(Photo)).all(), [])


if __name__ == "__main__":
    unittest.main()
