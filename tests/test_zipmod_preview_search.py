import tempfile
import time
import unittest
from pathlib import Path

from core.koi_loader.models import ZipmodInfo, ZipmodScanResult
from core.koi_loader.zipmod_cache import _connect, _replace_global_source, load_global_zipmod_preview_rows
from ui.mod_repository.preview import _zipmod_preview_row


def _zipmod_info(path: Path, *, guid: str, name: str) -> ZipmodInfo:
    return ZipmodInfo(
        guid=guid,
        name=name,
        version="1.0",
        author="Quokka",
        description="",
        game="KK",
        schema_ver="1",
        path=str(path),
        relative_path=path.name,
        file_name=path.name,
        file_size=123,
        enabled=True,
        source_root=str(path.parent),
    )


class ZipmodPreviewSearchTests(unittest.TestCase):
    def test_global_preview_search_matches_mod_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "mods"
            root.mkdir()
            cache_path = Path(tmp) / "cache.sqlite3"
            info = _zipmod_info(
                root / "zelda.zipmod",
                guid="com.example.accessory",
                name="Zelda Accessories",
            )
            scan = ZipmodScanResult(root=str(root), index={info.guid: info})

            conn = _connect(cache_path)
            try:
                _replace_global_source(
                    conn,
                    source_key="kk_mods",
                    source_label="KK Mods",
                    game="KK",
                    root=root,
                    result=scan,
                    updated_at=time.time(),
                )
                conn.commit()
            finally:
                conn.close()

            rows, total = load_global_zipmod_preview_rows("zelda", cache_path=cache_path)

        self.assertEqual(total, 1)
        self.assertEqual(rows[0]["guid"], "com.example.accessory")
        self.assertIn("zelda accessories", rows[0]["search_blob"])

    def test_memory_preview_search_blob_includes_mod_name(self):
        info = _zipmod_info(
            Path("Zelda.zipmod"),
            guid="com.example.accessory",
            name="Zelda Accessories",
        )

        row = _zipmod_preview_row("KK Mods", "kk_mods", info.guid, info)

        self.assertIn("zelda accessories", row["search_blob"])


if __name__ == "__main__":
    unittest.main()
