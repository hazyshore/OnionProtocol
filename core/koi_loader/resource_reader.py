from __future__ import annotations


from app.i18n import tr
import json
import struct
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

ASSET_EXTS = {".unity3d", ".assetbundle", ".bundle", ".assets"}
TEXTURE_EXTS = {".png", ".jpg", ".jpeg", ".tga", ".bmp", ".dds", ".webp", ".psd"}
TEXT_EXTS = {".txt", ".csv", ".xml", ".json", ".bytes", ".ini", ".cfg", ".yaml", ".yml"}
MODEL_EXTS = {".obj", ".fbx", ".dae", ".glb", ".gltf"}
ARCHIVE_EXTS = {".zip", ".zipmod", ".rar", ".7z"}
THUMBNAIL_HINTS = ("thumbnail", "thumb", "preview", "icon", "card")
LIST_HINTS = ("abdata/list", "/list/", "characustom", "list")
BUNDLE_HINTS = ("abdata/", "chara/", "studio/", "map/", "custom/", "h/", "sound/", "list/")
MATERIAL_HINTS = ("material", "mat_", "/mat", "shader")
MESH_HINTS = ("mesh", "model", "obj_", "body", "cloth", "hair", "accessory")


@dataclass
class ZipEntrySummary:
    path: str
    kind: str
    size: int = 0
    compressed_size: int = 0
    extension: str = ""
    image_width: int = 0
    image_height: int = 0

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


@dataclass
class ZipmodResourceReport:
    path: str
    file_name: str
    file_size: int = 0
    total_entries: int = 0
    total_uncompressed_size: int = 0
    total_compressed_size: int = 0
    manifest_paths: List[str] = field(default_factory=list)
    asset_bundles: List[ZipEntrySummary] = field(default_factory=list)
    bundle_candidates: List[ZipEntrySummary] = field(default_factory=list)
    textures: List[ZipEntrySummary] = field(default_factory=list)
    thumbnails: List[ZipEntrySummary] = field(default_factory=list)
    text_files: List[ZipEntrySummary] = field(default_factory=list)
    list_files: List[ZipEntrySummary] = field(default_factory=list)
    model_files: List[ZipEntrySummary] = field(default_factory=list)
    material_hints: List[ZipEntrySummary] = field(default_factory=list)
    mesh_hints: List[ZipEntrySummary] = field(default_factory=list)
    nested_archives: List[ZipEntrySummary] = field(default_factory=list)
    largest_files: List[ZipEntrySummary] = field(default_factory=list)
    suspicious_entries: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)

    @property
    def assetbundle_count(self) -> int:
        return len(self.asset_bundles)

    @property
    def bundle_candidate_count(self) -> int:
        return len(self.bundle_candidates)

    @property
    def texture_count(self) -> int:
        return len(self.textures)

    @property
    def thumbnail_count(self) -> int:
        return len(self.thumbnails)

    @property
    def text_file_count(self) -> int:
        return len(self.text_files)

    @property
    def list_file_count(self) -> int:
        return len(self.list_files)

    @property
    def model_file_count(self) -> int:
        return len(self.model_files)


def _path_suffix(name: str) -> str:
    return Path(name).suffix.lower()


def _lower_norm(name: str) -> str:
    return str(name).replace("\\", "/").lower()


def _entry_summary(info: zipfile.ZipInfo, kind: str, image_size: Tuple[int, int] = (0, 0)) -> ZipEntrySummary:
    suffix = _path_suffix(info.filename)
    return ZipEntrySummary(
        path=info.filename,
        kind=kind,
        size=int(info.file_size),
        compressed_size=int(info.compress_size),
        extension=suffix,
        image_width=int(image_size[0] or 0),
        image_height=int(image_size[1] or 0),
    )


def _read_png_size(data: bytes) -> Tuple[int, int]:
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        return 0, 0
    try:
        return struct.unpack(">II", data[16:24])
    except Exception:
        return 0, 0


