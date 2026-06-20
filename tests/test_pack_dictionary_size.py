import unittest
from pathlib import Path

from app.constants import DEFAULT_PACK_DICTIONARY_SIZE, PACK_DICTIONARY_OPTIONS
from core.utils import (
    normalize_pack_dictionary_size,
    pack_7z_compression_switch,
    pack_dictionary_7z_switch,
    pack_dictionary_tool_size,
    pack_dictionary_winrar_switch,
    pack_winrar_compression_switch,
)
from workers.pack_worker import PackWorker


class PackDictionarySizeTests(unittest.TestCase):
    def test_default_dictionary_size_is_32_mb(self):
        self.assertEqual(DEFAULT_PACK_DICTIONARY_SIZE, "32 MB")
        self.assertIn(DEFAULT_PACK_DICTIONARY_SIZE, PACK_DICTIONARY_OPTIONS)

    def test_dictionary_size_normalizes_config_aliases(self):
        self.assertEqual(normalize_pack_dictionary_size("32M"), "32 MB")
        self.assertEqual(normalize_pack_dictionary_size("32 MB"), "32 MB")
        self.assertEqual(normalize_pack_dictionary_size("1G"), "1 GB")
        self.assertEqual(normalize_pack_dictionary_size("12 GB"), "12 GB")

    def test_invalid_dictionary_size_falls_back_to_default(self):
        self.assertEqual(normalize_pack_dictionary_size(""), DEFAULT_PACK_DICTIONARY_SIZE)
        self.assertEqual(normalize_pack_dictionary_size("17 MB"), DEFAULT_PACK_DICTIONARY_SIZE)

    def test_dictionary_size_builds_tool_switches(self):
        self.assertEqual(pack_dictionary_tool_size("128 MB"), "128m")
        self.assertEqual(pack_dictionary_tool_size("4 GB"), "4g")
        self.assertEqual(pack_dictionary_7z_switch("32 MB"), "-md=32m")
        self.assertEqual(pack_dictionary_winrar_switch("32 MB"), "-md32m")

    def test_pack_compression_switches_do_not_use_store_mode(self):
        self.assertEqual(pack_7z_compression_switch(), "-mx=9")
        self.assertEqual(pack_winrar_compression_switch(), "-m5")

    def test_onion_mode_forces_single_layer_but_normal_mode_keeps_layers(self):
        normal_worker = PackWorker("7z.exe", "WinRAR.exe", [], "", "", "", "4G", "32 MB", "无 (使用 7-Zip)", "3层", False)
        onion_worker = PackWorker("7z.exe", "WinRAR.exe", [], "", "", "", "4G", "32 MB", "无 (使用 7-Zip)", "3层", True)

        self.assertEqual(normal_worker.pack_layers, 3)
        self.assertEqual(onion_worker.pack_layers, 1)

    def test_disguise_output_name_defaults_to_folder_name(self):
        worker = PackWorker("7z.exe", "WinRAR.exe", [], "", "", "", "4G", "32 MB", "无 (使用 7-Zip)", "1层", False)

        name = worker.final_disguise_name(Path(r"D:\payload\角色包"), Path(r"D:\media\cover.jpg"), 2)

        self.assertEqual(name, "角色包_part2.jpg")

    def test_disguise_output_name_can_use_media_name(self):
        worker = PackWorker("7z.exe", "WinRAR.exe", [], "", "", "", "4G", "32 MB", "无 (使用 7-Zip)", "1层", False, use_media_name=True)

        name = worker.final_disguise_name(Path(r"D:\payload\角色包"), Path(r"D:\media\cover.jpg"), 2)

        self.assertEqual(name, "cover_part2.jpg")


if __name__ == "__main__":
    unittest.main()
