from __future__ import annotations

import re
import struct
from pathlib import Path
from typing import Any, Iterable, List, Optional

from .models import ModRequirement, PngPayload
from .png_reader import read_png_payload

try:
    import msgpack  # type: ignore
    HAS_MSGPACK = True
except Exception:  # pragma: no cover - optional dependency until deep analysis is used
    msgpack = None  # type: ignore
    HAS_MSGPACK = False

GUID_TEXT_RE = re.compile(r"(?i)\b(?:com|org|net|jp|kk|kks|sideloader|illusionmods)[a-z0-9_.-]{5,}\b")
GUID_BYTES_RE = re.compile(rb"(?i)\b(?:com|org|net|jp|kk|kks|sideloader|illusionmods)[a-z0-9_.-]{5,}\b")
MODID_SLOT_RE = re.compile(rb"ModID[.\x00\x01-\x20]*([^\x00<>\r\n]{3,180}?)[.\x00\x01-\x20]*Slot", re.IGNORECASE)
MODID_MARKER_RE = re.compile(rb"ModID", re.IGNORECASE)

UAR_EXT_IDS = {
    "com.bepis.sideloader.universalautoresolver",
    "ec.core.sideloader.universalautoresolver",
}
UAR_PLUGIN_GUID = "com.bepis.bepinex.sideloader"

KNOWN_PLUGIN_GUIDS = {
    "com.bepis.sideloader.universalautoresolver",
    "com.bepis.bepinex.sideloader",
    "com.deathweasel.bepinex.materialeditor",
    "com.deathweasel.bepinex.accessorystates",
    "com.deathweasel.bepinex.dynamicboneeditor",
    "com.deathweasel.bepinex.pushup",
    "com.deathweasel.bepinex.uncensorselector",
    "com.jim60105.koiclothesoverlayx",
    "com.jim60105.koiskinoverlayx",
}

NOISE_WORDS = {
    "modid",
    "slot",
    "localslot",
    "property",
    "categoryno",
    "parameter",
    "coordinate",
    "status",
    "custom",
    "about",
    "info",
    "lstinfo",
    "version",
}

# PluginListTool records BepInEx plugin GUIDs embedded in KKEx.  Those are not
# Sideloader/zipmod dependencies and must not be counted by the zipmod missing
# checker.  They can be used later by a separate "plugin missing" checker that
# scans BepInEx/plugins instead of mods/*.zipmod.
PLUGIN_LIST_SOURCE_MARKERS = ("pluginlisttool", "pluginlist")
ZIPMOD_SOURCE_MARKERS = (
    "universalautoresolver",
    "sideloader.universalautoresolver",
    "uar_",
    "uar:",
    "uar modid",
    "modid",
    "clothes_modid",
)


def _key_text(key: Any) -> str:
    if isinstance(key, bytes):
        return key.decode("utf-8", errors="ignore")
    return str(key)


def _lower_key_map(mapping: dict[Any, Any]) -> dict[str, Any]:
    return {_key_text(k).lower(): v for k, v in mapping.items()}


def _merge_requirements(target: dict[str, ModRequirement], incoming: dict[str, ModRequirement], *, overwrite: bool = False) -> None:
    for guid, req in incoming.items():
        if overwrite or guid not in target:
            target[guid] = req


def _is_uar_ext_id(value: Any) -> bool:
    return _key_text(value).strip().lower() in UAR_EXT_IDS


def _is_plugin_list_source(source: str) -> bool:
    lowered = str(source or "").lower()
    return any(marker in lowered for marker in PLUGIN_LIST_SOURCE_MARKERS)


def _is_zipmod_dependency_source(source: str, raw_key: str = "") -> bool:
    lowered = str(source or "").lower()
    key = str(raw_key or "").lower()
    if _is_plugin_list_source(lowered):
        return False
    if key in {"modid", "mod_id", "modguid", "modguidid"}:
        return True
    return any(marker in lowered for marker in ZIPMOD_SOURCE_MARKERS)


