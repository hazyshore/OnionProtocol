from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


_TEXTURE_SLOT_ROLES: tuple[tuple[str, str], ...] = (
    ("main", "_maintex"),
    ("main", "_maintex02"),
    ("main", "map_kd"),
    ("alpha", "_alphamask"),
    ("alpha", "map_d"),
    ("color_mask", "_colormask"),
    ("color_mask", "_colormask02"),
    ("detail", "_detailmask"),
    ("line", "_linemask"),
    ("normal", "_bumpmap"),
    ("normal", "_normalmap"),
    ("normal", "bump"),
    ("specular", "_specglossmap"),
    ("specular", "map_ks"),
    ("emission", "_emissionmap"),
)


@dataclass
class ParsedMtlMaterial:
    name: str = ""
    colors: dict[str, tuple[float, ...]] = field(default_factory=dict)
    floats: dict[str, float] = field(default_factory=dict)
    textures: dict[str, dict[str, Any]] = field(default_factory=dict)


def load_material_profile_for_obj(
    obj_path: str | Path,
    mtllib: str = "",
    material_name: str = "",
    *,
    fallback_texture_name: str = "",
    fallback_texture_path: str = "",
    fallback_diffuse: tuple[float, float, float] | None = None,
) -> dict[str, Any]:
    """Build a compact MaterialEditor-style profile for preview use.

    The profile is intentionally our own schema. It borrows the useful material
    categories from in-game editors (shader, render queue, float, color,
    texture, keyword) without depending on their implementation.
    """

    obj = Path(obj_path)
    sidecar = _load_sidecar(obj, mtllib)
    mtl_path = _resolve_mtl_path(obj, mtllib)
    mtl = _read_mtl_material(mtl_path, material_name) if mtl_path else ParsedMtlMaterial(name=material_name)

    colors: dict[str, list[float]] = {}
    floats: dict[str, float] = {}
    textures: dict[str, dict[str, Any]] = {}
    keywords: dict[str, bool] = {}

    if fallback_diffuse is not None:
        colors["_Color"] = _rgba_list((*fallback_diffuse, 1.0))
    for key, value in mtl.colors.items():
        colors[key] = _rgba_list(value)
    for key, value in mtl.floats.items():
        floats[key] = float(value)
    for key, value in mtl.textures.items():
        textures[key] = dict(value)

    if fallback_texture_name and "_MainTex" not in textures:
        textures["_MainTex"] = {
            "name": fallback_texture_name,
            "path": fallback_texture_path,
            "role": _texture_role("_MainTex"),
            "source": "obj_mtl",
        }

    sidecar_slots = _sidecar_texture_slots(sidecar)
    for prop in sidecar_slots:
        textures.setdefault(
            prop,
            {
                "name": "",
                "path": "",
                "role": _texture_role(prop),
                "source": "kkshader_sidecar",
            },
        )

    raw_keywords = sidecar.get("shader_keywords") or sidecar.get("keywords") or []
    if isinstance(raw_keywords, str):
        raw_keywords = [item for item in raw_keywords.replace(";", " ").split() if item]
    if isinstance(raw_keywords, Iterable):
        for keyword in raw_keywords:
            name = str(keyword or "").strip()
            if name:
                keywords[name] = True

    shader_name = str(sidecar.get("shader_name") or sidecar.get("shader") or "")
    render_queue = _safe_int_or_none(sidecar.get("render_queue") or sidecar.get("renderQueue"))
    alpha_mode = _infer_alpha_mode(sidecar, shader_name, render_queue, textures, floats)
    preview_settings = _preview_settings(sidecar, alpha_mode, floats)
    floats.setdefault("_Opacity", preview_settings["opacity"])

    profile = {
        "schema": "onion-koi-material-profile-v1",
        "material_name": str(sidecar.get("material_name") or material_name or mtl.name or ""),
        "shader_name": shader_name,
        "render_queue": render_queue,
        "family": str(sidecar.get("family") or ""),
        "alpha_mode": alpha_mode,
        "opacity": preview_settings["opacity"],
        "ambient": preview_settings["ambient"],
        "diffuse": preview_settings["diffuse"],
        "specular": preview_settings["specular"],
        "specular_power": preview_settings["specular_power"],
        "roughness": preview_settings["roughness"],
        "detail_strength": preview_settings["detail_strength"],
        "line_strength": preview_settings["line_strength"],
        "properties": {
            "colors": colors,
            "floats": floats,
            "keywords": keywords,
            "textures": textures,
        },
        "texture_slots": [
            {"property": prop, **value}
            for prop, value in sorted(textures.items(), key=lambda item: _texture_slot_sort_key(item[0]))
        ],
        "source": {
            "mtl": str(mtl_path) if mtl_path else "",
            "sidecar": str(_sidecar_path(obj, mtllib) or ""),
        },
    }
    return profile