def _read_image_size_from_zip(zf: zipfile.ZipFile, name: str, suffix: str) -> Tuple[int, int]:
    # 只做轻量识别：PNG 能稳定读尺寸，其他格式先只计数，避免引入 PIL 依赖。
    if suffix != ".png":
        return 0, 0
    try:
        with zf.open(name, "r") as fp:
            return _read_png_size(fp.read(32))
    except Exception:
        return 0, 0


def _is_assetbundle_candidate(name: str, suffix: str) -> bool:
    lower = _lower_norm(name)
    if suffix in ASSET_EXTS:
        return True
    if suffix in TEXTURE_EXTS or suffix in TEXT_EXTS or suffix in MODEL_EXTS or suffix in ARCHIVE_EXTS:
        return False
    if lower.endswith("/") or "." in Path(lower).name:
        return False
    return any(hint in lower for hint in BUNDLE_HINTS)


def inspect_zipmod_resources(path: Path, max_items: int = 80) -> ZipmodResourceReport:
    target = Path(path)
    report = ZipmodResourceReport(path=str(target), file_name=target.name, file_size=target.stat().st_size if target.exists() else 0)
    if not target.is_file():
        report.warnings.append(tr("report.export_zipmod_unity_previews.text_c5c84d23a1", value1=target))
        return report
    try:
        with zipfile.ZipFile(target, "r") as zf:
            infos = [info for info in zf.infolist() if not info.is_dir()]
            report.total_entries = len(infos)
            report.total_uncompressed_size = sum(int(info.file_size) for info in infos)
            report.total_compressed_size = sum(int(info.compress_size) for info in infos)
            for info in infos:
                name = info.filename
                lower = _lower_norm(name)
                suffix = _path_suffix(name)
                if lower.endswith("manifest.xml"):
                    report.manifest_paths.append(name)
                if suffix in ASSET_EXTS:
                    report.asset_bundles.append(_entry_summary(info, "assetbundle"))
                elif _is_assetbundle_candidate(name, suffix):
                    report.bundle_candidates.append(_entry_summary(info, "bundle_candidate"))
                if suffix in TEXTURE_EXTS:
                    size = _read_image_size_from_zip(zf, name, suffix)
                    summary = _entry_summary(info, "texture", size)
                    report.textures.append(summary)
                    if any(hint in lower for hint in THUMBNAIL_HINTS):
                        report.thumbnails.append(ZipEntrySummary(**{**summary.to_dict(), "kind": "thumbnail"}))
                if suffix in TEXT_EXTS:
                    report.text_files.append(_entry_summary(info, "text"))
                if any(hint in lower for hint in LIST_HINTS):
                    report.list_files.append(_entry_summary(info, "list"))
                if suffix in MODEL_EXTS:
                    report.model_files.append(_entry_summary(info, "model"))
                if suffix in ARCHIVE_EXTS and lower != target.name.lower():
                    report.nested_archives.append(_entry_summary(info, "nested_archive"))
                if any(hint in lower for hint in MATERIAL_HINTS):
                    report.material_hints.append(_entry_summary(info, "material_hint"))
                if any(hint in lower for hint in MESH_HINTS):
                    report.mesh_hints.append(_entry_summary(info, "mesh_hint"))
                if ".." in Path(lower).parts or lower.startswith("/"):
                    report.suspicious_entries.append(name)
            largest = sorted(infos, key=lambda item: item.file_size, reverse=True)[:max_items]
            report.largest_files = [_entry_summary(info, "largest") for info in largest]
    except zipfile.BadZipFile:
        report.warnings.append(tr("report.export_zipmod_unity_previews.text_747108f4d8"))
    except Exception as exc:
        report.warnings.append(tr("report.inspect_zipmod_resources.text_1ea18d82ce", value1=exc))

    return report


def resource_report_to_json(report: ZipmodResourceReport) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2)