def _is_formal_uar_requirement(req: ModRequirement) -> bool:
    return str(req.source or "").lower().startswith("uar_modid")


def has_formal_uar_requirements(requirements: Iterable[ModRequirement]) -> bool:
    return any(_is_formal_uar_requirement(req) for req in requirements)


def filter_zipmod_requirements(requirements: Iterable[ModRequirement]) -> List[ModRequirement]:
    """Return only requirements that look like real Sideloader/zipmod deps.

    Broad GUID scans can also find BepInEx plugin IDs saved by PluginListTool.
    Those should not be compared against zipmod manifests, otherwise every card
    with PluginListTool data appears to be missing dozens of false "mods".
    """
    by_guid: dict[str, ModRequirement] = {}
    for req in requirements:
        if not _is_zipmod_dependency_source(req.source, req.raw_key):
            continue
        if req.guid in KNOWN_PLUGIN_GUIDS:
            continue
        by_guid.setdefault(req.guid, req)
    return [by_guid[g] for g in sorted(by_guid)]


def filter_plugin_list_requirements(requirements: Iterable[ModRequirement]) -> List[ModRequirement]:
    by_guid: dict[str, ModRequirement] = {}
    for req in requirements:
        if _is_plugin_list_source(req.source):
            by_guid.setdefault(req.guid, req)
    return [by_guid[g] for g in sorted(by_guid)]


def _strip_guid_outer_noise(raw: str) -> str:
    text = str(raw or "").strip("\x00\r\n\t .,;:'\"{}()<>/\\")
    if text.startswith("[") and text.endswith("]"):
        inner = text[1:-1].strip()
        if inner and "[" not in inner and "]" not in inner:
            text = inner
    return text


def _clean_guid(raw: str) -> str:
    text = _strip_guid_outer_noise(raw).lower()
    # Heuristic scans can catch the following msgpack/XML key as part of the GUID,
    # for example ``com.example.mod.Slot``.  Trim common UAR field suffixes.
    for suffix in (".slot", ".localslot", ".categoryno", ".property", ".modid"):
        if text.endswith(suffix) and text.count(".") >= 2:
            text = text[: -len(suffix)]
            break
    return text


def _looks_like_guid(text: str, *, require_dot: bool = True) -> bool:
    text = _clean_guid(text)
    min_length = 8 if require_dot else 3
    if not text or len(text) < min_length or len(text) > 180:
        return False
    if text in NOISE_WORDS:
        return False
    if text in KNOWN_PLUGIN_GUIDS:
        return False
    if text.startswith("com.bepis.sideloader"):
        return False
    alnum = sum(ch.isalnum() for ch in text)
    if alnum < 6:
        return False
    return "." in text if require_dot else True


def _make_requirement(
    guid: str,
    source: str,
    *,
    raw_key: str = "",
    slot: str = "",
    local_slot: str = "",
    category: str = "",
    property_name: str = "",
    ext_id: str = "",
) -> Optional[ModRequirement]:
    cleaned = _clean_guid(guid)
    source_text = str(source or "").lower()
    ext_text = str(ext_id or "").strip().lower()
    formal_uar = source_text.startswith("uar_modid") or ext_text in UAR_EXT_IDS
    if not _looks_like_guid(cleaned, require_dot=not formal_uar):
        return None
    return ModRequirement(
        guid=cleaned,
        source=source,
        raw_key=raw_key,
        slot=str(slot or ""),
        local_slot=str(local_slot or ""),
        category=str(category or ""),
        property_name=str(property_name or ""),
        ext_id=str(ext_id or ""),
    )


def _add_requirement(
    out: dict[str, ModRequirement],
    guid: str,
    source: str,
    *,
    raw_key: str = "",
    slot: str = "",
    local_slot: str = "",
    category: str = "",
    property_name: str = "",
    ext_id: str = "",
) -> None:
    req = _make_requirement(
        guid,
        source,
        raw_key=raw_key,
        slot=slot,
        local_slot=local_slot,
        category=category,
        property_name=property_name,
        ext_id=ext_id,
    )
    if req and req.guid not in out:
        out[req.guid] = req


