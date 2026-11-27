from __future__ import annotations


from app.i18n import tr
import importlib.util
import json
import tempfile
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from .resource_reader import ASSET_EXTS, inspect_zipmod_resources

UNITY_OBJECT_TYPES_INTERESTING = {
    "Texture2D",
    "Sprite",
    "Mesh",
    "Material",
    "TextAsset",
    "MonoBehaviour",
    "GameObject",
    "Transform",
    "SkinnedMeshRenderer",
    "MeshRenderer",
    "Renderer",
    "AnimationClip",
    "Animator",
    "Avatar",
    "Shader",
}


@dataclass
class UnityObjectSummary:
    bundle_path: str
    type_name: str
    name: str = ""
    path_id: str = ""
    size: int = 0
    width: int = 0
    height: int = 0
    vertex_count: int = 0
    triangle_count: int = 0
    material_count: int = 0
    text_size: int = 0
    readable: bool = True
    error: str = ""

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


@dataclass
class UnityBundleSummary:
    path: str
    size: int = 0
    skipped: bool = False
    skip_reason: str = ""
    object_count: int = 0
    type_counts: Dict[str, int] = field(default_factory=dict)
    objects: List[UnityObjectSummary] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


@dataclass
class UnityZipmodAssetReport:
    path: str
    file_name: str
    file_size: int = 0
    unitypy_available: bool = False
    unitypy_error: str = ""
    max_bundle_size_mb: int = 256
    bundle_count: int = 0
    analyzed_bundle_count: int = 0
    skipped_bundle_count: int = 0
    total_object_count: int = 0
    type_counts: Dict[str, int] = field(default_factory=dict)
    bundles: List[UnityBundleSummary] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


def unitypy_status() -> Tuple[bool, str]:
    """Return whether UnityPy can be imported without importing it eagerly."""
    if importlib.util.find_spec("UnityPy") is None:
        return False, tr("report.unitypy_status.text_2e845a2b6f")
    try:
        import UnityPy  # type: ignore  # noqa: F401
        return True, tr("report.unitypy_status.text_a6e7c060c9")
    except Exception as exc:
        return False, tr("report.unitypy_status.text_ab49a1b83e", value1=exc)


def _is_assetbundle_name(name: str) -> bool:
    suffix = Path(name).suffix.lower()
    if suffix in ASSET_EXTS:
        return True
    lower = str(name).replace("\\", "/").lower()
    if lower.endswith("/"):
        return False
    # Koikatsu zipmods often contain extensionless AssetBundles under abdata/chara/list/etc.
    if "." not in Path(lower).name and any(key in lower for key in ("abdata/", "chara/", "studio/", "map/", "list/", "custom/")):
        return True
    return False


def _bundle_names_from_zip(path: Path) -> List[zipfile.ZipInfo]:
    with zipfile.ZipFile(path, "r") as zf:
        infos = [info for info in zf.infolist() if not info.is_dir() and _is_assetbundle_name(info.filename)]
    return infos


def _safe_type_name(obj) -> str:
    try:
        return str(obj.type.name)
    except Exception:
        try:
            return str(obj.type)
        except Exception:
            return "Unknown"


def _safe_obj_name(data) -> str:
    for attr in ("m_Name", "name"):
        try:
            value = getattr(data, attr, "")
            if value:
                return str(value)
        except Exception:
            pass
    return ""


def _mesh_stats(data) -> Tuple[int, int]:
    vertex_count = 0
    triangle_count = 0
    try:
        vertices = getattr(data, "m_Vertices", None)
        if vertices is not None:
            try:
                vertex_count = int(len(vertices) // 3) if vertices and isinstance(vertices[0], (int, float)) else int(len(vertices))
            except Exception:
                vertex_count = int(len(vertices))
    except Exception:
        vertex_count = 0
    try:
        indices = []
        sub_meshes = getattr(data, "m_SubMeshes", None) or []
        for sub in sub_meshes:
            idx_count = getattr(sub, "indexCount", 0) or getattr(sub, "m_IndexCount", 0) or 0
            try:
                indices.append(int(idx_count))
            except Exception:
                pass
        if indices:
            triangle_count = sum(indices) // 3
    except Exception:
        triangle_count = 0
    return vertex_count, triangle_count


def _summarize_object(bundle_path: str, obj, max_objects_read: int) -> UnityObjectSummary:
    type_name = _safe_type_name(obj)
    path_id = ""
    try:
        path_id = str(obj.path_id)
    except Exception:
        pass
    summary = UnityObjectSummary(bundle_path=bundle_path, type_name=type_name, path_id=path_id)
    try:
        # Full read can be expensive for huge MonoBehaviours, but we need it for names and dimensions.
        data = obj.read()
        summary.name = _safe_obj_name(data)
        try:
            summary.size = int(getattr(obj, "byte_size", 0) or getattr(obj, "size", 0) or 0)
        except Exception:
            summary.size = 0
        if type_name in {"Texture2D", "Sprite"}:
            for w_attr, h_attr in (("m_Width", "m_Height"), ("width", "height")):
                try:
                    w = int(getattr(data, w_attr, 0) or 0)
                    h = int(getattr(data, h_attr, 0) or 0)
                    if w or h:
                        summary.width, summary.height = w, h
                        break
                except Exception:
                    pass
        elif type_name == "Mesh":
            summary.vertex_count, summary.triangle_count = _mesh_stats(data)
        elif type_name == "Material":
            try:
                saved = getattr(data, "m_SavedProperties", None)
                tex_envs = getattr(saved, "m_TexEnvs", None) if saved else None
                summary.material_count = len(tex_envs or [])
            except Exception:
                pass
        elif type_name == "TextAsset":
            try:
                script = getattr(data, "m_Script", b"")
                summary.text_size = len(script or b"")
            except Exception:
                pass
    except Exception as exc:
        summary.readable = False
        summary.error = str(exc)
    return summary


def _load_unity_env_from_bytes(raw: bytes):
    import UnityPy  # type: ignore
    try:
        return UnityPy.load(raw)
    except Exception:
        # Some UnityPy versions are happier with a real file path.
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".unity3d")
        try:
            tmp.write(raw)
            tmp.close()
            return UnityPy.load(tmp.name)
        finally:
            try:
                Path(tmp.name).unlink(missing_ok=True)
            except Exception:
                pass


