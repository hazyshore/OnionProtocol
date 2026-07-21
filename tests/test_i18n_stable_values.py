import unittest
from pathlib import Path
from types import SimpleNamespace

from app.i18n import configure_i18n, tr
from core.koi_loader.unused_mod_archive import (
    UNUSED_STATUS_UNREFERENCED,
    normalize_unused_mod_status,
)
from core.pack_options import (
    normalize_pack_compression_level,
    normalize_pack_solid_block_size,
)
from ui.mod_repository.dependency_table import (
    CLOUD_AVAILABLE,
    LOCAL_REPOSITORY_AVAILABLE,
    cloud_status_label,
    local_status_label,
    normalize_cloud_status,
    normalize_local_status,
)
from ui.resource_browser_v2.browser.auto_tags import (
    build_resource_auto_tags,
    builtin_auto_tag_label,
)
from workers.pack_worker import PackWorker
from workers.unpack_worker import UnpackWorker


ROOT = Path(__file__).resolve().parents[1]


class StableI18nValueTests(unittest.TestCase):
    def setUp(self):
        configure_i18n("en-US", ROOT)

    def tearDown(self):
        configure_i18n("zh-CN", ROOT)

    def test_mod_repository_statuses_normalize_before_display(self):
        self.assertEqual(normalize_local_status("仓库可补"), LOCAL_REPOSITORY_AVAILABLE)
        self.assertEqual(normalize_cloud_status("云端可补"), CLOUD_AVAILABLE)
        self.assertEqual(local_status_label("仓库可补"), "Available in repository")
        self.assertEqual(cloud_status_label("云端可补"), "Available in cloud")

    def test_unused_mod_status_accepts_legacy_value(self):
        self.assertEqual(
            normalize_unused_mod_status("未发现引用"),
            UNUSED_STATUS_UNREFERENCED,
        )

    def test_pack_options_migrate_legacy_display_values(self):
        self.assertEqual(normalize_pack_compression_level("7 - 最大压缩"), "7")
        self.assertEqual(normalize_pack_solid_block_size("非固实"), "non_solid")
        self.assertEqual(normalize_pack_solid_block_size("固实"), "solid")

    def test_worker_result_classification_uses_failure_codes(self):
        pack = PackWorker(
            "", [], "", "", "", "4G", "5", "32 MB", "LZMA2", "64",
            "non_solid", "1", "1",
        )
        pack.failure_reason_codes = {"zip"}
        self.assertEqual(
            pack.classify_result_message("failed", "任意已翻译原因"),
            tr("task.result.pack_zip"),
        )

        unpack = UnpackWorker("", [], "", [], False, False)
        unpack.failure_reason_codes = {"password"}
        self.assertEqual(
            unpack.classify_result_message("failed", "任意已翻译原因"),
            tr("task.result.unpack_password"),
        )

    def test_builtin_card_tag_identity_is_stable_but_display_is_localized(self):
        item = SimpleNamespace(game="kk", file_type="character", personality_name="")
        self.assertEqual(build_resource_auto_tags(item), ["KK", "角色卡"])
        self.assertEqual(builtin_auto_tag_label("角色卡"), "character card")


if __name__ == "__main__":
    unittest.main()
