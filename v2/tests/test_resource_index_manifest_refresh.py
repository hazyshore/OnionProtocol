import tempfile
import unittest
from pathlib import Path

from core.koi_loader import resource_browser_cache as rb


def _png(path: Path, fill: int) -> None:
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + bytes([fill]) * 64)


class RefreshResourceIndexManifestTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        _png(self.dir / "a.png", 0)
        _png(self.dir / "b.png", 1)
        self.conn = rb.connect(self.dir / "cache.sqlite3", allow_fallback=False)
        rb.put_resource_index_items(
            self.conn,
            root=str(self.dir),
            recursive=True,
            items=[
                {"path": str(self.dir / "a.png"), "file_name": "a.png", "file_type": "character", "game": "kk"},
                {"path": str(self.dir / "b.png"), "file_name": "b.png", "file_type": "scene", "game": "kk"},
            ],
        )

    def test_precise_delete_plus_refresh_is_a_clean_hit(self):
        (self.dir / "b.png").unlink()
        rb.delete_resource_index_paths(self.conn, [str(self.dir / "b.png")])
        self.assertTrue(rb.refresh_resource_index_manifest(self.dir, recursive=True, conn=self.conn))
        # signature now matches disk -> next open is a clean hit (no full diff)
        self.assertTrue(rb.resource_index_manifest_is_fresh(self.dir, recursive=True))
        manifest = rb.get_resource_index_manifest(self.dir)
        self.assertFalse(bool(manifest.get("dirty", False)))
        self.assertEqual(int(manifest.get("index_count", 0)), 1)

    def test_external_change_is_detected_as_stale(self):
        rb.refresh_resource_index_manifest(self.dir, recursive=True, conn=self.conn)
        self.assertTrue(rb.resource_index_manifest_is_fresh(self.dir, recursive=True))
        # external add with no index update -> must be detected stale (diff safety net)
        _png(self.dir / "c.png", 2)
        self.assertFalse(rb.resource_index_manifest_is_fresh(self.dir, recursive=True))

    def test_recursive_auto_detected_from_existing_manifest(self):
        rb.refresh_resource_index_manifest(self.dir, recursive=True, conn=self.conn)
        # recursive=None should read recursive from the stored manifest
        self.assertTrue(rb.refresh_resource_index_manifest(self.dir, recursive=None, conn=self.conn))
        self.assertTrue(rb.resource_index_manifest_is_fresh(self.dir, recursive=True))

    def test_refresh_without_conn_writes_signature_but_zero_count(self):
        # signature still gets written without a connection, but count stays 0,
        # so the manifest is not considered "fresh" (count>0 is required) -- the
        # background worker always passes a conn, so this is just defensive.
        self.assertTrue(rb.refresh_resource_index_manifest(self.dir, recursive=True, conn=None))
        manifest = rb.get_resource_index_manifest(self.dir)
        self.assertEqual(int(manifest.get("index_count", 0)), 0)
        self.assertFalse(rb.resource_index_manifest_is_fresh(self.dir, recursive=True))


if __name__ == "__main__":
    unittest.main()
