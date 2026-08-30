from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from tools.build_plugin_api_scf import _copy_package


def test_minimal_scf_source_tree_can_import_catalog(tmp_path: Path) -> None:
    package_root = tmp_path / "package"
    package_root.mkdir()
    _copy_package(package_root)

    environment = os.environ.copy()
    environment.pop("PYTHONPATH", None)
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from core.koi_loader.plugin_cloud_catalog import PluginCatalog; print(PluginCatalog.__name__)",
        ],
        cwd=package_root,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "PluginCatalog"
