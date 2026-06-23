import unittest
from pathlib import Path

from app.constants import DEFAULT_PACK_DICTIONARY_SIZE, PACK_DICTIONARY_OPTIONS
from core.utils import (
    normalize_pack_compression_level,
    normalize_pack_dictionary_size,
    normalize_pack_method,
    normalize_pack_solid_block_size,
    normalize_pack_thread_count,
    normalize_pack_word_size,
    pack_7z_option_switches,
    pack_7z_compression_switch,
    pack_compression_level_value,
    pack_dictionary_7z_switch,
    pack_dictionary_tool_size,
    pack_level_preset,
    pack_solid_block_7z_switch,
)
from workers.pack_worker import PackWorker


class PackDictionarySizeTests(unittest.TestCase):
    def test_default_dictionary_size_is_32_mb(self):
        self.assertEqual(DEFAULT_PACK_DICTIONARY_SIZE, "32 MB")
        self.assertIn(DEFAULT_PACK_DICTIONARY_SIZE, PACK_DICTIONARY_OPTIONS)

    def test_dictionary_size_normalizes_config_aliases(self):
        self.assertEqual(normalize_pack_dictionary_size("32M"), "32 MB")
        self.assertEqual(normalize_pack_dictionary_size("32 MB"), "32 MB")
        self.assertEqual(normalize_pack_dictionary_size("256K"), "256 KB")
        self.assertEqual(normalize_pack_dictionary_size("* 3840 MB"), "3840 MB")
        self.assertEqual(normalize_pack_dictionary_size("1G"), "1 GB")
        self.assertEqual(normalize_pack_dictionary_size("12 GB"), "12 GB")

    def test_invalid_dictionary_size_falls_back_to_default(self):
        self.assertEqual(normalize_pack_dictionary_size(""), DEFAULT_PACK_DICTIONARY_SIZE)
        self.assertEqual(normalize_pack_dictionary_size("17 MB"), DEFAULT_PACK_DICTIONARY_SIZE)

    def test_dictionary_size_builds_tool_switches(self):
        self.assertEqual(pack_dictionary_tool_size("128 MB"), "128m")
        self.assertEqual(pack_dictionary_tool_size("256 KB"), "256k")
        self.assertEqual(pack_dictionary_tool_size("4 GB"), "4g")
        self.assertEqual(pack_dictionary_7z_switch("32 MB"), "-md=32m")

    def test_pack_compression_level_normalizes_and_builds_7z_switches(self):
        self.assertEqual(normalize_pack_compression_level("7"), "7 - 最大压缩")
        self.assertEqual(pack_compression_level_value("9 - 极限压缩"), 9)
        self.assertEqual(pack_7z_compression_switch("5 - 标准压缩"), "-mx=5")
        self.assertEqual(
            pack_7z_option_switches("5 - 标准压缩", "LZMA2", "32 MB", "32", "8 GB", "20"),
            ["-mx=5", "-mmt=20", "-m0=lzma2", "-md=32m", "-mfb=32", "-ms=8g"],
        )
        self.assertEqual(pack_7z_option_switches("0 - 仅存储", "LZMA2", "32 MB", "32", "8 GB", "20"), ["-mx=0", "-mmt=20"])

    def test_pack_level_presets_match_7zip_defaults(self):
        self.assertEqual(pack_level_preset("1 - 极速压缩")["dictionary"], "256 KB")
        self.assertEqual(pack_level_preset("3 - 快速压缩")["solid"], "1 GB")
        self.assertEqual(pack_level_preset("5 - 标准压缩")["dictionary"], "32 MB")
        self.assertEqual(pack_level_preset("7 - 最大压缩")["word"], "64")
        self.assertEqual(pack_level_preset("8")["threads"], "18")
        self.assertEqual(pack_level_preset("9 - 极限压缩")["dictionary"], "256 MB")
        self.assertEqual(pack_level_preset("9 - 极限压缩")["threads"], "16")
        self.assertEqual(normalize_pack_method("* PPMd"), "PPMd")
        self.assertEqual(normalize_pack_word_size("64"), "64")
        self.assertEqual(normalize_pack_word_size("* 273"), "273")
        self.assertEqual(normalize_pack_thread_count("18"), "18")
        self.assertEqual(normalize_pack_solid_block_size("非固实"), "非固实")
        self.assertEqual(normalize_pack_solid_block_size("16G"), "16 GB")
        self.assertEqual(pack_solid_block_7z_switch("非固实"), "-ms=off")
        self.assertEqual(pack_solid_block_7z_switch("固实"), "-ms=on")

    def test_onion_mode_forces_single_layer_but_normal_mode_keeps_layers(self):
        normal_worker = PackWorker("7z.exe", [], "", "", "", "4G", "5 - 标准压缩", "32 MB", "LZMA2", "32", "8 GB", "20", "3层", False)
        onion_worker = PackWorker("7z.exe", [], "", "", "", "4G", "5 - 标准压缩", "32 MB", "LZMA2", "32", "8 GB", "20", "3层", True)

        self.assertEqual(normal_worker.pack_layers, 3)
        self.assertEqual(onion_worker.pack_layers, 1)

    def test_disguise_output_name_defaults_to_folder_name(self):
        worker = PackWorker("7z.exe", [], "", "", "", "4G", "5 - 标准压缩", "32 MB", "LZMA2", "32", "8 GB", "20", "1层", False)

        name = worker.final_disguise_name(Path(r"D:\payload\角色包"), Path(r"D:\media\cover.jpg"), 2)

        self.assertEqual(name, "角色包_part2.jpg")

    def test_disguise_output_name_can_use_media_name(self):
        worker = PackWorker("7z.exe", [], "", "", "", "4G", "5 - 标准压缩", "32 MB", "LZMA2", "32", "8 GB", "20", "1层", False, use_media_name=True)

        name = worker.final_disguise_name(Path(r"D:\payload\角色包"), Path(r"D:\media\cover.jpg"), 2)

        self.assertEqual(name, "cover_part2.jpg")

    def test_disguise_output_name_cleans_media_part_suffix(self):
        worker = PackWorker("7z.exe", [], "", "", "", "4G", "5 - 标准压缩", "32 MB", "LZMA2", "32", "8 GB", "20", "1层", False, use_media_name=True)

        first_name = worker.final_disguise_name(
            Path(r"D:\payload\角色包"),
            Path(r"D:\media\Python教程_part1.mp4"),
            1,
        )
        second_name = worker.final_disguise_name(
            Path(r"D:\payload\角色包"),
            Path(r"D:\media\Python教程_part1.mp4"),
            2,
        )

        self.assertEqual(first_name, "Python教程.mp4")
        self.assertEqual(second_name, "Python教程_part2.mp4")

    def test_plain_copy_disguise_name_has_variant_label(self):
        worker = PackWorker("7z.exe", [], "", "", "", "4G", "5 - 标准压缩", "32 MB", "LZMA2", "32", "8 GB", "20", "1层", True, use_media_name=True, export_plain_copy=True)

        first_name = worker.final_disguise_name(
            Path(r"D:\payload\角色包"),
            Path(r"D:\media\cover_part1.jpg"),
            1,
            "未加密",
        )
        second_name = worker.final_disguise_name(
            Path(r"D:\payload\角色包"),
            Path(r"D:\media\cover_part1.jpg"),
            2,
            "未加密",
        )

        self.assertEqual(first_name, "cover_未加密.jpg")
        self.assertEqual(second_name, "cover_未加密_part2.jpg")

    def test_plain_copy_can_be_enabled_for_plain_password_mode(self):
        worker = PackWorker("7z.exe", [], "", "", "secret", "4G", "5 - 标准压缩", "32 MB", "LZMA2", "32", "8 GB", "20", "1层", False, export_plain_copy=True)

        self.assertTrue(worker.should_export_plain_copy)


if __name__ == "__main__":
    unittest.main()
