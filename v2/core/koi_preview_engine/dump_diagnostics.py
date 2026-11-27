from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .asset_index import CharaAssetIndex, describe_asset, load_chara_asset_index
from .skinned_mesh import RendererDiagnostic, scan_skinned_mesh_renderers


@dataclass
class RendererAssetDiagnostic:
    renderer_path_id: int
    source_file: str
    mesh_path_id: int = 0
    mesh_name: str = ""
    mesh_asset: str = ""
    mesh_container: str = ""
    material_path_ids: list[int] = field(default_factory=list)
    root_bone_path_id: int = 0
    root_bone_name: str = ""
    bone_count: int = 0
    resolved_bone_name_count: int = 0
    aabb_center: tuple[float, float, float] = (0.0, 0.0, 0.0)
    aabb_extent: tuple[float, float, float] = (0.0, 0.0, 0.0)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class UnityDumpDiagnosticReport:
    dump_root: str
    asset_index_path: str = ""
    renderer_count: int = 0
    resolved_mesh_count: int = 0
    unresolved_mesh_count: int = 0
    mesh_name_counts: dict[str, int] = field(default_factory=dict)
    main_data_counts: dict[str, int] = field(default_factory=dict)
    renderers: list[RendererAssetDiagnostic] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["renderers"] = [item.to_dict() for item in self.renderers]
        return data


def analyze_unity_dump(
    dump_root: str | Path,
    *,
    chara_asset_index_path: str | Path | None = None,
    limit: int = 200,
) -> UnityDumpDiagnosticReport:
    root = Path(dump_root)
    report = UnityDumpDiagnosticReport(
        dump_root=str(root),
        asset_index_path=str(chara_asset_index_path or ""),
    )
    if not root.exists():
        report.warnings.append(f"Dump directory does not exist: {root}")
        return report
    asset_index = load_chara_asset_index(chara_asset_index_path) if chara_asset_index_path else CharaAssetIndex(Path(""))
    diagnostics = scan_skinned_mesh_renderers(root, limit=limit)
    mesh_names: Counter[str] = Counter()
    main_data: Counter[str] = Counter()
    for item in diagnostics:
        row = _renderer_asset_diagnostic(item, asset_index)
        report.renderers.append(row)
        if row.mesh_name:
            mesh_names[row.mesh_name] += 1
        asset = asset_index.get(row.mesh_path_id)
        if asset and asset.main_data_hint:
            main_data[asset.main_data_hint] += 1
    report.renderer_count = len(report.renderers)
    report.resolved_mesh_count = sum(1 for item in report.renderers if item.mesh_name)
    report.unresolved_mesh_count = report.renderer_count - report.resolved_mesh_count
    report.mesh_name_counts = dict(sorted(mesh_names.items()))
    report.main_data_counts = dict(sorted(main_data.items()))
    return report


def unity_dump_report_to_text(report: UnityDumpDiagnosticReport) -> str:
    lines: list[str] = [
        "# Unity Dump Diagnostics",
        "",
        f"Dump root: {report.dump_root}",
    ]
    if report.asset_index_path:
        lines.append(f"Asset index: {report.asset_index_path}")
    lines.append(
        f"Renderers: {report.renderer_count}, resolved meshes: {report.resolved_mesh_count}, "
        f"unresolved meshes: {report.unresolved_mesh_count}"
    )
    if report.main_data_counts:
        lines.append("MainData: " + ", ".join(f"{key}={value}" for key, value in report.main_data_counts.items()))
    if report.mesh_name_counts:
        lines.append("Meshes: " + ", ".join(f"{key}={value}" for key, value in report.mesh_name_counts.items()))
    if report.renderers:
        lines.append("")
        lines.append("## Skinned Mesh Renderers")
        for item in report.renderers:
            lines.append(
                f"- {Path(item.source_file).name}: mesh={item.mesh_name or item.mesh_path_id} "
                f"bones={item.bone_count} root={item.root_bone_name or item.root_bone_path_id} "
                f"aabb={item.aabb_center}/{item.aabb_extent}"
            )
            if item.mesh_asset:
                lines.append(f"  Asset: {item.mesh_asset}")
            if item.mesh_container:
                lines.append(f"  Container: {item.mesh_container}")
    if report.warnings:
        lines.append("")
        lines.append("## Warnings")
        lines.extend(f"- {warning}" for warning in report.warnings)
    return "\n".join(lines)


def _renderer_asset_diagnostic(item: RendererDiagnostic, asset_index: CharaAssetIndex) -> RendererAssetDiagnostic:
    renderer = item.renderer
    asset = asset_index.get(renderer.mesh_path_id)
    return RendererAssetDiagnostic(
        renderer_path_id=renderer.path_id,
        source_file=renderer.source_path,
        mesh_path_id=renderer.mesh_path_id,
        mesh_name=asset.name if asset else "",
        mesh_asset=describe_asset(asset) if asset else "",
        mesh_container=asset.container if asset else "",
        material_path_ids=list(renderer.material_path_ids),
        root_bone_path_id=renderer.root_bone_path_id,
        root_bone_name=item.root_bone_name,
        bone_count=len(renderer.bone_path_ids),
        resolved_bone_name_count=len(item.bone_names),
        aabb_center=renderer.aabb_center,
        aabb_extent=renderer.aabb_extent,
    )
