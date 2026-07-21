import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from app.main_window import AutoUnpackerApp


class ConfigBackupTests(unittest.TestCase):
    def test_write_config_creates_previous_version_backup_atomically(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = Path(tmp) / "OnionProtocol_config.json"
            config_path.write_text(json.dumps({"version": "old"}), encoding="utf-8")
            harness = SimpleNamespace(
                config_file=str(config_path),
                user_config_file=lambda: Path(tmp) / "fallback.json",
                log=lambda _message: None,
            )

            written = AutoUnpackerApp.write_config_file(
                harness, {"version": "new"}
            )

            self.assertEqual(written, config_path)
            self.assertEqual(
                json.loads(config_path.read_text(encoding="utf-8")),
                {"version": "new"},
            )
            self.assertEqual(
                json.loads(
                    config_path.with_name(
                        "OnionProtocol_config.json.bak"
                    ).read_text(encoding="utf-8")
                ),
                {"version": "old"},
            )
            self.assertFalse(
                config_path.with_name("OnionProtocol_config.json.tmp").exists()
            )


if __name__ == "__main__":
    unittest.main()
