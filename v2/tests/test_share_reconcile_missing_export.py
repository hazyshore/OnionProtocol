from pathlib import Path
import tempfile
from unittest.mock import patch

from ui.pages.koi_share_reconcile import _open_missing_mod_export_location


def test_open_missing_mod_export_location_selects_generated_zip_on_windows() -> None:
    with tempfile.TemporaryDirectory() as raw:
        target = Path(raw) / "missing-mods.zip"
        target.touch()
        with (
            patch("ui.pages.koi_share_reconcile.sys.platform", "win32"),
            patch("ui.pages.koi_share_reconcile.subprocess.Popen") as popen,
        ):
            assert _open_missing_mod_export_location(target) is True

        popen.assert_called_once_with(["explorer.exe", "/select,", str(target.resolve())])


def test_open_missing_mod_export_location_rejects_missing_path() -> None:
    with tempfile.TemporaryDirectory() as raw:
        assert _open_missing_mod_export_location(Path(raw) / "missing.zip") is False