def primary_texture_from_profile(profile: dict[str, Any]) -> tuple[str, str]:
    for slot in profile.get("texture_slots") or []:
        if not isinstance(slot, dict):
            continue
        if slot.get("role") == "main" and (slot.get("path") or slot.get("name")):
            return str(slot.get("name") or ""), str(slot.get("path") or "")
    for slot in profile.get("texture_slots") or []:
        if not isinstance(slot, dict):
            continue
        if slot.get("path") or slot.get("name"):
            return str(slot.get("name") or ""), str(slot.get("path") or "")
    return "", ""


def _resolve_mtl_path(obj_path: Path, mtllib: str) -> Path | None:
    if not mtllib:
        return None
    candidate = (obj_path.parent / str(mtllib).strip().strip('"')).resolve()
    return candidate if candidate.exists() and candidate.is_file() else None


def _sidecar_path(obj_path: Path, mtllib: str) -> Path | None:
    candidates = [obj_path.with_suffix(".kkshader.json")]
    mtl_path = _resolve_mtl_path(obj_path, mtllib)
    if mtl_path:
        candidates.append(mtl_path.with_suffix(".kkshader.json"))
    for candidate in candidates:
        try:
            if candidate.exists() and candidate.is_file():
                return candidate
        except Exception:
            continue
    return None


def _load_sidecar(obj_path: Path, mtllib: str) -> dict[str, Any]:
    path = _sidecar_path(obj_path, mtllib)
    if path is None:
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _read_mtl_material(path: Path | None, material_name: str = "") -> ParsedMtlMaterial:
    if path is None or not path.exists():
        return ParsedMtlMaterial(name=material_name)
    materials: dict[str, ParsedMtlMaterial] = {}
    current = ""
    try:
        for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if not parts:
                continue
            key = parts[0]
            key_lower = key.lower()
            if key_lower == "newmtl":
                current = line.split(maxsplit=1)[1].strip() if len(parts) > 1 else ""
                materials.setdefault(current, ParsedMtlMaterial(name=current))
                continue
            target = materials.setdefault(current, ParsedMtlMaterial(name=current))
            if key_lower in {"kd", "ka", "ks", "ke"}:
                color = _float_tuple(parts[1:])
                if color:
                    target.colors[_mtl_color_property(key_lower)] = color
            elif key_lower in {"d", "tr", "ns", "ni", "illum"}:
                value = _safe_float(parts[1] if len(parts) > 1 else "")
                if value is not None:
                    target.floats[_mtl_float_property(key_lower)] = value
            elif key_lower.startswith("map_") or key_lower == "bump":
                texture = _parse_mtl_texture(parts[1:])
                if texture:
                    prop = _mtl_texture_property(key_lower)
                    texture["path"] = _resolve_texture(path.parent, str(texture.get("name") or ""))
                    texture["role"] = _texture_role(prop)
                    texture["source"] = "mtl"
                    target.textures[prop] = texture
    except Exception:
        return ParsedMtlMaterial(name=material_name)

    if material_name and material_name in materials:
        return materials[material_name]
    for material in materials.values():
        return material
    return ParsedMtlMaterial(name=material_name)


def _parse_mtl_texture(parts: list[str]) -> dict[str, Any]:
    if not parts:
        return {}
    offset: list[float] | None = None
    scale: list[float] | None = None
    tokens = list(parts)
    index = 0
    while index < len(tokens):
        token = tokens[index].lower()
        if token == "-o" and index + 2 < len(tokens):
            offset = [_safe_float(tokens[index + 1]) or 0.0, _safe_float(tokens[index + 2]) or 0.0]
            index += 3
            continue
        if token == "-s" and index + 2 < len(tokens):
            scale = [_safe_float(tokens[index + 1]) or 1.0, _safe_float(tokens[index + 2]) or 1.0]
            index += 3
            continue
        index += 1
    name = tokens[-1].strip().strip('"')
    result: dict[str, Any] = {"name": name}
    if offset is not None:
        result["offset"] = offset
    if scale is not None:
        result["scale"] = scale
    return result


def _resolve_texture(directory: Path, name: str) -> str:
    cleaned = str(name or "").strip().strip('"')
    if not cleaned:
        return ""
    texture = Path(cleaned)
    candidates = [texture] if texture.is_absolute() else [directory / texture]
    for candidate in candidates:
        try:
            if candidate.exists() and candidate.is_file():
                return str(candidate.resolve())
        except Exception:
            continue
    return ""


