import os
import tempfile
import time
import unittest
from pathlib import Path

from core.koi_loader import resource_browser_cache as rb


def _card(path: Path, png: bytes = b"P" * 200, extra: bytes = b"EXTRA" * 40) -> None:
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + png + extra)


class ThumbnailContentSignatureTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.card = self.dir / "a.png"
        _card(self.card)
        self.thumb = self.dir / "thumb.png"
        self.thumb.write_bytes(b"thumb")
        self.conn = rb.connect(self.dir / "cache.sqlite3", allow_fallback=False)

    def _put(self, path, w=144, h=200, png=208, extra=200):
        rb.put_thumbnail_path(self.conn, path, w, h, self.thumb, png_size=png, extra_size=extra)

    def _get(self, path, w=144, h=200, png=208, extra=200):
        return rb.get_thumbnail_path(self.conn, path, w, h, png_size=png, extra_size=extra)

    def test_same_content_hits(self):
        self._put(self.card)
        self.assertTrue(self._get(self.card))

    def test_mtime_jitter_does_not_invalidate(self):
        self._put(self.card)
        os.utime(self.card, (time.time() + 1000, time.time() + 1000))
        self.assertTrue(self._get(self.card), "mtime change must not invalidate the thumbnail")

    def test_move_keeps_thumbnail(self):
        self._put(self.card)
        sub = self.dir / "sub"
        sub.mkdir()
        new_card = sub / "a.png"
        self.card.rename(new_card)
        rb.rename_cached_resource_path(self.conn, self.card, new_card, folder=str(self.dir))
        self.assertTrue(self._get(new_card), "move must keep the thumbnail valid at the new path")

    def test_real_content_change_invalidates(self):
        self._put(self.card)
        self.assertFalse(self._get(self.card, png=999, extra=1), "content change must regenerate")

    def test_degraded_path_is_mtime_independent(self):
        # no png_size/extra_size -> file_size-only signature, still mtime-independent
        rb.put_thumbnail_path(self.conn, self.card, 96, 128, self.thumb)
        self.assertTrue(rb.get_thumbnail_path(self.conn, self.card, 96, 128))
        os.utime(self.card, (time.time() + 5000, time.time() + 5000))
        self.assertTrue(
            rb.get_thumbnail_path(self.conn, self.card, 96, 128),
            "degraded (file_size-only) path must also be mtime-independent",
        )

    def test_content_signature_parts_fallback(self):
        # unknown png/extra -> content_sig 0 (degraded to file_size)
        size, sig = rb.content_signature_parts(self.card)
        self.assertGreater(size, 0)
        self.assertEqual(sig, 0)
        # known png/extra -> nonzero packed sig
        _size2, sig2 = rb.content_signature_parts(self.card, png_size=208, extra_size=200)
        self.assertNotEqual(sig2, 0)

    def test_new_thumbnail_path_filename_independent_of_mtime(self):
        name1 = rb.new_thumbnail_path(self.card, 144, 200, self.dir, png_size=208, extra_size=200)
        os.utime(self.card, (time.time() + 9000, time.time() + 9000))
        name2 = rb.new_thumbnail_path(self.card, 144, 200, self.dir, png_size=208, extra_size=200)
        self.assertEqual(name1, name2, "thumbnail filename must not depend on mtime")


if __name__ == "__main__":
    unittest.main()
