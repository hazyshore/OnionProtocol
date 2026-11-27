import unittest
import tempfile
from pathlib import Path

from app.constants import DEFAULT_PACK_DICTIONARY_SIZE, PACK_DICTIONARY_OPTIONS
from core.pack_options import (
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
    pack_thread_option_limit,
    pack_thread_options,
)
from workers.pack_worker import PackWorker


class RecordingPackWorker(PackWorker):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.commands = []
        self.sealed_targets = []

    def run_command(self, cmd_list, timeout=None):
        self.commands.append(list(cmd_list))
        target = self._command_target(cmd_list)
        if target is not None:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"fake-archive")
        return True

    def seal_onion_media_with_progress(
        self,
        source,
        media,
        target,
        package_id,
        part_index,
        part_count,
        progress_start,
        progress_end,
        label,
        compression,
    ):
        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(Path(media).read_bytes() + b"onion" + Path(source).read_bytes())
        self.sealed_targets.append(target)
        return target

    @staticmethod
    def _command_target(cmd_list):
        args = [str(item) for item in cmd_list]
        if len(args) >= 4 and args[1] == "a" and args[2] in {"-t7z", "-tzip"}:
            target = next((item for item in args[3:] if not item.startswith("-")), None)
            if target is None:
                return None
            if any(item.startswith("-v") for item in args):
                return Path(target + ".001")
            return Path(target)
        return None


