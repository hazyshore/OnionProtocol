from __future__ import annotations


from app.i18n import tr
import json
import re
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .unity_asset_reader import (
    _bundle_names_from_zip,
    _load_unity_env_from_bytes,
    _mesh_stats,
    _safe_obj_name,
    _safe_type_name,
    unitypy_status,
)


@dataclass
class UnityExportedAsset:
    """One exported preview/cache asset from a Unity AssetBundle inside a zipmod.

    This is intentionally a preview/export artifact, not a zipmod modification.
    """

    kind: str
    bundle_path: str
    type_name: str
    name: str = ""
    path_id: str = ""
    output_path: str = ""
    width: int = 0
    height: int = 0
    vertex_count: int = 0
    triangle_count: int = 0
    ok: bool = True
    error: str = ""

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


@dataclass
class UnityAssetExportReport:
    path: str
    file_name: str
    output_dir: str = ""
    unitypy_available: bool = False
    unitypy_error: str = ""
    export_textures: bool = True
    export_sprites: bool = True
    export_meshes: bool = False
    max_bundle_size_mb: int = 256
    max_images: int = 80
    max_meshes: int = 40
    bundle_count: int = 0
    analyzed_bundle_count: int = 0
    skipped_bundle_count: int = 0
    exported_image_count: int = 0
    exported_mesh_count: int = 0
    failed_count: int = 0
    skipped_count: int = 0
    items: List[UnityExportedAsset] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


@dataclass
class MaterialPreviewAsset:
    """One exported artifact in the stage-3 material preview package."""

    kind: str
    bundle_path: str = ""
    type_name: str = ""
    name: str = ""
    path_id: str = ""
    output_path: str = ""
    linked_texture_path: str = ""
    material_name: str = ""
    diffuse_color: Tuple[float, float, float] | None = None
    width: int = 0
    height: int = 0
    vertex_count: int = 0
    triangle_count: int = 0
    ok: bool = True
    error: str = ""

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


@dataclass
class MaterialPreviewReport:
    path: str
    file_name: str
    output_dir: str = ""
    unitypy_available: bool = False
    unitypy_error: str = ""
    max_bundle_size_mb: int = 256
    max_materials: int = 80
    max_textures: int = 120
    max_meshes: int = 40
    bundle_count: int = 0
    analyzed_bundle_count: int = 0
    skipped_bundle_count: int = 0
    exported_texture_count: int = 0
    exported_material_count: int = 0
    exported_mesh_count: int = 0
    failed_count: int = 0
    items: List[MaterialPreviewAsset] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


def _safe_filename(value: str, fallback: str = "asset") -> str:
    text = str(value or "").strip() or fallback
    text = re.sub(r"[\\/:*?\"<>|\x00-\x1f]+", "_", text)
    text = re.sub(r"\s+", "_", text)
    text = text.strip("._ ") or fallback
    return text[:120]


