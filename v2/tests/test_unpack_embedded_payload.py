import io
import os
import tempfile
import unittest
import zipfile
from pathlib import Path

from workers.unpack_worker import UnpackWorker


class UnpackEmbeddedPayloadTests(unittest.TestCase):
    @staticmethod
    def _write_koi_scene_card(path):
        # card_detector 只需有效 PNG 的 IEND 边界和恋活场景标记即可识别。
        png = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\x00IEND\x00\x00\x00\x00"
        path.write_bytes(png + b"KoiKatuStudio\x00scene-data-with-PK\x03\x04")

    def _write_disguised_file(self, tmp_path):
        payload = b"7z\xbc\xaf\x27\x1c\x00\x04payload"
        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w", compression=zipfile.ZIP_STORED) as archive:
            archive.writestr("payload.7z.001", payload)

        source = tmp_path / "disguised.mp4"
        source.write_bytes(b"\x00\x00\x00\x20ftypisom" + zip_buffer.getvalue())
        return source, payload

    def test_stored_zip_payload_can_be_located_and_carved(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            source, payload = self._write_disguised_file(tmp_path)

            worker = UnpackWorker("WinRAR.exe", [], str(tmp_path), [], False, False, "7z.exe")
            offsets = list(worker.iter_signature_offsets(source, b"PK\x03\x04"))
            entries = [
                worker.parse_zip_local_entry(source, offset, source.stat().st_size)
                for offset in offsets
            ]
            entry = next(item for item in entries if item and item["name"] == "payload.7z.001")

            target = tmp_path / worker.embedded_payload_target_name(entry, payload[:8])
            self.assertTrue(worker.copy_file_range(source, target, entry["data_start"], entry["compressed_size"]))
            self.assertEqual(target.read_bytes(), payload)

    def test_embedded_split_payload_clears_source_failure_on_success(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            source, payload = self._write_disguised_file(tmp_path)
            worker = UnpackWorker("WinRAR.exe", [], str(tmp_path), [], False, False, "7z.exe")
            worker.mark_password_failure("disguised.zip", "已尝试 1 个密码候选")
            self.assertTrue(worker.try_extract_embedded_zip_payload(source, tmp_path, "disguised.zip"))
            carved = next(tmp_path.rglob("payload.7z.001"))
            self.assertTrue(carved.exists())
            self.assertEqual(carved.read_bytes(), payload)
            self.assertEqual(worker.summarize_failure_reasons(), [])

    def test_embedded_split_volume_without_archive_header_is_carved(self):
        payload = b"not-a-first-volume"
        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w", compression=zipfile.ZIP_STORED) as archive:
            archive.writestr("payload.7z.004", payload)

        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            source = tmp_path / "disguised.mp4"
            source.write_bytes(b"\x00\x00\x00\x20ftypisom" + zip_buffer.getvalue())
            worker = UnpackWorker("WinRAR.exe", [], str(tmp_path), [], False, False, "7z.exe")

            self.assertTrue(worker.try_extract_embedded_zip_payload(source, tmp_path, "disguised.zip"))
            carved = next(tmp_path.rglob("payload.7z.004"))
            self.assertTrue(carved.exists())
            self.assertEqual(carved.read_bytes(), payload)

    def test_same_embedded_split_names_from_different_folders_are_isolated(self):
        def write_disguised_split(folder, payload):
            folder.mkdir()
            zip_buffer = io.BytesIO()
            with zipfile.ZipFile(zip_buffer, "w", compression=zipfile.ZIP_STORED) as archive:
                archive.writestr("25.7z.001", payload)
            source = folder / "disguised.mp4"
            source.write_bytes(b"\x00\x00\x00\x20ftypisom" + zip_buffer.getvalue())
            return source

        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            source_a = write_disguised_split(tmp_path / "set_a", b"7z\xbc\xaf\x27\x1cset-a")
            source_b = write_disguised_split(tmp_path / "set_b", b"7z\xbc\xaf\x27\x1cset-b")
            out_dir = tmp_path / "out"
            worker = UnpackWorker("WinRAR.exe", [], str(out_dir), [], False, False, "7z.exe")

            self.assertTrue(worker.try_extract_embedded_zip_payload(source_a, out_dir))
            self.assertTrue(worker.try_extract_embedded_zip_payload(source_b, out_dir))

            carved = sorted(out_dir.rglob("25.7z.001"))
            self.assertEqual(len(carved), 2)
            self.assertEqual({path.read_bytes() for path in carved}, {b"7z\xbc\xaf\x27\x1cset-a", b"7z\xbc\xaf\x27\x1cset-b"})
            self.assertFalse(list(out_dir.rglob("25.7z_提取保留_*.001")))

    def test_speculative_inner_zip_failure_does_not_pollute_task_failure_reason(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            temp_dir = tmp_path / "temp"
            final_dir = tmp_path / "final"
            temp_dir.mkdir()
            final_dir.mkdir()
            (temp_dir / "asset.png.zip").write_bytes(b"not this password")
            worker = UnpackWorker("WinRAR.exe", [], str(final_dir), ["pw"], False, False, "7z.exe")

            def fail_extract(file_path, out_dir):
                worker.mark_password_failure(Path(file_path).name, "已尝试 1 个密码候选")
                return False, None

            worker.try_extract_with_passwords = fail_extract
            worker.process_inner_layer(temp_dir, final_dir)

            self.assertEqual(worker.summarize_failure_reasons(), [])
            self.assertTrue((final_dir / "asset.png.zip").exists())

    def test_speculative_inner_split_failure_does_not_pollute_task_failure_reason(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            temp_dir = tmp_path / "temp"
            final_dir = tmp_path / "final"
            temp_dir.mkdir()
            final_dir.mkdir()
            (temp_dir / "broken.7z.001").write_bytes(b"incomplete")
            worker = UnpackWorker("WinRAR.exe", [], str(final_dir), ["pw"], False, False, "7z.exe")

            def fail_split(file_path, out_dir, info):
                worker.mark_password_failure(Path(file_path).name, "分卷压缩包已尝试 1 个密码候选")
                return False, None

            worker.try_extract_split_archive = fail_split
            worker.process_inner_layer(temp_dir, final_dir)

            self.assertEqual(worker.summarize_failure_reasons(), [])
            self.assertTrue((final_dir / "broken.7z.001").exists())

    def test_koi_zip_mod_zip_is_preserved_during_inner_scan(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            temp_dir = tmp_path / "temp"
            final_dir = tmp_path / "final"
            temp_dir.mkdir()
            final_dir.mkdir()
            mod_zip = temp_dir / "example_mod.zip"
            with zipfile.ZipFile(mod_zip, "w", compression=zipfile.ZIP_STORED) as archive:
                archive.writestr(
                    "manifest.xml",
                    "<manifest><guid>com.example.mod</guid><name>Example Mod</name><version>1.0</version></manifest>",
                )
                archive.writestr("abdata/list/characustom/example.csv", "id,name\n")
            worker = UnpackWorker("WinRAR.exe", [], str(final_dir), ["pw"], False, False, "7z.exe")

            def fail_if_called(file_path, out_dir):
                self.fail(f"Mod zip should be preserved, not extracted: {file_path}")

            worker.try_extract_with_passwords = fail_if_called
            worker.process_inner_layer(temp_dir, final_dir)

            self.assertTrue((final_dir / "example_mod.zip").exists())
            self.assertEqual(worker.summarize_failure_reasons(), [])

    def test_top_level_zipmod_is_skipped_by_unpack_task_preparation(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            mod_zip = tmp_path / "example_mod.zipmod"
            with zipfile.ZipFile(mod_zip, "w", compression=zipfile.ZIP_STORED) as archive:
                archive.writestr("manifest.xml", "<manifest><guid>com.example.mod</guid></manifest>")
                archive.writestr("abdata/list/characustom/example.csv", "id,name\n")
            worker = UnpackWorker("WinRAR.exe", [str(mod_zip)], str(tmp_path / "out"), ["pw"], False, False, "7z.exe")

            tasks, skipped = worker.prepare_file_tasks()

            self.assertEqual(tasks, [])
            self.assertEqual(skipped, 1)
            self.assertEqual(worker.summarize_failure_reasons(), [])

    def test_top_level_koi_scene_card_is_skipped_before_disguised_archive_probe(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            scene = tmp_path / "scene.png"
            self._write_koi_scene_card(scene)
            worker = UnpackWorker("WinRAR.exe", [str(scene)], str(tmp_path / "out"), ["pw"], True, False, "7z.exe")

            tasks, skipped = worker.prepare_file_tasks()

            self.assertEqual(worker.koi_card_type(scene), "scene")
            self.assertEqual(tasks, [])
            self.assertEqual(skipped, 1)
            self.assertTrue(scene.exists())

    def test_inner_koi_scene_card_is_not_sent_to_winrar(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            temp_dir = tmp_path / "temp"
            final_dir = tmp_path / "final"
            temp_dir.mkdir()
            final_dir.mkdir()
            scene = temp_dir / "scene.png"
            self._write_koi_scene_card(scene)
            worker = UnpackWorker("WinRAR.exe", [], str(final_dir), ["pw"], False, False, "7z.exe")

            def fail_if_called(file_path):
                self.fail(f"Koi scene card should not be probed as a disguised archive: {file_path}")

            worker.might_be_archive = fail_if_called
            worker.process_inner_layer(temp_dir, final_dir)

            self.assertTrue((final_dir / scene.name).exists())

    def test_extensionless_inner_zipmod_is_preserved_during_inner_scan(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            temp_dir = tmp_path / "temp"
            final_dir = tmp_path / "final"
            temp_dir.mkdir()
            final_dir.mkdir()
            mod_zip = temp_dir / "mod_without_suffix"
            with zipfile.ZipFile(mod_zip, "w", compression=zipfile.ZIP_STORED) as archive:
                archive.writestr("manifest.xml", "<manifest><guid>com.example.mod</guid></manifest>")
                archive.writestr("abdata/list/characustom/example.csv", "id,name\n")
            worker = UnpackWorker("WinRAR.exe", [], str(final_dir), ["pw"], False, False, "7z.exe")

            def fail_if_called(file_path, out_dir):
                self.fail(f"Extensionless zipmod should be preserved, not extracted: {file_path}")

            worker.try_extract_with_passwords = fail_if_called
            worker.process_inner_layer(temp_dir, final_dir)

            self.assertTrue((final_dir / "mod_without_suffix").exists())
            self.assertFalse((final_dir / "manifest.xml").exists())
            self.assertFalse((final_dir / "abdata").exists())
            self.assertEqual(worker.summarize_failure_reasons(), [])

    def test_extensionless_collection_with_nested_zipmod_manifest_is_extracted(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            temp_dir = tmp_path / "temp"
            final_dir = tmp_path / "final"
            temp_dir.mkdir()
            final_dir.mkdir()
            collection = temp_dir / "Polarisakura"
            with zipfile.ZipFile(collection, "w", compression=zipfile.ZIP_STORED) as archive:
                archive.writestr("Polarisakura/card.png", b"card")
                archive.writestr(
                    "Polarisakura/maid/[polarisakura]hair/manifest.xml",
                    "<manifest><guid>more_hair_polaris</guid></manifest>",
                )
            worker = UnpackWorker("WinRAR.exe", [], str(final_dir), ["pw"], False, False, "7z.exe")

            self.assertFalse(worker.is_koi_zipmod_archive(collection))

            def extract_collection(file_path, out_dir):
                target = Path(out_dir) / "Polarisakura" / "card.png"
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"card")
                return True, "pw"

            worker.try_extract_with_passwords = extract_collection
            worker.process_inner_layer(temp_dir, final_dir)

            self.assertTrue((final_dir / "Polarisakura" / "card.png").exists())
            self.assertEqual(worker.summarize_failure_reasons(), [])

    def test_extensionless_inner_zip_is_extracted_during_inner_scan(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            temp_dir = tmp_path / "temp"
            final_dir = tmp_path / "final"
            temp_dir.mkdir()
            final_dir.mkdir()
            inner_archive = temp_dir / "grafko"
            inner_archive.write_bytes(b"PK\x03\x04extensionless zip payload")
            worker = UnpackWorker("WinRAR.exe", [], str(final_dir), ["pw"], False, False, "7z.exe")

            def extract_extensionless(file_path, out_dir):
                if Path(file_path).name == "grafko":
                    (Path(out_dir) / "expanded.txt").write_text("ok", encoding="utf-8")
                    return True, "pw"
                return False, None

            worker.try_extract_with_passwords = extract_extensionless
            worker.process_inner_layer(temp_dir, final_dir)

            self.assertTrue((final_dir / "expanded.txt").exists())
            self.assertFalse((final_dir / "grafko").exists())
            self.assertEqual(worker.summarize_failure_reasons(), [])

    def test_nested_extensionless_archive_keeps_its_relative_parent(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            temp_dir = tmp_path / "temp"
            final_dir = tmp_path / "final"
            nested_dir = temp_dir / "package" / "UserData" / "coordinate"
            nested_dir.mkdir(parents=True)
            final_dir.mkdir()
            inner_archive = nested_dir / "clothes"
            inner_archive.write_bytes(b"7z\xbc\xaf\x27\x1c extensionless payload")
            worker = UnpackWorker("WinRAR.exe", [], str(final_dir), ["pw"], False, False, "7z.exe")

            def extract_extensionless(file_path, out_dir):
                self.assertEqual(Path(out_dir).parent, nested_dir)
                staging_dir = Path(out_dir)
                (staging_dir / "expanded.txt").write_text("ok", encoding="utf-8")
                return True, "pw"

            worker.try_extract_with_passwords = extract_extensionless
            worker.process_inner_layer(temp_dir, final_dir)

            expected = final_dir / "package" / "UserData" / "coordinate" / "expanded.txt"
            self.assertTrue(expected.exists())
            self.assertFalse((final_dir / "expanded.txt").exists())

    def test_new_extensionless_archive_chain_continues_in_relative_parent(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            temp_dir = tmp_path / "temp"
            final_dir = tmp_path / "final"
            nested_dir = temp_dir / "5-6" / "UserData" / "coordinate"
            nested_dir.mkdir(parents=True)
            final_dir.mkdir()
            outer = nested_dir / "服装包 不要在线解压"
            outer.write_bytes(b"7z\xbc\xaf\x27\x1c outer")
            worker = UnpackWorker("WinRAR.exe", [], str(final_dir), ["pw"], False, False, "7z.exe")
            extracted = []

            def extract_chain(file_path, out_dir):
                name = Path(file_path).name
                extracted.append((name, Path(out_dir)))
                if name == "服装包 不要在线解压":
                    (Path(out_dir) / "服装包").write_bytes(b"7z\xbc\xaf\x27\x1c middle")
                    return True, "pw"
                if name == "服装包":
                    (Path(out_dir) / "服装包.7z").write_bytes(b"7z\xbc\xaf\x27\x1c inner")
                    return True, "pw"
                if name == "服装包.7z":
                    (Path(out_dir) / "服装卡.png").write_bytes(b"card")
                    return True, "pw"
                return False, None

            worker.try_extract_with_passwords = extract_chain
            worker.process_inner_layer(temp_dir, final_dir)

            expected_parent = final_dir / "5-6" / "UserData" / "coordinate"
            self.assertTrue((expected_parent / "服装卡.png").exists())
            self.assertFalse((final_dir / "服装包").exists())
            self.assertEqual(
                [name for name, _out_dir in extracted],
                ["服装包 不要在线解压", "服装包", "服装包.7z"],
            )
            self.assertTrue(all(out_dir != temp_dir for _name, out_dir in extracted))

    def test_extensionless_inner_zip_failure_is_reported(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            temp_dir = tmp_path / "temp"
            final_dir = tmp_path / "final"
            temp_dir.mkdir()
            final_dir.mkdir()
            inner_archive = temp_dir / "202410"
            inner_archive.write_bytes(b"PK\x03\x04broken encrypted zip payload")
            worker = UnpackWorker("WinRAR.exe", [], str(final_dir), ["pw"], False, False, "7z.exe")

            def fail_extract(file_path, out_dir):
                return False, None

            worker.try_extract_with_passwords = fail_extract
            worker.process_inner_layer(temp_dir, final_dir)

            self.assertTrue((final_dir / "202410").exists())
            self.assertIn("无后缀内层压缩包未能提取：202410", worker.summarize_failure_reasons())

    def test_extensionless_inner_zip_extracts_when_root_folder_matches_archive_name(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            temp_dir = tmp_path / "temp"
            final_dir = tmp_path / "final"
            temp_dir.mkdir()
            final_dir.mkdir()
            inner_archive = temp_dir / "202410"
            inner_archive.write_bytes(b"PK\x03\x04encrypted zip payload")
            worker = UnpackWorker("WinRAR.exe", [], str(final_dir), ["bad", "good"], False, False, "7z.exe")

            def fail_winrar(file_path, out_dir):
                return False, None

            def fake_7z(file_path, out_dir, password=None):
                if password != "good":
                    return False
                target = Path(out_dir) / "202410" / "card.png"
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"ok")
                return True

            worker.try_extract_with_passwords = fail_winrar
            worker.run_7z_extract = fake_7z
            worker.process_inner_layer(temp_dir, final_dir)

            self.assertTrue((final_dir / "202410" / "card.png").exists())
            self.assertFalse((final_dir / "202410_提取保留_1").exists())
            self.assertFalse((final_dir / "202410").is_file())
            self.assertEqual(worker.summarize_failure_reasons(), [])

    def test_winrar_warning_with_wrong_password_does_not_stop_password_loop(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            source = tmp_path / "payload.zip"
            source.write_bytes(b"PK\x03\x04encrypted payload")
            out_dir = tmp_path / "out"
            out_dir.mkdir()
            worker = UnpackWorker("WinRAR.exe", [], str(out_dir), ["bad", "good"], False, False, "7z.exe")
            attempted = []

            def fake_run(cmd_list, timeout=None):
                password_arg = next((item for item in cmd_list if str(item).startswith("-p")), "")
                attempted.append(password_arg)
                if password_arg == "-pbad":
                    (out_dir / "payload").mkdir(exist_ok=True)
                    return 1, "ERROR: Wrong password : payload/file.png"
                (out_dir / "payload" / "file.png").write_bytes(b"ok")
                return 0, ""

            worker.run_command_capture = fake_run

            success, password = worker.try_extract_with_passwords(source, out_dir)

            self.assertTrue(success)
            self.assertEqual(password, "good")
            self.assertEqual(attempted, ["-pbad", "-pgood"])

    def test_7zip_fallback_extracts_when_winrar_command_fails(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            source = tmp_path / "payload.zip"
            source.write_bytes(b"PK\x03\x04payload")
            out_dir = tmp_path / "out"
            out_dir.mkdir()
            worker = UnpackWorker("WinRAR.exe", [], str(out_dir), ["pw"], False, False, "7z.exe")
            seen_tools = []

            def fake_run(cmd_list, timeout=None):
                tool = Path(cmd_list[0]).name
                seen_tools.append(tool)
                if tool.lower() == "winrar.exe":
                    return -1, "WinRAR 安装损坏"
                (out_dir / "payload" / "file.txt").parent.mkdir(parents=True, exist_ok=True)
                (out_dir / "payload" / "file.txt").write_text("ok", encoding="utf-8")
                return 0, ""

            worker.run_command_capture = fake_run

            success, password = worker.try_extract_with_passwords(source, out_dir)

            self.assertTrue(success)
            self.assertEqual(password, "pw")
            self.assertEqual(seen_tools, ["WinRAR.exe", "7z.exe"])
            self.assertTrue((out_dir / "payload" / "file.txt").exists())

    def test_7zip_only_mode_can_extract_with_password_candidate(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            source = tmp_path / "payload.7z"
            source.write_bytes(b"7z\xbc\xaf\x27\x1c\x00\x04payload")
            out_dir = tmp_path / "out"
            out_dir.mkdir()
            worker = UnpackWorker("", [], str(out_dir), ["pw"], False, False, "7z.exe")
            seen_tools = []

            def fake_run(cmd_list, timeout=None):
                seen_tools.append(Path(cmd_list[0]).name)
                (out_dir / "payload" / "file.txt").parent.mkdir(parents=True, exist_ok=True)
                (out_dir / "payload" / "file.txt").write_text("ok", encoding="utf-8")
                return 0, ""

            worker.run_command_capture = fake_run

            success, password = worker.try_extract_with_passwords(source, out_dir)

            self.assertTrue(success)
            self.assertEqual(password, "pw")
            self.assertEqual(seen_tools, ["7z.exe"])

    def test_move_output_item_cleans_readonly_directories_after_copy(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            source = tmp_path / "source"
            readonly_dir = source / "_TEX"
            readonly_dir.mkdir(parents=True)
            (readonly_dir / "texture.png").write_bytes(b"ok")
            os.chmod(readonly_dir, 0o555)
            dest = tmp_path / "dest"
            worker = UnpackWorker("WinRAR.exe", [], str(tmp_path / "out"), [], False, False, "7z.exe")

            try:
                worker.move_output_item(source, dest)
            finally:
                if readonly_dir.exists():
                    os.chmod(readonly_dir, 0o700)

            self.assertFalse(source.exists())
            self.assertTrue((dest / "_TEX" / "texture.png").exists())

    def test_scattered_split_volumes_are_consolidated_next_to_single_first_volume(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            root = tmp_path / "temp"
            nested = root / "__embedded_split_groups" / "source_123"
            nested.mkdir(parents=True)
            first = root / "Makise.7z.001"
            second = nested / "Makise.7z.002"
            first.write_bytes(b"first")
            second.write_bytes(b"second")
            worker = UnpackWorker("WinRAR.exe", [], str(tmp_path / "out"), ["pw"], False, False, "7z.exe")

            moved = worker.consolidate_split_groups(root)

            self.assertEqual(moved, 1)
            self.assertTrue(first.exists())
            self.assertTrue((root / "Makise.7z.002").exists())
            self.assertFalse(second.exists())

    def test_scattered_split_volumes_are_not_merged_when_multiple_first_volumes_exist(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            root = tmp_path / "temp"
            nested = root / "__embedded_split_groups" / "source_123"
            nested.mkdir(parents=True)
            (root / "Makise.7z.001").write_bytes(b"first-a")
            nested_first = nested / "Makise.7z.001"
            nested_second = nested / "Makise.7z.002"
            nested_first.write_bytes(b"first-b")
            nested_second.write_bytes(b"second-b")
            worker = UnpackWorker("WinRAR.exe", [], str(tmp_path / "out"), ["pw"], False, False, "7z.exe")

            moved = worker.consolidate_split_groups(root)

            self.assertEqual(moved, 0)
            self.assertTrue(nested_first.exists())
            self.assertTrue(nested_second.exists())

    def test_embedded_split_group_outputs_drop_internal_prefix(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            root = tmp_path / "temp"
            group = root / "__embedded_split_groups" / "man_9cd7abfa0e"
            package = group / "5-6" / "UserData" / "coordinate"
            package.mkdir(parents=True)
            (package / "card.png").write_bytes(b"card")
            worker = UnpackWorker("WinRAR.exe", [], str(tmp_path / "out"), ["pw"], False, False, "7z.exe")

            stats = worker.promote_embedded_split_group_outputs(root)

            self.assertEqual(stats, {"groups": 1, "items": 1, "failures": 0})
            self.assertTrue((root / "5-6" / "UserData" / "coordinate" / "card.png").exists())
            self.assertFalse((root / "__embedded_split_groups").exists())

    def test_embedded_split_group_output_collision_uses_group_source_label(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            root = tmp_path / "temp"
            existing = root / "5-6"
            incoming = root / "__embedded_split_groups" / "man_9cd7abfa0e" / "5-6"
            existing.mkdir(parents=True)
            incoming.mkdir(parents=True)
            (existing / "existing.txt").write_text("existing", encoding="utf-8")
            (incoming / "incoming.txt").write_text("incoming", encoding="utf-8")
            worker = UnpackWorker("WinRAR.exe", [], str(tmp_path / "out"), ["pw"], False, False, "7z.exe")

            stats = worker.promote_embedded_split_group_outputs(root)

            self.assertEqual(stats["failures"], 0)
            self.assertEqual((root / "5-6" / "existing.txt").read_text(encoding="utf-8"), "existing")
            renamed = root / "5-6_来自_man" / "incoming.txt"
            self.assertEqual(renamed.read_text(encoding="utf-8"), "incoming")
            self.assertFalse((root / "__embedded_split_groups").exists())

    def test_embedded_split_collision_uses_parent_source_when_item_matches_source_folder(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            root = tmp_path / "temp"
            source = tmp_path / "Downloads" / "26rnk(1)" / "7" / "video.mp4"
            existing = root / "7"
            existing.mkdir(parents=True)
            (existing / "first.txt").write_text("first", encoding="utf-8")
            worker = UnpackWorker("WinRAR.exe", [], str(tmp_path / "out"), ["pw"], False, False, "7z.exe")
            group = worker.embedded_split_group_dir(source, root)
            incoming = group / "7"
            incoming.mkdir(parents=True)
            (incoming / "second.txt").write_text("second", encoding="utf-8")

            stats = worker.promote_embedded_split_group_outputs(root)

            self.assertEqual(stats["failures"], 0)
            self.assertTrue((root / "7" / "first.txt").exists())
            named = root / "7_来自_26rnk(1)" / "second.txt"
            self.assertEqual(named.read_text(encoding="utf-8"), "second")
            self.assertFalse((root / "__embedded_split_groups").exists())

    def test_source_named_collision_still_uses_safe_numeric_fallback(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            root = tmp_path / "temp"
            group = root / "__embedded_split_groups" / "man_9cd7abfa0e"
            (root / "7").mkdir(parents=True)
            (root / "7_来自_man").mkdir(parents=True)
            incoming = group / "7"
            incoming.mkdir(parents=True)
            (incoming / "payload.txt").write_text("payload", encoding="utf-8")
            worker = UnpackWorker("WinRAR.exe", [], str(tmp_path / "out"), ["pw"], False, False, "7z.exe")

            worker.promote_embedded_split_group_outputs(root)

            fallback = root / "7_来自_man_提取保留_1" / "payload.txt"
            self.assertEqual(fallback.read_text(encoding="utf-8"), "payload")

    def test_empty_embedded_split_group_directories_are_removed(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            root = tmp_path / "temp"
            (root / "__embedded_split_groups" / "empty_123").mkdir(parents=True)
            worker = UnpackWorker("WinRAR.exe", [], str(tmp_path / "out"), ["pw"], False, False, "7z.exe")

            stats = worker.promote_embedded_split_group_outputs(root)

            self.assertEqual(stats, {"groups": 1, "items": 0, "failures": 0})
            self.assertFalse((root / "__embedded_split_groups").exists())

    def test_process_inner_layer_never_exports_embedded_split_internal_directories(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            temp_dir = tmp_path / "temp"
            final_dir = tmp_path / "final"
            result_dir = temp_dir / "__embedded_split_groups" / "source_123" / "result"
            result_dir.mkdir(parents=True)
            final_dir.mkdir()
            (result_dir / "payload.txt").write_text("ok", encoding="utf-8")
            worker = UnpackWorker("WinRAR.exe", [], str(final_dir), ["pw"], False, False, "7z.exe")

            worker.process_inner_layer(temp_dir, final_dir)

            self.assertTrue((final_dir / "result" / "payload.txt").exists())
            self.assertFalse((final_dir / "__embedded_split_groups").exists())

    def test_split_consolidation_keeps_case_distinct_archive_names_separate(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            root = tmp_path / "temp"
            lower_dir = root / "__embedded_split_groups" / "lower_123"
            upper_dir = root / "__embedded_split_groups" / "upper_123"
            lower_dir.mkdir(parents=True)
            upper_dir.mkdir(parents=True)
            (lower_dir / "makise.7z.001").write_bytes(b"lower-first")
            upper_first = root / "Makise.7z.001"
            upper_second = upper_dir / "Makise.7z.002"
            upper_first.write_bytes(b"upper-first")
            upper_second.write_bytes(b"upper-second")
            worker = UnpackWorker("WinRAR.exe", [], str(tmp_path / "out"), ["pw"], False, False, "7z.exe")

            moved = worker.consolidate_split_groups(root)

            self.assertEqual(moved, 1)
            self.assertTrue((root / "Makise.7z.002").exists())
            self.assertTrue((lower_dir / "makise.7z.001").exists())
            self.assertFalse(upper_second.exists())

    def test_unpack_folder_scan_skips_koi_zip_mod_zip(self):
        from ui.pages.unpack_page import _is_unpack_folder_candidate

        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            mod_zip = tmp_path / "example_mod.zip"
            normal_zip = tmp_path / "payload.zip"
            with zipfile.ZipFile(mod_zip, "w", compression=zipfile.ZIP_STORED) as archive:
                archive.writestr("manifest.xml", "<manifest><guid>com.example.mod</guid></manifest>")
            normal_zip.write_bytes(b"PK\x03\x04payload")

            self.assertFalse(_is_unpack_folder_candidate(mod_zip))
            self.assertTrue(_is_unpack_folder_candidate(normal_zip))


if __name__ == "__main__":
    unittest.main()
