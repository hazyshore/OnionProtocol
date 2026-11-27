from __future__ import annotations


from app.i18n import tr
import json
import struct
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .dependency_reader import (
    KNOWN_PLUGIN_GUIDS,
    _extract_uar_plugins_from_mapping,
    extract_requirements_from_bytes,
    extract_zipmod_requirements_from_bytes,
    filter_zipmod_requirements,
)
from .models import DependencyCheckResult, DependencyResolution, ModRequirement, ZipmodInfo, ZipmodScanResult
from .png_reader import read_png_payload
from .scene_timeline import (
    SceneTimelineInfo,
    analyze_scene_timeline_bytes,
    format_timeline_duration,
)
from .zipmod_cache import load_global_zipmod_scan, lookup_zipmod_hit, scan_zipmods_result_cached

try:
    import msgpack  # type: ignore
    HAS_MSGPACK = True
except Exception:  # pragma: no cover - optional runtime dependency
    msgpack = None  # type: ignore
    HAS_MSGPACK = False


_SCENE_VERSION_CHARS = set("0123456789.")
_CHAR_MARKERS = (b"KoiKatuCharaSun", b"KoiKatuCharaSP", b"KoiKatuCharaS", b"KoiKatuChara")
_BRACKET_PREFIX = "【".encode("utf-8")
_BRACKET_SUFFIX = "】".encode("utf-8")


@dataclass
class SceneHeaderInfo:
    version: str = ""
    object_count: int = -1
    first_object_key: int = 0
    first_object_type: int = -1
    first_object_type_label: str = ""
    header_size: int = 0
    parse_error: str = ""


@dataclass
class EmbeddedSceneCharacter:
    index: int
    offset: int
    end_offset: int
    product_no: int
    header: str
    version: str
    face_image_size: int
    block_names: List[str] = field(default_factory=list)
    lastname: str = ""
    firstname: str = ""
    nickname: str = ""
    required_mod_count: int = 0
    required_mod_guids: List[str] = field(default_factory=list)
    parse_error: str = ""

    @property
    def display_name(self) -> str:
        name = " ".join(part for part in (self.lastname, self.firstname) if part).strip()
        return name or self.nickname or tr("report.display_name.text_19d0b4c1f6", value1=self.index + 1)


@dataclass
class SceneObjectSummary:
    path: str
    key: str
    dic_key: int
    object_type: int
    type_label: str
    depth: int
    name: str = ""
    visible: bool = True
    tree_state: int = 0
    position: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    rotation: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    scale: Tuple[float, float, float] = (1.0, 1.0, 1.0)
    child_count: int = 0
    sex: int = -1
    character_name: str = ""
    item_group: int = -1
    item_category: int = -1
    item_no: int = -1
    light_no: int = -1
    camera_active: bool = False
    text_id: int = -1
    fields: Dict[str, Any] = field(default_factory=dict)
    parse_error: str = ""

    @property
    def display_name(self) -> str:
        return self.name or self.character_name or f"{self.type_label} #{self.dic_key}"


@dataclass
class SceneEnvironmentSummary:
    parse_error: str = ""
    object_stream_end: int = 0
    object_stream_complete: bool = False
    map_id: int = -1
    map_option: Optional[bool] = None
    sun_light_type: int = -1
    ace_no: int = -1
    ace_blend: float = 0.0
    enable_bloom: Optional[bool] = None
    enable_depth: Optional[bool] = None
    enable_vignette: Optional[bool] = None
    enable_fog: Optional[bool] = None
    enable_shadow: Optional[bool] = None
    background: str = ""
    frame: str = ""
    tail: str = ""
    mod_header: str = ""
    map_transform: Dict[str, Any] = field(default_factory=dict)
    settings: Dict[str, Any] = field(default_factory=dict)
    cameras: List[Dict[str, Any]] = field(default_factory=list)
    lights: Dict[str, Any] = field(default_factory=dict)
    audio: Dict[str, Any] = field(default_factory=dict)
    plugin_data: Dict[str, Any] = field(default_factory=dict)


@dataclass
class KoiSceneInfo:
    path: str
    file_name: str
    is_png: bool
    is_scene: bool
    file_size: int = 0
    png_size: int = 0
    extra_size: int = 0
    version: str = ""
    object_count: int = -1
    first_object_type: int = -1
    first_object_type_label: str = ""
    game_hint: str = ""
    embedded_character_count: int = 0
    required_mod_count: int = 0
    object_type_counts: Dict[str, int] = field(default_factory=dict)
    dependency_source_counts: Dict[str, int] = field(default_factory=dict)
    required_mod_guids: List[str] = field(default_factory=list)
    embedded_characters: List[EmbeddedSceneCharacter] = field(default_factory=list)
    scene_objects: List[SceneObjectSummary] = field(default_factory=list)
    environment: SceneEnvironmentSummary = field(default_factory=SceneEnvironmentSummary)
    timeline: SceneTimelineInfo = field(default_factory=SceneTimelineInfo)
    analysis_notes: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    dependencies_analyzed: bool = True
    parser: str = "OnionKoiLoader.Scene"


OBJECT_TYPE_LABELS = {
    0: tr("report.module.text_a9c79c81c3"),
    1: tr("report.module.text_2cce7328c1"),
    2: tr("report.module.text_ea7e6aecd2"),
    3: tr("report.module.text_e11d8ef05f"),
    4: tr("report.module.text_8feb3c8ff3"),
    5: tr("report.module.text_733383f297"),
    7: tr("report.module.text_51d9e77812"),
}

DEPENDENCY_SOURCE_LABELS = {
    "clothes_modid": tr("report.module.text_26a3019046"),
    "scene_extra": tr("report.module.text_33d2d89f4f"),
    "scene_extra:utf16": tr("report.module.text_8101e88868"),
    "scene_embedded_kkex": tr("report.module.text_5757c664dd"),
}


def _read_7bit_string(data: bytes, pos: int = 0) -> Tuple[str, int]:
    length = 0
    shift = 0
    for _ in range(5):
        if pos >= len(data):
            raise ValueError(tr("report.read_7bit_string.text_528a9542ea"))
        b = data[pos]
        pos += 1
        length |= (b & 0x7F) << shift
        if not (b & 0x80):
            break
        shift += 7
    else:
        raise ValueError(tr("report.read_7bit_string.text_53c67d3823"))
    if length < 0 or length > 32 or pos + length > len(data):
        raise ValueError(tr("report.read_7bit_string.text_bbd02fb50c", value1=length))
    raw = data[pos:pos + length]
    pos += length
    text = raw.decode("utf-8", errors="replace")
    return text, pos


def _read_i32(data: bytes, pos: int) -> Tuple[int, int]:
    if pos + 4 > len(data):
        raise ValueError(tr("report.read_i32.text_6cb6c66462"))
    return struct.unpack_from("<i", data, pos)[0], pos + 4


def _read_i64(data: bytes, pos: int) -> Tuple[int, int]:
    if pos + 8 > len(data):
        raise ValueError(tr("report.read_i64.text_90ce585bc6"))
    return struct.unpack_from("<q", data, pos)[0], pos + 8


def _read_len_i32(data: bytes, pos: int, label: str) -> Tuple[bytes, int]:
    length, pos = _read_i32(data, pos)
    if length < 0 or pos + length > len(data):
        raise ValueError(tr("report.read_len_i32.text_b7cff43405", value1=label, value2=length))
    return data[pos:pos + length], pos + length


def _read_len_i64(data: bytes, pos: int, label: str) -> Tuple[bytes, int]:
    length, pos = _read_i64(data, pos)
    if length < 0 or pos + length > len(data):
        raise ValueError(tr("report.read_len_i32.text_b7cff43405", value1=label, value2=length))
    return data[pos:pos + length], pos + length


def _safe_text(value: Any, max_len: int = 120) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        try:
            value = value.decode("utf-8", errors="strict")
        except Exception:
            return ""
    if not isinstance(value, (str, int, float)):
        return ""
    text = str(value).strip()
    if not text or len(text) > max_len:
        return ""
    if any(ch in text for ch in "\x00\r\n\t") or "�" in text:
        return ""
    return text


def _pick(data: Dict[str, Any], *keys: str) -> str:
    lower = {str(k).lower(): v for k, v in data.items()}
    for key in keys:
        if key.lower() in lower:
            text = _safe_text(lower[key.lower()])
            if text:
                return text
    return ""


def parse_scene_header(extra: bytes) -> SceneHeaderInfo:
    info = SceneHeaderInfo()
    try:
        version, pos = _read_7bit_string(extra, 0)
        if not version or any(ch not in _SCENE_VERSION_CHARS for ch in version) or "." not in version:
            raise ValueError(tr("report.parse_scene_header.text_45f51c8900"))
        object_count, pos = _read_i32(extra, pos)
        if object_count < 0 or object_count > 200000:
            raise ValueError(tr("report.parse_scene_header.text_7bf738a48e", value1=object_count))
        info.version = version
        info.object_count = object_count
        info.header_size = pos
        if object_count > 0 and pos + 8 <= len(extra):
            key, pos2 = _read_i32(extra, pos)
            obj_type, _ = _read_i32(extra, pos2)
            info.first_object_key = key
            info.first_object_type = obj_type
            info.first_object_type_label = OBJECT_TYPE_LABELS.get(obj_type, tr("report.scene_object_type_counts.text_422e59cef9", value1=obj_type))
    except Exception as exc:
        info.parse_error = str(exc)
    return info