def _extract_ascii_guids(blob: bytes, source: str) -> dict[str, ModRequirement]:
    found: dict[str, ModRequirement] = {}
    for m in GUID_BYTES_RE.finditer(blob):
        text = m.group(0).decode("utf-8", errors="ignore")
        _add_requirement(found, text, source)
    return found


def _extract_utf16le_candidates(blob: bytes, source: str) -> dict[str, ModRequirement]:
    found: dict[str, ModRequirement] = {}
    try:
        text = blob.decode("utf-16le", errors="ignore")
    except Exception:
        return found
    for match in GUID_TEXT_RE.finditer(text):
        _add_requirement(found, match.group(0), source)
    return found


def _try_unpack_msgpack(blob: bytes) -> Any:
    global msgpack, HAS_MSGPACK
    if not HAS_MSGPACK:
        try:
            import msgpack as _msgpack  # type: ignore
        except Exception:
            _msgpack = None  # type: ignore
        if _msgpack is None:
            return None
        msgpack = _msgpack  # type: ignore
        HAS_MSGPACK = True
    try:
        return msgpack.unpackb(blob, raw=False, strict_map_key=False)  # type: ignore[union-attr]
    except Exception:
        return None


def _decode_bytes_text(blob: bytes) -> str:
    return blob.decode("utf-8", errors="ignore").strip("\x00\r\n\t ")


def _plugin_data_payload(plugin_value: Any) -> tuple[Any, str]:
    """Return ``(data, version)`` from a KKEx PluginData object.

    MessagePack-CSharp can serialize ``PluginData`` either as an int-keyed map
    ``{0: version, 1: data}`` or as an array ``[version, data]`` depending on the
    resolver.  Some older/extreme cards use string keys.  Support all variants.
    """
    if isinstance(plugin_value, dict):
        version = plugin_value.get(0, plugin_value.get("0", plugin_value.get("version", "")))
        if 1 in plugin_value:
            return plugin_value.get(1), str(version or "")
        lower = _lower_key_map(plugin_value)
        for key in ("1", "data"):
            if key in lower:
                return lower[key], str(version or "")
        return plugin_value, str(version or "")
    if isinstance(plugin_value, (list, tuple)):
        if len(plugin_value) >= 2:
            return plugin_value[1], str(plugin_value[0] or "")
        if len(plugin_value) == 1:
            return plugin_value[0], ""
    return plugin_value, ""


def _mapping_value_ci(mapping: dict[Any, Any], *keys: str) -> Any:
    lower = _lower_key_map(mapping)
    for key in keys:
        if key.lower() in lower:
            return lower[key.lower()]
    return None


def _text_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return _decode_bytes_text(value)
    return str(value)


