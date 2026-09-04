from __future__ import annotations

"""KKEx/MaterialEditor inspection helpers for KK/KKS character cards.

The card reader owns the PNG and block framing.  This module deliberately sits
above it and only interprets KKEx plugin payloads, keeping unknown plugin data
available for round-tripping by :class:`KoiCharacterData`.
"""

import base64
import copy
import json
import re
import struct
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping

try:  # pragma: no cover - dependency availability is tested by callers
    import msgpack  # type: ignore
except Exception:  # pragma: no cover
    msgpack = None  # type: ignore

from .errors import KoiLoaderError, SafeWriteError
from app.i18n import tr


MATERIAL_EDITOR_ID = "com.deathweasel.bepinex.materialeditor"
KSOX_ID = "KSOX"
RISK_PLUGIN_IDS = ("KSOX", "KCOX", "madevil.kk.ca")
KSOX_V1_TEXTURE_SLOTS = (
    "Unknown",
    "BodyOver",
    "FaceOver",
    "BodyUnder",
    "FaceUnder",
    "EyeUnder",
    "EyeOver",
)
_KSOX_V2_TEXTURE_KEY = re.compile(r"^_TextureID_(\d+)$")
IMAGE_FORMATS = {"PNG", "WEBP", "JPG"}
REPLACEABLE_FORMATS = {"PNG", "WEBP"}


def _require_msgpack() -> Any:
    if msgpack is None:
        raise KoiLoaderError(tr("card_editor.kkex.missing_msgpack"))
    return msgpack


def _unpack(value: Any) -> Any:
    if isinstance(value, (bytes, bytearray)):
        try:
            return _require_msgpack().unpackb(bytes(value), raw=False, strict_map_key=False)
        except Exception:
            return None
    return value


def _pack(value: Any) -> bytes:
    return _require_msgpack().packb(value, use_single_float=True, use_bin_type=True)


def _plugin_payload(value: Any) -> tuple[Any, Any]:
    if isinstance(value, (list, tuple)) and len(value) >= 2:
        return value[0], value[1]
    if isinstance(value, dict):
        if "data" in value:
            return value.get("version"), value.get("data")
        return value.get("version"), value
    return None, value


def _text(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value) if value is not None else ""


def _fmt_size(size: int) -> str:
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.2f} MB"
    if size >= 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size} B"


def detect_image_format(data: bytes | bytearray | None) -> str:
    raw = bytes(data or b"")
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "WEBP"
    if raw.startswith(b"\xff\xd8\xff"):
        return "JPG"
    return "BIN"


def image_dimensions(data: bytes | bytearray | None, image_format: str | None = None) -> tuple[int, int]:
    raw = bytes(data or b"")
    fmt = image_format or detect_image_format(raw)
    if fmt == "PNG" and len(raw) >= 24:
        return struct.unpack(">II", raw[16:24])
    if fmt == "WEBP" and len(raw) >= 30:
        subtype = raw[12:16]
        if subtype == b"VP8X" and len(raw) >= 30:
            width = 1 + int.from_bytes(raw[24:27], "little")
            height = 1 + int.from_bytes(raw[27:30], "little")
            return width, height
        if subtype == b"VP8 " and len(raw) >= 30:
            marker = raw.find(b"\x9d\x01\x2a", 20, 40)
            if marker >= 0 and marker + 7 <= len(raw):
                return struct.unpack("<HH", raw[marker + 3:marker + 7])
        if subtype == b"VP8L" and len(raw) >= 25 and raw[20] == 0x2F:
            bits = int.from_bytes(raw[21:25], "little")
            return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    return 0, 0


def _find_png_end(data: bytes, start: int) -> int | None:
    if data[start:start + 8] != b"\x89PNG\r\n\x1a\n":
        return None
    pos = start + 8
    while pos + 12 <= len(data):
        length = int.from_bytes(data[pos:pos + 4], "big")
        end = pos + 12 + length
        if end > len(data):
            return None
        if data[pos + 4:pos + 8] == b"IEND":
            return end
        pos = end
    return None


@dataclass
class EmbeddedImage:
    source: str
    index: int
    data: bytes
    image_format: str
    width: int = 0
    height: int = 0
    offset: int = 0

    @property
    def size(self) -> int:
        return len(self.data)


