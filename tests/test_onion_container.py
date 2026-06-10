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