def _extract_uar_resolve_info_object(value: Any, *, ext_id: str, source: str = "uar_modid") -> dict[str, ModRequirement]:
    """Parse one Universal Auto Resolver ResolveInfo record.

    KKManager deserializes these as ``ResolveInfo`` objects with MessagePack keys
    ``ModID``, ``Slot``, ``LocalSlot``, ``Property`` and ``CategoryNo``.  This
    parser reads that formal record first and only uses byte-pattern fallback
    when the record cannot be decoded.
    """
    found: dict[str, ModRequirement] = {}
    if isinstance(value, bytes):
        unpacked = _try_unpack_msgpack(value)
        if unpacked is not None:
            _merge_requirements(found, _extract_uar_resolve_info_object(unpacked, ext_id=ext_id, source=source))
        if found:
            return found
        # Last-resort fallback for malformed/legacy UAR bytes under the actual
        # UAR plugin block.  Mark it separately so reports reveal the source.
        end = value.find(b"\xa4Slot", 8)
        if end > 8:
            _add_requirement(found, _decode_bytes_text(value[8:end]), "uar_modid_binary", raw_key="ModID", ext_id=ext_id)
        for match in MODID_SLOT_RE.finditer(value):
            _add_requirement(found, _decode_bytes_text(match.group(1)), "uar_modid_binary", raw_key="ModID", ext_id=ext_id)
        return found

    if isinstance(value, dict):
        mod_id = _mapping_value_ci(value, "ModID", "mod_id", "modguid", "modguidid")
        if mod_id is None:
            return found
        _add_requirement(
            found,
            _text_value(mod_id),
            source,
            raw_key="ModID",
            slot=_text_value(_mapping_value_ci(value, "Slot")),
            local_slot=_text_value(_mapping_value_ci(value, "LocalSlot", "local_slot")),
            category=_text_value(_mapping_value_ci(value, "CategoryNo", "category", "category_no")),
            property_name=_text_value(_mapping_value_ci(value, "Property")),
            ext_id=ext_id,
        )
        return found

    # Very defensive support for a positional ResolveInfo-like array.  The
    # official UAR data uses string keys, but this costs little and helps with
    # odd cards saved through custom resolvers.
    if isinstance(value, (list, tuple)) and value:
        _add_requirement(
            found,
            _text_value(value[0]),
            source,
            raw_key="ModID",
            slot=_text_value(value[1]) if len(value) > 1 else "",
            local_slot=_text_value(value[2]) if len(value) > 2 else "",
            property_name=_text_value(value[3]) if len(value) > 3 else "",
            category=_text_value(value[4]) if len(value) > 4 else "",
            ext_id=ext_id,
        )
    return found


def _extract_uar_plugin_data(plugin_value: Any, *, ext_id: str, source: str = "uar_plugin") -> dict[str, ModRequirement]:
    found: dict[str, ModRequirement] = {}
    data, _version = _plugin_data_payload(plugin_value)
    info_value: Any = None
    if isinstance(data, dict):
        info_value = _mapping_value_ci(data, "info")
    elif isinstance(data, (list, tuple)):
        # Extremely rare, but if a plugin data payload is already a list, treat
        # its elements as ResolveInfo records.
        info_value = data
    elif isinstance(data, bytes):
        unpacked = _try_unpack_msgpack(data)
        if unpacked is not None:
            return _extract_uar_plugin_data(unpacked, ext_id=ext_id, source=source)

    if isinstance(info_value, (list, tuple)):
        for item in info_value:
            _merge_requirements(found, _extract_uar_resolve_info_object(item, ext_id=ext_id, source="uar_modid"))
    elif info_value is not None:
        _merge_requirements(found, _extract_uar_resolve_info_object(info_value, ext_id=ext_id, source="uar_modid"))
    return found


def _extract_uar_plugins_from_mapping(mapping: dict[Any, Any], source: str) -> dict[str, ModRequirement]:
    found: dict[str, ModRequirement] = {}
    for raw_key, value in mapping.items():
        key_text = _key_text(raw_key).strip()
        if _is_uar_ext_id(key_text):
            _merge_requirements(found, _extract_uar_plugin_data(value, ext_id=key_text.lower(), source=f"{source}:{key_text}"))
    return found


def _extract_uar_info_bytes(blob: bytes) -> dict[str, ModRequirement]:
    """Extract ModID values from Universal Auto Resolver ``info`` entries.

    Prefer formal MessagePack ResolveInfo parsing.  Some cards/plugins store
    compact binary blobs where the ModID string appears before the msgpack key
    ``Slot``; those remain as a named fallback.
    """
    found: dict[str, ModRequirement] = {}
    _merge_requirements(found, _extract_uar_resolve_info_object(blob, ext_id="", source="uar_modid"))
    if found:
        return found

    unpacked = _try_unpack_msgpack(blob)
    if unpacked is not None:
        _merge_requirements(found, _extract_from_object(unpacked, source="uar_msgpack"))

    end = blob.find(b"\xa4Slot", 8)
    if end > 8:
        _add_requirement(found, _decode_bytes_text(blob[8:end]), "uar_binary", raw_key="ModID")

    for match in MODID_SLOT_RE.finditer(blob):
        _add_requirement(found, _decode_bytes_text(match.group(1)), "uar_binary", raw_key="ModID")

    for guid, req in _extract_ascii_guids(blob, "uar_bytes").items():
        found.setdefault(guid, req)
    return found


