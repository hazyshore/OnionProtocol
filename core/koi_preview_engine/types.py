from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class PreviewSceneStats:
    mesh_count: int = 0
    vertex_count: int = 0
    triangle_count: int = 0
    role_counts: dict[str, int] = field(default_factory=dict)

    @classmethod
    def from_assembly_report(cls, report: Any) -> "PreviewSceneStats":
        return cls(
            mesh_count=int(getattr(report, "mesh_count", 0) or getattr(report, "assembled_count", 0) or 0),
            vertex_count=int(getattr(report, "vertex_count", 0) or 0),
            triangle_count=int(getattr(report, "triangle_count", 0) or 0),
            role_counts=dict(getattr(report, "role_counts", {}) or {}),
        )


@dataclass
class PreviewOutputPaths:
    output_dir: Path
    preview_dir: Path
    assembly_dir: Path
    visible_obj_paths: list[Path] = field(default_factory=list)

    @classmethod
    def from_reports(cls, output_dir: Path, preview_report: Any, assembly_report: Any) -> "PreviewOutputPaths":
        paths = getattr(assembly_report, "visible_obj_paths", None) or getattr(assembly_report, "obj_paths", None) or []
        return cls(
            output_dir=Path(output_dir),
            preview_dir=Path(getattr(preview_report, "preview_dir", Path(output_dir) / "one_click_preview")),
            assembly_dir=Path(getattr(assembly_report, "assembly_dir", Path(output_dir) / "one_click_preview" / "assembled_scene")),
            visible_obj_paths=[Path(p) for p in paths if p and Path(p).exists()],
        )
