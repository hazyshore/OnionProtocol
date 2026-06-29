import unittest
from pathlib import Path

try:
    from tools.cloudflare_r2_mod_mirror_worker.upload_gui import (
        UPLOADER_PROTOCOL_VERSION,
        ModUploadItem,
        is_sha256_not_found_response,
        upload_metadata_for_item,
    )
except Exception as exc:  # pragma: no cover - depends on optional GUI runtime
    UPLOAD_GUI_IMPORT_ERROR = exc
else:
    UPLOAD_GUI_IMPORT_ERROR = None


class UploadGuiMetadataTests(unittest.TestCase):
    def test_metadata_contains_v2_shader_and_chalist_fields(self):
        if UPLOAD_GUI_IMPORT_ERROR is not None:
            self.skipTest(f"upload_gui import unavailable: {UPLOAD_GUI_IMPORT_ERROR}")
        item = ModUploadItem(
            path=Path("Test.zipmod"),
            guid="com.test.mod",
            migration_guids=["com.old.mod"],
            name="Test",
            version="1.0",
            author="tester",
            size=123,
            sha256="a" * 64,
            material_editor_shaders=["KKUTS", "xukmi/EyeWPlusTess"],
            ch_list_entries=[{"category": 414, "slot": 1919, "property_name": "nose"}],
        )

        metadata = upload_metadata_for_item(item, "mods")

        self.assertEqual(metadata["uploader_protocol_version"], UPLOADER_PROTOCOL_VERSION)
        self.assertEqual(metadata["guid"], "com.test.mod")
        self.assertEqual(metadata["migration_guids"], ["com.old.mod"])
        self.assertEqual(metadata["material_editor_shaders"], ["KKUTS", "xukmi/EyeWPlusTess"])
        self.assertEqual(metadata["ch_list_entries"][0]["category"], 414)
        self.assertEqual(metadata["ch_list_entries"][0]["slot"], 1919)

    def test_sha256_not_found_response_is_recoverable(self):
        if UPLOAD_GUI_IMPORT_ERROR is not None:
            self.skipTest(f"upload_gui import unavailable: {UPLOAD_GUI_IMPORT_ERROR}")

        self.assertTrue(is_sha256_not_found_response({"status": "file_not_found", "error": "sha256_not_found"}))
        self.assertTrue(is_sha256_not_found_response({"status": "sha256_not_found"}))
        self.assertFalse(is_sha256_not_found_response({"status": "invalid_guid"}))


if __name__ == "__main__":
    unittest.main()