def _extract_from_mapping(mapping: dict[Any, Any], source: str) -> dict[str, ModRequirement]:
    found: dict[str, ModRequirement] = {}

    # Dedicated KKManager-style UAR path: KKEx top-level plugin ID -> PluginData
    # -> data["info"] -> ResolveInfo.ModID.  This is the first trusted source
    # for zipmod dependencies.
    _merge_requirements(found, _extract_uar_plugins_from_mapping(mapping, source), overwrite=True)

    lower_map = _lower_key_map(mapping)

    mod_value = None
    raw_key = ""
    for key in ("modid", "mod_id", "guid", "modguid", "modguidid"):
        if key in lower_map:
            mod_value = lower_map[key]
            raw_key = key
            break
    if isinstance(mod_value, bytes):
        mod_value = _decode_bytes_text(mod_value)
    if isinstance(mod_value, str):
        _add_requirement(
            found,
            mod_value,
            source,
            raw_key=raw_key or "ModID",
            slot=_text_value(lower_map.get("slot", "")),
            local_slot=_text_value(lower_map.get("localslot", lower_map.get("local_slot", ""))),
            category=_text_value(lower_map.get("categoryno", lower_map.get("category", ""))),
            property_name=_text_value(lower_map.get("property", "")),
        )

    # A UniversalAutoResolver dict usually contains an ``info`` list where every
    # byte entry is one mod reference.  Treat it specially for better labels.
    info_value = lower_map.get("info")
    if isinstance(info_value, list):
        for item in info_value:
            if isinstance(item, bytes):
                _merge_requirements(found, _extract_uar_info_bytes(item))
            else:
                _merge_requirements(found, _extract_from_object(item, source="uar_info"))

    for key, value in mapping.items():
        key_text = _key_text(key)
        # UAR plugin blocks were parsed above by the formal parser.  Do not run
        # the generic GUID sweeper through them again; that is how noisy prefixes
        # and duplicate records sneak back into reports.
        if _is_uar_ext_id(key_text):
            continue
        if isinstance(value, bytes):
            # Some nested values are MessagePack.  Try that before heuristic scan.
            unpacked = _try_unpack_msgpack(value)
            if unpacked is not None and unpacked is not value:
                _merge_requirements(found, _extract_from_object(unpacked, source=f"{source}:{key_text}"))
            _merge_requirements(found, _extract_ascii_guids(value, f"{source}:{key_text}:bytes"))
        else:
            _merge_requirements(found, _extract_from_object(value, source=f"{source}:{key_text}"))
    return found


def _extract_from_object(value: Any, source: str = "object") -> dict[str, ModRequirement]:
    found: dict[str, ModRequirement] = {}
    if isinstance(value, dict):
        _merge_requirements(found, _extract_from_mapping(value, source))
    elif isinstance(value, (list, tuple, set)):
        for idx, item in enumerate(value):
            if isinstance(item, bytes) and source.lower().endswith("info"):
                _merge_requirements(found, _extract_uar_info_bytes(item))
            else:
                _merge_requirements(found, _extract_from_object(item, source=f"{source}[{idx}]"))
    elif isinstance(value, bytes):
        unpacked = _try_unpack_msgpack(value)
        if unpacked is not None and unpacked is not value:
            _merge_requirements(found, _extract_from_object(unpacked, source=f"{source}:msgpack"))
        _merge_requirements(found, _extract_ascii_guids(value, f"{source}:bytes"))
    elif isinstance(value, str):
        for match in GUID_TEXT_RE.finditer(value):
            _add_requirement(found, match.group(0), f"{source}:text")
    return found