def inspect_zipmod_unity_assets(
    path: Path,
    max_bundle_size_mb: int = 256,
    max_objects_per_bundle: int = 300,
    include_all_types: bool = False,
) -> UnityZipmodAssetReport:
    target = Path(path)
    available, status_text = unitypy_status()
    report = UnityZipmodAssetReport(
        path=str(target),
        file_name=target.name,
        file_size=target.stat().st_size if target.exists() else 0,
        unitypy_available=available,
        unitypy_error="" if available else status_text,
        max_bundle_size_mb=max_bundle_size_mb,
    )
    if not target.is_file():
        report.warnings.append(tr("report.export_zipmod_unity_previews.text_c5c84d23a1", value1=target))
        return report
    try:
        bundle_infos = _bundle_names_from_zip(target)
    except zipfile.BadZipFile:
        report.warnings.append(tr("report.export_zipmod_unity_previews.text_747108f4d8"))
        return report
    except Exception as exc:
        report.warnings.append(tr("report.export_zipmod_unity_previews.text_afed87984a", value1=exc))
        return report

    report.bundle_count = len(bundle_infos)
    if not available:
        for info in bundle_infos[:80]:
            report.bundles.append(UnityBundleSummary(path=info.filename, size=int(info.file_size), skipped=True, skip_reason=report.unitypy_error))
            report.skipped_bundle_count += 1
        return report

    max_bytes = int(max_bundle_size_mb) * 1024 * 1024
    try:
        with zipfile.ZipFile(target, "r") as zf:
            for info in bundle_infos:
                bundle = UnityBundleSummary(path=info.filename, size=int(info.file_size))
                if int(info.file_size) > max_bytes:
                    bundle.skipped = True
                    bundle.skip_reason = tr("report.inspect_zipmod_unity_assets.text_bf250798f7", value1=info.file_size / 1024 / 1024, value2=max_bundle_size_mb)
                    report.skipped_bundle_count += 1
                    report.bundles.append(bundle)
                    continue
                try:
                    raw = zf.read(info.filename)
                    env = _load_unity_env_from_bytes(raw)
                    objects = list(getattr(env, "objects", []))
                    bundle.object_count = len(objects)
                    report.total_object_count += len(objects)
                    read_count = 0
                    for obj in objects:
                        type_name = _safe_type_name(obj)
                        bundle.type_counts[type_name] = bundle.type_counts.get(type_name, 0) + 1
                        report.type_counts[type_name] = report.type_counts.get(type_name, 0) + 1
                        if include_all_types or type_name in UNITY_OBJECT_TYPES_INTERESTING:
                            if read_count < max_objects_per_bundle:
                                bundle.objects.append(_summarize_object(info.filename, obj, max_objects_per_bundle))
                                read_count += 1
                    if len(bundle.objects) >= max_objects_per_bundle:
                        bundle.warnings.append(tr("report.inspect_zipmod_unity_assets.text_2afc41f423", value1=max_objects_per_bundle))
                    report.analyzed_bundle_count += 1
                except Exception as exc:
                    bundle.skipped = True
                    bundle.skip_reason = tr("report.export_zipmod_unity_previews.text_e2ae8e4e14", value1=exc)
                    report.skipped_bundle_count += 1
                report.bundles.append(bundle)
    except Exception as exc:
        report.warnings.append(tr("report.inspect_zipmod_unity_assets.text_d6ade80716", value1=exc))
    return report


def unity_asset_report_to_json(report: UnityZipmodAssetReport) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2)


