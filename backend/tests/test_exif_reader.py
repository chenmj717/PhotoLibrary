import struct
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from exifread.utils import Ratio

from app.services.exif_reader import (
    MetadataStatus,
    gps_dms_to_decimal,
    parse_exif_datetime,
    rational_to_float,
    read_metadata,
)
from app.services.media_types import MediaType


def make_test_tiff() -> bytes:
    """Generate a tiny TIFF/EXIF fixture; it contains no user image data."""
    make = b"FixtureCam\x00"
    model = b"Fixture One\x00"
    capture_time = b"2026:09:05 14:23:01\x00"
    ifd0_size = 2 + 5 * 12 + 4
    make_offset = 8 + ifd0_size
    model_offset = make_offset + len(make)
    exif_ifd_offset = model_offset + len(model)
    date_offset = exif_ifd_offset + 2 + 12 + 4

    def entry(tag: int, kind: int, count: int, value: int) -> bytes:
        return struct.pack("<HHII", tag, kind, count, value)

    ifd0 = (
        struct.pack("<H", 5)
        + entry(0x0100, 4, 1, 2000)
        + entry(0x0101, 4, 1, 1500)
        + entry(0x010F, 2, len(make), make_offset)
        + entry(0x0110, 2, len(model), model_offset)
        + entry(0x8769, 4, 1, exif_ifd_offset)
        + struct.pack("<I", 0)
    )
    exif_ifd = (
        struct.pack("<H", 1)
        + entry(0x9003, 2, len(capture_time), date_offset)
        + struct.pack("<I", 0)
    )
    return b"II*\x00" + struct.pack("<I", 8) + ifd0 + make + model + exif_ifd + capture_time

def make_test_raw_tiff() -> bytes:
    """TIFF/EXIF fixture for a TIFF-based RAW (renamed .ARW in tests)."""
    make = b"SONY\x00"
    model = b"ILCE-7M3\x00"
    capture_time = b"2026:10:03 12:34:56\x00"
    ifd0_count = 7
    ifd0_size = 2 + ifd0_count * 12 + 4
    make_offset = 8 + ifd0_size
    model_offset = make_offset + len(make)
    exif_ifd_offset = model_offset + len(model)
    exif_count = 4
    exif_ifd_size = 2 + exif_count * 12 + 4
    date_offset = exif_ifd_offset + exif_ifd_size
    gps_ifd_offset = date_offset + len(capture_time)
    gps_count = 4
    gps_ifd_size = 2 + gps_count * 12 + 4
    latitude_offset = gps_ifd_offset + gps_ifd_size
    longitude_offset = latitude_offset + 24

    def entry(tag: int, kind: int, count: int, value: int) -> bytes:
        return struct.pack("<HHII", tag, kind, count, value)

    def rational(value: int, denominator: int = 1) -> bytes:
        return struct.pack("<II", value, denominator)

    ifd0 = (
        struct.pack("<H", ifd0_count)
        + entry(0x0100, 4, 1, 6000)          # ImageWidth
        + entry(0x0101, 4, 1, 4000)          # ImageLength
        + entry(0x010F, 2, len(make), make_offset)
        + entry(0x0110, 2, len(model), model_offset)
        + entry(0x0112, 3, 1, 1)             # Orientation
        + entry(0x8769, 4, 1, exif_ifd_offset)
        + entry(0x8825, 4, 1, gps_ifd_offset)
        + struct.pack("<I", 0)
    )
    exif_ifd = (
        struct.pack("<H", exif_count)
        + entry(0x9003, 2, len(capture_time), date_offset)
        + entry(0xA002, 4, 1, 6000)          # ExifImageWidth
        + entry(0xA003, 4, 1, 4000)          # ExifImageLength
        + entry(0x8827, 3, 1, 200)           # ISOSpeedRatings
        + struct.pack("<I", 0)
    )
    gps_ifd = (
        struct.pack("<H", gps_count)
        + entry(0x0001, 2, 2, 0x0000004E)    # GPSLatitudeRef "N\0"
        + entry(0x0002, 5, 3, latitude_offset)
        + entry(0x0003, 2, 2, 0x00000045)    # GPSLongitudeRef "E\0"
        + entry(0x0004, 5, 3, longitude_offset)
        + struct.pack("<I", 0)
    )
    latitude = rational(35) + rational(0) + rational(0)
    longitude = rational(135) + rational(0) + rational(0)
    return (
        b"II*\x00"
        + struct.pack("<I", 8)
        + ifd0
        + make
        + model
        + exif_ifd
        + capture_time
        + gps_ifd
        + latitude
        + longitude
    )