def _unique_path(directory: Path, stem: str, suffix: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    base = _safe_filename(stem)
    target = directory / f"{base}{suffix}"
    if not target.exists():
        return target
    for i in range(1, 10000):
        candidate = directory / f"{base}_{i}{suffix}"
        if not candidate.exists():
            return candidate
    return directory / f"{base}_{id(directory)}{suffix}"


def _path_id_of(obj) -> str:
    try:
        return str(obj.path_id)
    except Exception:
        return ""


def _save_image_preview(data, output_path: Path) -> tuple[int, int]:
    image = getattr(data, "image", None)
    if callable(image):
        image = image()
    if image is None:
        raise ValueError(tr("report.save_image_preview.text_e563eb5483"))
    width, height = 0, 0
    try:
        width, height = int(getattr(image, "width", 0) or 0), int(getattr(image, "height", 0) or 0)
    except Exception:
        pass
    output_path.parent.mkdir(parents=True, exist_ok=True)
    image.save(str(output_path))
    return width, height


def _save_mesh_obj(data, output_path: Path) -> tuple[int, int]:
    exporter = getattr(data, "export", None)
    if not callable(exporter):
        raise ValueError(tr("report.save_mesh_obj.text_cae0d26732"))
    exported = exporter()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(exported, bytes):
        output_path.write_bytes(exported)
    else:
        output_path.write_text(str(exported), encoding="utf-8", errors="replace")
    return _mesh_stats(data)


def export_zipmod_unity_previews(
    path: Path,
    output_dir: Optional[Path] = None,
    *,
    export_textures: bool = True,
    export_sprites: bool = True,
    export_meshes: bool = False,
    max_bundle_size_mb: int = 256,
    max_images: int = 80,
    max_meshes: int = 40,
) -> UnityAssetExportReport:
    """Export preview-friendly assets from Unity bundles inside a zipmod.

    This function is strictly read-only for the source zipmod. It exports derived
    PNG/OBJ files into ``output_dir`` for cache/preview usage.
    """
    target = Path(path)
    if output_dir is None:
        output_dir = target.parent / f"{target.stem}_koi_preview_cache"
    output_dir = Path(output_dir)

    available, status_text = unitypy_status()
    report = UnityAssetExportReport(
        path=str(target),
        file_name=target.name,
        output_dir=str(output_dir),
        unitypy_available=available,
        unitypy_error="" if available else status_text,
        export_textures=export_textures,
        export_sprites=export_sprites,
        export_meshes=export_meshes,
        max_bundle_size_mb=max_bundle_size_mb,
        max_images=max_images,
        max_meshes=max_meshes,
    )
    if not target.is_file():
        report.warnings.append(tr("report.export_zipmod_unity_previews.text_c5c84d23a1", value1=target))
        return report
    if not available:
        report.warnings.append(status_text)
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
    max_bytes = int(max_bundle_size_mb) * 1024 * 1024
    image_limit_reached = False
    mesh_limit_reached = False

    try:
        with zipfile.ZipFile(target, "r") as zf:
            for info in bundle_infos:
                if int(info.file_size) > max_bytes:
                    report.skipped_bundle_count += 1
                    report.skipped_count += 1
                    continue
                try:
                    raw = zf.read(info.filename)
                    env = _load_unity_env_from_bytes(raw)
                    objects = list(getattr(env, "objects", []))
                    report.analyzed_bundle_count += 1
                except Exception as exc:
                    report.skipped_bundle_count += 1
                    report.items.append(
                        UnityExportedAsset(
                            kind="bundle",
                            bundle_path=info.filename,
                            type_name="Bundle",
                            ok=False,
                            error=tr("report.export_zipmod_unity_previews.text_e2ae8e4e14", value1=exc),
                        )
                    )
                    report.failed_count += 1
                    continue

                for obj in objects:
                    type_name = _safe_type_name(obj)
                    should_image = (type_name == "Texture2D" and export_textures) or (type_name == "Sprite" and export_sprites)
                    should_mesh = type_name == "Mesh" and export_meshes
                    if not should_image and not should_mesh:
                        continue

                    if should_image and report.exported_image_count >= max_images:
                        image_limit_reached = True
                        continue
                    if should_mesh and report.exported_mesh_count >= max_meshes:
                        mesh_limit_reached = True
                        continue

                    item = UnityExportedAsset(
                        kind="image" if should_image else "mesh",
                        bundle_path=info.filename,
                        type_name=type_name,
                        path_id=_path_id_of(obj),
                    )
                    try:
                        data = obj.read()
                        item.name = _safe_obj_name(data)
                        stem = f"{type_name}_{item.name or item.path_id or 'asset'}"
                        subdir = output_dir / ("images" if should_image else "meshes") / _safe_filename(Path(info.filename).stem, "bundle")
                        if should_image:
                            output_path = _unique_path(subdir, stem, ".png")
                            item.width, item.height = _save_image_preview(data, output_path)
                            item.output_path = str(output_path)
                            report.exported_image_count += 1
                        else:
                            output_path = _unique_path(subdir, stem, ".obj")
                            item.vertex_count, item.triangle_count = _save_mesh_obj(data, output_path)
                            item.output_path = str(output_path)
                            report.exported_mesh_count += 1
                    except Exception as exc:
                        item.ok = False
                        item.error = str(exc)
                        report.failed_count += 1
                    report.items.append(item)
    except Exception as exc:
        report.warnings.append(tr("report.export_zipmod_unity_previews.text_f9dd77540b", value1=exc))

    if image_limit_reached:
        report.warnings.append(tr("report.export_zipmod_unity_previews.text_dba5009164", value1=max_images))
    if mesh_limit_reached:
        report.warnings.append(tr("report.export_zipmod_unity_previews.text_dfa1265e3a", value1=max_meshes))
    return report


# ---------------------------------------------------------------------------
# Stage 3: material/texture preview package
# ---------------------------------------------------------------------------
_MAIN_TEXTURE_KEYS = ("_MainTex", "_BaseMap", "_BaseColorMap", "_Diffuse", "_Albedo", "MainTex", "Diffuse")
_COLOR_KEYS = ("_Color", "_BaseColor", "_TintColor")


def _image_from_data(data):
    image = getattr(data, "image", None)
    if callable(image):
        image = image()
    return image


def _save_image_and_average(data, output_path: Path) -> tuple[int, int, Tuple[float, float, float]]:
    image = _image_from_data(data)
    if image is None:
        raise ValueError(tr("report.save_image_preview.text_e563eb5483"))
    width, height = 0, 0
    try:
        width, height = int(getattr(image, "width", 0) or 0), int(getattr(image, "height", 0) or 0)
    except Exception:
        pass
    output_path.parent.mkdir(parents=True, exist_ok=True)
    image.save(str(output_path))
    color = (0.72, 0.74, 0.80)
    try:
        sample = image.convert("RGB")
        sample.thumbnail((32, 32))
        pixels = list(sample.getdata())
        if pixels:
            r = sum(p[0] for p in pixels) / (255.0 * len(pixels))
            g = sum(p[1] for p in pixels) / (255.0 * len(pixels))
            b = sum(p[2] for p in pixels) / (255.0 * len(pixels))
            color = (max(0.02, min(1.0, r)), max(0.02, min(1.0, g)), max(0.02, min(1.0, b)))
    except Exception:
        pass
    return width, height, color


def _kv_key_value(item):
    """Return (key, value) from Unity key/value shapes used by UnityPy."""
    key = ""
    value = None
    try:
        key = str(getattr(item, "key", "") or getattr(item, "Key", ""))
        value = getattr(item, "value", None)
        if value is None:
            value = getattr(item, "Value", None)
    except Exception:
        pass
    if not key and isinstance(item, (tuple, list)) and len(item) >= 2:
        key = str(item[0])
        value = item[1]
    return key, value


def _iter_saved_property_list(saved, attr_name: str):
    try:
        raw = getattr(saved, attr_name, None) if saved else None
    except Exception:
        raw = None
    if raw is None:
        return []
    try:
        return list(raw)
    except Exception:
        return []


def _color_from_value(value) -> Tuple[float, float, float] | None:
    if value is None:
        return None
    for names in (("r", "g", "b"), ("R", "G", "B")):
        try:
            return (float(getattr(value, names[0])), float(getattr(value, names[1])), float(getattr(value, names[2])))
        except Exception:
            pass
    try:
        vals = list(value)
        if len(vals) >= 3:
            return (float(vals[0]), float(vals[1]), float(vals[2]))
    except Exception:
        pass
    return None


def _material_diffuse_color(material_data) -> Tuple[float, float, float] | None:
    try:
        saved = getattr(material_data, "m_SavedProperties", None)
    except Exception:
        saved = None
    colors = _iter_saved_property_list(saved, "m_Colors")
    first = None
    for item in colors:
        key, value = _kv_key_value(item)
        color = _color_from_value(value)
        if color and first is None:
            first = color
        if color and key in _COLOR_KEYS:
            return tuple(max(0.0, min(1.0, c)) for c in color)  # type: ignore[return-value]
    if first:
        return tuple(max(0.0, min(1.0, c)) for c in first)  # type: ignore[return-value]
    return None


def _ptr_path_id(ptr) -> str:
    if ptr is None:
        return ""
    for attr in ("path_id", "m_PathID", "pathID"):
        try:
            value = getattr(ptr, attr, None)
            if value not in (None, 0, "0"):
                return str(value)
        except Exception:
            pass
    return ""


def _read_texture_from_ptr(ptr):
    if ptr is None:
        return None
    for method in ("read", "resolve"):
        try:
            fn = getattr(ptr, method, None)
            if callable(fn):
                data = fn()
                if data is not None:
                    return data
        except Exception:
            pass
    return None


def _material_texture_candidates(material_data, textures_by_path_id: Dict[str, object]) -> list[tuple[str, object | None]]:
    try:
        saved = getattr(material_data, "m_SavedProperties", None)
    except Exception:
        saved = None
    tex_envs = _iter_saved_property_list(saved, "m_TexEnvs")
    candidates: list[tuple[str, object | None]] = []
    for item in tex_envs:
        key, value = _kv_key_value(item)
        texture_ptr = None
        try:
            texture_ptr = getattr(value, "m_Texture", None)
        except Exception:
            texture_ptr = None
        pid = _ptr_path_id(texture_ptr)
        data = textures_by_path_id.get(pid) if pid else None
        if data is None:
            data = _read_texture_from_ptr(texture_ptr)
        if data is not None:
            candidates.append((key, data))
    # Prefer main/diffuse/base textures.
    def score(item):
        key = item[0]
        for idx, known in enumerate(_MAIN_TEXTURE_KEYS):
            if known.lower() in str(key).lower():
                return idx
        return len(_MAIN_TEXTURE_KEYS) + 1
    candidates.sort(key=score)
    return candidates


def _write_mtl(path: Path, material_name: str, diffuse: Tuple[float, float, float] | None = None, texture_path: Path | None = None) -> None:
    material_name = _safe_filename(material_name, "koi_material")
    diffuse = diffuse or (0.72, 0.74, 0.80)
    lines = [
        "# Generated by OnionProtocol material preview exporter",
        f"newmtl {material_name}",
        f"Kd {diffuse[0]:.6f} {diffuse[1]:.6f} {diffuse[2]:.6f}",
        "Ka 0.000000 0.000000 0.000000",
        "Ks 0.120000 0.120000 0.120000",
        "Ns 16.000000",
        "d 1.000000",
        "illum 2",
    ]
    if texture_path:
        try:
            rel = texture_path.relative_to(path.parent).as_posix()
        except Exception:
            rel = texture_path.as_posix()
        lines.append(f"map_Kd {rel}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _inject_obj_material(obj_path: Path, mtl_path: Path, material_name: str) -> None:
    """Add mtllib/usemtl to an exported OBJ for preview/external DCC use."""
    try:
        text = obj_path.read_text(encoding="utf-8", errors="replace")
        rel_mtl = mtl_path.name
        material_name = _safe_filename(material_name, "koi_material")
        lines = text.splitlines()
        # Avoid duplicate injection if the file already has material declarations.
        has_mtllib = any(line.startswith("mtllib ") for line in lines[:20])
        has_usemtl = any(line.startswith("usemtl ") for line in lines[:80])
        prefix = []
        if not has_mtllib:
            prefix.append(f"mtllib {rel_mtl}")
        if not has_usemtl:
            # Put usemtl before the first face if possible.
            out = []
            inserted = False
            for line in lines:
                if not inserted and line.startswith("f "):
                    out.append(f"usemtl {material_name}")
                    inserted = True
                out.append(line)
            if not inserted:
                prefix.append(f"usemtl {material_name}")
                out = lines
            lines = out
        if prefix:
            lines = prefix + lines
        obj_path.write_text("\n".join(lines) + "\n", encoding="utf-8", errors="replace")
    except Exception:
        pass


def _choose_material_for_mesh(mesh_name: str, material_infos: list[dict]) -> dict | None:
    if not material_infos:
        return None
    key = _safe_filename(mesh_name, "").lower()
    if key:
        for mat in material_infos:
            name = _safe_filename(str(mat.get("name", "")), "").lower()
            tex = _safe_filename(str(mat.get("texture_name", "")), "").lower()
            if name and (name in key or key in name):
                return mat
            if tex and (tex in key or key in tex):
                return mat
    return material_infos[0]


def export_zipmod_material_preview_package(
    path: Path,
    output_dir: Optional[Path] = None,
    *,
    max_bundle_size_mb: int = 256,
    max_textures: int = 120,
    max_materials: int = 80,
    max_meshes: int = 40,
) -> MaterialPreviewReport:
    """Export a read-only material preview package from Unity bundles in a zipmod.

    Stage 3 intentionally stops at preview artifacts: Texture PNGs, Material MTL
    files and Mesh OBJ files wired to a best-effort material.  It does not
    modify the source zipmod and it does not attempt game-accurate shaders.
    """
    target = Path(path)
    if output_dir is None:
        output_dir = target.parent / f"{target.stem}_koi_preview_cache"
    output_dir = Path(output_dir)
    available, status_text = unitypy_status()
    report = MaterialPreviewReport(
        path=str(target),
        file_name=target.name,
        output_dir=str(output_dir),
        unitypy_available=available,
        unitypy_error="" if available else status_text,
        max_bundle_size_mb=max_bundle_size_mb,
        max_materials=max_materials,
        max_textures=max_textures,
        max_meshes=max_meshes,
    )
    if not target.is_file():
        report.warnings.append(tr("report.export_zipmod_unity_previews.text_c5c84d23a1", value1=target))
        return report
    if not available:
        report.warnings.append(status_text)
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
    max_bytes = int(max_bundle_size_mb) * 1024 * 1024
    exported_textures = 0
    exported_materials = 0
    exported_meshes = 0

    try:
        with zipfile.ZipFile(target, "r") as zf:
            for info in bundle_infos:
                if int(info.file_size) > max_bytes:
                    report.skipped_bundle_count += 1
                    continue
                try:
                    raw = zf.read(info.filename)
                    env = _load_unity_env_from_bytes(raw)
                    objects = list(getattr(env, "objects", []))
                    report.analyzed_bundle_count += 1
                except Exception as exc:
                    report.failed_count += 1
                    report.items.append(MaterialPreviewAsset(kind="bundle", bundle_path=info.filename, type_name="Bundle", ok=False, error=str(exc)))
                    continue

                bundle_stem = _safe_filename(Path(info.filename).stem, "bundle")
                textures_by_path_id: Dict[str, object] = {}
                texture_exports_by_path_id: Dict[str, dict] = {}
                material_infos: list[dict] = []

                # First pass: export texture candidates so materials can link to them.
                for obj in objects:
                    if exported_textures >= max_textures:
                        break
                    if _safe_type_name(obj) != "Texture2D":
                        continue
                    try:
                        data = obj.read()
                        pid = _path_id_of(obj)
                        textures_by_path_id[pid] = data
                        name = _safe_obj_name(data) or pid or "Texture2D"
                        subdir = output_dir / "material_textures" / bundle_stem
                        out = _unique_path(subdir, f"Texture2D_{name}", ".png")
                        width, height, avg = _save_image_and_average(data, out)
                        exported_textures += 1
                        texture_exports_by_path_id[pid] = {"name": name, "path": out, "color": avg, "width": width, "height": height}
                        report.items.append(MaterialPreviewAsset(
                            kind="texture",
                            bundle_path=info.filename,
                            type_name="Texture2D",
                            name=name,
                            path_id=pid,
                            output_path=str(out),
                            diffuse_color=avg,
                            width=width,
                            height=height,
                        ))
                    except Exception as exc:
                        report.failed_count += 1
                        report.items.append(MaterialPreviewAsset(kind="texture", bundle_path=info.filename, type_name="Texture2D", path_id=_path_id_of(obj), ok=False, error=str(exc)))

                # Second pass: materials.  Try to find a main texture, fall back to material colour.
                for obj in objects:
                    if exported_materials >= max_materials:
                        break
                    if _safe_type_name(obj) != "Material":
                        continue
                    item = MaterialPreviewAsset(kind="material", bundle_path=info.filename, type_name="Material", path_id=_path_id_of(obj))
                    try:
                        data = obj.read()
                        mat_name = _safe_obj_name(data) or item.path_id or "Material"
                        item.name = mat_name
                        diffuse = _material_diffuse_color(data)
                        linked_texture: Path | None = None
                        linked_texture_name = ""
                        tex_candidates = _material_texture_candidates(data, textures_by_path_id)
                        if tex_candidates:
                            tex_key, tex_data = tex_candidates[0]
                            linked_texture_name = _safe_obj_name(tex_data) or tex_key or "Texture2D"
                            out = _unique_path(output_dir / "material_textures" / bundle_stem, f"{mat_name}_{linked_texture_name}", ".png")
                            width, height, avg = _save_image_and_average(tex_data, out)
                            linked_texture = out
                            item.width, item.height = width, height
                            if diffuse is None:
                                diffuse = avg
                        if diffuse is None:
                            diffuse = (0.72, 0.74, 0.80)
                        mtl_path = _unique_path(output_dir / "materials" / bundle_stem, f"{mat_name}", ".mtl")
                        _write_mtl(mtl_path, mat_name, diffuse, linked_texture)
                        item.output_path = str(mtl_path)
                        item.linked_texture_path = str(linked_texture or "")
                        item.material_name = _safe_filename(mat_name, "koi_material")
                        item.diffuse_color = diffuse
                        material_infos.append({"name": mat_name, "mtl_path": mtl_path, "texture_path": linked_texture, "texture_name": linked_texture_name, "diffuse": diffuse})
                        exported_materials += 1
                    except Exception as exc:
                        item.ok = False
                        item.error = str(exc)
                        report.failed_count += 1
                    report.items.append(item)

                # Third pass: Mesh OBJ.  Inject a best-effort MTL so external viewers and the built-in previewer get a colour hint.
                for obj in objects:
                    if exported_meshes >= max_meshes:
                        break
                    if _safe_type_name(obj) != "Mesh":
                        continue
                    item = MaterialPreviewAsset(kind="mesh", bundle_path=info.filename, type_name="Mesh", path_id=_path_id_of(obj))
                    try:
                        data = obj.read()
                        mesh_name = _safe_obj_name(data) or item.path_id or "Mesh"
                        item.name = mesh_name
                        out = _unique_path(output_dir / "meshes_material" / bundle_stem, f"Mesh_{mesh_name}", ".obj")
                        item.vertex_count, item.triangle_count = _save_mesh_obj(data, out)
                        chosen = _choose_material_for_mesh(mesh_name, material_infos)
                        if chosen:
                            mtl_src = Path(chosen["mtl_path"])
                            mtl_path = out.with_suffix(".mtl")
                            try:
                                mtl_text = mtl_src.read_text(encoding="utf-8", errors="replace")
                                # If the original MTL referenced a texture in another directory, copy/update the map path.
                                tex_path = chosen.get("texture_path")
                                if tex_path:
                                    tex_path = Path(tex_path)
                                    tex_target = out.parent / tex_path.name
                                    try:
                                        if tex_path.exists() and tex_path.resolve() != tex_target.resolve():
                                            tex_target.write_bytes(tex_path.read_bytes())
                                    except Exception:
                                        tex_target = tex_path
                                    material_name = _safe_filename(str(chosen.get("name") or "koi_material"), "koi_material")
                                    _write_mtl(mtl_path, material_name, chosen.get("diffuse"), tex_target)
                                else:
                                    mtl_path.write_text(mtl_text, encoding="utf-8", errors="replace")
                                _inject_obj_material(out, mtl_path, _safe_filename(str(chosen.get("name") or "koi_material"), "koi_material"))
                                item.linked_texture_path = str(chosen.get("texture_path") or "")
                                item.material_name = _safe_filename(str(chosen.get("name") or "koi_material"), "koi_material")
                                item.diffuse_color = chosen.get("diffuse")
                            except Exception:
                                pass
                        item.output_path = str(out)
                        exported_meshes += 1
                    except Exception as exc:
                        item.ok = False
                        item.error = str(exc)
                        report.failed_count += 1
                    report.items.append(item)
    except Exception as exc:
        report.warnings.append(tr("report.export_zipmod_material_preview_package.text_59b9eb23f9", value1=exc))

    report.exported_texture_count = exported_textures
    report.exported_material_count = exported_materials
    report.exported_mesh_count = exported_meshes
    if exported_materials == 0:
        report.warnings.append(tr("report.export_zipmod_material_preview_package.text_f525a38bc1"))
    if exported_meshes == 0:
        report.warnings.append(tr("report.export_zipmod_material_preview_package.text_74a613820f"))
    return report


def material_preview_report_to_json(report: MaterialPreviewReport) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2)


def save_material_preview_report(path: Path, report: MaterialPreviewReport) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(material_preview_report_to_json(report), encoding="utf-8")


def material_preview_report_to_text(report: MaterialPreviewReport) -> str:
    lines = [
        tr("report.material_preview_report_to_text.text_68780c12bd"),
        tr("report.material_preview_report_to_text.text_fdb2d62def", value1=report.file_name),
        tr("report.character_smart_preview_report_to_text.text_417c47a3fd", value1=report.path),
        tr("report.character_auto_preview_report_to_text.text_4f432b2f12", value1=report.output_dir or tr("report.scene_dependency_report_to_text.text_55a04b58cd")),
        f"UnityPy：{tr("report.material_preview_report_to_text.text_e91365cf9e") if report.unitypy_available else tr("report.material_preview_report_to_text.text_beff4a1cd1")}",
    ]
    if report.unitypy_error:
        lines.append(tr("report.material_preview_report_to_text.text_9f06f9e6f6", value1=report.unitypy_error))
    lines.extend([
        "",
        tr("report.material_preview_report_to_text.text_9d1ba46304"),
        tr("report.material_preview_report_to_text.text_ea85e8b58a", value1=report.bundle_count),
        tr("report.material_preview_report_to_text.text_c6a15bbbf9", value1=report.analyzed_bundle_count),
        tr("report.material_preview_report_to_text.text_9f6f84c81a", value1=report.skipped_bundle_count),
        tr("report.material_preview_report_to_text.text_dc9b9ae86b", value1=report.exported_texture_count),
        tr("report.material_preview_report_to_text.text_70e52285a6", value1=report.exported_material_count),
        tr("report.material_preview_report_to_text.text_40c681e57d", value1=report.exported_mesh_count),
        tr("report.material_preview_report_to_text.text_c633c6d3d0", value1=report.failed_count),
        "",
    ])
    if report.items:
        lines.append(tr("report.material_preview_report_to_text.text_53220d6c49"))
        for item in report.items[:160]:
            status = tr("report.material_preview_report_to_text.text_51991a5d11") if item.ok else tr("report.characterautopreviewreport.text_3e3c8068bb")
            extra = []
            if item.name:
                extra.append(f"name={item.name}")
            if item.material_name:
                extra.append(f"material={item.material_name}")
            if item.diffuse_color:
                extra.append("Kd=" + ",".join(f"{c:.2f}" for c in item.diffuse_color))
            if item.width or item.height:
                extra.append(f"{item.width}×{item.height}")
            if item.vertex_count:
                extra.append(f"vertices={item.vertex_count}")
            if item.triangle_count:
                extra.append(f"triangles={item.triangle_count}")
            if item.linked_texture_path:
                extra.append(f"texture={item.linked_texture_path}")
            if item.output_path:
                extra.append(f"out={item.output_path}")
            if item.error:
                extra.append(f"error={item.error}")
            lines.append(f"- {status} | {item.kind} | {item.type_name} | {item.path_id} | {item.bundle_path}" + (" | " + " | ".join(extra) if extra else ""))
        if len(report.items) > 160:
            lines.append(tr("report.material_preview_report_to_text.text_5094d01c2b", value1=len(report.items) - 160))
        lines.append("")
    if report.warnings:
        lines.append(tr("report.character_smart_preview_report_to_text.text_3857afe0ca"))
        lines.extend(f"- {item}" for item in report.warnings)
    return "\n".join(lines)

def unity_export_report_to_json(report: UnityAssetExportReport) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2)