@dataclass
class MaterialTexture:
    tex_id: Any
    data: bytes
    image_format: str
    width: int
    height: int
    usage_count: int = 0
    risk_plugins: tuple[str, ...] = ()
    # MaterialEditor properties that reference this texture.  Keeping these
    # names lets the UI choose an appropriate preview without changing the
    # bytes stored in the card.
    properties: tuple[str, ...] = ()
    materials: tuple[str, ...] = ()

    @property
    def tex_id_text(self) -> str:
        return _text(self.tex_id)

    @property
    def size(self) -> int:
        return len(self.data)

    @property
    def replaceable(self) -> bool:
        return self.image_format in REPLACEABLE_FORMATS and not self.risk_plugins


@dataclass
class MaterialTextureReplacement:
    tex_id: Any
    replacement_bytes: bytes
    original_bytes: bytes = b""


@dataclass
class KSOXTexture:
    texture_key: str
    tex_id: Any
    data: bytes
    image_format: str
    width: int
    height: int
    version: str = ""
    usage_count: int = 0
    usage_slots: tuple[str, ...] = ()
    risk_plugins: tuple[str, ...] = ()

    @property
    def tex_id_text(self) -> str:
        return _text(self.tex_id)

    @property
    def size(self) -> int:
        return len(self.data)

    @property
    def replaceable(self) -> bool:
        return self.image_format in REPLACEABLE_FORMATS and not self.risk_plugins


@dataclass
class KSOXTextureReplacement:
    texture_key: str
    replacement_bytes: bytes
    original_bytes: bytes = b""


@dataclass
class KKExPlugin:
    name: str
    version: Any = None
    keys: list[str] = field(default_factory=list)
    raw_size: int = 0
    parsed: bool = True
    error: str = ""
    preview_lines: list[str] = field(default_factory=list)
    value: Any = None

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "keys": self.keys,
            "key_count": len(self.keys),
            "raw_size": self.raw_size,
            "raw_size_human": _fmt_size(self.raw_size),
            "parsed": self.parsed,
            "error": self.error,
            "preview_lines": list(self.preview_lines),
        }


@dataclass
class KKExAnalysis:
    version: str = ""
    raw_bytes: bytes = b""
    plugins: list[KKExPlugin] = field(default_factory=list)
    textures: list[MaterialTexture] = field(default_factory=list)
    ksox_textures: list[KSOXTexture] = field(default_factory=list)
    embedded_images: list[EmbeddedImage] = field(default_factory=list)
    uar_entries: list[dict[str, Any]] = field(default_factory=list)
    migration_mods: list[dict[str, Any]] = field(default_factory=list)
    madevil_resolution: list[dict[str, Any]] = field(default_factory=list)
    plugin_list_tool: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def has_kkex(self) -> bool:
        return bool(self.raw_bytes or self.plugins)

    @property
    def material_editor_present(self) -> bool:
        return any(item.name == MATERIAL_EDITOR_ID and item.parsed for item in self.plugins)

    @property
    def ksox_present(self) -> bool:
        return any(item.name == KSOX_ID and item.parsed for item in self.plugins)

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "raw_size": len(self.raw_bytes),
            "raw_size_human": _fmt_size(len(self.raw_bytes)),
            "plugin_count": len(self.plugins),
            "plugins": [item.to_jsonable() for item in self.plugins],
            "textures": [
                {
                    "tex_id": item.tex_id_text,
                    "format": item.image_format,
                    "width": item.width,
                    "height": item.height,
                    "size": item.size,
                    "size_human": _fmt_size(item.size),
                    "usage_count": item.usage_count,
                    "risk_plugins": list(item.risk_plugins),
                    "replaceable": item.replaceable,
                }
                for item in self.textures
            ],
            "ksox_textures": [
                {
                    "texture_key": item.texture_key,
                    "tex_id": item.tex_id_text,
                    "version": item.version,
                    "format": item.image_format,
                    "width": item.width,
                    "height": item.height,
                    "size": item.size,
                    "size_human": _fmt_size(item.size),
                    "usage_count": item.usage_count,
                    "usage_slots": list(item.usage_slots),
                    "risk_plugins": list(item.risk_plugins),
                    "replaceable": item.replaceable,
                }
                for item in self.ksox_textures
            ],
            "embedded_images": [
                {
                    "source": item.source,
                    "index": item.index,
                    "format": item.image_format,
                    "width": item.width,
                    "height": item.height,
                    "size": item.size,
                    "offset": item.offset,
                }
                for item in self.embedded_images
            ],
            "uar_entries": self.uar_entries,
            "migration_mods": self.migration_mods,
            "madevil_resolution": self.madevil_resolution,
            "plugin_list_tool": self.plugin_list_tool,
            "warnings": list(self.warnings),
        }

    def to_json(self) -> str:
        return json.dumps(self.to_jsonable(), ensure_ascii=False, indent=2, default=_json_default)


