import io
import tempfile
import unittest
import zipfile
from pathlib import Path

from workers.unpack_worker import UnpackWorker


class UnpackEmbeddedPayloadTests(unittest.TestCase):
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
            carved = tmp_path / "payload.7z.001"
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
            carved = tmp_path / "payload.7z.004"
            self.assertTrue(carved.exists())
            self.assertEqual(carved.read_bytes(), payload)


if __name__ == "__main__":
    unittest.main()
