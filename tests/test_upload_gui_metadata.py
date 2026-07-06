import unittest
from pathlib import Path

try:
    from tools.cloudflare_r2_mod_mirror_worker.upload_gui import (
        UPLOADER_PROTOCOL_VERSION,
        UPLOAD_GUID_EXCLUSIONS_ENABLED,
        ModUploadItem,
        apply_upload_history_skip,
        is_sha256_not_found_response,
        should_use_metadata_session,
        should_use_multipart_upload,
        upload_metadata_json_size,
        upload_metadata_for_item,
    )
except Exception as exc:  # pragma: no cover - depends on optional GUI runtime
    UPLOAD_GUI_IMPORT_ERROR = exc
else:
    UPLOAD_GUI_IMPORT_ERROR = None


class UploadGuiMetadataTests(unittest.TestCase):
    def test_upload_guid_exclusions_are_disabled(self):
        if UPLOAD_GUI_IMPORT_ERROR is not None:
            self.skipTest(f"upload_gui import unavailable: {UPLOAD_GUI_IMPORT_ERROR}")

        self.assertFalse(UPLOAD_GUID_EXCLUSIONS_ENABLED)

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
        self.assertFalse(should_use_multipart_upload(item, metadata))

    def test_large_chalist_metadata_uses_direct_metadata_session(self):
        if UPLOAD_GUI_IMPORT_ERROR is not None:
            self.skipTest(f"upload_gui import unavailable: {UPLOAD_GUI_IMPORT_ERROR}")
        item = ModUploadItem(
            path=Path("LargeChaList.zipmod"),
            guid="com.test.large.chalist",
            name="Large ChaList",
            version="1.0",
            author="tester",
            size=8 * 1024 * 1024,
            sha256="b" * 64,
            ch_list_entries=[
                {"category": 408, "slot": 500 + index, "property_name": f"entry{index}"}
                for index in range(650)
            ],
        )

        metadata = upload_metadata_for_item(item, "mods")

        self.assertGreater(upload_metadata_json_size(metadata), 16 * 1024)
        self.assertTrue(should_use_metadata_session(metadata))
        self.assertFalse(should_use_multipart_upload(item, metadata))

    def test_medium_file_with_small_metadata_does_not_use_multipart(self):
        if UPLOAD_GUI_IMPORT_ERROR is not None:
            self.skipTest(f"upload_gui import unavailable: {UPLOAD_GUI_IMPORT_ERROR}")
        item = ModUploadItem(
            path=Path("Medium.zipmod"),
            guid="com.test.medium",
            name="Medium",
            version="1.0",
            author="tester",
            size=30 * 1024 * 1024,
            sha256="c" * 64,
            ch_list_entries=[],
        )

        metadata = upload_metadata_for_item(item, "mods")

        self.assertLess(upload_metadata_json_size(metadata), 8 * 1024)
        self.assertFalse(should_use_metadata_session(metadata))
        self.assertFalse(should_use_multipart_upload(item, metadata))

    def test_upload_records_skip_by_guid_without_cloud_preflight(self):
        if UPLOAD_GUI_IMPORT_ERROR is not None:
            self.skipTest(f"upload_gui import unavailable: {UPLOAD_GUI_IMPORT_ERROR}")
        item = ModUploadItem(
            path=Path("SameGuidDifferentSha.zipmod"),
            guid="com.test.recorded",
            name="Same GUID",
            version="2.0",
            author="tester",
            size=123,
            sha256="d" * 64,
        )
        item.status = "待上传"
        history = {
            "sha256": {},
            "guid": {
                "com.test.recorded": {
                    "status": "已上传",
                    "guid": "com.test.recorded",
                    "sha256": "e" * 64,
                    "recorded_at": "2026-07-06 18:42:06",
                }
            },
        }

        self.assertTrue(apply_upload_history_skip(item, history))
        self.assertEqual(item.status, "本地记录跳过")
        self.assertIn("guid:com.test.recorded", item.error)

    def test_sha256_not_found_response_is_recoverable(self):
        if UPLOAD_GUI_IMPORT_ERROR is not None:
            self.skipTest(f"upload_gui import unavailable: {UPLOAD_GUI_IMPORT_ERROR}")

        self.assertTrue(is_sha256_not_found_response({"status": "file_not_found", "error": "sha256_not_found"}))
        self.assertTrue(is_sha256_not_found_response({"status": "sha256_not_found"}))
        self.assertFalse(is_sha256_not_found_response({"status": "invalid_guid"}))


if __name__ == "__main__":
    unittest.main()
