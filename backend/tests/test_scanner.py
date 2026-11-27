import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.services.media_types import MediaType
from app.services.scanner import ScanRootError, scan_library


class ScannerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_dir.name) / "测试照片"
        self.root.mkdir()

    def tearDown(self) -> None:
        self.temporary_dir.cleanup()

    def test_recursive_scan_unicode_path_and_filesystem_fields(self) -> None:
        travel = self.root / "日本旅行" / "京都"
        travel.mkdir(parents=True)
        first = self.root / "A.JPG"
        second = travel / "京都.jpg"
        first.write_bytes(b"a")
        second.write_bytes(b"test")

        result = scan_library(self.root / "日本旅行" / "..")
        self.assertEqual(result.root, self.root.resolve())
        self.assertEqual(result.total_files, 2)
        self.assertEqual(result.supported_photos, 2)
        self.assertEqual(result.unsupported_files, 0)
        self.assertEqual(result.errors, 0)

        photos = {photo.file_name: photo for photo in result.photos}
        self.assertEqual(photos["A.JPG"].extension, ".jpg")
        self.assertEqual(photos["京都.jpg"].file_path, str(second.resolve()))
        self.assertEqual(photos["京都.jpg"].file_size, second.stat().st_size)
        self.assertEqual(photos["京都.jpg"].file_mtime_ns, second.stat().st_mtime_ns)

    def test_case_insensitive_extensions_and_unsupported_counts(self) -> None:
        for name in ("A.JPG", "B.Jpg", "C.jpeg", "D.PNG", "notes.txt", "camera.ARW", "new.HEIC"):
            (self.root / name).touch()

        result = scan_library(self.root)
        self.assertEqual(result.total_files, 7)
        # HEIC is now a standard image; unsupported = notes.txt + camera.ARW.
        self.assertEqual(result.supported_photos, 5)
        self.assertEqual(result.unsupported_files, 2)
        self.assertEqual(result.errors, 0)
        self.assertEqual(
            dict(result.extension_counts),
            {".jpg": 2, ".jpeg": 1, ".png": 1, ".txt": 1, ".arw": 1, ".heic": 1},
        )

    def test_empty_directory(self) -> None:
        result = scan_library(self.root)
        self.assertEqual(result.total_files, 0)
        self.assertEqual(result.supported_photos, 0)
        self.assertEqual(result.unsupported_files, 0)
        self.assertEqual(result.errors, 0)

    def test_missing_root_and_file_root_have_clear_errors(self) -> None:
        with self.assertRaisesRegex(ScanRootError, "扫描目录不存在"):
            scan_library(self.root / "missing")

        not_a_directory = self.root / "file.jpg"
        not_a_directory.touch()
        with self.assertRaisesRegex(ScanRootError, "不是目录"):
            scan_library(not_a_directory)

    def test_file_stat_error_does_not_stop_scan(self) -> None:
        healthy = self.root / "healthy.jpg"
        broken = self.root / "broken.jpg"
        healthy.touch()
        broken.touch()
        original_stat = Path.stat

        def simulated_stat(path, *args, **kwargs):
            if path == broken:
                raise PermissionError("simulated stat failure")
            return original_stat(path, *args, **kwargs)

        with patch.object(Path, "stat", simulated_stat):
            result = scan_library(self.root)

        self.assertEqual(result.total_files, 2)
        self.assertEqual(result.supported_photos, 1)
        self.assertEqual(result.unsupported_files, 0)
        self.assertEqual(result.errors, 1)
        self.assertEqual(result.photos[0].file_name, "healthy.jpg")
        self.assertIn("PermissionError", result.error_details[0].message)

    def test_directory_error_does_not_stop_other_directories(self) -> None:
        good = self.root / "good"
        blocked = self.root / "blocked"
        good.mkdir()
        blocked.mkdir()
        (good / "A.jpg").touch()
        (blocked / "B.jpg").touch()
        original_iterdir = Path.iterdir

        def simulated_iterdir(path):
            if path == blocked:
                raise PermissionError("simulated directory failure")
            return original_iterdir(path)

        with patch.object(Path, "iterdir", simulated_iterdir):
            result = scan_library(self.root)

        self.assertEqual(result.total_files, 1)
        self.assertEqual(result.supported_photos, 1)
        self.assertEqual(result.errors, 1)
        self.assertIn("PermissionError", result.error_details[0].message)

    def test_cli_unicode_output_and_clear_missing_root_error(self) -> None:
        (self.root / "京都.JPG").touch()
        script = Path(__file__).resolve().parents[2] / "scripts" / "scan_library.py"
        completed = subprocess.run(
            [sys.executable, str(script), str(self.root), "--samples", "1"],
            capture_output=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(completed.returncode, 0)
        self.assertIn("京都.JPG", completed.stdout)

        missing = subprocess.run(
            [sys.executable, str(script), str(self.root / "missing")],
            capture_output=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(missing.returncode, 2)
        self.assertIn("扫描目录不存在", missing.stderr)
        self.assertNotIn("Traceback", missing.stderr)


    def test_video_and_heic_media_are_indexed(self) -> None:
        for name in ("photo.HEIC", "extra.HEIF", "clip.MP4", "clip.MOV", "notes.txt"):
            (self.root / name).touch()
        result = scan_library(self.root)
        self.assertEqual(result.total_files, 5)
        self.assertEqual(result.errors, 0)
        self.assertEqual(result.supported_photos, 2)
        self.assertEqual(result.unsupported_files, 1)
        self.assertEqual(
            result.media_type_counts[MediaType.STANDARD_IMAGE], 2
        )
        self.assertEqual(result.media_type_counts[MediaType.VIDEO], 2)
        self.assertEqual(len(result.media_assets), 4)
        self.assertEqual(
            {asset.media_type for asset in result.media_assets},
            {MediaType.STANDARD_IMAGE, MediaType.VIDEO},
        )


    def test_skips_macos_appledouble_and_os_metadata(self) -> None:
        (self.root / "photo.jpg").write_bytes(b"fake-jpeg")
        (self.root / "._photo.jpg").write_bytes(b"appledouble")
        (self.root / ".DS_Store").write_bytes(b"metadata")
        (self.root / "Thumbs.db").write_bytes(b"metadata")
        result = scan_library(self.root)
        self.assertEqual([asset.file_name for asset in result.media_assets], ["photo.jpg"])
        self.assertEqual(result.total_files, 1)

if __name__ == "__main__":
    unittest.main()

    def test_skips_macos_appledouble_and_os_metadata(self) -> None:
        root = Path(self.tempdir.name) / "library"
        root.mkdir()
        (root / "photo.jpg").write_bytes(b"fake-jpeg")
        (root / "._photo.jpg").write_bytes(b"appledouble")
        (root / ".DS_Store").write_bytes(b"metadata")
        (root / "Thumbs.db").write_bytes(b"metadata")
        result = scan_library(root)
        self.assertEqual([asset.file_name for asset in result.media_assets], ["photo.jpg"])
        self.assertEqual(result.total_files, 1)