def _iter_kkex_payloads_from_blob(blob: bytes) -> Iterable[bytes]:
    """Yield length-prefixed KKEx payloads from coordinate/clothes card bytes."""
    marker = b"KKEx"
    start = 0
    while True:
        idx = blob.find(marker, start)
        if idx < 0:
            break
        start = idx + len(marker)
        pos = idx + len(marker)
        if pos + 8 > len(blob):
            continue
        try:
            _version = struct.unpack("<i", blob[pos : pos + 4])[0]
            length = struct.unpack("<i", blob[pos + 4 : pos + 8])[0]
        except Exception:
            continue
        data_start = pos + 8
        data_end = data_start + int(length)
        if 0 < length <= len(blob) - data_start and length < 64 * 1024 * 1024:
            yield blob[data_start:data_end]


def extract_kkex_mappings_from_bytes(blob: bytes) -> list[dict[Any, Any]]:
    """Decode coordinate-style KKEx payloads from an already-read card body."""
    mappings: list[dict[Any, Any]] = []
    for payload in _iter_kkex_payloads_from_blob(blob):
        unpacked = _try_unpack_msgpack(payload)
        if isinstance(unpacked, dict):
            mappings.append(unpacked)
    return mappings


def extract_kkex_uar_requirements_from_bytes(blob: bytes, source: str = "kkex_uar") -> List[ModRequirement]:
    found: dict[str, ModRequirement] = {}
    for payload in _iter_kkex_payloads_from_blob(blob):
        unpacked = _try_unpack_msgpack(payload)
        if isinstance(unpacked, dict):
            _merge_requirements(found, _extract_uar_plugins_from_mapping(unpacked, source))
    return [found[g] for g in sorted(found)]


def extract_requirements_from_bytes(blob: bytes, source: str = "heuristic") -> List[ModRequirement]:
    """Broad extraction used for diagnostics and scene/legacy inspection.

    Do not use this result directly for zipmod missing checks.  Use
    ``extract_requirements_from_card`` or ``extract_zipmod_requirements_from_bytes``
    so PluginListTool/plugin GUIDs do not become false zipmod misses.
    """
    found = _extract_ascii_guids(blob, source)
    found.update(_extract_utf16le_candidates(blob, f"{source}:utf16"))
    for match in MODID_SLOT_RE.finditer(blob):
        _add_requirement(found, _decode_bytes_text(match.group(1)), "clothes_modid", raw_key="ModID")
    return [found[g] for g in sorted(found)]


def extract_zipmod_requirements_from_bytes(blob: bytes, source: str = "zipmod_strict") -> List[ModRequirement]:
    """Strict byte extraction for zipmod dependencies only.

    This intentionally ignores arbitrary GUID-looking strings.  It only accepts
    ModID...Slot style records used by Sideloader/coordinate data, preventing
    BepInEx plugin lists from being treated as missing zipmods.
    """
    found: dict[str, ModRequirement] = {}
    for marker in MODID_MARKER_RE.finditer(blob):
        match = MODID_SLOT_RE.match(
            blob,
            marker.start(),
            min(len(blob), marker.start() + 512),
        )
        if match is None:
            continue
        _add_requirement(found, _decode_bytes_text(match.group(1)), source or "clothes_modid", raw_key="ModID")
    return [found[g] for g in sorted(found)]


def extract_zipmod_requirements_from_file(
    path: str | Path,
    *,
    start_offset: int = 0,
    source: str = "zipmod_strict",
    chunk_size: int = 4 * 1024 * 1024,
) -> List[ModRequirement]:
    """Scan strict ModID records with bounded memory and boundary overlap."""
    found: dict[str, ModRequirement] = {}
    overlap = 512
    carry = b""
    try:
        with Path(path).open("rb") as stream:
            stream.seek(max(0, int(start_offset or 0)))
            while True:
                chunk = stream.read(max(overlap * 2, int(chunk_size)))
                if not chunk:
                    break
                blob = carry + chunk
                for marker in MODID_MARKER_RE.finditer(blob):
                    match = MODID_SLOT_RE.match(
                        blob,
                        marker.start(),
                        min(len(blob), marker.start() + overlap),
                    )
                    if match is None:
                        continue
                    _add_requirement(
                        found,
                        _decode_bytes_text(match.group(1)),
                        source or "clothes_modid",
                        raw_key="ModID",
                    )
                carry = blob[-overlap:]
    except OSError:
        return []
    return [found[guid] for guid in sorted(found)]


