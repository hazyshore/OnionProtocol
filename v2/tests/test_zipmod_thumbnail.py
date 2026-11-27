import tempfile
import unittest
import zipfile
from io import BytesIO
from pathlib import Path

from PIL import Image

from core.koi_loader.zipmod_cache import clear_zipmod_cache_detail
from core.koi_loader.zipmod_thumbnail import (
    load_or_extract_zipmod_thumbnail,
    select_direct_thumbnail_entry,
)


def _png_bytes(size=(180, 90), color=(220, 40, 70, 255)) -> bytes:
    stream = BytesIO()
    Image.new("RGBA", size, color).save(stream, format="PNG")
    return stream.getvalue()


class ZipmodThumbnailTests(unittest.TestCase):
    def test_selector_prefers_named_cover_and_rejects_material_texture(self):
        names = [
            "abdata/chara/body_albedo.png",
            "abdata/chara/thumb/item.png",
            "preview.jpg",
            "abdata/chara/icon.png",
        ]

        self.assertEqual(select_direct_thumbnail_entry(names), "preview.jpg")
        self.assertEqual(
            select_direct_thumbnail_entry(["abdata/chara/body_albedo.png"]),
            "",
        )

    def test_direct_thumbnail_is_square_rounded_and_persistently_cached(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            zipmod = root / "direct.zipmod"
            cache_path = root / "cache.sqlite3"
            with zipfile.ZipFile(zipmod, "w") as archive:
                archive.writestr("manifest.xml", "<manifest><guid>test.direct</guid></manifest>")
                archive.writestr("abdata/chara/thumb/item.png", _png_bytes())

            first = load_or_extract_zipmod_thumbnail(zipmod, cache_path=cache_path)
            second = load_or_extract_zipmod_thumbnail(zipmod, cache_path=cache_path)

            self.assertTrue(first.available)
            self.assertEqual(first.source_kind, "direct")
            self.assertFalse(first.cached)
            self.assertTrue(second.available)
            self.assertTrue(second.cached)
            with Image.open(first.thumbnail_path) as image:
                self.assertEqual(image.size, (112, 112))
                self.assertEqual(image.mode, "RGBA")
                self.assertEqual(image.getpixel((0, 0))[3], 0)
                self.assertGreater(image.getpixel((56, 56))[3], 0)

    def test_missing_thumbnail_result_is_cached_without_reopening_forever(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            zipmod = root / "plain.zipmod"
            cache_path = root / "cache.sqlite3"
            with zipfile.ZipFile(zipmod, "w") as archive:
                archive.writestr("manifest.xml", "<manifest><guid>test.plain</guid></manifest>")
                archive.writestr("abdata/chara/body_albedo.png", _png_bytes())

            first = load_or_extract_zipmod_thumbnail(zipmod, cache_path=cache_path)
            second = load_or_extract_zipmod_thumbnail(zipmod, cache_path=cache_path)

            self.assertEqual(first.status, "no_preview")
            self.assertFalse(first.cached)
            self.assertEqual(second.status, "no_preview")
            self.assertTrue(second.cached)

    def test_cancelled_extraction_does_not_publish_cache_or_leave_image(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            zipmod = root / "direct.zipmod"
            cache_path = root / "cache.sqlite3"
            with zipfile.ZipFile(zipmod, "w") as archive:
                archive.writestr("abdata/chara/thumb/item.png", _png_bytes())

            cancelled = load_or_extract_zipmod_thumbnail(
                zipmod,
                cache_path=cache_path,
                cancelled=lambda: True,
            )
            retry = load_or_extract_zipmod_thumbnail(zipmod, cache_path=cache_path)

            self.assertEqual(cancelled.status, "cancelled")
            self.assertFalse(cancelled.cached)
            self.assertTrue(retry.available)
            self.assertFalse(retry.cached)

    def test_clear_zipmod_cache_removes_thumbnail_records_and_files(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            root = Path(raw_tmp)
            zipmod = root / "direct.zipmod"
            cache_path = root / "cache.sqlite3"
            with zipfile.ZipFile(zipmod, "w") as archive:
                archive.writestr("abdata/chara/thumb/item.png", _png_bytes())
            result = load_or_extract_zipmod_thumbnail(zipmod, cache_path=cache_path)
            thumbnail_path = Path(result.thumbnail_path)
            self.assertTrue(thumbnail_path.is_file())

            cleared = clear_zipmod_cache_detail(cache_path)

            self.assertEqual(cleared.thumbnail_cache_count, 1)
            self.assertFalse(thumbnail_path.exists())


if __name__ == "__main__":
    unittest.main()