def make_test_jpeg() -> bytes:
    app1 = b"Exif\x00\x00" + make_test_tiff()
    return b"\xff\xd8\xff\xe1" + struct.pack(">H", len(app1) + 2) + app1 + b"\xff\xd9"


class ExifReaderTest(unittest.TestCase):
    def test_datetime_is_naive_and_original_has_priority(self) -> None:
        self.assertEqual(
            parse_exif_datetime("2026:09:05 14:23:01"),
            datetime(2026, 9, 5, 14, 23, 1),
        )
        self.assertIsNone(parse_exif_datetime("0000:00:00 00:00:00"))

        with tempfile.TemporaryDirectory() as temporary_dir:
            path = Path(temporary_dir) / "test.JPG"
            path.write_bytes(make_test_jpeg())
            metadata = read_metadata(path)
        self.assertEqual(metadata.metadata_status, MetadataStatus.SUCCESS)
        self.assertEqual(metadata.capture_time, datetime(2026, 9, 5, 14, 23, 1))
        self.assertIsNone(metadata.capture_time.tzinfo)

        with tempfile.TemporaryDirectory() as temporary_dir:
            path = Path(temporary_dir) / "priority.jpg"
            path.write_bytes(make_test_jpeg())
            fake_tags = {
                "EXIF DateTimeOriginal": "2026:09:05 14:23:01",
                "EXIF DateTimeDigitized": "2026:09:06 01:02:03",
            }
            with patch("app.services.exif_reader.exifread.process_file", return_value=fake_tags):
                metadata = read_metadata(path)
            self.assertEqual(metadata.capture_time, datetime(2026, 9, 5, 14, 23, 1))

            fake_tags["EXIF DateTimeOriginal"] = "0000:00:00 00:00:00"
            with patch("app.services.exif_reader.exifread.process_file", return_value=fake_tags):
                metadata = read_metadata(path)
            self.assertEqual(metadata.capture_time, datetime(2026, 9, 6, 1, 2, 3))

    def test_rationals_are_normalized_for_exposure_fields(self) -> None:
        self.assertEqual(rational_to_float(Ratio(35, 1)), 35.0)
        self.assertAlmostEqual(rational_to_float(Ratio(18, 10)), 1.8)
        self.assertAlmostEqual(rational_to_float(Ratio(1, 125)), 0.008)
        self.assertIsNone(rational_to_float(Ratio(1, 0)))

        with tempfile.TemporaryDirectory() as temporary_dir:
            path = Path(temporary_dir) / "fixture.jpg"
            path.write_bytes(make_test_jpeg())
            fake_tags = {
                "EXIF FocalLength": [Ratio(35, 1)],
                "EXIF FNumber": [Ratio(18, 10)],
                "EXIF ExposureTime": [Ratio(1, 125)],
                "EXIF ISOSpeedRatings": [800],
            }
            with patch("app.services.exif_reader.exifread.process_file", return_value=fake_tags):
                metadata = read_metadata(path)
        self.assertEqual(metadata.focal_length, 35.0)
        self.assertAlmostEqual(metadata.aperture, 1.8)
        self.assertAlmostEqual(metadata.shutter_speed, 0.008)
        self.assertEqual(metadata.iso, 800)

    def test_gps_hemispheres_and_bounds(self) -> None:
        dms = [Ratio(35, 1), Ratio(30, 1), Ratio(0, 1)]
        self.assertEqual(gps_dms_to_decimal(dms, "N", max_degrees=90), 35.5)
        self.assertEqual(gps_dms_to_decimal(dms, "S", max_degrees=90), -35.5)
        self.assertEqual(gps_dms_to_decimal(dms, "E", max_degrees=180), 35.5)
        self.assertEqual(gps_dms_to_decimal(dms, "W", max_degrees=180), -35.5)
        self.assertIsNone(gps_dms_to_decimal(dms, "W", max_degrees=90))
        self.assertIsNone(
            gps_dms_to_decimal([Ratio(91, 1), Ratio(0, 1), Ratio(0, 1)], "N", max_degrees=90)
        )

        with tempfile.TemporaryDirectory() as temporary_dir:
            path = Path(temporary_dir) / "virtual_gps.jpg"
            path.write_bytes(make_test_jpeg())
            fake_tags = {
                "GPS GPSLatitude": dms,
                "GPS GPSLatitudeRef": "S",
                "GPS GPSLongitude": dms,
                "GPS GPSLongitudeRef": "W",
            }
            with patch("app.services.exif_reader.exifread.process_file", return_value=fake_tags):
                metadata = read_metadata(path)
            self.assertEqual((metadata.latitude, metadata.longitude), (-35.5, -35.5))

            fake_tags["GPS GPSLatitude"] = [Ratio(91, 1), Ratio(0, 1), Ratio(0, 1)]
            with patch("app.services.exif_reader.exifread.process_file", return_value=fake_tags):
                metadata = read_metadata(path)
            self.assertIsNone(metadata.latitude)
            self.assertIsNone(metadata.longitude)

    def test_generated_jpeg_and_nef_succeed_with_missing_lens_and_gps(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_dir:
            root = Path(temporary_dir) / "中文 空格"
            root.mkdir()
            jpeg = root / "test.JPG"
            nef = root / "test.NEF"
            jpeg.write_bytes(make_test_jpeg())
            nef.write_bytes(make_test_tiff())
            results = (read_metadata(jpeg), read_metadata(nef))

        for metadata, media_type in zip(
            results, (MediaType.STANDARD_IMAGE, MediaType.RAW_IMAGE)
        ):
            self.assertEqual(metadata.media_type, media_type)
            self.assertEqual(metadata.metadata_status, MetadataStatus.SUCCESS)
            self.assertEqual(metadata.capture_time, datetime(2026, 9, 5, 14, 23, 1))
            self.assertEqual((metadata.width, metadata.height), (2000, 1500))
            self.assertEqual(metadata.camera_model, "Fixture One")
            self.assertIsNone(metadata.lens_model)
            self.assertIsNone(metadata.latitude)
            self.assertIsNone(metadata.longitude)

    def test_sidecars_and_edited_media_are_never_opened(self) -> None:
        with patch.object(Path, "open", side_effect=AssertionError("must not open")):
            for name, media_type in (
                ("settings.XMP", MediaType.SIDECAR),
                ("settings.ACR", MediaType.SIDECAR),
                ("master.PSD", MediaType.EDITED_MEDIA),
                ("notes.txt", MediaType.OTHER),
            ):
                metadata = read_metadata(Path(name))
                self.assertEqual(metadata.media_type, media_type)
                self.assertEqual(metadata.metadata_status, MetadataStatus.SKIPPED)

    def test_corrupt_file_does_not_stop_next_file(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_dir:
            root = Path(temporary_dir)
            broken = root / "broken.jpg"
            healthy = root / "healthy.nef"
            broken.write_bytes(b"invalid JPEG data")
            healthy.write_bytes(make_test_tiff())
            results = [read_metadata(path) for path in (broken, healthy)]

        self.assertEqual(results[0].metadata_status, MetadataStatus.ERROR)
        self.assertIn("invalid JPEG header", results[0].metadata_error)
        self.assertEqual(results[1].metadata_status, MetadataStatus.SUCCESS)


    def test_tiff_based_arw_metadata_is_parsed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_dir:
            path = Path(temporary_dir) / "photo.ARW"
            path.write_bytes(make_test_raw_tiff())
            metadata = read_metadata(path)

        self.assertEqual(metadata.metadata_status, MetadataStatus.SUCCESS)
        self.assertEqual(metadata.capture_time, datetime(2026, 10, 3, 12, 34, 56))
        self.assertEqual(metadata.camera_make, "SONY")
        self.assertEqual(metadata.camera_model, "ILCE-7M3")
        self.assertEqual((metadata.width, metadata.height), (6000, 4000))
        self.assertEqual(metadata.orientation, 1)
        self.assertEqual(metadata.iso, 200)
        self.assertAlmostEqual(metadata.latitude, 35.0)
        self.assertAlmostEqual(metadata.longitude, 135.0)
        self.assertEqual(metadata.media_type, MediaType.RAW_IMAGE)

    def test_tiff_based_raw_rejects_invalid_header(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_dir:
            path = Path(temporary_dir) / "broken.ARW"
            path.write_bytes(b"not a tiff file")
            metadata = read_metadata(path)
        self.assertEqual(metadata.metadata_status, MetadataStatus.ERROR)
        self.assertIn("invalid TIFF-based RAW header", metadata.metadata_error)

if __name__ == "__main__":
    unittest.main()