def extract_structured_requirements_from_card(path: Path) -> List[ModRequirement]:
    """Use OnionKoiLoader character parsing to inspect KKEx when possible."""
    path = Path(path)
    found: dict[str, ModRequirement] = {}
    try:
        from .character_data import KoiCharacterData

        card = KoiCharacterData.load(path)
        kkex = card.blocks.get("KKEx")
        if kkex and kkex.data is not None:
            _merge_requirements(found, _extract_from_object(kkex.data, source="kkex"))
    except Exception:
        pass
    return [found[g] for g in sorted(found)]


def extract_structured_requirements_from_kkex_data(data: Any) -> List[ModRequirement]:
    """Extract formal UAR requirements from an already-decoded KKEx mapping."""
    found = _extract_from_object(data, source="kkex")
    return [found[g] for g in sorted(found)]


def extract_plugin_dependency_guids_from_kkex_data(data: Any) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Return explicit PluginListTool GUIDs and inferred top-level KKEx keys."""
    if not isinstance(data, dict):
        return (), ()
    explicit = {
        str(requirement.guid or "").strip().casefold()
        for requirement in filter_plugin_list_requirements(
            extract_structured_requirements_from_kkex_data(data)
        )
        if str(requirement.guid or "").strip()
    }
    inferred: set[str] = set()
    for raw_key in data:
        guid = _key_text(raw_key).strip()
        cleaned = _clean_guid(guid)
        lower = cleaned.casefold()
        if (
            cleaned
            and GUID_TEXT_RE.fullmatch(cleaned)
            and lower not in explicit
            and "universalautoresolver" not in lower
            and "pluginlist" not in lower
        ):
            inferred.add(lower)
    return tuple(sorted(explicit)), tuple(sorted(inferred))


def extract_clothes_requirements_from_card(path: Path) -> List[ModRequirement]:
    path = Path(path)
    try:
        payload = read_png_payload(path)
    except Exception:
        return []
    extra = payload.extra_bytes or b""
    if b"KoiKatuClothes" not in extra:
        return []
    found: dict[str, ModRequirement] = {}
    for req in extract_kkex_uar_requirements_from_bytes(extra, source="coordinate_kkex"):
        found.setdefault(req.guid, req)
    # If formal UAR ResolveInfo records exist, they are the account book.  Only
    # fall back to byte-pattern ModID...Slot when no formal record is available.
    if not has_formal_uar_requirements(found.values()):
        for req in extract_zipmod_requirements_from_bytes(extra, source="clothes_modid"):
            found.setdefault(req.guid, req)
    return [found[g] for g in sorted(found)]


def extract_all_guid_records_from_card(path: Path) -> List[ModRequirement]:
    """Diagnostic extraction that includes plugin-list GUIDs and broad scans."""
    path = Path(path)
    by_guid: dict[str, ModRequirement] = {}
    for req in extract_structured_requirements_from_card(path):
        by_guid.setdefault(req.guid, req)
    for req in extract_clothes_requirements_from_card(path):
        by_guid.setdefault(req.guid, req)
    try:
        payload = read_png_payload(path)
        blob = payload.extra_bytes or path.read_bytes()
    except Exception:
        try:
            blob = path.read_bytes()
        except Exception:
            blob = b""
    for req in extract_requirements_from_bytes(blob, source="png_extra"):
        by_guid.setdefault(req.guid, req)
    return [by_guid[g] for g in sorted(by_guid)]


def extract_requirements_from_card(path: Path) -> List[ModRequirement]:
    """Extract real zipmod requirements from a character/coordinate card.

    PluginListTool/BepInEx plugin records are deliberately excluded.  Those are
    not zipmods and should not be checked against the ``mods`` folder.
    """
    path = Path(path)
    by_guid: dict[str, ModRequirement] = {}

    # Formal UAR ResolveInfo records are the highest-trust source.  When present
    # on a character card, do not add raw PNG fallback matches that may be plugin
    # GUIDs or truncated binary leftovers.
    structured = filter_zipmod_requirements(extract_structured_requirements_from_card(path))
    structured_has_formal_uar = has_formal_uar_requirements(structured)
    for req in structured:
        by_guid.setdefault(req.guid, req)

    # Coordinate/clothes cards store their own KKEx block.  It gets the same
    # formal-UAR-first treatment inside extract_clothes_requirements_from_card().
    for req in extract_clothes_requirements_from_card(path):
        by_guid.setdefault(req.guid, req)

    if not structured_has_formal_uar:
        # Strict fallback: only ModID...Slot records from the raw PNG extra data.
        try:
            payload = read_png_payload(path)
            blob = payload.extra_bytes or path.read_bytes()
        except Exception:
            try:
                blob = path.read_bytes()
            except Exception:
                blob = b""
        for req in extract_zipmod_requirements_from_bytes(blob, source="png_extra_modid"):
            by_guid.setdefault(req.guid, req)

    return [by_guid[g] for g in sorted(by_guid)]


def extract_plugin_records_from_card(path: Path) -> List[ModRequirement]:
    """Return PluginListTool/BepInEx plugin records for diagnostics only."""
    return filter_plugin_list_requirements(extract_all_guid_records_from_card(Path(path)))


def extract_card_plugin_dependency_guids(
    path: str | Path,
    *,
    file_type: str = "",
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Read one card once and return explicit and inferred plugin GUIDs."""
    from .character_data import KoiCharacterData

    card_path = Path(path)
    payload = read_png_payload(card_path)
    if not payload.is_png:
        return (), ()

    explicit: set[str] = set()
    inferred: set[str] = set()

    def merge_kkex(data: Any) -> None:
        found_explicit, found_inferred = extract_plugin_dependency_guids_from_kkex_data(data)
        explicit.update(found_explicit)
        inferred.update(found_inferred)

    kind = str(file_type or "").strip().casefold()
    parsed_character = False
    if kind in {"", "character"}:
        try:
            card = KoiCharacterData.load_payload(payload, source_path=card_path)
            block = card.blocks.get("KKEx")
            if block is not None:
                merge_kkex(block.data)
            parsed_character = True
        except Exception:
            if kind == "character":
                return (), ()

    if kind == "coordinate" or (not kind and not parsed_character):
        for mapping in extract_kkex_mappings_from_bytes(payload.extra_bytes or b""):
            merge_kkex(mapping)

    if kind == "scene" or (not kind and not parsed_character and not explicit and not inferred):
        try:
            from .scene_data import find_embedded_scene_characters

            for _item, raw_card in find_embedded_scene_characters(payload.extra_bytes or b""):
                embedded_payload = PngPayload(
                    path=str(card_path),
                    is_png=True,
                    extra_size=len(raw_card),
                    extra_bytes=raw_card,
                )
                try:
                    card = KoiCharacterData.load_payload(embedded_payload, source_path=card_path)
                    block = card.blocks.get("KKEx")
                    if block is not None:
                        merge_kkex(block.data)
                except Exception:
                    continue
        except Exception:
            pass

    inferred.difference_update(explicit)
    return tuple(sorted(explicit)), tuple(sorted(inferred))


def extract_card_plugin_dependency_guids_job(
    payload: tuple[int, str, str, tuple[str, int, int]],
) -> tuple[int, str, tuple[str, ...], tuple[str, ...], tuple[str, int, int], str]:
    """Picklable process-pool entry point for plugin dependency checks."""
    index, path, file_type, cache_key = payload
    try:
        explicit, inferred = extract_card_plugin_dependency_guids(path, file_type=file_type)
        return int(index), str(path), explicit, inferred, cache_key, ""
    except Exception as exc:
        return int(index), str(path), (), (), cache_key, str(exc)


def extract_required_guids_from_card(path: Path) -> List[str]:
    return sorted({req.guid for req in extract_requirements_from_card(Path(path))})