def is_scene_card_file(path: str | Path) -> bool:
    """Validate a scene card from its small header without reading its full payload."""

    payload = read_png_payload(
        Path(path),
        keep_png_bytes=False,
        extra_read_limit=64,
    )
    if not payload.is_png:
        return False
    return not bool(parse_scene_header(payload.extra_bytes or b"").parse_error)


def _emit_scene_progress(
    callback: Callable[[int, str], None] | None,
    value: int,
    stage: str,
) -> None:
    if callback is None:
        return
    try:
        callback(max(0, min(int(value), 100)), str(stage))
    except Exception:
        # Progress reporting must never make the read-only parser fail.
        pass


def _unique_requirement_guids(requirements: List[ModRequirement]) -> List[str]:
    by_key: Dict[str, str] = {}
    for req in requirements:
        guid = (req.guid or "").strip()
        key = guid.lower()
        if key:
            by_key.setdefault(key, guid)
    return [by_key[key] for key in sorted(by_key)]


def _dependency_source_counts(requirements: List[ModRequirement]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    seen: set[tuple[str, str]] = set()
    for req in requirements:
        guid = (req.guid or "").strip().lower()
        if not guid:
            continue
        source = (req.source or "unknown").strip() or "unknown"
        marker = (guid, source)
        if marker in seen:
            continue
        seen.add(marker)
        counts[source] = counts.get(source, 0) + 1
    return dict(sorted(counts.items(), key=lambda item: item[0].lower()))


def _dependency_source_label(source: str) -> str:
    return DEPENDENCY_SOURCE_LABELS.get(source, source or "unknown")


def _scene_game_hint(embedded: List[EmbeddedSceneCharacter]) -> str:
    headers = " ".join(item.header for item in embedded)
    if "KoiKatuCharaSun" in headers:
        return tr("report.scene_game_hint.text_2bceac1692")
    if "KoiKatuCharaSP" in headers:
        return tr("report.scene_game_hint.text_677df0412c")
    if "KoiKatuCharaS" in headers:
        return tr("report.scene_game_hint.text_481dc1aaf3")
    if "KoiKatuChara" in headers:
        return tr("report.scene_game_hint.text_c348fdc7aa")
    return tr("report.scene_game_hint.text_80f04d13c4")


def _scene_object_line_counts(header: SceneHeaderInfo, embedded: List[EmbeddedSceneCharacter]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    if header.first_object_type_label:
        counts[tr("report.scene_object_line_counts.text_88d02f5a5f", value1=header.first_object_type_label)] = 1
    if header.object_count > 1:
        counts[tr("report.scene_object_line_counts.text_7932ecd75e")] = header.object_count - 1
    return counts


def _scene_analysis_notes(
    header: SceneHeaderInfo,
    embedded: List[EmbeddedSceneCharacter],
    requirements: List[ModRequirement],
    scene_objects: List[SceneObjectSummary],
    environment: SceneEnvironmentSummary,
) -> List[str]:
    notes: list[str] = []
    if scene_objects:
        notes.append(tr("report.scene_analysis_notes.text_6f820fc165"))
        notes.append(tr("report.scene_analysis_notes.text_3088401128"))
        notes.append(tr("report.scene_analysis_notes.text_ad38fc4627"))
    elif header.object_count > 0:
        notes.append(tr("report.scene_analysis_notes.text_2c57141c45"))
    if embedded:
        notes.append(tr("report.scene_analysis_notes.text_61550b134d"))
    if requirements:
        notes.append(tr("report.scene_analysis_notes.text_405d251eb3"))
    if environment.parse_error:
        notes.append(tr("report.scene_analysis_notes.text_5aba1878ab", value1=environment.parse_error))
    return notes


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


def _character_block_names(index_bytes: bytes) -> List[str]:
    index = _try_unpack_msgpack(index_bytes)
    if not isinstance(index, dict):
        return []
    lst = index.get("lstInfo")
    if not isinstance(lst, list):
        return []
    names: list[str] = []
    for item in lst:
        if isinstance(item, dict) and item.get("name"):
            names.append(str(item.get("name")))
    return names


def _character_name_from_blocks(index_bytes: bytes, block_payload: bytes) -> tuple[str, str, str, list[str], list[str]]:
    block_names: list[str] = []
    lastname = firstname = nickname = ""
    dep_guids: list[str] = []
    index = _try_unpack_msgpack(index_bytes)
    if not isinstance(index, dict):
        return lastname, firstname, nickname, block_names, dep_guids
    lst = index.get("lstInfo")
    if not isinstance(lst, list):
        return lastname, firstname, nickname, block_names, dep_guids
    for item in lst:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", ""))
        block_names.append(name)
        try:
            pos = int(item.get("pos", 0))
            size = int(item.get("size", 0))
        except Exception:
            continue
        raw = block_payload[pos:pos + size]
        if name == "Parameter":
            param = _try_unpack_msgpack(raw)
            if isinstance(param, dict):
                lastname = _pick(param, "lastname", "lastName", "familyName")
                firstname = _pick(param, "firstname", "firstName", "givenName")
                nickname = _pick(param, "nickname", "nickName")
        if name == "KKEx":
            kkex = _try_unpack_msgpack(raw)
            if isinstance(kkex, dict):
                dep_guids.extend(
                    _unique_requirement_guids(
                        filter_zipmod_requirements(_extract_uar_plugins_from_mapping(kkex, "scene_embedded_kkex").values())
                    )
                )
    return lastname, firstname, nickname, block_names, _unique_requirement_guids([ModRequirement(guid=guid) for guid in dep_guids])


def _parse_embedded_character(data: bytes, product_start: int, index: int) -> Optional[tuple[EmbeddedSceneCharacter, bytes]]:
    try:
        pos = product_start
        product_no, pos = _read_i32(data, pos)
        if product_no < 0 or product_no > 10000:
            return None
        if pos >= len(data):
            return None
        header_len = data[pos]
        pos += 1
        if header_len <= 0 or pos + header_len > len(data):
            return None
        header_bytes = data[pos:pos + header_len]
        pos += header_len
        if not any(marker in header_bytes for marker in _CHAR_MARKERS):
            return None
        header = header_bytes.decode("utf-8", errors="replace")
        if pos >= len(data):
            return None
        version_len = data[pos]
        pos += 1
        if version_len <= 0 or pos + version_len > len(data):
            return None
        version_bytes = data[pos:pos + version_len]
        pos += version_len
        version = version_bytes.decode("utf-8", errors="replace")
        face_image, pos = _read_len_i32(data, pos, "face_image")
        if not face_image.startswith(b"\x89PNG\r\n\x1a\n"):
            return None
        index_bytes, pos = _read_len_i32(data, pos, "block index")
        block_payload, pos = _read_len_i64(data, pos, "block payload")
        binary = data[product_start:pos]
        lastname, firstname, nickname, block_names, dep_guids = _character_name_from_blocks(index_bytes, block_payload)
        standalone_card = face_image + binary
        item = EmbeddedSceneCharacter(
            index=index,
            offset=product_start,
            end_offset=pos,
            product_no=product_no,
            header=header,
            version=version,
            face_image_size=len(face_image),
            block_names=block_names,
            lastname=lastname,
            firstname=firstname,
            nickname=nickname,
            required_mod_count=len(dep_guids),
            required_mod_guids=dep_guids,
        )
        return item, standalone_card
    except Exception:
        return None


def find_embedded_scene_characters(extra: bytes) -> List[tuple[EmbeddedSceneCharacter, bytes]]:
    results: list[tuple[EmbeddedSceneCharacter, bytes]] = []
    seen_starts: set[int] = set()
    index = 0
    # Search the ASCII part of the header marker.  The full header is usually
    # UTF-8 brackets + KoiKatuChara* + UTF-8 bracket, preceded by one byte length.
    for marker in _CHAR_MARKERS:
        start = 0
        while True:
            found = extra.find(marker, start)
            if found < 0:
                break
            header_start = found
            if found >= len(_BRACKET_PREFIX) and extra[found - len(_BRACKET_PREFIX):found] == _BRACKET_PREFIX:
                header_start = found - len(_BRACKET_PREFIX)
            header_len_pos = header_start - 1
            product_start = header_len_pos - 4
            if product_start >= 0 and product_start not in seen_starts:
                try:
                    declared_len = extra[header_len_pos]
                    header_end = header_start + declared_len
                    if header_end <= len(extra) and extra[header_end - len(_BRACKET_SUFFIX):header_end] == _BRACKET_SUFFIX:
                        parsed = _parse_embedded_character(extra, product_start, index)
                        if parsed:
                            results.append(parsed)
                            seen_starts.add(product_start)
                            index += 1
                except Exception:
                    pass
            start = found + len(marker)
    results.sort(key=lambda pair: pair[0].offset)
    for idx, (item, card_bytes) in enumerate(results):
        item.index = idx
    return results


class _SceneStream:
    def __init__(self, data: bytes, pos: int = 0):
        self.data = data
        self.pos = pos

    def remaining(self) -> int:
        return len(self.data) - self.pos

    def read(self, size: int, label: str = "data") -> bytes:
        if size < 0 or self.pos + size > len(self.data):
            raise ValueError(tr("report.read.text_1f71698f94", value1=label, value2=self.pos, value3=size))
        out = self.data[self.pos:self.pos + size]
        self.pos += size
        return out

    def i32(self, label: str = "int32") -> int:
        value, self.pos = _read_i32(self.data, self.pos)
        return value

    def i64(self, label: str = "int64") -> int:
        value, self.pos = _read_i64(self.data, self.pos)
        return value

    def f32(self, label: str = "float") -> float:
        if self.pos + 4 > len(self.data):
            raise ValueError(tr("report.f32.text_719fe1196e", value1=label))
        value = struct.unpack_from("<f", self.data, self.pos)[0]
        self.pos += 4
        return float(value)

    def bool(self, label: str = "bool") -> bool:
        if self.pos >= len(self.data):
            raise ValueError(tr("report.f32.text_719fe1196e", value1=label))
        value = self.data[self.pos]
        self.pos += 1
        return bool(value)

    def vector3(self) -> Tuple[float, float, float]:
        return (self.f32("x"), self.f32("y"), self.f32("z"))

    def string(self, max_len: int = 1024 * 1024) -> str:
        text, pos = _read_7bit_string_unbounded(self.data, self.pos, max_len=max_len)
        self.pos = pos
        return text

    def len_bytes(self, len_kind: str, label: str, max_len: int = 128 * 1024 * 1024) -> bytes:
        if len_kind == "b":
            if self.pos >= len(self.data):
                raise ValueError(tr("report.len_bytes.text_7777cf0c1b", value1=label))
            length = self.data[self.pos]
            self.pos += 1
        elif len_kind == "i":
            length = self.i32(f"{label} length")
        elif len_kind == "q":
            length = self.i64(f"{label} length")
        else:
            raise ValueError(tr("report.len_bytes.text_a82abd75b4", value1=len_kind))
        if length < 0 or length > max_len or self.pos + length > len(self.data):
            raise ValueError(tr("report.read_len_i32.text_b7cff43405", value1=label, value2=length))
        return self.read(length, label)


def _read_7bit_string_unbounded(data: bytes, pos: int = 0, *, max_len: int = 1024 * 1024) -> Tuple[str, int]:
    length = 0
    shift = 0
    for _ in range(5):
        if pos >= len(data):
            raise ValueError(tr("report.read_7bit_string.text_528a9542ea"))
        b = data[pos]
        pos += 1
        length |= (b & 0x7F) << shift
        if not (b & 0x80):
            break
        shift += 7
    else:
        raise ValueError(tr("report.read_7bit_string.text_53c67d3823"))
    if length < 0 or length > max_len or pos + length > len(data):
        raise ValueError(tr("report.read_7bit_string_unbounded.text_efa1dd8a39", value1=length))
    raw = data[pos:pos + length]
    pos += length
    return raw.decode("utf-8", errors="replace"), pos


def _version_tuple(version: str) -> Tuple[int, ...]:
    values: list[int] = []
    for part in str(version or "").split("."):
        try:
            values.append(int(part))
        except Exception:
            values.append(0)
    return tuple(values)


def _version_cmp(version: str, target: str) -> int:
    left = list(_version_tuple(version))
    right = list(_version_tuple(target))
    width = max(len(left), len(right))
    left.extend([0] * (width - len(left)))
    right.extend([0] * (width - len(right)))
    return (left > right) - (left < right)


def _vec3_dict(value: Tuple[float, float, float]) -> Dict[str, float]:
    return {"x": value[0], "y": value[1], "z": value[2]}


def _read_change_amount(stream: _SceneStream) -> Dict[str, Any]:
    return {
        "position": _vec3_dict(stream.vector3()),
        "rotation": _vec3_dict(stream.vector3()),
        "scale": _vec3_dict(stream.vector3()),
    }


def _read_bone_info(stream: _SceneStream) -> Dict[str, Any]:
    return {
        "dicKey": stream.i32("bone dicKey"),
        "changeAmount": _read_change_amount(stream),
    }


def _json_from_text(text: str) -> Any:
    text = str(text or "")
    if not text:
        return None
    try:
        return json.loads(text)
    except Exception:
        return text


def _read_color_string(stream: _SceneStream) -> Any:
    return _json_from_text(stream.string())


def _read_color_len(stream: _SceneStream, len_kind: str = "b") -> Any:
    raw = stream.len_bytes(len_kind, "color", max_len=4096)
    return _json_from_text(raw.decode("utf-8", errors="replace"))


def _read_pattern_info(stream: _SceneStream) -> Dict[str, Any]:
    return {
        "key": stream.i32("pattern key"),
        "file_path": stream.string(),
        "clamp": stream.bool("pattern clamp"),
        "uv": _json_from_text(stream.string()),
        "rot": stream.f32("pattern rot"),
    }


def _bytes_summary(blob: bytes, *, preview: int = 64) -> Dict[str, Any]:
    return {
        "size": len(blob),
        "hex_preview": blob[:preview].hex(" "),
    }


def _json_safe(value: Any, *, max_list: int = 5000) -> Any:
    if isinstance(value, bytes):
        return _bytes_summary(value)
    if isinstance(value, dict):
        return {str(k): _json_safe(v, max_list=max_list) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        seq = list(value)
        if len(seq) > max_list:
            return {
                "count": len(seq),
                "items": [_json_safe(v, max_list=max_list) for v in seq[:max_list]],
                "truncated": len(seq) - max_list,
            }
        return [_json_safe(v, max_list=max_list) for v in seq]
    return value


def _msgpack_or_bytes_summary(blob: bytes) -> Any:
    unpacked = _try_unpack_msgpack(blob)
    if unpacked is None:
        return _bytes_summary(blob)
    return _json_safe(unpacked)


def _read_bool_array(stream: _SceneStream, count: int, label: str) -> List[bool]:
    return [stream.bool(f"{label}[{idx}]") for idx in range(count)]


def _read_int_dict(stream: _SceneStream, label: str) -> Dict[str, int]:
    count = _safe_count(stream.i32(f"{label} count"), label, 200000)
    out: Dict[str, int] = {}
    for _ in range(count):
        key = stream.i32(f"{label} key")
        value = stream.i32(f"{label} value")
        out[str(key)] = value
    return out


def _read_route_point_info(stream: _SceneStream, version: str) -> Dict[str, Any]:
    item: Dict[str, Any] = {
        "dicKey": stream.i32("route point key"),
        "changeAmount": _read_change_amount(stream),
        "speed": stream.f32("route point speed"),
        "easeType": stream.i32("route point ease"),
    }
    if _version_cmp(version, "1.0.3") == 0:
        item["legacy_unused"] = stream.bool("route point unused")
    if _version_cmp(version, "1.0.4.1") >= 0:
        item["connection"] = stream.i32("route connection")
        item["aidInfo"] = {
            "dicKey": stream.i32("route aid key"),
            "changeAmount": _read_change_amount(stream),
            "isInit": stream.bool("route aid init"),
        }
    if _version_cmp(version, "1.0.4.2") >= 0:
        item["link"] = stream.bool("route link")
    return item


def _read_camera_data(stream: _SceneStream) -> Dict[str, Any]:
    version = stream.i32("camera version")
    data: Dict[str, Any] = {
        "version": version,
        "position": _vec3_dict(stream.vector3()),
        "rotation": _vec3_dict(stream.vector3()),
    }
    if version == 1:
        data["deprecated_distance"] = stream.f32("camera old distance")
        data["distance"] = {"x": 0.0, "y": 0.0, "z": 0.0}
    else:
        data["distance"] = _vec3_dict(stream.vector3())
    data["fieldOfView"] = stream.f32("camera fov")
    return data


def _read_light_info_base(stream: _SceneStream) -> Dict[str, Any]:
    return {
        "color": _read_color_string(stream),
        "intensity": stream.f32("light intensity"),
        "rot": [stream.f32("light rot0"), stream.f32("light rot1")],
        "shadow": stream.bool("light shadow"),
    }


def _safe_count(value: int, label: str, max_count: int = 200000) -> int:
    if value < 0 or value > max_count:
        raise ValueError(tr("report.safe_count.text_c067f24da0", value1=label, value2=value))
    return value


def _parse_scene_base(stream: _SceneStream) -> dict[str, Any]:
    dic_key = stream.i32("dicKey")
    position = stream.vector3()
    rotation = stream.vector3()
    scale = stream.vector3()
    return {
        "dic_key": dic_key,
        "position": position,
        "rotation": rotation,
        "scale": scale,
        "tree_state": stream.i32("treeState"),
        "visible": stream.bool("visible"),
    }


def _make_scene_node(
    *,
    path: str,
    key: str,
    obj_type: int,
    depth: int,
    base: dict[str, Any],
) -> SceneObjectSummary:
    return SceneObjectSummary(
        path=path,
        key=key,
        dic_key=int(base.get("dic_key", 0)),
        object_type=obj_type,
        type_label=OBJECT_TYPE_LABELS.get(obj_type, tr("report.scene_object_type_counts.text_422e59cef9", value1=obj_type)),
        depth=depth,
        visible=bool(base.get("visible", True)),
        tree_state=int(base.get("tree_state", 0)),
        position=base.get("position", (0.0, 0.0, 0.0)),
        rotation=base.get("rotation", (0.0, 0.0, 0.0)),
        scale=base.get("scale", (1.0, 1.0, 1.0)),
        fields={
            "base": {
                "dicKey": int(base.get("dic_key", 0)),
                "position": _vec3_dict(base.get("position", (0.0, 0.0, 0.0))),
                "rotation": _vec3_dict(base.get("rotation", (0.0, 0.0, 0.0))),
                "scale": _vec3_dict(base.get("scale", (1.0, 1.0, 1.0))),
                "treeState": int(base.get("tree_state", 0)),
                "visible": bool(base.get("visible", True)),
            }
        },
    )


def _parse_child_objects(stream: _SceneStream, version: str, depth: int, path: str) -> list[SceneObjectSummary]:
    count = _safe_count(stream.i32("child count"), tr("report.parse_child_objects.text_ee9b596f9f"), 50000)
    out: list[SceneObjectSummary] = []
    for idx in range(count):
        child_type = stream.i32("child type")
        child_path = f"{path}/{idx}:{child_type}"
        out.extend(_parse_scene_object(stream, version, child_type, depth=depth, key=str(idx), path=child_path))
    return out


def _parse_char_object_after_card(stream: _SceneStream, version: str, node: SceneObjectSummary, path: str, depth: int) -> list[SceneObjectSummary]:
    children: list[SceneObjectSummary] = []
    char_fields = node.fields.setdefault("character", {})
    bones_count = _safe_count(stream.i32("bones count"), tr("report.parse_char_object_after_card.text_64a6abed21"), 200000)
    bones: Dict[str, Any] = {}
    for _ in range(bones_count):
        bones[str(stream.i32("bone key"))] = _read_bone_info(stream)
    char_fields["bones"] = bones
    ik_count = _safe_count(stream.i32("ik count"), "IK", 200000)
    ik_targets: Dict[str, Any] = {}
    for _ in range(ik_count):
        ik_targets[str(stream.i32("ik key"))] = _read_bone_info(stream)
    char_fields["ik_targets"] = ik_targets
    child_group_count = _safe_count(stream.i32("character child group count"), tr("report.parse_char_object_after_card.text_c01ba70597"), 50000)
    total_child_count = 0
    child_groups: Dict[str, int] = {}
    for _ in range(child_group_count):
        child_key = stream.i32("character child key")
        group_path = f"{path}/char:{child_key}"
        parsed = _parse_child_objects(stream, version, depth + 1, group_path)
        direct_count = len([item for item in parsed if item.depth == depth + 1])
        total_child_count += direct_count
        child_groups[str(child_key)] = direct_count
        children.extend(parsed)
    node.child_count = total_child_count
    char_fields["child_groups"] = child_groups

    char_fields["kinematic_mode"] = stream.i32("kinematic mode")
    char_fields["anime_info"] = {
        "group": stream.i32("anime group"),
        "category": stream.i32("anime category"),
        "no": stream.i32("anime no"),
    }
    char_fields["hand_patterns"] = [stream.i32("hand pattern left"), stream.i32("hand pattern right")]
    char_fields["nipple"] = stream.f32("nipple")
    char_fields["siru"] = list(stream.read(5, "siru"))
    char_fields["mouth_open"] = stream.f32("mouth open")
    char_fields["lip_sync"] = stream.bool("lip sync")
    char_fields["lookAtTarget"] = {
        "dicKey": stream.i32("lookAtTarget dicKey"),
        "changeAmount": _read_change_amount(stream),
    }
    char_fields["enable_ik"] = stream.bool("enable ik")
    char_fields["active_ik"] = _read_bool_array(stream, 5, "active ik")
    char_fields["enable_fk"] = stream.bool("enable fk")
    char_fields["active_fk"] = _read_bool_array(stream, 7, "active fk")
    char_fields["expression"] = _read_bool_array(stream, 8 if _version_cmp(version, "0.0.9") >= 0 else 4, "expression")
    char_fields["anime_speed"] = stream.f32("anime speed")
    char_fields["anime_pattern"] = stream.f32("anime pattern")
    char_fields["anime_option_visible"] = stream.bool("anime option visible")
    char_fields["is_anime_force_loop"] = stream.bool("anime force loop")
    voice_count = _safe_count(stream.i32("voice count"), tr("report.parse_char_object_after_card.text_7a73e125c1"), 200000)
    voices: list[dict[str, int]] = []
    for _ in range(voice_count):
        voices.append({
            "group": stream.i32("voice group"),
            "category": stream.i32("voice category"),
            "no": stream.i32("voice no"),
        })
    char_fields["voiceCtrl"] = {"list": voices, "repeat": stream.i32("voice repeat")}
    char_fields["visible_son"] = stream.bool("visible son")
    char_fields["son_length"] = stream.f32("son length")
    char_fields["visible_simple"] = stream.bool("visible simple")
    char_fields["simple_color"] = _read_color_len(stream, "b")
    char_fields["anime_option_param"] = [stream.f32("anime option param 0"), stream.f32("anime option param 1")]
    char_fields["neck_byte_data"] = _bytes_summary(stream.len_bytes("i", "neck byte data"))
    char_fields["eyes_byte_data"] = _bytes_summary(stream.len_bytes("i", "eyes byte data"))
    char_fields["anime_normalized_time"] = stream.f32("anime normalized time")
    char_fields["dic_access_group"] = _read_int_dict(stream, "access group")
    char_fields["dic_access_no"] = _read_int_dict(stream, "access no")
    return children


def _parse_scene_object(stream: _SceneStream, version: str, obj_type: int, *, depth: int, key: str, path: str) -> list[SceneObjectSummary]:
    start = stream.pos
    base = _parse_scene_base(stream)
    node = _make_scene_node(path=path, key=key, obj_type=obj_type, depth=depth, base=base)
    nodes = [node]
    try:
        if obj_type == 0:
            node.sex = stream.i32("sex")
            node.fields.setdefault("character", {})["sex"] = node.sex
            parsed = _parse_embedded_character(stream.data, stream.pos, len(nodes) - 1)
            if parsed is None:
                raise ValueError(tr("report.parse_scene_object.text_f1ff0ffcec", value1=stream.pos))
            char_info, _card_bytes = parsed
            node.character_name = char_info.display_name
            node.name = node.character_name
            node.fields["character"]["embedded_card"] = {
                "offset": char_info.offset,
                "end_offset": char_info.end_offset,
                "product_no": char_info.product_no,
                "header": char_info.header,
                "version": char_info.version,
                "face_image_size": char_info.face_image_size,
                "block_names": list(char_info.block_names),
                "lastname": char_info.lastname,
                "firstname": char_info.firstname,
                "nickname": char_info.nickname,
                "required_mod_guids": list(char_info.required_mod_guids),
            }
            stream.pos = char_info.end_offset
            nodes.extend(_parse_char_object_after_card(stream, version, node, path, depth))
        elif obj_type == 1:
            item_fields = node.fields.setdefault("item", {})
            node.item_group = stream.i32("item group")
            node.item_category = stream.i32("item category")
            node.item_no = stream.i32("item no")
            item_fields["group"] = node.item_group
            item_fields["category"] = node.item_category
            item_fields["no"] = node.item_no
            if _version_cmp(version, "1.1.1.0") >= 0:
                item_fields["anime_pattern"] = stream.i32("item anime pattern")
            else:
                item_fields["anime_pattern"] = 0
            item_fields["anime_speed"] = stream.f32("item anime speed")
            color_count = 8 if _version_cmp(version, "0.0.3") >= 0 else 7
            colors: list[Any] = []
            for _ in range(color_count):
                colors.append(_read_color_string(stream))
            if color_count < 8:
                colors.append({"r": 1.0, "g": 1.0, "b": 1.0, "a": 1.0})
            item_fields["colors"] = colors
            patterns: list[dict[str, Any]] = []
            for _ in range(3):
                patterns.append(_read_pattern_info(stream))
            item_fields["patterns"] = patterns
            item_fields["alpha"] = stream.f32("item alpha")
            if _version_cmp(version, "0.0.4") >= 0:
                item_fields["line_color"] = _read_color_string(stream)
                item_fields["line_width"] = stream.f32("item line width")
            else:
                item_fields["line_color"] = {"r": 128.0 / 255.0, "g": 128.0 / 255.0, "b": 128.0 / 255.0, "a": 1.0}
                item_fields["line_width"] = 1.0
            if _version_cmp(version, "0.0.7") >= 0:
                item_fields["emission_color"] = _read_color_string(stream)
                item_fields["emission_power"] = stream.f32("item emission power")
                item_fields["light_cancel"] = stream.f32("item light cancel")
            else:
                item_fields["emission_color"] = {"r": 1.0, "g": 1.0, "b": 1.0, "a": 1.0}
                item_fields["emission_power"] = 0.0
                item_fields["light_cancel"] = 0.0
            if _version_cmp(version, "0.0.6") >= 0:
                item_fields["panel"] = _read_pattern_info(stream)
            else:
                item_fields["panel"] = {"key": 0, "file_path": "", "clamp": True, "uv": {"x": 0.0, "y": 0.0, "z": 1.0, "w": 1.0}, "rot": 0.0}
            item_fields["enable_fk"] = stream.bool("item enable fk")
            bones_count = _safe_count(stream.i32("item bones count"), tr("report.parse_scene_object.text_d80152bf10"), 200000)
            bones: Dict[str, Any] = {}
            for _ in range(bones_count):
                bone_key = stream.string()
                bones[bone_key] = _read_bone_info(stream)
            item_fields["bones"] = bones
            if _version_cmp(version, "1.0.1") >= 0:
                item_fields["enable_dynamic_bone"] = stream.bool("item enable dynamic bone")
            else:
                item_fields["enable_dynamic_bone"] = True
            item_fields["anime_normalized_time"] = stream.f32("item anime normalized time")
            children = _parse_child_objects(stream, version, depth + 1, path)
            node.child_count = len([item for item in children if item.depth == depth + 1])
            item_fields["child_count"] = node.child_count
            nodes.extend(children)
        elif obj_type == 2:
            light_fields = node.fields.setdefault("light", {})
            node.light_no = stream.i32("light no")
            light_fields["no"] = node.light_no
            light_fields["color"] = {
                "r": stream.f32("light color r"),
                "g": stream.f32("light color g"),
                "b": stream.f32("light color b"),
                "a": stream.f32("light color a"),
            }
            light_fields["intensity"] = stream.f32("light intensity")
            light_fields["range"] = stream.f32("light range")
            light_fields["spotAngle"] = stream.f32("light spotAngle")
            light_fields["shadow"] = stream.bool("light shadow")
            light_fields["enable"] = stream.bool("light enable")
            light_fields["drawTarget"] = stream.bool("light drawTarget")
        elif obj_type == 3:
            node.name = stream.string()
            folder_fields = node.fields.setdefault("folder", {})
            folder_fields["name"] = node.name
            children = _parse_child_objects(stream, version, depth + 1, path)
            node.child_count = len([item for item in children if item.depth == depth + 1])
            folder_fields["child_count"] = node.child_count
            nodes.extend(children)
        elif obj_type == 4:
            node.name = stream.string()
            route_fields = node.fields.setdefault("route", {})
            route_fields["name"] = node.name
            children = _parse_child_objects(stream, version, depth + 1, path)
            node.child_count = len([item for item in children if item.depth == depth + 1])
            route_fields["child_count"] = node.child_count
            nodes.extend(children)
            route_count = _safe_count(stream.i32("route point count"), tr("report.parse_scene_object.text_59b0d24652"), 200000)
            route_fields["route_points"] = [_read_route_point_info(stream, version) for _ in range(route_count)]
            if _version_cmp(version, "1.0.3") >= 0:
                route_fields["active"] = stream.bool("route active")
                route_fields["loop"] = stream.bool("route loop")
                route_fields["visibleLine"] = stream.bool("route visibleLine")
            if _version_cmp(version, "1.0.4") >= 0:
                route_fields["orient"] = stream.i32("route orient")
            if _version_cmp(version, "1.0.4.1") >= 0:
                route_fields["color"] = _read_color_string(stream)
        elif obj_type == 5:
            node.name = stream.string()
            node.camera_active = stream.bool("camera active")
            node.fields["camera"] = {"name": node.name, "active": node.camera_active}
        elif obj_type == 7:
            text_fields = node.fields.setdefault("text", {})
            node.text_id = stream.i32("text id")
            text_fields["id"] = node.text_id
            text_fields["color"] = _read_color_string(stream)
            text_fields["outlineColor"] = _read_color_string(stream)
            text_fields["outlineSize"] = stream.f32("outline size")
            text_raw = stream.len_bytes("i", "text msgpack")
            text_fields["textInfos"] = _msgpack_or_bytes_summary(text_raw)
        else:
            raise ValueError(tr("report.parse_scene_object.text_fdf6d00bd6", value1=obj_type))
    except Exception as exc:
        node.parse_error = f"{exc} (start={start}, pos={stream.pos})"
        raise
    return nodes


def _parse_scene_environment(stream: _SceneStream, version: str, object_stream_end: int) -> SceneEnvironmentSummary:
    env = SceneEnvironmentSummary(object_stream_end=object_stream_end)
    try:
        env.map_id = stream.i32("map")
        env.map_transform = _read_change_amount(stream)
        env.sun_light_type = stream.i32("sunLightType")
        env.map_option = stream.bool("mapOption")
        env.ace_no = stream.i32("aceNo")
        env.settings.update({
            "map": env.map_id,
            "caMap": env.map_transform,
            "sunLightType": env.sun_light_type,
            "mapOption": env.map_option,
            "aceNo": env.ace_no,
        })
        if _version_cmp(version, "0.0.2") >= 0:
            env.ace_blend = stream.f32("aceBlend")
            env.settings["aceBlend"] = env.ace_blend
            env.settings["enableAOE"] = stream.bool("enableAOE")
            env.settings["aoeColor"] = _read_color_len(stream, "b")
            env.settings["aoeRadius"] = stream.f32("aoe radius")
        elif _version_cmp(version, "0.0.1") <= 0:
            env.settings["deprecated_v001_bool"] = stream.bool("deprecated bool")
            env.settings["deprecated_v001_float"] = stream.f32("deprecated float")
            env.settings["deprecated_v001_string"] = stream.len_bytes("b", "deprecated string", max_len=4096).decode("utf-8", errors="replace")
        env.enable_bloom = stream.bool("enableBloom")
        env.settings["enableBloom"] = env.enable_bloom
        env.settings["bloomIntensity"] = stream.f32("bloom intensity")
        env.settings["bloomBlur"] = stream.f32("bloom blur")
        if _version_cmp(version, "0.0.2") >= 0:
            env.settings["bloomThreshold"] = stream.f32("bloom threshold")
        elif _version_cmp(version, "0.0.1") <= 0:
            env.settings["deprecated_v001_bool2"] = stream.bool("deprecated bool2")
        env.enable_depth = stream.bool("enableDepth")
        env.settings["enableDepth"] = env.enable_depth
        env.settings["depthFocalSize"] = stream.f32("depth focal")
        env.settings["depthAperture"] = stream.f32("depth aperture")
        env.enable_vignette = stream.bool("enableVignette")
        env.settings["enableVignette"] = env.enable_vignette
        if _version_cmp(version, "0.0.1") <= 0:
            env.settings["deprecated_v001_float2"] = stream.f32("deprecated float2")
        env.enable_fog = stream.bool("enableFog")
        env.settings["enableFog"] = env.enable_fog
        if _version_cmp(version, "0.0.2") >= 0:
            env.settings["fogColor"] = _read_color_len(stream, "b")
            env.settings["fogHeight"] = stream.f32("fog height")
            env.settings["fogStartDistance"] = stream.f32("fog start")
        env.settings["enableSunShafts"] = stream.bool("enableSunShafts")
        if _version_cmp(version, "0.0.2") >= 0:
            env.settings["sunThresholdColor"] = _read_color_len(stream, "b")
            env.settings["sunColor"] = _read_color_len(stream, "b")
        if _version_cmp(version, "0.0.4") >= 0:
            env.settings["sunCaster"] = stream.i32("sunCaster")
        if _version_cmp(version, "0.0.2") >= 0:
            env.enable_shadow = stream.bool("enableShadow")
            env.settings["enableShadow"] = env.enable_shadow
        if _version_cmp(version, "0.0.4") >= 0:
            env.settings["faceNormal"] = stream.bool("faceNormal")
            env.settings["faceShadow"] = stream.bool("faceShadow")
            env.settings["lineColorG"] = stream.f32("lineColorG")
            env.settings["ambientShadow"] = _read_color_len(stream, "b")
        if _version_cmp(version, "0.0.5") >= 0:
            env.settings["lineWidthG"] = stream.f32("lineWidthG")
            env.settings["rampG"] = stream.i32("rampG")
            env.settings["ambientShadowG"] = stream.f32("ambientShadowG")
        if _version_cmp(version, "1.1.0.0") >= 0:
            env.settings["shaderType"] = stream.i32("shaderType")
        if _version_cmp(version, "1.1.2.0") >= 0:
            env.settings["skyInfo"] = _msgpack_or_bytes_summary(stream.len_bytes("i", "skyInfo", max_len=8 * 1024 * 1024))
        # Camera data: active camera + 10 saved slots.
        env.cameras.append({"slot": "current", **_read_camera_data(stream)})
        for idx in range(10):
            env.cameras.append({"slot": idx, **_read_camera_data(stream)})
        # Character and map lights.
        env.lights["character"] = _read_light_info_base(stream)
        env.lights["map"] = _read_light_info_base(stream)
        env.lights["map"]["type"] = stream.i32("map light type")
        # BGM / ENV / outside sound.
        env.audio["bgm"] = {
            "repeat": stream.i32("bgm repeat"),
            "no": stream.i32("bgm no"),
            "play": stream.bool("bgm play"),
        }
        env.audio["env"] = {
            "repeat": stream.i32("env repeat"),
            "no": stream.i32("env no"),
            "play": stream.bool("env play"),
        }
        env.audio["outside"] = {
            "repeat": stream.i32("outside repeat"),
            "fileName": stream.string(),
            "play": stream.bool("outside play"),
        }
        env.background = stream.string(max_len=4096)
        env.frame = stream.string(max_len=4096)
        env.tail = stream.string(max_len=4096)
        env.settings["background"] = env.background
        env.settings["frame"] = env.frame
        env.settings["tail"] = env.tail
        if stream.remaining() > 0:
            try:
                env.mod_header = stream.len_bytes("b", "mod header", max_len=4096).decode("utf-8", errors="replace")
                env.plugin_data["header"] = env.mod_header
                if stream.remaining() >= 4:
                    env.plugin_data["unknown"] = stream.i32("mod unknown")
                if stream.remaining() >= 4:
                    env.plugin_data["data"] = _msgpack_or_bytes_summary(stream.len_bytes("i", "mod data", max_len=128 * 1024 * 1024))
                if stream.remaining() > 0:
                    env.plugin_data["tail"] = _bytes_summary(stream.read(stream.remaining(), "mod tail"))
            except Exception:
                env.mod_header = ""
    except Exception as exc:
        env.parse_error = f"{exc} (pos={stream.pos})"
    return env


def parse_scene_object_tree(extra: bytes, header: SceneHeaderInfo) -> tuple[list[SceneObjectSummary], SceneEnvironmentSummary]:
    if header.parse_error:
        return [], SceneEnvironmentSummary(parse_error=header.parse_error)
    stream = _SceneStream(extra, 0)
    version = stream.string(max_len=64)
    count = _safe_count(stream.i32("top object count"), tr("report.parse_scene_object_tree.text_2eb7478817"), 50000)
    objects: list[SceneObjectSummary] = []
    try:
        for idx in range(count):
            key = stream.i32("top object key")
            obj_type = stream.i32("top object type")
            objects.extend(_parse_scene_object(stream, version, obj_type, depth=0, key=str(key), path=str(key)))
        object_stream_end = stream.pos
        env = _parse_scene_environment(stream, version, object_stream_end)
        env.object_stream_complete = True
        return objects, env
    except Exception as exc:
        env = SceneEnvironmentSummary(parse_error=f"{exc} (pos={stream.pos})", object_stream_end=stream.pos)
        return objects, env


def _scene_object_type_counts(objects: List[SceneObjectSummary]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for obj in objects:
        key = obj.type_label or tr("report.scene_object_type_counts.text_422e59cef9", value1=obj.object_type)
        counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items(), key=lambda item: item[0].lower()))


def inspect_scene_card(
    path: str | Path,
    *,
    progress_callback: Callable[[int, str], None] | None = None,
    include_dependencies: bool = True,
) -> KoiSceneInfo:
    path = Path(path)
    _emit_scene_progress(progress_callback, 2, "reading")
    payload = read_png_payload(path, keep_png_bytes=False)
    warnings: list[str] = []
    if not payload.is_png:
        _emit_scene_progress(progress_callback, 100, "complete")
        return KoiSceneInfo(path=str(path), file_name=path.name, is_png=False, is_scene=False, file_size=path.stat().st_size if path.exists() else 0, warnings=[payload.error or tr("report.inspect_scene_card.text_edeb0a2677")])
    extra = payload.extra_bytes or b""
    _emit_scene_progress(progress_callback, 10, "header")
    header = parse_scene_header(extra)
    is_scene = not bool(header.parse_error)
    if header.parse_error:
        warnings.append(tr("report.inspect_scene_card.text_78142333d9", value1=header.parse_error))
    _emit_scene_progress(progress_callback, 18, "characters")
    embedded_pairs = find_embedded_scene_characters(extra) if is_scene else []
    embedded = [item for item, _ in embedded_pairs]
    scene_objects: list[SceneObjectSummary] = []
    environment = SceneEnvironmentSummary()
    _emit_scene_progress(progress_callback, 28, "objects")
    if is_scene:
        scene_objects, environment = parse_scene_object_tree(extra, header)
        if environment.parse_error and not scene_objects:
            warnings.append(tr("report.inspect_scene_card.text_0abaa4216e", value1=environment.parse_error))
    _emit_scene_progress(progress_callback, 38, "timeline")
    timeline = (
        analyze_scene_timeline_bytes(extra, scene_objects=scene_objects)
        if is_scene
        else SceneTimelineInfo(
            classification="unknown",
            classification_confidence="low",
            parse_error=tr("timeline.error.not_scene"),
        )
    )
    all_requirements: list[ModRequirement] = []
    if include_dependencies:
        _emit_scene_progress(progress_callback, 68, "dependencies")
        requirements = filter_zipmod_requirements(extract_requirements_from_bytes(extra, source="scene_extra")) if is_scene else []
        embedded_requirements = [
            ModRequirement(guid=guid, source="scene_embedded_kkex")
            for item in embedded
            for guid in item.required_mod_guids
        ]
        all_requirements = requirements + embedded_requirements
    else:
        _emit_scene_progress(progress_callback, 72, "report")
    required_mod_guids = _unique_requirement_guids(all_requirements)
    if is_scene and header.object_count >= 0 and not embedded:
        warnings.append(tr("report.inspect_scene_card.text_df595cae0f"))
    _emit_scene_progress(progress_callback, 96, "report")
    info = KoiSceneInfo(
        path=str(path),
        file_name=path.name,
        is_png=True,
        is_scene=is_scene,
        file_size=path.stat().st_size if path.exists() else 0,
        png_size=payload.png_size,
        extra_size=payload.extra_size,
        version=header.version,
        object_count=header.object_count,
        first_object_type=header.first_object_type,
        first_object_type_label=header.first_object_type_label,
        game_hint=_scene_game_hint(embedded) if is_scene else "",
        embedded_character_count=len(embedded),
        required_mod_count=len(required_mod_guids),
        object_type_counts=_scene_object_type_counts(scene_objects) if scene_objects else (_scene_object_line_counts(header, embedded) if is_scene else {}),
        dependency_source_counts=_dependency_source_counts(all_requirements) if is_scene else {},
        required_mod_guids=required_mod_guids,
        embedded_characters=embedded,
        scene_objects=scene_objects,
        environment=environment,
        timeline=timeline,
        analysis_notes=_scene_analysis_notes(header, embedded, all_requirements, scene_objects, environment) if is_scene else [],
        warnings=warnings,
        dependencies_analyzed=bool(include_dependencies),
    )
    _emit_scene_progress(progress_callback, 100, "complete")
    return info


def inspect_scene_card_process_job(path: str, connection, include_dependencies: bool = False) -> None:
    """Run scene analysis in a child process and stream progress through a pipe."""

    try:
        info = inspect_scene_card(
            path,
            progress_callback=lambda value, stage: connection.send(("progress", value, stage)),
            include_dependencies=include_dependencies,
        )
        connection.send(("finished", info))
    except Exception as exc:
        try:
            connection.send(("failed", str(exc)))
        except Exception:
            pass
    finally:
        try:
            connection.close()
        except Exception:
            pass


def _scene_info_dict(info: KoiSceneInfo) -> Dict[str, Any]:
    return asdict(info)


def scene_info_json(info: KoiSceneInfo) -> str:
    return json.dumps(_scene_info_dict(info), ensure_ascii=False, indent=2)


def export_scene_info_json(info: KoiSceneInfo, target: str | Path) -> str:
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(scene_info_json(info), encoding="utf-8")
    return str(target)


def scene_info_to_text(info: KoiSceneInfo) -> str:
    lines: list[str] = []
    lines.append(tr("report.scene_info_to_text.text_4e946c0f96"))
    lines.append("")
    lines.append(tr("report.scene_info_to_text.text_4eb1f70d70"))
    lines.append(tr("report.scene_info_to_text.text_0f19a91ad0", value1=info.path))
    lines.append(f"  PNG：{tr("report.scene_info_to_text.text_30160a21b9") if info.is_png else tr("report.scene_info_to_text.text_8bf5c10ad9")}")
    lines.append(tr("report.scene_info_to_text.text_f98ca985df", value1=tr("report.scene_info_to_text.text_30160a21b9") if info.is_scene else tr("report.scene_info_to_text.text_8bf5c10ad9")))
    lines.append(tr("report.scene_info_to_text.text_de0a391c48", value1=info.game_hint or '-'))
    lines.append(tr("report.scene_info_to_text.text_49a960cb0e", value1=info.version or '-'))
    lines.append(tr("report.scene_info_to_text.text_ac84bdf21e", value1=info.png_size))
    lines.append(tr("report.scene_info_to_text.text_f84bbe18ee", value1=info.extra_size))
    lines.append("")
    lines.append(tr("report.scene_info_to_text.text_4f6e03f641"))
    lines.append(tr("report.scene_info_to_text.text_91af955cc7", value1=info.object_count if info.object_count >= 0 else '-'))
    lines.append(tr("report.scene_info_to_text.text_38891f8a6d", value1=info.first_object_type_label or '-'))
    if info.object_type_counts:
        for key, value in info.object_type_counts.items():
            lines.append(f"  {key}：{value}")
    lines.append(tr("report.scene_info_to_text.text_33fb069e07", value1=info.embedded_character_count))
    if info.dependencies_analyzed:
        lines.append(tr("report.scene_info_to_text.text_26bf0cefc5", value1=info.required_mod_count))
    if info.environment and (info.environment.map_id >= 0 or info.environment.tail or info.environment.mod_header):
        lines.append("")
        lines.append(tr("report.scene_info_to_text.text_6d5da5efb3"))
        lines.append(tr("report.scene_info_to_text.text_c868bd5cd8", value1=info.environment.map_id if info.environment.map_id >= 0 else '-'))
        lines.append(tr("report.scene_info_to_text.text_f231112c74", value1=info.environment.background or '-'))
        lines.append(tr("report.scene_info_to_text.text_cfa9668d1e", value1=info.environment.frame or '-'))
        lines.append(tr("report.scene_info_to_text.text_69e228397d", value1=info.environment.tail or '-'))
        lines.append(tr("report.scene_info_to_text.text_80fe5be20f", value1=info.environment.mod_header or '-'))
    timeline = info.timeline
    lines.append("")
    lines.append(tr("timeline.report.title"))
    lines.append(tr("timeline.report.classification", value=tr(f"timeline.classification.{timeline.classification}")))
    lines.append(tr("timeline.report.present", value=tr("common.yes") if timeline.timeline_present else tr("common.no")))
    lines.append(
        tr(
            "timeline.report.duration",
            value=format_timeline_duration(timeline.duration_seconds, known=timeline.duration_known),
        )
    )
    lines.append(tr("timeline.report.sfx", value=tr("common.yes") if timeline.sfx_detected else tr("common.no")))
    lines.append(tr("timeline.report.confidence", value=tr(f"timeline.confidence.{timeline.classification_confidence}")))
    lines.append(
        tr(
            "timeline.report.tracks",
            tracks=timeline.interpolable_count,
            keyframes=timeline.keyframe_count,
            character=timeline.character_motion_track_count,
        )
    )
    if timeline.studio_animation_reference_count:
        lines.append(tr("timeline.report.presets", count=timeline.studio_animation_reference_count))
    if timeline.parse_error:
        lines.append(tr("timeline.report.error", value=timeline.parse_error))
    for warning in timeline.warnings:
        lines.append(f"  - {warning}")
    if info.scene_objects:
        lines.append("")
        lines.append(tr("report.scene_info_to_text.text_6c259752a2"))
        max_objects = 120
        for obj in info.scene_objects[:max_objects]:
            indent = "  " + "  " * obj.depth
            name = obj.display_name
            state = tr("report.scene_info_to_text.text_fcafc66aea") if obj.visible else tr("report.scene_info_to_text.text_bb0e7e01aa")
            details: list[str] = []
            if obj.object_type == 0 and obj.sex >= 0:
                details.append(f"sex={obj.sex}")
            if obj.object_type == 1 and obj.item_group >= 0:
                details.append(f"item={obj.item_group}/{obj.item_category}/{obj.item_no}")
            if obj.object_type == 2 and obj.light_no >= 0:
                details.append(f"light={obj.light_no}")
            if obj.object_type == 5:
                details.append("active" if obj.camera_active else "inactive")
            if obj.child_count:
                details.append(f"children={obj.child_count}")
            pos = ", ".join(f"{value:.3g}" for value in obj.position)
            detail_text = f" | {'; '.join(details)}" if details else ""
            lines.append(f"{indent}- {obj.type_label} #{obj.dic_key}：{name} [{state}] pos=({pos}){detail_text}")
            if obj.parse_error:
                lines.append(tr("report.scene_info_to_text.text_e5c9a97d5b", value1=indent, value2=obj.parse_error))
        if len(info.scene_objects) > max_objects:
            lines.append(tr("report.scene_info_to_text.text_ceb73248bd", value1=len(info.scene_objects) - max_objects))
    if info.embedded_characters:
        lines.append("")
        lines.append(tr("report.scene_info_to_text.text_07258a39a1"))
        for item in info.embedded_characters:
            blocks = ", ".join(item.block_names[:8]) if item.block_names else "-"
            if len(item.block_names) > 8:
                blocks += f" ... +{len(item.block_names) - 8}"
            lines.append(f"  #{item.index + 1} {item.display_name}")
            lines.append(tr("report.scene_info_to_text.text_ddd76c3267", value1=item.header, value2=item.version))
            lines.append(tr("report.scene_info_to_text.text_7cc2a5e972", value1=item.offset, value2=item.end_offset, value3=item.face_image_size))
            lines.append(tr("report.scene_info_to_text.text_c1d4048229", value1=blocks))
            if info.dependencies_analyzed:
                lines.append(tr("report.scene_info_to_text.text_b418d6a6c3", value1=item.required_mod_count))
            if info.dependencies_analyzed and item.required_mod_guids:
                sample = ", ".join(item.required_mod_guids[:8])
                if len(item.required_mod_guids) > 8:
                    sample += f" ... +{len(item.required_mod_guids) - 8}"
                lines.append(tr("report.scene_info_to_text.text_53d9a759ce", value1=sample))
    if info.dependencies_analyzed and info.dependency_source_counts:
        lines.append("")
        lines.append(tr("report.scene_info_to_text.text_efa4cb443d"))
        for source, count in info.dependency_source_counts.items():
            lines.append(f"  {_dependency_source_label(source)}：{count}")
    if info.dependencies_analyzed and info.required_mod_guids:
        lines.append("")
        lines.append(tr("report.scene_info_to_text.text_23ad5dfcaf"))
        max_items = 80
        for guid in info.required_mod_guids[:max_items]:
            lines.append(f"  - {guid}")
        if len(info.required_mod_guids) > max_items:
            lines.append(tr("report.scene_info_to_text.text_0501d86cce", value1=len(info.required_mod_guids) - max_items))
    if info.analysis_notes:
        lines.append("")
        lines.append(tr("report.scene_info_to_text.text_34de12ce43"))
        for item in info.analysis_notes:
            lines.append(f"  - {item}")
    if info.warnings:
        lines.append("")
        lines.append(tr("report.scene_info_to_text.text_69fe6d3160"))
        for item in info.warnings:
            lines.append(f"  - {item}")
    return "\n".join(lines)


def extract_scene_characters(scene_path: str | Path, output_dir: str | Path) -> List[str]:
    scene_path = Path(scene_path)
    output_dir = Path(output_dir)
    payload = read_png_payload(scene_path)
    if not payload.is_png or not payload.extra_bytes:
        raise ValueError(tr("report.extract_scene_characters.text_f8499e0446"))
    header = parse_scene_header(payload.extra_bytes)
    if header.parse_error:
        raise ValueError(tr("report.extract_scene_characters.text_e611ce0660", value1=header.parse_error))
    pairs = find_embedded_scene_characters(payload.extra_bytes)
    if not pairs:
        return []
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    stem = scene_path.stem
    for item, card_bytes in pairs:
        safe_name = item.display_name.replace("/", "_").replace("\\", "_").strip() or f"character_{item.index + 1}"
        target = output_dir / f"{stem}_scene_chara_{item.index + 1:02d}_{safe_name}.png"
        if target.exists():
            base = target.with_suffix("")
            suffix = target.suffix
            i = 1
            while target.exists():
                target = Path(f"{base}_{i}{suffix}")
                i += 1
        target.write_bytes(card_bytes)
        written.append(str(target))
    return written


def _dedupe_requirements(requirements: List[ModRequirement]) -> List[ModRequirement]:
    by_guid: Dict[str, ModRequirement] = {}
    for req in requirements:
        guid = req.guid.strip().lower()
        if guid:
            by_guid.setdefault(guid, req)
    return [by_guid[g] for g in sorted(by_guid)]


def _is_scene_plugin_guid(guid: str) -> bool:
    value = str(guid or "").strip().lower()
    if not value:
        return True
    if value[0] in {"!", "-", "#", "%", "&"}:
        return True
    if value in KNOWN_PLUGIN_GUIDS:
        return True
    parts = {part for part in value.replace("-", ".").replace("_", ".").split(".") if part}
    if "bepinex" in parts:
        return True
    plugin_markers = {
        "abmdata",
        "abmplugin",
        "blendshapecreator",
        "clothingblendshape",
    }
    return bool(parts & plugin_markers)


def extract_scene_zipmod_requirements(scene_path: str | Path) -> List[ModRequirement]:
    """Extract only zipmod-like GUID requirements from a KK/KKS scene card.

    Scene cards can contain Studio object data, embedded characters, plugin
    records, and effect settings.  The Mod repository queue only补齐 zipmod
    GUIDs, so this intentionally avoids shader/plugin output.
    """
    scene = Path(scene_path)
    try:
        payload = read_png_payload(scene, keep_png_bytes=False)
    except Exception:
        return []
    if not payload.is_png:
        return []
    blob = payload.extra_bytes or b""
    header = parse_scene_header(blob)
    if header.parse_error:
        return []

    try:
        embedded_pairs = find_embedded_scene_characters(blob)
    except Exception:
        embedded_pairs = []

    scene_blob = bytearray(blob)
    for item, _raw in embedded_pairs:
        try:
            start = max(0, int(getattr(item, "offset", 0) or 0))
            end = min(len(scene_blob), int(getattr(item, "end_offset", 0) or 0))
        except Exception:
            start = end = 0
        if start < end:
            scene_blob[start:end] = b"\x00" * (end - start)

    by_guid: Dict[str, ModRequirement] = {}
    for req in extract_zipmod_requirements_from_bytes(bytes(scene_blob), source="scene_modid"):
        guid = str(req.guid or "").strip().lower()
        if guid and not _is_scene_plugin_guid(guid):
            by_guid.setdefault(guid, req)

    for item, _raw in embedded_pairs:
        for raw_guid in list(getattr(item, "required_mod_guids", []) or []):
            guid = str(raw_guid or "").strip().lower()
            if guid and not _is_scene_plugin_guid(guid):
                by_guid.setdefault(guid, ModRequirement(guid=guid, source="scene_embedded_kkex"))
    return [by_guid[g] for g in sorted(by_guid)]


def parse_scene_zipmod_requirements_job(
    payload: tuple[int, str],
) -> tuple[int, str, list[ModRequirement], float, str]:
    """Picklable scene dependency task for ProcessPoolExecutor callers."""
    import time

    index, path = payload
    started = time.perf_counter()
    try:
        required = list(extract_scene_zipmod_requirements(path))
        return int(index), str(path), required, time.perf_counter() - started, ""
    except Exception as exc:
        return int(index), str(path), [], time.perf_counter() - started, str(exc)


def _scan_scene_index(root: str | Path | None, source_key: str | None):
    if not root or not str(root).strip():
        return None
    path = Path(root)
    if not path.is_dir():
        return scan_zipmods_result_cached(path)
    if source_key:
        scan = load_global_zipmod_scan(source_key, path)
        if scan is not None:
            return scan
    scan = scan_zipmods_result_cached(path)
    scan.warnings.append(tr("report.scan_index.text_26e3b0f467"))
    return scan


def analyze_scene_mod_dependencies(
    scene_path: str | Path,
    game_mods_path: str | Path,
    repository_path: str | Path | None = None,
    *,
    game: str = "kk",
) -> DependencyCheckResult:
    scene = Path(scene_path)
    payload = read_png_payload(scene)
    blob = payload.extra_bytes if payload.is_png else scene.read_bytes()
    header = parse_scene_header(blob if payload.is_png else b"")
    if payload.is_png and header.parse_error:
        required = []
    else:
        required = _dedupe_requirements(extract_scene_zipmod_requirements(scene))
    game_key = f"{(game or 'kk').lower()}_mods"
    game_scan = _scan_scene_index(game_mods_path, game_key)
    if game_scan is None:
        game_scan = ZipmodScanResult(root=str(game_mods_path or ""))
    repo = Path(repository_path) if repository_path else None
    repo_scan = _scan_scene_index(repo, "mod_repository") if repo and str(repo).strip() else None
    repo_index: Dict[str, ZipmodInfo] = repo_scan.index if repo_scan else {}

    installed: list[ModRequirement] = []
    missing: list[ModRequirement] = []
    available: list[ModRequirement] = []
    not_found: list[ModRequirement] = []
    resolutions: dict[str, DependencyResolution] = {}
    for req in required:
        req_key = str(req.guid or "").strip().lower()
        game_hit = lookup_zipmod_hit(game_scan.index, req.guid)
        if game_hit is not None:
            installed.append(req)
            info = game_hit.info
            resolutions[req_key] = DependencyResolution(
                guid=req_key,
                status="installed",
                source="game",
                matched_guid=game_hit.matched_guid,
                primary_guid=game_hit.primary_guid,
                match_method=game_hit.match_method,
                mod_name=info.name or info.file_name or game_hit.primary_guid,
                relative_path=info.relative_path or "",
                path=info.path or "",
            )
        else:
            missing.append(req)
            repo_hit = lookup_zipmod_hit(repo_index, req.guid)
            if repo_hit is not None:
                available.append(req)
                info = repo_hit.info
                resolutions[req_key] = DependencyResolution(
                    guid=req_key,
                    status="available",
                    source="repository",
                    matched_guid=repo_hit.matched_guid,
                    primary_guid=repo_hit.primary_guid,
                    match_method=repo_hit.match_method,
                    mod_name=info.name or info.file_name or repo_hit.primary_guid,
                    relative_path=info.relative_path or "",
                    path=info.path or "",
                )
            else:
                not_found.append(req)
                resolutions[req_key] = DependencyResolution(guid=req_key, status="not_found", source="none")

    warnings: list[str] = []
    if not required:
        warnings.append(tr("report.analyze_scene_mod_dependencies.text_74b37bbe58"))
    warnings.append(tr("report.analyze_scene_mod_dependencies.text_b58c1bd782"))
    if not repo or not str(repo).strip():
        warnings.append(tr("report.analyze_scene_mod_dependencies.text_1e2033d529"))
    for item in getattr(game_scan, "warnings", []) or []:
        warnings.append(tr("report.scene_dependency_report_to_text.text_cc91c48e01", value1=item))
    if repo_scan:
        for item in getattr(repo_scan, "warnings", []) or []:
            warnings.append(tr("report.batch_report_to_text.text_e4b5ffb6e5", value1=item))

    return DependencyCheckResult(
        card_path=str(scene),
        game=game,
        game_mods_path=str(game_mods_path),
        repository_path=str(repo) if repo else "",
        card_type="scene",
        required=required,
        installed=installed,
        missing=missing,
        available=available,
        not_found=not_found,
        game_duplicates=game_scan.duplicates,
        repo_duplicates=repo_scan.duplicates if repo_scan else [],
        game_bad_files=game_scan.bad_files,
        repo_bad_files=repo_scan.bad_files if repo_scan else [],
        repo_index=repo_index,
        game_index=game_scan.index,
        warnings=warnings,
        resolutions=resolutions,
    )


def scene_dependency_report_to_text(result: DependencyCheckResult) -> str:
    lines = [
        tr("report.scene_dependency_report_to_text.text_5b3e6d99d5"),
        tr("report.scene_dependency_report_to_text.text_0188ed4abc", value1=result.card_path),
        tr("report.scene_dependency_report_to_text.text_6d9e4bca24", value1=result.game.upper()),
        tr("report.scene_dependency_report_to_text.text_cc91c48e01", value1=result.game_mods_path or tr("report.scene_dependency_report_to_text.text_55a04b58cd")),
        tr("report.batch_report_to_text.text_e4b5ffb6e5", value1=result.repository_path or tr("report.scene_dependency_report_to_text.text_55a04b58cd")),
        "",
        tr("report.scene_dependency_report_to_text.text_c1d840cb7b", value1=len(result.required)),
        tr("report.scene_dependency_report_to_text.text_abe0edbd95", value1=len(result.installed)),
        tr("report.scene_dependency_report_to_text.text_7ece682fd2", value1=len(result.missing)),
        tr("report.scene_dependency_report_to_text.text_b34292347a", value1=len(result.available)),
        tr("report.scene_dependency_report_to_text.text_f7e9b65141", value1=len(result.not_found)),
    ]
    def add_section(title: str, items: List[ModRequirement]) -> None:
        lines.append("")
        lines.append(title)
        if not items:
            lines.append(tr("report.add_section.text_bffa3fc145"))
            return
        for item in items[:200]:
            suffix = f" | {item.source}" if item.source else ""
            resolution = result.resolution_for(item.guid) if hasattr(result, "resolution_for") else None
            note_parts: list[str] = []
            if resolution is not None:
                if resolution.matched_guid and resolution.matched_guid != resolution.guid:
                    note_parts.append(tr("report.add_section.text_bf154f552f", value1=resolution.matched_guid))
                if resolution.primary_guid and resolution.primary_guid not in {resolution.guid, resolution.matched_guid}:
                    note_parts.append(tr("report.add_section.text_975e7460ac", value1=resolution.primary_guid))
                if resolution.match_method and resolution.match_method != "exact":
                    note_parts.append(tr("report.add_section.text_0d3dd76e2b", value1=resolution.match_method))
            note = f" | {' | '.join(note_parts)}" if note_parts else ""
            lines.append(f"  - {item.guid}{suffix}{note}")
        if len(items) > 200:
            lines.append(tr("report.add_section.text_3e828976c2", value1=len(items) - 200))
    add_section(tr("report.scene_dependency_report_to_text.text_fcbcc79da6"), result.missing)
    add_section(tr("report.scene_dependency_report_to_text.text_4999ff25a1"), result.available)
    add_section(tr("report.scene_dependency_report_to_text.text_23cf9137b4"), result.not_found)
    if result.warnings:
        lines.append("")
        lines.append(tr("report.scene_dependency_report_to_text.text_ed00fc7f20"))
        for item in result.warnings:
            lines.append(f"  - {item}")
    if result.game_bad_files or result.repo_bad_files:
        lines.append("")
        lines.append(tr("report.scene_dependency_report_to_text.text_17aa055281"))
        for item in (result.game_bad_files + result.repo_bad_files)[:100]:
            lines.append(f"  - {item}")
    return "\n".join(lines)