def _sidecar_texture_slots(sidecar: dict[str, Any]) -> list[str]:
    out: list[str] = []
    raw = sidecar.get("texture_slots") or []
    if isinstance(raw, dict):
        raw = raw.keys()
    if isinstance(raw, Iterable) and not isinstance(raw, (str, bytes)):
        for item in raw:
            if isinstance(item, dict):
                prop = item.get("property") or item.get("name")
            else:
                prop = item
            prop = str(prop or "").strip()
            if prop and prop not in out:
                out.append(prop)
    return out


def _infer_alpha_mode(
    sidecar: dict[str, Any],
    shader_name: str,
    render_queue: int | None,
    textures: dict[str, dict[str, Any]],
    floats: dict[str, float],
) -> str:
    explicit = str(sidecar.get("alpha_mode") or "").lower()
    if explicit in {"opaque", "blend", "cutout"}:
        return explicit
    text = " ".join(
        str(value or "").lower()
        for value in (
            shader_name,
            " ".join(textures),
            " ".join(str(item.get("name") or "") for item in textures.values()),
        )
    )
    if render_queue is not None and render_queue >= 3000:
        return "blend"
    if "_AlphaMask" in textures or "alphamask" in text or "cutout" in text:
        return "cutout"
    if any(token in text for token in ("transparent", "alpha", "blend")):
        return "blend"
    opacity = floats.get("_Opacity")
    if opacity is not None and opacity < 0.985:
        return "blend"
    return "opaque"


def _preview_settings(sidecar: dict[str, Any], alpha_mode: str, floats: dict[str, float]) -> dict[str, float]:
    opacity = _float_from(sidecar, "opacity", floats.get("_Opacity", 1.0))
    if "_Transparency" in floats:
        opacity = 1.0 - max(0.0, min(1.0, floats["_Transparency"]))
    if alpha_mode == "blend":
        opacity = min(opacity, 0.74)
    elif alpha_mode == "cutout":
        opacity = min(opacity, 0.92)
    return {
        "opacity": max(0.05, min(1.0, opacity)),
        "ambient": _float_from(sidecar, "ambient", 0.36),
        "diffuse": _float_from(sidecar, "diffuse", 0.86),
        "specular": _float_from(sidecar, "specular", 0.14),
        "specular_power": _float_from(sidecar, "specular_power", floats.get("_SpecularPower", 24.0)),
        "roughness": _float_from(sidecar, "roughness", 0.80),
        "detail_strength": _float_from(sidecar, "detail_strength", 0.0),
        "line_strength": _float_from(sidecar, "line_strength", 0.0),
    }


def _texture_slot_sort_key(prop: str) -> tuple[int, str]:
    role = _texture_role(prop)
    role_order = {
        "main": 0,
        "color_mask": 1,
        "detail": 2,
        "line": 3,
        "alpha": 4,
        "normal": 5,
        "specular": 6,
        "emission": 7,
    }
    return role_order.get(role, 99), str(prop or "").lower()


def _texture_role(prop: str) -> str:
    lower = str(prop or "").lower()
    for role, token in _TEXTURE_SLOT_ROLES:
        if token in lower:
            return role
    return "texture"


def _mtl_color_property(key: str) -> str:
    return {"kd": "_Color", "ka": "_AmbientColor", "ks": "_SpecColor", "ke": "_EmissionColor"}.get(key, f"_{key}")


def _mtl_float_property(key: str) -> str:
    return {"d": "_Opacity", "tr": "_Transparency", "ns": "_SpecularPower", "ni": "_OpticalDensity", "illum": "_Illumination"}.get(key, f"_{key}")


def _mtl_texture_property(key: str) -> str:
    return {
        "map_kd": "_MainTex",
        "map_ka": "_AmbientTex",
        "map_ks": "_SpecGlossMap",
        "map_ke": "_EmissionMap",
        "map_d": "_AlphaMask",
        "map_bump": "_BumpMap",
        "bump": "_BumpMap",
    }.get(key, f"_{key}")


def _float_tuple(values: list[str]) -> tuple[float, ...]:
    out: list[float] = []
    for raw in values[:4]:
        value = _safe_float(raw)
        if value is None:
            break
        out.append(max(0.0, min(1.0, value)))
    return tuple(out)


def _rgba_list(values: tuple[float, ...]) -> list[float]:
    source = list(values[:4])
    while len(source) < 4:
        source.append(1.0)
    return [float(max(0.0, min(1.0, value))) for value in source[:4]]


def _float_from(data: dict[str, Any], key: str, default: float) -> float:
    value = _safe_float(data.get(key))
    return float(default if value is None else value)


def _safe_float(value: Any) -> float | None:
    try:
        return float(str(value).strip())
    except Exception:
        return None


def _safe_int_or_none(value: Any) -> int | None:
    try:
        text = str(value).strip()
        return int(text) if text else None
    except Exception:
        return None
