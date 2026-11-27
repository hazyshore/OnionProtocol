from __future__ import annotations

from pathlib import Path
from typing import Any

from core.koi_loader.character_preview_assembler import assemble_character_preview_scene

from .context import KoiPreviewContext


def assemble_preview_scene(context: KoiPreviewContext, preview_report: Any) -> Any:
    return assemble_character_preview_scene(
        preview_report,
        Path(preview_report.preview_dir) / "assembled_scene",
        normalize=True,
        target_height=1.75,
        hide_unknown=True,
        max_meshes=96,
    )
