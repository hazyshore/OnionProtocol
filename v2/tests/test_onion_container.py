import tempfile
import unittest
from pathlib import Path

try:
    import cryptography  # noqa: F401
    HAS_CRYPTOGRAPHY = True
except Exception:
    HAS_CRYPTOGRAPHY = False

from core.onion_container import (
    OnionDecryptError,
    new_package_id,
    open_onion_package,
    read_footer,
    seal_file_to_media,
)
from workers.pack_worker import PackWorker
from workers.unpack_worker import UnpackWorker


@unittest.skipUnless(HAS_CRYPTOGRAPHY, "cryptography is required for Onion container tests")
class OnionContainerTests(unittest.TestCase):
    def _fixture_paths(self, tmp_path: Path):
        media = tmp_path / "cover.jpg"
        payload = tmp_path / "payload.7z.001"
        target = tmp_path / "out.jpg"
        media.write_bytes(b"\xff\xd8\xff\xe0fake-jpeg-data")
        payload.write_bytes(b"7z\xbc\xaf\x27\x1c\x00\x04secret-volume")
        return media, payload, target

    def _capture_worker_logs(self, worker: UnpackWorker):
        logs = []
        worker.log = lambda message: logs.append(str(message))
        return logs

    def test_password_package_round_trips_without_archive_signature(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            media, payload, target = self._fixture_paths(tmp_path)
            package_id = new_package_id()

            seal_file_to_media(
                payload,
                media,
                target,
                password="secret",
                package_id=package_id,
                part_index=1,
                part_count=1,
                payload_name=payload.name,
            )

            data = target.read_bytes()
            self.assertTrue(data.startswith(media.read_bytes()))
            self.assertEqual(data.find(payload.read_bytes()), -1)
            footer = read_footer(target)
            self.assertIsNotNone(footer)
            self.assertEqual(footer["package_id"], package_id)
            self.assertEqual(footer["kdf"], "password")

            restored, manifest = open_onion_package(target, tmp_path / "restore", password="secret")
            self.assertEqual(restored.name, payload.name)
            self.assertEqual(restored.read_bytes(), payload.read_bytes())
            self.assertEqual(manifest["payload_name"], payload.name)

    def test_wrong_password_is_rejected(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            media, payload, target = self._fixture_paths(tmp_path)
            seal_file_to_media(payload, media, target, password="correct")

            with self.assertRaises(OnionDecryptError):
                open_onion_package(target, tmp_path / "restore", password="wrong")

    def test_image_key_package_round_trips(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            media, payload, target = self._fixture_paths(tmp_path)
            image_key = tmp_path / "key.png"
            wrong_key = tmp_path / "wrong.png"
            image_key.write_bytes(b"\x89PNG original image key bytes")
            wrong_key.write_bytes(b"\x89PNG other image key bytes")

            seal_file_to_media(payload, media, target, key_mode="image", image_key_path=image_key)

            footer = read_footer(target)
            self.assertIsNotNone(footer)
            self.assertEqual(footer["kdf"], "image")
            self.assertEqual(len(footer.get("key_fingerprint", "")), 16)

            restored, manifest = open_onion_package(target, tmp_path / "restore", image_key_path=image_key)
            self.assertEqual(restored.read_bytes(), payload.read_bytes())
            self.assertEqual(manifest["payload_name"], payload.name)

            with self.assertRaises(OnionDecryptError):
                open_onion_package(target, tmp_path / "wrong_restore", image_key_path=wrong_key)

    def test_image_and_password_package_requires_both_factors(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            media, payload, target = self._fixture_paths(tmp_path)
            image_key = tmp_path / "key.jpg"
            image_key.write_bytes(b"\xff\xd8 image key bytes")

            seal_file_to_media(
                payload,
                media,
                target,
                password="secret",
                key_mode="image+password",
                image_key_path=image_key,
            )

            footer = read_footer(target)
            self.assertEqual(footer["kdf"], "image+password")
            restored, _manifest = open_onion_package(
                target,
                tmp_path / "restore",
                password="secret",
                image_key_path=image_key,
            )
            self.assertEqual(restored.read_bytes(), payload.read_bytes())

            with self.assertRaises(OnionDecryptError):
                open_onion_package(target, tmp_path / "bad_password", password="wrong", image_key_path=image_key)

    def test_unpack_worker_restores_onion_payload(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            media, payload, target = self._fixture_paths(tmp_path)
            seal_file_to_media(payload, media, target, password="pw", package_id="package-test")

            out_dir = tmp_path / "out"
            worker = UnpackWorker("WinRAR.exe", [], str(out_dir), ["pw"], False, False, "7z.exe")

            self.assertTrue(worker.try_extract_onion_package(target, out_dir))
            restored = out_dir / "__onion_packages" / "package-test" / payload.name
            self.assertTrue(restored.exists())
            self.assertEqual(restored.read_bytes(), payload.read_bytes())
            self.assertEqual(worker.summarize_failure_reasons(), [])

    def test_unpack_worker_restores_image_key_onion_payload(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            media, payload, target = self._fixture_paths(tmp_path)
            image_key = tmp_path / "key.png"
            image_key.write_bytes(b"\x89PNG worker image key")
            seal_file_to_media(payload, media, target, key_mode="image", image_key_path=image_key, package_id="image-test")

            out_dir = tmp_path / "out"
            worker = UnpackWorker("WinRAR.exe", [], str(out_dir), [], False, False, "7z.exe", image_key_path=str(image_key))

            self.assertTrue(worker.try_extract_onion_package(target, out_dir))
            restored = out_dir / "__onion_packages" / "image-test" / payload.name
            self.assertTrue(restored.exists())
            self.assertEqual(restored.read_bytes(), payload.read_bytes())
            self.assertEqual(worker.summarize_failure_reasons(), [])

    def test_unpack_worker_logs_onion_image_key_modes(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            media, payload, image_target = self._fixture_paths(tmp_path)
            mixed_target = tmp_path / "mixed.jpg"
            image_key = tmp_path / "key.png"
            image_key.write_bytes(b"\x89PNG mode probe key")
            seal_file_to_media(payload, media, image_target, key_mode="image", image_key_path=image_key)
            seal_file_to_media(payload, media, mixed_target, password="pw", key_mode="image+password", image_key_path=image_key)

            image_worker = UnpackWorker("WinRAR.exe", [], str(tmp_path / "out1"), [], False, False, "7z.exe", image_key_path=str(image_key))
            image_logs = self._capture_worker_logs(image_worker)
            self.assertTrue(image_worker.try_extract_onion_package(image_target, tmp_path / "out1"))
            self.assertTrue(any("密钥模式：图片密钥" in line for line in image_logs))

            mixed_worker = UnpackWorker("WinRAR.exe", [], str(tmp_path / "out2"), ["pw"], False, False, "7z.exe", image_key_path=str(image_key))
            mixed_logs = self._capture_worker_logs(mixed_worker)
            self.assertTrue(mixed_worker.try_extract_onion_package(mixed_target, tmp_path / "out2"))
            self.assertTrue(any("密钥模式：图片密钥 + 密码" in line for line in mixed_logs))

    def test_pack_worker_seals_with_image_key_mode(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            media, payload, target = self._fixture_paths(tmp_path)
            image_key = tmp_path / "key.png"
            image_key.write_bytes(b"\x89PNG pack worker image key")
            worker = PackWorker(
                "7z.exe",
                [],
                "",
                "",
                "",
                "4G",
                "5 - 标准压缩",
                "32 MB",
                "LZMA2",
                "32",
                "8 GB",
                "20",
                "1层",
                True,
                onion_key_mode="图片",
                image_key_path=str(image_key),
            )

            worker.seal_onion_media_with_progress(
                payload,
                media,
                target,
                "pack-worker-image",
                1,
                1,
                0,
                100,
                "testing",
                "7z",
            )

            footer = read_footer(target)
            self.assertEqual(footer["kdf"], "image")
            restored, _manifest = open_onion_package(target, tmp_path / "restore", image_key_path=image_key)
            self.assertEqual(restored.read_bytes(), payload.read_bytes())

    def test_unpack_worker_reports_missing_onion_part_before_archive_extract(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp_path = Path(raw_tmp)
            media, payload, target = self._fixture_paths(tmp_path)
            seal_file_to_media(
                payload,
                media,
                target,
                password="pw",
                package_id="missing-part",
                part_index=1,
                part_count=2,
            )

            temp_dir = tmp_path / "temp"
            final_dir = tmp_path / "final"
            temp_dir.mkdir()
            final_dir.mkdir()
            worker = UnpackWorker("WinRAR.exe", [], str(final_dir), ["pw"], False, False, "7z.exe")
            self.assertTrue(worker.try_extract_onion_package(target, temp_dir))

            def fail_if_called(file_path, out_dir, info):
                self.fail(f"Incomplete Onion split should not be sent to archive extractor: {file_path}")

            worker.try_extract_split_archive = fail_if_called
            worker.process_inner_layer(temp_dir, final_dir)

            reasons = "；".join(worker.summarize_failure_reasons())
            self.assertIn("Onion 分卷不完整", reasons)
            self.assertTrue((final_dir / "__onion_packages" / "missing-part" / payload.name).exists())


if __name__ == "__main__":
    unittest.main()
