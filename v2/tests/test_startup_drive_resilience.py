import json
from pathlib import Path

import app.main_window as main_window_module
from app.main_window import AutoUnpackerApp
from core import forum_checkin


def test_extra_tool_scan_skips_drive_whose_root_cannot_be_queried(monkeypatch) -> None:
    failing_root = Path("D:\\")
    original_exists = Path.exists

    def inaccessible_drive(path: Path) -> bool:
        if path == failing_root:
            raise OSError(87, "invalid parameter", str(path))
        return original_exists(path)

    monkeypatch.setattr(Path, "exists", inaccessible_drive)
    monkeypatch.setattr(main_window_module, "EXTRA_TOOL_SCAN_DRIVES", ("D",))
    probe = AutoUnpackerApp.__new__(AutoUnpackerApp)

    assert probe.find_exe_on_extra_drives(["7z.exe"], []) == ""


def test_current_checkin_config_loads_from_main_config(tmp_path: Path) -> None:
    config_path = tmp_path / "OnionProtocol_config.json"
    config_path.write_text(
        json.dumps(
            {
                forum_checkin.CHECKIN_CONFIG_KEY: {
                    "zod": {"cookie": "saved-cookie"},
                }
            }
        ),
        encoding="utf-8",
    )
    probe = AutoUnpackerApp.__new__(AutoUnpackerApp)
    probe.existing_config_file = lambda: config_path

    config = probe.load_startup_checkin_config()

    assert config["zod"]["cookie"] == "saved-cookie"


def test_missing_integrated_checkin_config_uses_defaults(tmp_path: Path) -> None:
    config_path = tmp_path / "OnionProtocol_config.json"
    config_path.write_text(json.dumps({"language": "zh-CN"}), encoding="utf-8")
    probe = AutoUnpackerApp.__new__(AutoUnpackerApp)
    probe.existing_config_file = lambda: config_path

    assert probe.load_startup_checkin_config() == forum_checkin.default_checkin_config()