@dataclass
class TextureWriteReport:
    replaced: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _json_default(value: Any) -> Any:
    if isinstance(value, bytes):
        return {"__type__": "bytes", "length": len(value), "base64": base64.b64encode(value[:256]).decode("ascii")}
    return _text(value)


def _safe_unpack(value: Any) -> Any:
    decoded = _unpack(value)
    return decoded if decoded is not None else value


def _walk_values(value: Any, *, limit: int = 5000) -> Iterable[Any]:
    stack = [value]
    seen = 0
    while stack and seen < limit:
        current = stack.pop()
        seen += 1
        yield current
        if isinstance(current, dict):
            stack.extend(current.values())
        elif isinstance(current, (list, tuple, set)):
            stack.extend(current)
        elif isinstance(current, (bytes, bytearray)):
            nested = _unpack(current)
            if nested is not None and nested is not current:
                stack.append(nested)


def _contains_bytes(value: Any, target: bytes) -> bool:
    return any(isinstance(item, (bytes, bytearray)) and bytes(item) == target for item in _walk_values(value))


def _mod_refs(kkex: Mapping[Any, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    uar_entries: list[dict[str, Any]] = []
    migration_mods: list[dict[str, Any]] = []
    madevil_resolution: list[dict[str, Any]] = []
    plugin_list: list[dict[str, Any]] = []

    _version, uar_data = _plugin_payload(kkex.get("com.bepis.sideloader.universalautoresolver"))
    info = uar_data.get("info") if isinstance(uar_data, dict) else None
    if isinstance(info, list):
        for index, item in enumerate(info):
            row = _safe_unpack(item)
            if isinstance(row, dict):
                uar_entries.append({"index": index, **{_text(k): _json_default(v) if isinstance(v, bytes) else v for k, v in row.items()}})

    _version, migration_data = _plugin_payload(kkex.get("MigrationHelper"))
    migration_info = _safe_unpack(migration_data.get("Info")) if isinstance(migration_data, dict) else None
    if isinstance(migration_info, dict):
        migration_mods = [{"mod": _text(key), "version": value} for key, value in migration_info.items()]

    _version, madevil_data = _plugin_payload(kkex.get("madevil.kk.ca"))
    resolution = _safe_unpack(madevil_data.get("ResolutionInfoExtdata")) if isinstance(madevil_data, dict) else None
    if isinstance(resolution, dict):
        for key, row in resolution.items():
            if isinstance(row, dict):
                madevil_resolution.append({"index": key, **{_text(k): _json_default(v) if isinstance(v, bytes) else v for k, v in row.items()}})

    _version, plt_data = _plugin_payload(kkex.get("PluginListTool"))
    rows = plt_data.get("PluginList") if isinstance(plt_data, dict) else None
    if isinstance(rows, list):
        plugin_list.extend(row for row in rows if isinstance(row, dict))
    return uar_entries, migration_mods, madevil_resolution, plugin_list


def _material_textures(kkex: Mapping[Any, Any]) -> tuple[list[MaterialTexture], str | None, list[str]]:
    value = kkex.get(MATERIAL_EDITOR_ID)
    if value is None:
        return [], None, []
    version, data = _plugin_payload(value)
    if not isinstance(data, dict):
        return [], _text(version), [tr("card_editor.kkex.material_not_dict")]
    tex_blob = data.get("TextureDictionary")
    tex_dict = _unpack(tex_blob)
    if not isinstance(tex_dict, dict):
        return [], _text(version), [tr("card_editor.kkex.texture_dict_invalid")]
    usage: dict[Any, int] = {}
    usage_properties: dict[Any, set[str]] = {}
    usage_materials: dict[Any, set[str]] = {}
    usage_blob = data.get("MaterialTexturePropertyList")
    usage_list = _unpack(usage_blob)
    if isinstance(usage_list, list):
        for row in usage_list:
            if isinstance(row, dict) and "TexID" in row:
                key = row.get("TexID")
                usage[key] = usage.get(key, 0) + 1
                property_name = row.get("Property")
                material_name = row.get("MaterialName")
                if property_name:
                    usage_properties.setdefault(key, set()).add(_text(property_name))
                if material_name:
                    usage_materials.setdefault(key, set()).add(_text(material_name))
    risks: dict[Any, list[str]] = {}
    for plugin_name in RISK_PLUGIN_IDS:
        _version, plugin_data = _plugin_payload(kkex.get(plugin_name))
        for tex_id, raw in tex_dict.items():
            if isinstance(raw, (bytes, bytearray)) and _contains_bytes(plugin_data, bytes(raw)):
                risks.setdefault(tex_id, []).append(plugin_name)
    textures: list[MaterialTexture] = []
    for tex_id, raw in tex_dict.items():
        if not isinstance(raw, (bytes, bytearray)):
            continue
        data_bytes = bytes(raw)
        fmt = detect_image_format(data_bytes)
        width, height = image_dimensions(data_bytes, fmt)
        textures.append(MaterialTexture(
            tex_id,
            data_bytes,
            fmt,
            width,
            height,
            usage.get(tex_id, 0),
            tuple(risks.get(tex_id, ())),
            tuple(sorted(usage_properties.get(tex_id, set()))),
            tuple(sorted(usage_materials.get(tex_id, set()))),
        ))
    return textures, _text(version), []


def _ksox_lookup_references(value: Any) -> tuple[dict[int, int], dict[int, list[str]]]:
    counts: dict[int, int] = {}
    slots: dict[int, list[str]] = {}

    def walk(current: Any, path: tuple[Any, ...] = ()) -> None:
        if isinstance(current, dict):
            for key, child in current.items():
                walk(child, (*path, key))
        elif isinstance(current, (list, tuple)):
            for index, child in enumerate(current):
                walk(child, (*path, index))
        elif isinstance(current, int) and not isinstance(current, bool):
            counts[current] = counts.get(current, 0) + 1
            slots.setdefault(current, []).append("/".join(_text(part) for part in path))

    walk(value)
    return counts, slots


def _ksox_textures(kkex: Mapping[Any, Any]) -> tuple[list[KSOXTexture], list[str]]:
    value = kkex.get(KSOX_ID)
    if value is None:
        return [], []
    version, data = _plugin_payload(value)
    if not isinstance(data, dict):
        return [], [tr("card_editor.kkex.ksox_not_dict")]

    version_text = _text(version)
    usage: dict[int, int] = {}
    usage_slots: dict[int, list[str]] = {}
    if version_text == "2":
        lookup = _unpack(data.get("Lookup"))
        if not isinstance(lookup, (dict, list, tuple)):
            return [], [tr("card_editor.kkex.ksox_lookup_invalid")]
        usage, usage_slots = _ksox_lookup_references(lookup)

    other_plugin_ids = (MATERIAL_EDITOR_ID, "KCOX", "madevil.kk.ca")
    textures: list[KSOXTexture] = []
    for raw_key, raw in data.items():
        key = _text(raw_key)
        if not isinstance(raw, (bytes, bytearray)) or not raw:
            continue
        tex_id: Any = key
        if version_text == "2":
            match = _KSOX_V2_TEXTURE_KEY.fullmatch(key)
            if match is None:
                continue
            tex_id = int(match.group(1))
            if usage.get(tex_id, 0) < 1:
                continue
        elif version_text == "1":
            if key not in KSOX_V1_TEXTURE_SLOTS:
                continue
        else:
            continue
        data_bytes = bytes(raw)
        fmt = detect_image_format(data_bytes)
        if fmt not in IMAGE_FORMATS:
            continue
        width, height = image_dimensions(data_bytes, fmt)
        risks = []
        for plugin_name in other_plugin_ids:
            _other_version, plugin_data = _plugin_payload(kkex.get(plugin_name))
            if _contains_bytes(plugin_data, data_bytes):
                risks.append(plugin_name)
        textures.append(
            KSOXTexture(
                texture_key=key,
                tex_id=tex_id,
                data=data_bytes,
                image_format=fmt,
                width=width,
                height=height,
                version=version_text,
                usage_count=usage.get(tex_id, 1 if version_text == "1" else 0),
                usage_slots=tuple(usage_slots.get(tex_id, (key,) if version_text == "1" else ())),
                risk_plugins=tuple(risks),
            )
        )
    return sorted(textures, key=lambda item: item.texture_key.casefold()), []


def _plugin_records(kkex: Mapping[Any, Any]) -> list[KKExPlugin]:
    records: list[KKExPlugin] = []
    for raw_name, value in kkex.items():
        name = _text(raw_name)
        version, data = _plugin_payload(value)
        keys = [ _text(key) for key in data.keys() ] if isinstance(data, dict) else []
        preview_lines: list[str] = []
        if isinstance(data, dict):
            for index, (key, item) in enumerate(data.items()):
                if index >= 16:
                    preview_lines.append(f"... {len(data) - 16} more fields")
                    break
                key_text = _text(key)
                if isinstance(item, (str, int, float, bool)) or item is None:
                    preview_lines.append(f"{key_text} = {item!r}")
                elif isinstance(item, dict):
                    preview_lines.append(f"{key_text} = <dict {len(item)} keys>")
                elif isinstance(item, (list, tuple)):
                    preview_lines.append(f"{key_text} = <list {len(item)} items>")
                elif isinstance(item, (bytes, bytearray)):
                    preview_lines.append(f"{key_text} = <bytes {len(item)} bytes>")
                else:
                    preview_lines.append(f"{key_text} = <{type(item).__name__}>")
        try:
            raw_size = len(_pack(value))
            records.append(KKExPlugin(name, version, keys, raw_size, True, "", preview_lines, value))
        except Exception as exc:
            records.append(KKExPlugin(name, version, keys, 0, False, str(exc), preview_lines, value))
    return sorted(records, key=lambda item: item.name.casefold())


def _scan_images(data: bytes, source: str) -> list[EmbeddedImage]:
    result: list[EmbeddedImage] = []
    pos = 0
    index = 0
    while pos + 12 <= len(data):
        fmt = ""
        end: int | None = None
        if data[pos:pos + 8] == b"\x89PNG\r\n\x1a\n":
            end = _find_png_end(data, pos)
            fmt = "PNG"
        elif data[pos:pos + 4] == b"RIFF" and data[pos + 8:pos + 12] == b"WEBP" and pos + 8 <= len(data):
            riff_size = int.from_bytes(data[pos + 4:pos + 8], "little")
            end = pos + 8 + riff_size
            fmt = "WEBP" if end <= len(data) and end > pos + 12 else ""
        elif data[pos:pos + 3] == b"\xff\xd8\xff":
            marker = data.find(b"\xff\xd9", pos + 3)
            end = marker + 2 if marker >= 0 else None
            fmt = "JPG" if end else ""
        if fmt and end and end > pos:
            blob = data[pos:end]
            width, height = image_dimensions(blob, fmt)
            result.append(EmbeddedImage(source, index, blob, fmt, width, height, pos))
            index += 1
            pos = end
            continue
        pos += 1
    return result


def extract_embedded_images(card: Any) -> list[EmbeddedImage]:
    """Extract displayable images without treating them as writable textures."""
    result: list[EmbeddedImage] = []
    seen: set[tuple[str, int, int]] = set()
    sources: list[tuple[str, bytes]] = [("preview", bytes(getattr(card, "png_bytes", b""))), ("face_image", bytes(getattr(card, "face_image", b"")))]
    for name, block in getattr(card, "blocks", {}).items():
        raw = bytes(getattr(block, "raw", b""))
        if raw:
            sources.append((f"Block:{name}", raw))
    for source, data in sources:
        for image in _scan_images(data, source):
            key = (source, image.offset, image.size)
            if key not in seen:
                seen.add(key)
                image.index = len(result)
                result.append(image)
    return result


def analyze_kkex(card: Any) -> KKExAnalysis:
    block = getattr(card, "blocks", {}).get("KKEx")
    if block is None:
        return KKExAnalysis(embedded_images=extract_embedded_images(card), warnings=[tr("card_editor.kkex.no_block")])
    raw = bytes(getattr(block, "raw", b""))
    data = getattr(block, "data", None)
    if not isinstance(data, dict):
        data = _unpack(raw)
    if not isinstance(data, dict):
        return KKExAnalysis(version=_text(getattr(block, "version", "")), raw_bytes=raw, embedded_images=extract_embedded_images(card), warnings=[tr("card_editor.kkex.root_invalid")])
    textures, _me_version, warnings = _material_textures(data)
    ksox_textures, ksox_warnings = _ksox_textures(data)
    uar, migration, madevil, plugin_list = _mod_refs(data)
    return KKExAnalysis(
        version=_text(getattr(block, "version", "")),
        raw_bytes=raw,
        plugins=_plugin_records(data),
        textures=textures,
        ksox_textures=ksox_textures,
        embedded_images=extract_embedded_images(card),
        uar_entries=uar,
        migration_mods=migration,
        madevil_resolution=madevil,
        plugin_list_tool=plugin_list,
        warnings=warnings + ksox_warnings + ([getattr(block, "parse_error", "")] if getattr(block, "parse_error", "") else []),
    )


def apply_material_texture_replacements(card: Any, replacements: list[MaterialTextureReplacement]) -> TextureWriteReport:
    if not replacements:
        return TextureWriteReport()
    block = getattr(card, "blocks", {}).get("KKEx")
    data = getattr(block, "data", None) if block is not None else None
    if block is None or not isinstance(data, dict):
        raise SafeWriteError(tr("card_editor.kkex.write_no_block"))
    plugin_value = data.get(MATERIAL_EDITOR_ID)
    if plugin_value is None:
        raise SafeWriteError(tr("card_editor.kkex.write_no_material"))
    _version, plugin_data = _plugin_payload(plugin_value)
    if not isinstance(plugin_data, dict):
        raise SafeWriteError(tr("card_editor.kkex.write_material_not_dict"))
    tex_dict = _unpack(plugin_data.get("TextureDictionary"))
    if not isinstance(tex_dict, dict):
        raise SafeWriteError(tr("card_editor.kkex.write_texture_dict_invalid"))

    report = TextureWriteReport()
    for replacement in replacements:
        if replacement.tex_id not in tex_dict:
            raise SafeWriteError(tr("card_editor.kkex.write_texid_missing", tex_id=_text(replacement.tex_id)))
        original = bytes(tex_dict[replacement.tex_id]) if isinstance(tex_dict[replacement.tex_id], (bytes, bytearray)) else b""
        if not original:
            raise SafeWriteError(tr("card_editor.kkex.write_texid_not_image", tex_id=_text(replacement.tex_id)))
        if replacement.original_bytes and bytes(replacement.original_bytes) != original:
            raise SafeWriteError(tr("card_editor.kkex.write_original_changed", target=_text(replacement.tex_id)))
        original_format = detect_image_format(original)
        replacement_bytes = bytes(replacement.replacement_bytes)
        replacement_format = detect_image_format(replacement_bytes)
        if original_format not in REPLACEABLE_FORMATS or replacement_format not in REPLACEABLE_FORMATS:
            raise SafeWriteError(tr("card_editor.kkex.write_format_unsupported", tex_id=_text(replacement.tex_id)))
        for plugin_name in RISK_PLUGIN_IDS:
            _version, risk_data = _plugin_payload(data.get(plugin_name))
            if _contains_bytes(risk_data, original):
                raise SafeWriteError(tr("card_editor.kkex.write_risk", tex_id=_text(replacement.tex_id), plugin=plugin_name))
        tex_dict[replacement.tex_id] = replacement_bytes
        width, height = image_dimensions(replacement_bytes, replacement_format)
        report.replaced.append({
            "plugin": MATERIAL_EDITOR_ID,
            "tex_id": _text(replacement.tex_id),
            "old_format": original_format,
            "new_format": replacement_format,
            "old_size": len(original),
            "new_size": len(replacement_bytes),
            "width": width,
            "height": height,
        })
    plugin_data["TextureDictionary"] = _pack(tex_dict)
    block.changed = True
    return report


def apply_ksox_texture_replacements(card: Any, replacements: list[KSOXTextureReplacement]) -> TextureWriteReport:
    if not replacements:
        return TextureWriteReport()
    block = getattr(card, "blocks", {}).get("KKEx")
    data = getattr(block, "data", None) if block is not None else None
    if block is None or not isinstance(data, dict):
        raise SafeWriteError(tr("card_editor.kkex.write_no_block"))
    plugin_value = data.get(KSOX_ID)
    if plugin_value is None:
        raise SafeWriteError(tr("card_editor.kkex.write_no_ksox"))
    version, plugin_data = _plugin_payload(plugin_value)
    if not isinstance(plugin_data, dict):
        raise SafeWriteError(tr("card_editor.kkex.ksox_not_dict"))
    version_text = _text(version)

    usage: dict[int, int] = {}
    if version_text == "2":
        lookup = _unpack(plugin_data.get("Lookup"))
        if not isinstance(lookup, (dict, list, tuple)):
            raise SafeWriteError(tr("card_editor.kkex.ksox_lookup_invalid"))
        usage, _slots = _ksox_lookup_references(lookup)
    elif version_text != "1":
        raise SafeWriteError(tr("card_editor.kkex.write_ksox_version", version=version_text or "?"))

    report = TextureWriteReport()
    for replacement in replacements:
        key = _text(replacement.texture_key)
        if key not in plugin_data:
            raise SafeWriteError(tr("card_editor.kkex.write_ksox_key_missing", key=key))
        if version_text == "2":
            match = _KSOX_V2_TEXTURE_KEY.fullmatch(key)
            if match is None or usage.get(int(match.group(1)), 0) < 1:
                raise SafeWriteError(tr("card_editor.kkex.write_ksox_key_invalid", key=key))
        elif key not in KSOX_V1_TEXTURE_SLOTS:
            raise SafeWriteError(tr("card_editor.kkex.write_ksox_key_invalid", key=key))

        raw = plugin_data.get(key)
        original = bytes(raw) if isinstance(raw, (bytes, bytearray)) else b""
        if not original or detect_image_format(original) not in IMAGE_FORMATS:
            raise SafeWriteError(tr("card_editor.kkex.write_ksox_key_invalid", key=key))
        if replacement.original_bytes and bytes(replacement.original_bytes) != original:
            raise SafeWriteError(tr("card_editor.kkex.write_original_changed", target=key))
        original_format = detect_image_format(original)
        replacement_bytes = bytes(replacement.replacement_bytes)
        replacement_format = detect_image_format(replacement_bytes)
        if original_format not in REPLACEABLE_FORMATS or replacement_format not in REPLACEABLE_FORMATS:
            raise SafeWriteError(tr("card_editor.kkex.write_format_unsupported", tex_id=key))
        for plugin_name in (MATERIAL_EDITOR_ID, "KCOX", "madevil.kk.ca"):
            _other_version, other_data = _plugin_payload(data.get(plugin_name))
            if _contains_bytes(other_data, original):
                raise SafeWriteError(tr("card_editor.kkex.write_risk", tex_id=key, plugin=plugin_name))

        plugin_data[key] = replacement_bytes
        width, height = image_dimensions(replacement_bytes, replacement_format)
        report.replaced.append({
            "plugin": KSOX_ID,
            "tex_id": key,
            "old_format": original_format,
            "new_format": replacement_format,
            "old_size": len(original),
            "new_size": len(replacement_bytes),
            "width": width,
            "height": height,
        })
    block.changed = True
    return report


def apply_kkex_texture_replacements(
    card: Any,
    replacements: list[MaterialTextureReplacement | KSOXTextureReplacement],
) -> TextureWriteReport:
    """Apply supported plugin-owned texture replacements by stable keys."""
    material = [item for item in replacements if isinstance(item, MaterialTextureReplacement)]
    ksox = [item for item in replacements if isinstance(item, KSOXTextureReplacement)]
    if len(material) + len(ksox) != len(replacements):
        raise SafeWriteError(tr("card_editor.kkex.write_replacement_unknown"))
    report = TextureWriteReport()
    block = getattr(card, "blocks", {}).get("KKEx")
    original_data = copy.deepcopy(getattr(block, "data", None)) if block is not None else None
    original_changed = bool(getattr(block, "changed", False)) if block is not None else False
    try:
        for partial in (
            apply_material_texture_replacements(card, material),
            apply_ksox_texture_replacements(card, ksox),
        ):
            report.replaced.extend(partial.replaced)
            report.warnings.extend(partial.warnings)
    except Exception:
        if block is not None:
            block.data = original_data
            block.changed = original_changed
        raise
    return report