def save_unity_export_report(path: Path, report: UnityAssetExportReport) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(unity_export_report_to_json(report), encoding="utf-8")


def unity_export_report_to_text(report: UnityAssetExportReport) -> str:
    lines = [
        tr("report.unity_export_report_to_text.text_77182c6027"),
        tr("report.material_preview_report_to_text.text_fdb2d62def", value1=report.file_name),
        tr("report.character_smart_preview_report_to_text.text_417c47a3fd", value1=report.path),
        tr("report.character_auto_preview_report_to_text.text_4f432b2f12", value1=report.output_dir or tr("report.scene_dependency_report_to_text.text_55a04b58cd")),
        f"UnityPy：{tr("report.material_preview_report_to_text.text_e91365cf9e") if report.unitypy_available else tr("report.material_preview_report_to_text.text_beff4a1cd1")}",
    ]
    if report.unitypy_error:
        lines.append(tr("report.material_preview_report_to_text.text_9f06f9e6f6", value1=report.unitypy_error))
    lines.extend([
        "",
        tr("report.unity_export_report_to_text.text_491da0d22b"),
        f"- Texture2D：{tr("report.scene_info_to_text.text_30160a21b9") if report.export_textures else tr("report.scene_info_to_text.text_8bf5c10ad9")}",
        f"- Sprite：{tr("report.scene_info_to_text.text_30160a21b9") if report.export_sprites else tr("report.scene_info_to_text.text_8bf5c10ad9")}",
        f"- Mesh OBJ：{tr("report.scene_info_to_text.text_30160a21b9") if report.export_meshes else tr("report.scene_info_to_text.text_8bf5c10ad9")}",
        tr("report.unity_export_report_to_text.text_ab731c320c", value1=report.max_images),
        tr("report.unity_export_report_to_text.text_1b5b07687b", value1=report.max_meshes),
        "",
        tr("report.material_preview_report_to_text.text_9d1ba46304"),
        tr("report.material_preview_report_to_text.text_ea85e8b58a", value1=report.bundle_count),
        tr("report.material_preview_report_to_text.text_c6a15bbbf9", value1=report.analyzed_bundle_count),
        tr("report.material_preview_report_to_text.text_9f6f84c81a", value1=report.skipped_bundle_count),
        tr("report.unity_export_report_to_text.text_ae843c5154", value1=report.exported_image_count),
        tr("report.unity_export_report_to_text.text_be976f16f2", value1=report.exported_mesh_count),
        tr("report.material_preview_report_to_text.text_c633c6d3d0", value1=report.failed_count),
        "",
    ])
    if report.items:
        lines.append(tr("report.material_preview_report_to_text.text_53220d6c49"))
        for item in report.items[:120]:
            status = tr("report.material_preview_report_to_text.text_51991a5d11") if item.ok else tr("report.characterautopreviewreport.text_3e3c8068bb")
            extra = []
            if item.name:
                extra.append(f"name={item.name}")
            if item.width or item.height:
                extra.append(f"{item.width}×{item.height}")
            if item.vertex_count:
                extra.append(f"vertices={item.vertex_count}")
            if item.triangle_count:
                extra.append(f"triangles={item.triangle_count}")
            if item.output_path:
                extra.append(f"out={item.output_path}")
            if item.error:
                extra.append(f"error={item.error}")
            suffix = " | " + " | ".join(extra) if extra else ""
            lines.append(f"- {status} | {item.kind} | {item.type_name} | {item.path_id} | {item.bundle_path}{suffix}")
        if len(report.items) > 120:
            lines.append(tr("report.material_preview_report_to_text.text_5094d01c2b", value1=len(report.items) - 120))
        lines.append("")
    if report.warnings:
        lines.append(tr("report.character_smart_preview_report_to_text.text_3857afe0ca"))
        for warning in report.warnings:
            lines.append(f"- {warning}")
    return "\n".join(lines)