def save_unity_asset_report(path: Path, report: UnityZipmodAssetReport) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(unity_asset_report_to_json(report), encoding="utf-8")


def _format_type_counts(type_counts: Dict[str, int], limit: int = 40) -> List[str]:
    if not type_counts:
        return [tr("report.format_type_counts.text_3c89db80eb")]
    lines = []
    for type_name, count in sorted(type_counts.items(), key=lambda item: (-item[1], item[0]))[:limit]:
        lines.append(f"- {type_name}: {count}")
    if len(type_counts) > limit:
        lines.append(tr("report.format_type_counts.text_5918ac5cc4", value1=len(type_counts) - limit))
    return lines


def _format_objects(objects: List[UnityObjectSummary], limit: int = 80) -> List[str]:
    if not objects:
        return []
    lines = [tr("report.format_objects.text_33f2d38eb8")]
    for item in objects[:limit]:
        extra = []
        if item.name:
            extra.append(f"name={item.name}")
        if item.width or item.height:
            extra.append(f"{item.width}×{item.height}")
        if item.vertex_count:
            extra.append(f"vertices={item.vertex_count}")
        if item.triangle_count:
            extra.append(f"triangles={item.triangle_count}")
        if item.text_size:
            extra.append(f"text={item.text_size} bytes")
        if not item.readable:
            extra.append(tr("report.format_objects.text_d6c19e5cf8", value1=item.error))
        suffix = " | " + " | ".join(extra) if extra else ""
        lines.append(f"- {item.type_name} | {item.path_id}{suffix}")
    if len(objects) > limit:
        lines.append(tr("report.format_objects.text_72f8ad2b7b", value1=len(objects) - limit))
    return lines


def unity_asset_report_to_text(report: UnityZipmodAssetReport) -> str:
    lines = [
        tr("report.unity_asset_report_to_text.text_0b206fbcad"),
        tr("report.material_preview_report_to_text.text_fdb2d62def", value1=report.file_name),
        tr("report.character_smart_preview_report_to_text.text_417c47a3fd", value1=report.path),
        tr("report.unity_asset_report_to_text.text_f38f99c574", value1=report.file_size / 1024 / 1024) if report.file_size else tr("report.unity_asset_report_to_text.text_f464b103d5"),
        f"UnityPy：{tr("report.material_preview_report_to_text.text_e91365cf9e") if report.unitypy_available else tr("report.material_preview_report_to_text.text_beff4a1cd1")}",
    ]
    if report.unitypy_error:
        lines.append(tr("report.material_preview_report_to_text.text_9f06f9e6f6", value1=report.unitypy_error))
    lines.extend([
        "",
        tr("report.unity_asset_report_to_text.text_089f8c13c3"),
        tr("report.unity_asset_report_to_text.text_f6a061f4ba", value1=report.bundle_count),
        tr("report.unity_asset_report_to_text.text_f1905b1e9f", value1=report.analyzed_bundle_count),
        tr("report.unity_asset_report_to_text.text_1605f46bda", value1=report.skipped_bundle_count),
        tr("report.unity_asset_report_to_text.text_1944a67ece", value1=report.total_object_count),
        "",
        tr("report.unity_asset_report_to_text.text_46d4bfdd39"),
    ])
    lines.extend(_format_type_counts(report.type_counts))
    lines.append("")
    if report.bundles:
        lines.append(tr("report.unity_asset_report_to_text.text_ee2aeb2939"))
        for bundle in report.bundles[:30]:
            size = f"{bundle.size / 1024 / 1024:.2f} MB" if bundle.size else tr("report.unity_asset_report_to_text.text_23165c3fc3")
            state = tr("report.unity_asset_report_to_text.text_31a98593f1") if bundle.skipped else tr("report.unity_asset_report_to_text.text_38d69c8d20")
            reason = f" | {bundle.skip_reason}" if bundle.skip_reason else ""
            lines.append(f"- {bundle.path} | {size} | {state} | objects={bundle.object_count}{reason}")
            if bundle.type_counts and not bundle.skipped:
                top_types = ", ".join(f"{k}:{v}" for k, v in sorted(bundle.type_counts.items(), key=lambda item: (-item[1], item[0]))[:8])
                lines.append(tr("report.unity_asset_report_to_text.text_36bf8addcf", value1=top_types))
            if bundle.objects and not bundle.skipped:
                for obj_line in _format_objects(bundle.objects, limit=20):
                    lines.append("  " + obj_line)
            if bundle.warnings:
                for warning in bundle.warnings:
                    lines.append(tr("report.batch_report_to_text.text_c941eaf80d", value1=warning))
            lines.append("")
        if len(report.bundles) > 30:
            lines.append(tr("report.unity_asset_report_to_text.text_6fb60da31d", value1=len(report.bundles) - 30))
            lines.append("")
    if report.warnings:
        lines.append(tr("report.character_smart_preview_report_to_text.text_3857afe0ca"))
        for item in report.warnings:
            lines.append(f"- {item}")
    return "\n".join(lines)
