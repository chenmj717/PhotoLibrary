import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import rawpy
from PIL import Image
from sqlalchemy import create_engine, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models.photo import Photo
from app.services import thumbnail as thumbnail_service
from app.services.thumbnail import (
    ThumbnailStatus,
    generate_missing_thumbnails,
    generate_thumbnail,
    thumbnail_fingerprint,
    thumbnail_relative_path,
)


def test_jpeg_bytes(size=(160, 80), orientation=None) -> bytes:
    buffer = BytesIO()
    image = Image.new("RGB", size, (110, 40, 180))
    try:
        if orientation is None:
            image.save(buffer, format="JPEG")
        else:
            exif = Image.Exif()
            exif[274] = orientation
            image.save(buffer, format="JPEG", exif=exif)
    finally:
        image.close()
    return buffer.getvalue()


class ThumbnailTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_dir = tempfile.TemporaryDirectory()
        self.project = Path(self.temporary_dir.name) / "project with space"
        self.project.mkdir()
        self.root = self.project / "测试照片"
        self.root.mkdir()
        database_path = self.project / "test-thumbnails.db"
        self.engine = create_engine(
            URL.create("sqlite+pysqlite", database=str(database_path))
        )
        Base.metadata.create_all(bind=self.engine)
        self.SessionLocal = sessionmaker(bind=self.engine)
        self.project_patch = patch("app.services.thumbnail.PROJECT_ROOT", self.project)
        self.project_patch.start()

    def tearDown(self) -> None:
        self.project_patch.stop()
        self.engine.dispose()
        self.temporary_dir.cleanup()

    def _add_photo(self, path: Path, *, is_missing: bool = False) -> int:
        stat = path.stat()
        with self.SessionLocal() as session:
            photo = Photo(
                file_path=str(path.resolve()),
                file_name=path.name,
                extension=path.suffix.lower(),
                file_size=stat.st_size,
                file_mtime_ns=stat.st_mtime_ns,
                is_missing=is_missing,
            )
            session.add(photo)
            session.commit()
            return photo.id

    def _photo(self, photo_id: int) -> Photo:
        with self.SessionLocal() as session:
            return session.get(Photo, photo_id)

    def _batch(self, *, force: bool = False):
        with self.SessionLocal() as session:
            return generate_missing_thumbnails(session, force=force)

    def _output(self, photo_id: int) -> Path:
        photo = self._photo(photo_id)
        return self.project / photo.thumbnail_path

    def test_jpg_webp_size_ratio_and_relative_path(self) -> None:
        path = self.root / "travel.jpg"
        path.write_bytes(test_jpeg_bytes((1024, 768)))
        photo_id = self._add_photo(path)
        batch = self._batch()

        self.assertEqual((batch.total, batch.generated, batch.errors), (1, 1, 0))
        self.assertEqual(batch.results[0].method, "pillow")
        photo = self._photo(photo_id)
        relative = thumbnail_relative_path(photo).as_posix()
        self.assertEqual(photo.thumbnail_path, relative)
        self.assertTrue(relative.startswith("data/thumbnails/"))
        self.assertFalse(Path(relative).is_absolute())
        with Image.open(self._output(photo_id)) as preview:
            self.assertEqual(preview.format, "WEBP")
            self.assertEqual(preview.size, (512, 384))
            self.assertIn(preview.mode, ("RGB", "RGBA"))

    def test_small_source_is_not_upscaled(self) -> None:
        path = self.root / "small.jpg"
        path.write_bytes(test_jpeg_bytes((100, 80)))
        photo_id = self._add_photo(path)
        self._batch()
        with Image.open(self._output(photo_id)) as preview:
            self.assertEqual(preview.size, (100, 80))

    def test_unicode_path_and_orientation(self) -> None:
        place = self.root / "京都 旅行"
        place.mkdir()
        path = place / "照片.JPG"
        path.write_bytes(test_jpeg_bytes((80, 40), orientation=6))
        photo_id = self._add_photo(path)
        self._batch()
        with Image.open(self._output(photo_id)) as preview:
            self.assertEqual(preview.size, (40, 80))

    def test_same_name_different_directories_have_distinct_fingerprints(self) -> None:
        paths = []
        for name in ("A", "B"):
            directory = self.root / name
            directory.mkdir()
            path = directory / "IMG_0001.JPG"
            path.write_bytes(test_jpeg_bytes())
            paths.append(path)
        ids = [self._add_photo(path) for path in paths]
        batch = self._batch()
        self.assertEqual(batch.generated, 2)
        self.assertNotEqual(thumbnail_fingerprint(self._photo(ids[0])), thumbnail_fingerprint(self._photo(ids[1])))
        self.assertNotEqual(self._photo(ids[0]).thumbnail_path, self._photo(ids[1]).thumbnail_path)
        self.assertTrue(all(self._output(photo_id).is_file() for photo_id in ids))

    def test_repeated_batch_skips_without_opening_source(self) -> None:
        path = self.root / "repeat.jpg"
        path.write_bytes(test_jpeg_bytes())
        photo_id = self._add_photo(path)
        first = self._batch()
        with patch("app.services.thumbnail._read_pillow_source", side_effect=AssertionError("source reread")) as reader:
            second = self._batch()
        self.assertEqual((first.generated, second.generated, second.skipped), (1, 0, 1))
        self.assertEqual(reader.call_count, 0)
        self.assertTrue(self._output(photo_id).is_file())

    def test_force_regenerates_valid_preview(self) -> None:
        path = self.root / "force.jpg"
        path.write_bytes(test_jpeg_bytes())
        photo_id = self._add_photo(path)
        self._batch()
        original_reader = thumbnail_service._read_pillow_source
        with patch("app.services.thumbnail._read_pillow_source", wraps=original_reader) as reader:
            forced = self._batch(force=True)
        self.assertEqual((forced.generated, forced.skipped, forced.errors), (1, 0, 0))
        self.assertEqual(reader.call_count, 1)
        self.assertTrue(self._output(photo_id).is_file())

    def test_source_change_creates_new_path_and_keeps_old_preview(self) -> None:
        path = self.root / "changing.jpg"
        path.write_bytes(test_jpeg_bytes((100, 80)))
        photo_id = self._add_photo(path)
        self._batch()
        old_output = self._output(photo_id)
        path.write_bytes(test_jpeg_bytes((220, 120)))
        stat = path.stat()
        with self.SessionLocal() as session:
            photo = session.get(Photo, photo_id)
            photo.file_size = stat.st_size
            photo.file_mtime_ns = stat.st_mtime_ns
            session.commit()
        result = self._batch()
        new_output = self._output(photo_id)

        self.assertEqual(result.generated, 1)
        self.assertNotEqual(old_output, new_output)
        self.assertTrue(old_output.is_file())
        self.assertTrue(new_output.is_file())

    def test_stale_database_identity_does_not_write_wrong_fingerprint(self) -> None:
        path = self.root / "stale.jpg"
        path.write_bytes(test_jpeg_bytes())
        photo_id = self._add_photo(path)
        path.write_bytes(test_jpeg_bytes((300, 200)))
        batch = self._batch()
        self.assertEqual((batch.generated, batch.errors), (0, 1))
        self.assertIn("run sync_library.py first", batch.results[0].error)
        self.assertIsNone(self._photo(photo_id).thumbnail_path)

    def test_missing_source_and_flag_preserve_existing_preview(self) -> None:
        path = self.root / "missing.jpg"
        path.write_bytes(test_jpeg_bytes())
        photo_id = self._add_photo(path)
        self._batch()
        output = self._output(photo_id)
        path.unlink()  # A generated tempfile fixture only.
        batch = self._batch()
        self.assertEqual((batch.generated, batch.missing), (0, 1))
        self.assertEqual(self._photo(photo_id).thumbnail_path, output.relative_to(self.project).as_posix())
        self.assertTrue(output.is_file())

        flagged = self.root / "flagged.jpg"
        flagged.write_bytes(test_jpeg_bytes())
        flagged_id = self._add_photo(flagged, is_missing=True)
        batch = self._batch()
        self.assertEqual(batch.missing, 2)
        self.assertIsNone(self._photo(flagged_id).thumbnail_path)

    def test_broken_jpeg_does_not_stop_batch(self) -> None:
        broken = self.root / "A-broken.jpg"
        healthy = self.root / "B-healthy.jpg"
        broken.write_bytes(b"invalid image")
        healthy.write_bytes(test_jpeg_bytes())
        broken_id, healthy_id = self._add_photo(broken), self._add_photo(healthy)
        batch = self._batch()
        self.assertEqual((batch.total, batch.generated, batch.errors), (2, 1, 1))
        self.assertIsNone(self._photo(broken_id).thumbnail_path)
        self.assertTrue(self._output(healthy_id).is_file())

    def _mock_raw(self, raw):
        raw.__enter__.return_value = raw
        return patch("app.services.thumbnail.rawpy.imread", return_value=raw)

    def test_raw_embedded_jpeg(self) -> None:
        path = self.root / "embedded.NEF"
        path.write_bytes(b"virtual raw")
        photo_id = self._add_photo(path)
        raw = MagicMock()
        raw.extract_thumb.return_value = SimpleNamespace(
            format=rawpy.ThumbFormat.JPEG,
            data=test_jpeg_bytes((160, 80), orientation=6),
        )
        with self._mock_raw(raw) as reader:
            batch = self._batch()
        self.assertEqual((batch.generated, batch.raw_embedded_jpeg, batch.raw_postprocess), (1, 1, 0))
        self.assertEqual(batch.results[0].method, "raw_embedded_jpeg")
        raw.postprocess.assert_not_called()
        self.assertEqual(reader.call_count, 1)
        self.assertEqual(reader.call_args.args[0].mode, "rb")
        with Image.open(self._output(photo_id)) as preview:
            self.assertEqual(preview.size, (80, 160))

    def test_raw_embedded_bitmap(self) -> None:
        path = self.root / "bitmap.NEF"
        path.write_bytes(b"virtual raw")
        photo_id = self._add_photo(path)
        raw = MagicMock()
        raw.extract_thumb.return_value = SimpleNamespace(
            format=rawpy.ThumbFormat.BITMAP,
            data=np.full((80, 160, 3), 120, dtype=np.uint8),
        )
        with self._mock_raw(raw):
            batch = self._batch()
        self.assertEqual((batch.generated, batch.raw_embedded_bitmap), (1, 1))
        raw.postprocess.assert_not_called()
        with Image.open(self._output(photo_id)) as preview:
            self.assertEqual(preview.size, (160, 80))

    def test_raw_fallback_only_after_embedded_failure(self) -> None:
        path = self.root / "fallback.NEF"
        path.write_bytes(b"virtual raw")
        photo_id = self._add_photo(path)
        raw = MagicMock()
        raw.extract_thumb.side_effect = RuntimeError("no embedded preview")
        raw.postprocess.return_value = np.full((100, 200, 3), 80, dtype=np.uint8)
        with self._mock_raw(raw):
            batch = self._batch()
        self.assertEqual((batch.generated, batch.raw_postprocess), (1, 1))
        self.assertEqual(batch.results[0].method, "raw_postprocess")
        self.assertEqual(raw.postprocess.call_args.kwargs, {
            "half_size": True, "output_bps": 8, "use_camera_wb": True
        })
        self.assertTrue(self._output(photo_id).is_file())

    def test_raw_total_failure_isolated_from_other_photo(self) -> None:
        raw_path = self.root / "A-fail.NEF"
        jpg_path = self.root / "B-good.jpg"
        raw_path.write_bytes(b"virtual raw")
        jpg_path.write_bytes(test_jpeg_bytes())
        raw_id, jpg_id = self._add_photo(raw_path), self._add_photo(jpg_path)
        raw = MagicMock()
        raw.extract_thumb.side_effect = RuntimeError("no preview")
        raw.postprocess.side_effect = RuntimeError("decode failed")
        with self._mock_raw(raw):
            batch = self._batch()
        self.assertEqual((batch.generated, batch.errors, batch.raw_failed), (1, 1, 1))
        self.assertIsNone(self._photo(raw_id).thumbnail_path)
        self.assertTrue(self._output(jpg_id).is_file())

    def test_tiff_cmyk_and_png_palette_modes(self) -> None:
        tif = self.root / "edited.TIFF"
        png = self.root / "palette.PNG"
        with Image.new("CMYK", (60, 90), (0, 20, 60, 10)) as image:
            image.save(tif, format="TIFF")
        with Image.new("P", (50, 40)) as image:
            image.save(png, format="PNG")
        tif_id, png_id = self._add_photo(tif), self._add_photo(png)
        batch = self._batch()
        self.assertEqual((batch.generated, batch.errors, batch.edited_media), (2, 0, 1))
        self.assertEqual({result.method for result in batch.results}, {"pillow", "edited_pillow"})
        for photo_id in (tif_id, png_id):
            with Image.open(self._output(photo_id)) as preview:
                self.assertIn(preview.mode, ("RGB", "RGBA"))

    def test_invalid_psd_fails_gracefully_while_tiff_succeeds(self) -> None:
        psd = self.root / "A-master.PSD"
        tif = self.root / "B-master.TIF"
        psd.write_bytes(b"invalid PSD")
        with Image.new("RGB", (80, 60), (20, 30, 40)) as image:
            image.save(tif, format="TIFF")
        psd_id, tif_id = self._add_photo(psd), self._add_photo(tif)
        batch = self._batch()
        self.assertEqual((batch.generated, batch.errors, batch.edited_media), (1, 1, 2))
        self.assertIsNone(self._photo(psd_id).thumbnail_path)
        self.assertTrue(self._output(tif_id).is_file())

    def test_atomic_write_error_cleans_temporary_file(self) -> None:
        path = self.root / "atomic.jpg"
        path.write_bytes(test_jpeg_bytes())
        photo_id = self._add_photo(path)
        with patch("app.services.thumbnail.os.replace", side_effect=OSError("simulated replace error")):
            batch = self._batch()
        self.assertEqual((batch.generated, batch.errors), (0, 1))
        self.assertIsNone(self._photo(photo_id).thumbnail_path)
        self.assertEqual(list((self.project / "data" / "thumbnails").rglob("*.tmp.webp")), [])
        self.assertFalse((self.project / thumbnail_relative_path(self._photo(photo_id))).exists())


    def test_heic_thumbnail_uses_pillow_heif(self) -> None:
        try:
            import pillow_heif  # noqa: F401
        except Exception:  # noqa: BLE001 - optional dependency
            self.skipTest("pillow-heif 未安装")
        path = self.root / "phone.HEIC"
        try:
            with Image.new("RGB", (90, 60), (30, 90, 160)) as image:
                image.save(path, format="HEIF")
        except Exception as error:  # noqa: BLE001 - encoder unavailable
            self.skipTest(f"HEIC fixture unavailable: {error}")
        photo_id = self._add_photo(path)
        batch = self._batch()
        self.assertEqual(
            (batch.generated, batch.errors, batch.standard_images), (1, 0, 1)
        )
        output = self._output(photo_id)
        self.assertTrue(output.is_file())
        with Image.open(output) as preview:
            self.assertEqual((preview.format, preview.size), ("WEBP", (90, 60)))

    def test_video_poster_thumbnail_success_and_fallback(self) -> None:
        path = self.root / "clip.MP4"
        path.write_bytes(b"virtual video")
        photo_id = self._add_photo(path)
        commands = []

        def fake_run(command, **kwargs):
            commands.append((list(command), dict(kwargs)))
            output = Path(command[-1])
            if command[command.index("-ss") + 1] == "1":
                return SimpleNamespace(returncode=1, stderr=b"no frame at 1s")
            with Image.new("RGB", (120, 68), (10, 20, 30)) as image:
                image.save(output, format="JPEG")
            return SimpleNamespace(returncode=0, stderr=b"")

        with patch(
            "app.services.thumbnail.ffmpeg_executable", return_value="ffmpeg"
        ), patch(
            "app.services.thumbnail.subprocess.run", side_effect=fake_run
        ):
            batch = self._batch()
        self.assertEqual(
            (batch.generated, batch.videos, batch.errors), (1, 1, 0)
        )
        self.assertEqual(batch.results[0].method, "ffmpeg_poster")
        self.assertEqual(
            [command[command.index("-ss") + 1] for command, _ in commands],
            ["1", "0"],
        )
        self.assertTrue(
            all(kwargs.get("timeout") == 30 for _, kwargs in commands)
        )
        output = self._output(photo_id)
        with Image.open(output) as preview:
            self.assertEqual(preview.size, (120, 68))

    def test_video_thumbnail_without_ffmpeg_is_per_item_error(self) -> None:
        video = self.root / "A-clip.mp4"
        video.write_bytes(b"virtual video")
        still = self.root / "B-still.jpg"
        still.write_bytes(test_jpeg_bytes())
        video_id = self._add_photo(video)
        still_id = self._add_photo(still)
        with patch(
            "app.services.thumbnail.ffmpeg_executable", return_value=None
        ):
            batch = self._batch()
        self.assertEqual(
            (batch.generated, batch.errors, batch.videos), (1, 1, 1)
        )
        self.assertIsNone(self._photo(video_id).thumbnail_path)
        self.assertTrue(self._output(still_id).is_file())

if __name__ == "__main__":
    unittest.main()