def save_resource_report(path: Path, report: ZipmodResourceReport) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(resource_report_to_json(report), encoding="utf-8")


def _format_entries(title: str, entries: List[ZipEntrySummary], limit: int = 30) -> List[str]:
    if not entries:
        return []
    lines = [title]
    for item in entries[:limit]:
        size = f"{item.size / 1024:.1f} KB"
        if item.image_width and item.image_height:
            size += f" | {item.image_width}×{item.image_height}"
        lines.append(f"- {item.path} | {size}")
    if len(entries) > limit:
        lines.append(tr("report.format_entries.text_f3fc04a534", value1=len(entries) - limit))
    lines.append("")
    return lines


def resource_report_to_text(report: ZipmodResourceReport) -> str:
    lines = [
        tr("report.resource_report_to_text.text_a738a7aa39"),
        tr("report.material_preview_report_to_text.text_fdb2d62def", value1=report.file_name),
        tr("report.character_smart_preview_report_to_text.text_417c47a3fd", value1=report.path),
        tr("report.unity_asset_report_to_text.text_f38f99c574", value1=report.file_size / 1024 / 1024) if report.file_size else tr("report.unity_asset_report_to_text.text_f464b103d5"),
        tr("report.resource_report_to_text.text_9cb1ee720e", value1=report.total_entries),
        tr("report.resource_report_to_text.text_c561d9eb5f", value1=report.total_uncompressed_size / 1024 / 1024),
        tr("report.resource_report_to_text.text_e589ccb10d", value1=report.total_compressed_size / 1024 / 1024),
        "",
        tr("report.resource_report_to_text.text_8640f7d180"),
        f"- manifest.xml：{len(report.manifest_paths)}",
        tr("report.resource_report_to_text.text_72f8ac3219", value1=len(report.asset_bundles)),
        tr("report.resource_report_to_text.text_48b9bd9c00", value1=len(report.bundle_candidates)),
        tr("report.resource_report_to_text.text_a61b447adc", value1=len(report.textures)),
        tr("report.resource_report_to_text.text_c5d05a4e55", value1=len(report.thumbnails)),
        tr("report.resource_report_to_text.text_88628c583b", value1=len(report.text_files)),
        tr("report.resource_report_to_text.text_673a10801a", value1=len(report.list_files)),
        tr("report.resource_report_to_text.text_6a172a83a9", value1=len(report.model_files)),
        tr("report.resource_report_to_text.text_8396535856", value1=len(report.material_hints)),
        tr("report.resource_report_to_text.text_0af2398dd0", value1=len(report.mesh_hints)),
        tr("report.resource_report_to_text.text_905cb88aba", value1=len(report.nested_archives)),
        "",
    ]
    if report.manifest_paths:
        lines.append("Manifest：")
        for item in report.manifest_paths[:20]:
            lines.append(f"- {item}")
        lines.append("")
    lines.extend(_format_entries(tr("report.resource_report_to_text.text_67dcc656fe"), report.asset_bundles))
    lines.extend(_format_entries(tr("report.resource_report_to_text.text_b1b6558809"), report.bundle_candidates))
    lines.extend(_format_entries(tr("report.resource_report_to_text.text_48f704d8ee"), report.textures))
    lines.extend(_format_entries(tr("report.resource_report_to_text.text_610d18d36f"), report.thumbnails))
    lines.extend(_format_entries(tr("report.resource_report_to_text.text_108b746415"), report.list_files))
    lines.extend(_format_entries(tr("report.resource_report_to_text.text_4ee1503945"), report.largest_files, limit=20))
    if report.suspicious_entries:
        lines.append(tr("report.resource_report_to_text.text_24e3966db9"))
        for item in report.suspicious_entries[:20]:
            lines.append(f"- {item}")
        lines.append("")
    if report.warnings:
        lines.append(tr("report.character_smart_preview_report_to_text.text_3857afe0ca"))
        for item in report.warnings:
            lines.append(f"- {item}")
    return "\n".join(lines)
