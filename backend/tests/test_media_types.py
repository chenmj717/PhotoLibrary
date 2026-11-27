import unittest
from pathlib import Path

from app.services.media_types import MediaType, classify_media
from app.services.scanner import scan_library


class MediaTypesTest(unittest.TestCase):
    def test_extension_classification_is_case_insensitive(self) -> None:
        cases = {
            "holiday.JPG": MediaType.STANDARD_IMAGE,
            "holiday.JpEg": MediaType.STANDARD_IMAGE,
            "holiday.PNG": MediaType.STANDARD_IMAGE,
            "phone.HEIC": MediaType.STANDARD_IMAGE,
            "phone.HeIf": MediaType.STANDARD_IMAGE,
            "clip.MP4": MediaType.VIDEO,
            "clip.Mov": MediaType.VIDEO,
            "clip.M4V": MediaType.VIDEO,
            "clip.WEBM": MediaType.VIDEO,
            "clip.AVI": MediaType.VIDEO,
            "clip.MKV": MediaType.VIDEO,
            "negative.NEF": MediaType.RAW_IMAGE,
            "negative.NrW": MediaType.RAW_IMAGE,
            "negative.ARW": MediaType.RAW_IMAGE,
            "negative.CR2": MediaType.RAW_IMAGE,
            "negative.CR3": MediaType.RAW_IMAGE,
            "negative.RAF": MediaType.RAW_IMAGE,
            "negative.DNG": MediaType.RAW_IMAGE,
            "negative.ORF": MediaType.RAW_IMAGE,
            "negative.RW2": MediaType.RAW_IMAGE,
            "settings.XMP": MediaType.SIDECAR,
            "settings.AcR": MediaType.SIDECAR,
            "master.PSD": MediaType.EDITED_MEDIA,
            "master.PSB": MediaType.EDITED_MEDIA,
            "master.TIF": MediaType.EDITED_MEDIA,
            "master.TIFF": MediaType.EDITED_MEDIA,
            "notes.TXT": MediaType.OTHER,
            "README": MediaType.OTHER,
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                self.assertEqual(classify_media(Path("测试 空格") / name), expected)

    def test_scanner_keeps_legacy_supported_count_and_classifies_raw(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as temporary_dir:
            root = Path(temporary_dir)
            for name in ("preview.JPG", "negative.NEF", "settings.XMP", "master.PSD"):
                (root / name).write_bytes(b"test fixture")
            result = scan_library(root)

        self.assertEqual(result.supported_photos, 1)
        self.assertEqual(result.unsupported_files, 3)
        self.assertEqual(result.media_type_counts[MediaType.STANDARD_IMAGE], 1)
        self.assertEqual(result.media_type_counts[MediaType.RAW_IMAGE], 1)
        self.assertEqual(result.media_type_counts[MediaType.SIDECAR], 1)
        self.assertEqual(result.media_type_counts[MediaType.EDITED_MEDIA], 1)
        self.assertEqual(len(result.media_assets), 3)
        assets = {asset.file_name: asset for asset in result.media_assets}
        self.assertEqual(assets["negative.NEF"].media_type, MediaType.RAW_IMAGE)
        self.assertEqual(assets["master.PSD"].media_type, MediaType.EDITED_MEDIA)
        self.assertEqual(assets["preview.JPG"].file_size, len(b"test fixture"))
        self.assertNotIn("settings.XMP", assets)


if __name__ == "__main__":
    unittest.main()
