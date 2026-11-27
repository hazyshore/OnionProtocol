import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from tools.cloudflare_r2_mod_mirror_worker.upload_gui import (
        MAX_UPLOAD_CHALIST_METADATA_ENTRIES,
        UPLOADER_PROTOCOL_VERSION,
        UPLOADER_VERSION,
        UPLOAD_GUID_EXCLUSIONS_ENABLED,
        UPLOAD_MAX_FILE_BYTES,
        ModUploadItem,
        apply_upload_history_skip,
        chalist_signature,
        is_sha256_not_found_response,
        mark_duplicate_chalist_items,
        run_upload_network_step,
        should_use_metadata_session,
        should_use_multipart_upload,
        upload_metadata_json_size,
        upload_metadata_for_item,
        upload_one_item_via_worker,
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

    def test_upload_max_file_size_is_350_mb(self):
        if UPLOAD_GUI_IMPORT_ERROR is not None:
            self.skipTest(f"upload_gui import unavailable: {UPLOAD_GUI_IMPORT_ERROR}")

        self.assertEqual(UPLOAD_MAX_FILE_BYTES, 350 * 1024 * 1024)
        item = ModUploadItem(
            path=Path("Large.zipmod"),
            guid="com.test.large",
            size=UPLOAD_MAX_FILE_BYTES,
        )
        self.assertTrue(should_use_multipart_upload(item, upload_metadata_for_item(item, "mods")))

    def test_uploader_release_version_is_1_6(self):
        if UPLOAD_GUI_IMPORT_ERROR is not None:
            self.skipTest(f"upload_gui import unavailable: {UPLOAD_GUI_IMPORT_ERROR}")

        self.assertEqual(UPLOADER_VERSION, "1.6-cloud-v2")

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

    def test_large_chalist_metadata_is_skipped_for_upload(self):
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
                for index in range(MAX_UPLOAD_CHALIST_METADATA_ENTRIES + 1)
            ],
        )

        metadata = upload_metadata_for_item(item, "mods")

        self.assertEqual(metadata["ch_list_entries"], [])
        self.assertEqual(metadata["ch_list_entry_count"], MAX_UPLOAD_CHALIST_METADATA_ENTRIES + 1)
        self.assertTrue(metadata["ch_list_entries_skipped"])
        self.assertLess(upload_metadata_json_size(metadata), 8 * 1024)
        self.assertFalse(should_use_metadata_session(metadata))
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

    def test_guid_history_does_not_hide_different_chalist(self):
        if UPLOAD_GUI_IMPORT_ERROR is not None:
            self.skipTest(f"upload_gui import unavailable: {UPLOAD_GUI_IMPORT_ERROR}")
        item = ModUploadItem(
            path=Path("DifferentChaList.zipmod"),
            guid="com.test.recorded",
            ch_list_entries=[{"category": 414, "slot": 2, "property_name": "face"}],
        )
        item.status = "待上传"
        history = {
            "sha256": {},
            "guid": {
                "com.test.recorded": {
                    "status": "已上传",
                    "guid": "com.test.recorded",
                    "sha256": "e" * 64,
                    "ch_list_signature": chalist_signature([{"category": 414, "slot": 1, "property_name": "face"}]),
                }
            },
        }

        self.assertFalse(apply_upload_history_skip(item, history))
        self.assertEqual(item.status, "待上传")

    def test_duplicate_guid_chalist_preflight_is_reported_as_skip(self):
        if UPLOAD_GUI_IMPORT_ERROR is not None:
            self.skipTest(f"upload_gui import unavailable: {UPLOAD_GUI_IMPORT_ERROR}")
        item = ModUploadItem(
            path=Path("DuplicateChaList.zipmod"),
            guid="com.test.duplicate",
            name="Duplicate",
            size=100,
            sha256="f" * 64,
            ch_list_entries=[{"category": 414, "slot": 2, "property_name": "face"}],
        )
        with patch(
            "tools.cloudflare_r2_mod_mirror_worker.upload_gui.upload_preflight",
            return_value={"ok": False, "status": "duplicate_guid_chalist", "error": "duplicate_guid_chalist"},
        ) as preflight:
            message = upload_one_item_via_worker(item, "https://example.invalid", "token", "device", "mods")

        preflight.assert_called_once()
        self.assertEqual(item.status, "重复跳过")
        self.assertIn("相同 GUID 和 ChaList", message)

    def test_same_guid_and_chalist_different_sha_is_blocked_in_same_scan(self):
        if UPLOAD_GUI_IMPORT_ERROR is not None:
            self.skipTest(f"upload_gui import unavailable: {UPLOAD_GUI_IMPORT_ERROR}")
        first = ModUploadItem(
            path=Path("first.zipmod"),
            guid="com.test.same",
            sha256="a" * 64,
            ch_list_entries=[{"category": 414, "slot": 2, "property_name": "face"}],
        )
        first.status = "待上传"
        second = ModUploadItem(
            path=Path("second.zipmod"),
            guid="com.test.same",
            sha256="b" * 64,
            ch_list_entries=[{"category": 414, "slot": 2, "property_name": "face"}],
        )
        second.status = "待上传"

        marked = mark_duplicate_chalist_items([first, second])

        self.assertEqual(marked, 1)
        self.assertEqual(first.status, "待上传")
        self.assertEqual(second.status, "重复跳过")

    def test_different_chalist_is_not_blocked_in_same_scan(self):
        if UPLOAD_GUI_IMPORT_ERROR is not None:
            self.skipTest(f"upload_gui import unavailable: {UPLOAD_GUI_IMPORT_ERROR}")
        first = ModUploadItem(
            path=Path("first.zipmod"),
            guid="com.test.same",
            sha256="a" * 64,
            ch_list_entries=[{"category": 414, "slot": 2, "property_name": "face"}],
        )
        first.status = "待上传"
        second = ModUploadItem(
            path=Path("second.zipmod"),
            guid="com.test.same",
            sha256="b" * 64,
            ch_list_entries=[{"category": 414, "slot": 3, "property_name": "face"}],
        )
        second.status = "待上传"

        self.assertEqual(mark_duplicate_chalist_items([first, second]), 0)
        self.assertEqual(second.status, "待上传")

    def test_sha256_not_found_response_is_recoverable(self):
        if UPLOAD_GUI_IMPORT_ERROR is not None:
            self.skipTest(f"upload_gui import unavailable: {UPLOAD_GUI_IMPORT_ERROR}")

        self.assertTrue(is_sha256_not_found_response({"status": "file_not_found", "error": "sha256_not_found"}))
        self.assertTrue(is_sha256_not_found_response({"status": "sha256_not_found"}))
        self.assertFalse(is_sha256_not_found_response({"status": "invalid_guid"}))

    def test_upload_network_step_retries_timeout(self):
        if UPLOAD_GUI_IMPORT_ERROR is not None:
            self.skipTest(f"upload_gui import unavailable: {UPLOAD_GUI_IMPORT_ERROR}")
        calls = {"count": 0}

        def flaky():
            calls["count"] += 1
            if calls["count"] < 3:
                raise TimeoutError("The read operation timed out")
            return {"ok": True}

        with patch("tools.cloudflare_r2_mod_mirror_worker.upload_gui.time.sleep") as sleep:
            result = run_upload_network_step("预检云端", "Test.zipmod", flaky)

        self.assertEqual(result, {"ok": True})
        self.assertEqual(calls["count"], 3)
        retry_delays = [call.args[0] for call in sleep.call_args_list if call.args and call.args[0] >= 1]
        self.assertGreaterEqual(len(retry_delays), 2)


if __name__ == "__main__":
    unittest.main()