class MultiVolumeRecordingPackWorker(RecordingPackWorker):
    volume_count = 3

    def run_command(self, cmd_list, timeout=None):
        self.commands.append(list(cmd_list))
        target = self._command_target(cmd_list)
        if target is not None:
            target.parent.mkdir(parents=True, exist_ok=True)
            if any(str(item).startswith("-v") for item in cmd_list):
                prefix = str(target)
                if prefix.endswith(".001"):
                    prefix = prefix[:-4]
                for index in range(1, self.volume_count + 1):
                    Path(f"{prefix}.{index:03d}").write_bytes(b"fake-archive")
            else:
                target.write_bytes(b"fake-archive")
        return True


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
        self.assertEqual(normalize_pack_compression_level("7"), "7")
        self.assertEqual(normalize_pack_compression_level("7 - 最大压缩"), "7")
        self.assertEqual(pack_compression_level_value("9 - 极限压缩"), 9)
        self.assertEqual(pack_7z_compression_switch("5 - 标准压缩"), "-mx=5")
        self.assertEqual(
            pack_7z_option_switches("5 - 标准压缩", "LZMA2", "32 MB", "32", "8 GB", "20"),
            ["-mx=5", "-mmt=20", "-m0=lzma2", "-md=32m", "-mfb=32", "-ms=8g"],
        )
        self.assertEqual(pack_7z_option_switches("0 - 仅存储", "LZMA2", "32 MB", "32", "8 GB", "20"), ["-mx=0", "-mmt=20"])

    def test_bzip2_skips_lzma_only_dictionary_and_word_switches(self):
        switches = pack_7z_option_switches("9 - 极限压缩", "BZip2", "12 GB", "64", "4 GB", "2")

        self.assertEqual(switches, ["-mx=9", "-mmt=2", "-m0=bzip2", "-ms=4g"])
        self.assertFalse(any(str(item).startswith("-md=") for item in switches))
        self.assertFalse(any(str(item).startswith("-mfb=") for item in switches))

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
        self.assertEqual(normalize_pack_solid_block_size("非固实"), "non_solid")
        self.assertEqual(normalize_pack_solid_block_size("固实"), "solid")
        self.assertEqual(normalize_pack_solid_block_size("16G"), "16 GB")
        self.assertEqual(pack_solid_block_7z_switch("非固实"), "-ms=off")
        self.assertEqual(pack_solid_block_7z_switch("固实"), "-ms=on")

    def test_thread_options_follow_7zip_method_and_hardware_limits(self):
        self.assertEqual(pack_thread_option_limit("LZMA2", hardware_threads=20), 40)
        self.assertEqual(pack_thread_options("LZMA2", hardware_threads=20)[-1], "40")
        self.assertEqual(pack_thread_option_limit("LZMA", hardware_threads=20), 2)
        self.assertEqual(pack_thread_options("LZMA", hardware_threads=20), ("1", "2"))
        self.assertEqual(pack_thread_option_limit("PPMd", hardware_threads=20), 1)
        self.assertEqual(pack_thread_options("PPMd", hardware_threads=20), ("1",))
        self.assertEqual(pack_thread_option_limit("BZip2", hardware_threads=20), 40)
        self.assertEqual(pack_thread_option_limit("BZip2", hardware_threads=64), 64)
        self.assertEqual(normalize_pack_thread_count("40", "LZMA2", hardware_threads=20), "40")
        self.assertEqual(normalize_pack_thread_count("41", "LZMA2", hardware_threads=20), "20")
        self.assertEqual(normalize_pack_thread_count("16", "PPMd", hardware_threads=20), "1")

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

    def test_plain_copy_can_be_enabled_for_plain_password_mode(self):
        worker = PackWorker("7z.exe", [], "", "", "secret", "4G", "5 - 标准压缩", "32 MB", "LZMA2", "32", "8 GB", "20", "1层", False, export_plain_copy=True)

        self.assertTrue(worker.should_export_plain_copy)

    def test_plain_copy_archive_name_uses_unencrypted_7z_volume(self):
        worker = PackWorker("7z.exe", [], "", "", "secret", "4G", "5 - 标准压缩", "32 MB", "LZMA2", "32", "8 GB", "20", "1层", False, export_plain_copy=True)

        name = worker.plain_archive_output_name(Path(r"D:\payload\角色包"), 2)

        self.assertEqual(name, "角色包_plain.7z.002")

    def test_pack_worker_applies_selected_7z_options_to_commands(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            payload = root / "payload"
            media_dir = root / "media"
            output_dir = root / "out"
            payload.mkdir()
            media_dir.mkdir()
            (payload / "data.txt").write_text("hello", encoding="utf-8")
            (media_dir / "cover.jpg").write_bytes(b"jpg")
            worker = RecordingPackWorker(
                "7z.exe",
                [str(payload)],
                str(output_dir),
                str(media_dir),
                "secret",
                "500M",
                "9 - 极限压缩",
                "256 MB",
                "LZMA2",
                "64",
                "非固实",
                "16",
                "2层",
                False,
            )

            worker.run()

            core_cmd = worker.commands[0]
            nested_cmd = next(cmd for cmd in worker.commands if any(str(item).startswith("-psecret") for item in cmd) and "-mx0" in cmd)
            self.assertIn("-mx=9", core_cmd)
            self.assertIn("-mmt=16", core_cmd)
            self.assertIn("-m0=lzma2", core_cmd)
            self.assertIn("-md=256m", core_cmd)
            self.assertIn("-mfb=64", core_cmd)
            self.assertIn("-ms=off", core_cmd)
            self.assertIn("-v500M", core_cmd)
            self.assertIn("-psecret", core_cmd)
            self.assertIn("-mhe=on", core_cmd)
            self.assertIn("-psecret", nested_cmd)
            self.assertTrue(any(output_dir.iterdir()))

    def test_plain_password_mode_outputs_extra_unencrypted_copy(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            payload = root / "payload"
            media_dir = root / "media"
            output_dir = root / "out"
            payload.mkdir()
            media_dir.mkdir()
            (payload / "data.txt").write_text("hello", encoding="utf-8")
            (media_dir / "cover.jpg").write_bytes(b"jpg")
            worker = RecordingPackWorker(
                "7z.exe",
                [str(payload)],
                str(output_dir),
                str(media_dir),
                "secret",
                "4G",
                "5 - 标准压缩",
                "32 MB",
                "LZMA2",
                "32",
                "8 GB",
                "20",
                "1层",
                False,
                export_plain_copy=True,
            )

            worker.run()

            output_names = sorted(path.name for path in output_dir.iterdir())
            self.assertIn("payload_plain.7z.001", output_names)
            self.assertTrue(any("_未加密" not in name for name in output_names))
            encrypted_core = worker.commands[0]
            plain_core = next(cmd for cmd in worker.commands if any(str(item).endswith("_plain.7z") for item in cmd))
            self.assertIn("-psecret", encrypted_core)
            self.assertNotIn("-psecret", plain_core)
            self.assertNotIn("-mhe=on", plain_core)

    def test_pack_worker_keeps_used_media_by_default(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            payload = root / "payload"
            media_dir = root / "media"
            output_dir = root / "out"
            payload.mkdir()
            media_dir.mkdir()
            (payload / "data.txt").write_text("hello", encoding="utf-8")
            media = media_dir / "cover.jpg"
            media.write_bytes(b"jpg")
            worker = RecordingPackWorker(
                "7z.exe",
                [str(payload)],
                str(output_dir),
                str(media_dir),
                "",
                "4G",
                "5 - 标准压缩",
                "32 MB",
                "LZMA2",
                "32",
                "8 GB",
                "20",
                "1层",
                False,
            )

            worker.run()

            self.assertTrue(media.exists())
            self.assertTrue(any(output_dir.iterdir()))

    def test_pack_worker_removes_successfully_used_media_when_enabled(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            payload = root / "payload"
            media_dir = root / "media"
            output_dir = root / "out"
            payload.mkdir()
            media_dir.mkdir()
            (payload / "data.txt").write_text("hello", encoding="utf-8")
            media = media_dir / "cover.jpg"
            media.write_bytes(b"jpg")
            worker = RecordingPackWorker(
                "7z.exe",
                [str(payload)],
                str(output_dir),
                str(media_dir),
                "",
                "4G",
                "5 - 标准压缩",
                "32 MB",
                "LZMA2",
                "32",
                "8 GB",
                "20",
                "1层",
                False,
                remove_used_media=True,
            )

            worker.run()

            self.assertFalse(media.exists())
            self.assertTrue(any(output_dir.iterdir()))

    def test_plain_copy_does_not_consume_disguise_media_when_remove_used_media_is_enabled(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            payload = root / "payload"
            media_dir = root / "media"
            output_dir = root / "out"
            payload.mkdir()
            media_dir.mkdir()
            (payload / "data.txt").write_text("hello", encoding="utf-8")
            media = media_dir / "cover.jpg"
            media.write_bytes(b"jpg")
            worker = RecordingPackWorker(
                "7z.exe",
                [str(payload)],
                str(output_dir),
                str(media_dir),
                "secret",
                "4G",
                "5 - 标准压缩",
                "32 MB",
                "LZMA2",
                "32",
                "8 GB",
                "20",
                "1层",
                False,
                export_plain_copy=True,
                remove_used_media=True,
            )

            worker.run()

            output_names = sorted(path.name for path in output_dir.iterdir())
            self.assertEqual(worker.result_status, "success")
            self.assertFalse(media.exists())
            self.assertIn("payload_plain.7z.001", output_names)
            self.assertTrue(any(name.endswith(".jpg") and "_未加密" not in name for name in output_names))

    def test_remove_used_media_fails_before_work_when_minimum_media_is_insufficient(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            media_dir = root / "media"
            output_dir = root / "out"
            media_dir.mkdir()
            payloads = []
            for index in range(1, 5):
                payload = root / f"payload{index}"
                payload.mkdir()
                (payload / "data.txt").write_text("hello", encoding="utf-8")
                payloads.append(payload)
            media_files = []
            for index in range(1, 4):
                media = media_dir / f"cover{index}.jpg"
                media.write_bytes(b"jpg")
                media_files.append(media)
            worker = RecordingPackWorker(
                "7z.exe",
                [str(payload) for payload in payloads],
                str(output_dir),
                str(media_dir),
                "",
                "4G",
                "5 - 标准压缩",
                "32 MB",
                "LZMA2",
                "32",
                "8 GB",
                "20",
                "1层",
                False,
                remove_used_media=True,
            )

            worker.run()

            self.assertEqual(worker.commands, [])
            self.assertTrue(all(media.exists() for media in media_files))
            self.assertFalse(any(output_dir.iterdir()))
            self.assertEqual(worker.result_status, "failed")

    def test_remove_used_media_fails_before_disguise_when_volume_media_is_insufficient(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            payload = root / "payload"
            media_dir = root / "media"
            output_dir = root / "out"
            payload.mkdir()
            media_dir.mkdir()
            (payload / "data.txt").write_text("hello", encoding="utf-8")
            media_files = []
            for index in range(1, 3):
                media = media_dir / f"cover{index}.jpg"
                media.write_bytes(b"jpg")
                media_files.append(media)
            worker = MultiVolumeRecordingPackWorker(
                "7z.exe",
                [str(payload)],
                str(output_dir),
                str(media_dir),
                "",
                "4G",
                "5 - 标准压缩",
                "32 MB",
                "LZMA2",
                "32",
                "8 GB",
                "20",
                "1层",
                False,
                remove_used_media=True,
            )

            worker.run()

            self.assertEqual(len(worker.commands), 1)
            self.assertTrue(all(media.exists() for media in media_files))
            self.assertFalse(any(output_dir.iterdir()))
            self.assertEqual(worker.result_status, "failed")

    def test_onion_mode_uses_onion_seal_and_plain_copy_option(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            payload = root / "payload"
            media_dir = root / "media"
            output_dir = root / "out"
            payload.mkdir()
            media_dir.mkdir()
            (payload / "data.txt").write_text("hello", encoding="utf-8")
            (media_dir / "cover_part1.jpg").write_bytes(b"jpg")
            worker = RecordingPackWorker(
                "7z.exe",
                [str(payload)],
                str(output_dir),
                str(media_dir),
                "onion-pass",
                "4G",
                "5 - 标准压缩",
                "32 MB",
                "LZMA2",
                "32",
                "8 GB",
                "20",
                "4层",
                True,
                use_media_name=True,
                export_plain_copy=True,
            )

            worker.run()

            core_cmd = worker.commands[0]
            output_names = sorted(path.name for path in output_dir.iterdir())
            self.assertEqual(worker.pack_layers, 1)
            self.assertNotIn("-ponion-pass", core_cmd)
            self.assertTrue(worker.sealed_targets)
            self.assertIn("cover.jpg", output_names)
            self.assertIn("payload_plain.7z.001", output_names)
            self.assertNotIn("cover_未加密.jpg", output_names)


if __name__ == "__main__":
    unittest.main()
