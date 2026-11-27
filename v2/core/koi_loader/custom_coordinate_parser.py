from __future__ import annotations


from app.i18n import tr
import io
import struct
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable, List, Mapping, Optional, Sequence, Tuple

from .character_data import KoiCharacterData
from .errors import KoiLoaderError
from .game_profiles import KoiGameProfile, detect_profile_from_header, get_game_profile
from .face_style_parser import ParsedFaceStyle, parse_face_style

try:
    import msgpack  # type: ignore
    HAS_MSGPACK = True
except Exception:  # pragma: no cover
    msgpack = None  # type: ignore
    HAS_MSGPACK = False


@dataclass
class ParsedHair:
    part_ids: List[int] = field(default_factory=list)
    raw_object: Any = None
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"part_ids": list(self.part_ids), "warnings": list(self.warnings), "raw_preview": _preview_value(self.raw_object)}


@dataclass
class ParsedCustom:
    face_raw: Any = None
    face_style: ParsedFaceStyle = field(default_factory=ParsedFaceStyle)
    body_raw: Any = None
    hair: ParsedHair = field(default_factory=ParsedHair)
    chunk_count: int = 0
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "chunk_count": self.chunk_count,
            "hair": self.hair.to_dict(),
            "warnings": list(self.warnings),
            "face_style": self.face_style.to_dict(),
            "face_preview": _preview_value(self.face_raw),
            "body_preview": _preview_value(self.body_raw),
        }


@dataclass
class ParsedAccessorySlot:
    slot_index: int
    type_id: int = 120
    item_id: int = 0
    parent_key: str = ""
    add_move_position: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    add_move_rotation: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    add_move_scale: Tuple[float, float, float] = (1.0, 1.0, 1.0)

    @property
    def occupied(self) -> bool:
        return self.type_id != 120 or self.item_id != 0 or bool(self.parent_key)

    def to_dict(self) -> dict:
        return {
            "slot_index": self.slot_index,
            "type_id": self.type_id,
            "item_id": self.item_id,
            "parent_key": self.parent_key,
            "add_move_position": list(self.add_move_position),
            "add_move_rotation": list(self.add_move_rotation),
            "add_move_scale": list(self.add_move_scale),
            "occupied": self.occupied,
        }


@dataclass
class ParsedColorInfo:
    base_color: Tuple[float, float, float, float] = (1.0, 1.0, 1.0, 1.0)
    pattern_color: Tuple[float, float, float, float] = (1.0, 1.0, 1.0, 1.0)
    pattern: int = 0
    tiling: Tuple[float, float] = (0.0, 0.0)

    def to_dict(self) -> dict:
        return {
            "base_color": list(self.base_color),
            "pattern_color": list(self.pattern_color),
            "pattern": int(self.pattern),
            "tiling": list(self.tiling),
        }


@dataclass
class ParsedCoordinateSet:
    index: int
    clothes_part_ids: List[int] = field(default_factory=list)
    sub_part_ids: List[int] = field(default_factory=list)
    clothes_colors: List[List[ParsedColorInfo]] = field(default_factory=list)
    accessory_ids: List[int] = field(default_factory=list)
    accessory_slots: List[ParsedAccessorySlot] = field(default_factory=list)
    raw_object: Any = None
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "clothes_part_ids": list(self.clothes_part_ids),
            "sub_part_ids": list(self.sub_part_ids),
            "clothes_colors": [[color.to_dict() for color in slot] for slot in self.clothes_colors],
            "accessory_ids": list(self.accessory_ids),
            "accessory_slots": [slot.to_dict() for slot in self.accessory_slots],
            "warnings": list(self.warnings),
            "raw_preview": _preview_value(self.raw_object),
        }


@dataclass
class ParsedCoordinate:
    sets: List[ParsedCoordinateSet] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"sets": [item.to_dict() for item in self.sets], "warnings": list(self.warnings)}


@dataclass
class ParsedCharacterIds:
    source_path: str
    product_no: int
    header: str
    version: str
    profile_key: str = "kk"
    profile_title: str = "Koikatsu / Koikatu"
    custom: ParsedCustom = field(default_factory=ParsedCustom)
    coordinate: ParsedCoordinate = field(default_factory=ParsedCoordinate)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "source_path": self.source_path,
            "product_no": self.product_no,
            "header": self.header,
            "version": self.version,
            "profile_key": self.profile_key,
            "profile_title": self.profile_title,
            "custom": self.custom.to_dict(),
            "coordinate": self.coordinate.to_dict(),
            "warnings": list(self.warnings),
        }


def _require_msgpack() -> None:
    global msgpack, HAS_MSGPACK
    if not HAS_MSGPACK:
        try:
            import msgpack as _msgpack  # type: ignore
        except Exception:
            _msgpack = None  # type: ignore
        if _msgpack is not None:
            msgpack = _msgpack  # type: ignore
            HAS_MSGPACK = True
            return
    if not HAS_MSGPACK:
        raise KoiLoaderError(tr("report.require_msgpack.text_5b65a5822c"))


def _unpack(data: bytes) -> Any:
    _require_msgpack()
    return msgpack.unpackb(data, raw=False, strict_map_key=False)  # type: ignore[union-attr]


def _try_unpack(data: bytes) -> Optional[Any]:
    try:
        return _unpack(data)
    except Exception:
        return None


def _read_len_prefixed_msgpack_sequence(data: bytes) -> List[Any]:
    pos = 0
    out: list[Any] = []
    while pos < len(data):
        if pos + 4 > len(data):
            return []
        length = struct.unpack_from("<I", data, pos)[0]
        if length <= 0 or length > len(data) - pos - 4:
            if data[pos] == 0 and pos + 5 <= len(data):
                pos += 1
                continue
            return []
        start = pos + 4
        end = start + int(length)
        value = _try_unpack(data[start:end])
        if value is None:
            return []
        out.append(value)
        pos = end
    return out


def _decode_nested_msgpack(value: Any, *, depth: int = 0, max_depth: int = 8) -> Any:
    if depth >= max_depth:
        return value
    if isinstance(value, (bytes, bytearray)):
        unpacked = _try_unpack(bytes(value))
        if unpacked is None:
            chunks = _read_len_prefixed_msgpack_sequence(bytes(value))
            if not chunks:
                return value
            return _decode_nested_msgpack(chunks, depth=depth + 1, max_depth=max_depth)
        return _decode_nested_msgpack(unpacked, depth=depth + 1, max_depth=max_depth)
    if isinstance(value, Mapping):
        return {
            _decode_nested_msgpack(key, depth=depth + 1, max_depth=max_depth): _decode_nested_msgpack(
                item, depth=depth + 1, max_depth=max_depth
            )
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_decode_nested_msgpack(item, depth=depth + 1, max_depth=max_depth) for item in value]
    if isinstance(value, tuple):
        return tuple(_decode_nested_msgpack(item, depth=depth + 1, max_depth=max_depth) for item in value)
    return value


def _read_7bit_int(stream: io.BytesIO) -> Optional[int]:
    result = 0
    shift = 0
    while shift < 35:
        raw = stream.read(1)
        if not raw:
            return None
        byte = raw[0]
        result |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            return result
        shift += 7
    return None


def _read_prefixed_chunks(data: bytes, *, expected: int = 0) -> List[Any]:
    """Try common KK/KKS length-prefixed MessagePack layouts.

    The current KK sample uses three length-prefixed Custom chunks.  This helper
    tries int32, uint32, int64 and .NET BinaryWriter 7-bit length prefixes so the
    parser is not married to a single dump style.
    """

    candidates: list[list[Any]] = []
    for fmt in ("<i", "<I", "<q"):
        parsed = _read_chunks_struct(data, fmt)
        if parsed:
            candidates.append(parsed)
    parsed_7bit = _read_chunks_7bit(data)
    if parsed_7bit:
        candidates.append(parsed_7bit)
    if not candidates:
        direct = _try_unpack(data)
        return [direct] if direct is not None else []
    if expected:
        exact = [items for items in candidates if len(items) == expected]
        if exact:
            return max(exact, key=len)
    return max(candidates, key=len)


def _read_chunks_struct(data: bytes, fmt: str) -> List[Any]:
    size = struct.calcsize(fmt)
    pos = 0
    out: list[Any] = []
    while pos + size <= len(data):
        length = struct.unpack_from(fmt, data, pos)[0]
        pos += size
        if length < 0 or length > len(data) - pos:
            return []
        chunk = data[pos : pos + int(length)]
        pos += int(length)
        value = _try_unpack(chunk)
        if value is None:
            return []
        out.append(value)
    if pos != len(data):
        return []
    return out


def _read_chunks_7bit(data: bytes) -> List[Any]:
    stream = io.BytesIO(data)
    out: list[Any] = []
    while stream.tell() < len(data):
        length = _read_7bit_int(stream)
        if length is None or length < 0 or length > len(data) - stream.tell():
            return []
        chunk = stream.read(length)
        value = _try_unpack(chunk)
        if value is None:
            return []
        out.append(value)
    return out


def _to_int(value: Any) -> Optional[int]:
    if isinstance(value, bool):
        return int(value)
    try:
        ivalue = int(value)
    except Exception:
        return None
    if -1 <= ivalue <= 100000:
        return ivalue
    return None


def _key_text(key: Any) -> str:
    if isinstance(key, bytes):
        return key.decode("utf-8", errors="replace")
    return str(key)


def _is_id_key(key: Any) -> bool:
    text = _key_text(key).lower()
    return text in {"id", "no", "partsid", "partid", "idmain", "mainid", "hairid", "clothesid", "itemid"}


def _interesting_key(key: Any, needles: Sequence[str]) -> bool:
    text = _key_text(key).replace("_", "").replace("-", "").lower()
    return any(needle in text for needle in needles)


def _extract_id_from_part(obj: Any) -> Optional[int]:
    if isinstance(obj, Mapping):
        # Prefer explicit id-like keys.
        for key, value in obj.items():
            if _is_id_key(key):
                ivalue = _to_int(value)
                if ivalue is not None:
                    return ivalue
        # KK parts objects often carry the main selection in the first small int.
        for value in obj.values():
            ivalue = _to_int(value)
            if ivalue is not None:
                return ivalue
    if isinstance(obj, (list, tuple)):
        for value in obj:
            ivalue = _to_int(value)
            if ivalue is not None:
                return ivalue
    return _to_int(obj)


def _candidate_sequences(obj: Any, *, target_len: int, context: str = "") -> List[Tuple[int, List[int]]]:
    found: list[tuple[int, list[int]]] = []
    if isinstance(obj, Mapping):
        for key, value in obj.items():
            next_context = f"{context}/{_key_text(key)}"
            key_lower = _key_text(key).lower()
            boost = 0
            if any(word in key_lower for word in ("hair", "parts", "cloth", "coordinate", "clothes", "sub")):
                boost += 30
            for score, seq in _candidate_sequences(value, target_len=target_len, context=next_context):
                found.append((score + boost, seq))
        return found
    if isinstance(obj, (list, tuple)):
        # Direct list of ids.
        direct = [_to_int(item) for item in obj]
        if len(obj) >= target_len and all(value is not None for value in direct[:target_len]):
            seq = [int(value) for value in direct[:target_len] if value is not None]
            found.append((80 if len(seq) == target_len else 40, seq))
        # List of part objects.
        part_ids = [_extract_id_from_part(item) for item in obj]
        if len(obj) >= target_len and all(value is not None for value in part_ids[:target_len]):
            seq = [int(value) for value in part_ids[:target_len] if value is not None]
            found.append((100 if len(seq) == target_len else 60, seq))
        for item in obj:
            found.extend(_candidate_sequences(item, target_len=target_len, context=context))
    return found


def _pick_sequence(obj: Any, *, target_len: int, needles: Sequence[str] = ()) -> List[int]:
    # Targeted key lookup first.
    direct = _extract_from_named_keys(obj, target_len=target_len, needles=needles)
    if direct:
        return direct[:target_len]
    candidates = _candidate_sequences(obj, target_len=target_len)
    if not candidates:
        return []
    candidates.sort(key=lambda item: (item[0], sum(1 for v in item[1] if v != 0)), reverse=True)
    return candidates[0][1][:target_len]


def _extract_from_named_keys(obj: Any, *, target_len: int, needles: Sequence[str]) -> List[int]:
    if isinstance(obj, Mapping):
        for key, value in obj.items():
            if _interesting_key(key, needles):
                seq = _sequence_from_value(value, target_len=target_len)
                if seq:
                    return seq
        for value in obj.values():
            seq = _extract_from_named_keys(value, target_len=target_len, needles=needles)
            if seq:
                return seq
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            seq = _extract_from_named_keys(item, target_len=target_len, needles=needles)
            if seq:
                return seq
    return []


def _sequence_from_value(value: Any, *, target_len: int) -> List[int]:
    if isinstance(value, (list, tuple)):
        direct = [_to_int(item) for item in value]
        if len(value) >= target_len and all(item is not None for item in direct[:target_len]):
            return [int(item) for item in direct[:target_len] if item is not None]
        part_ids = [_extract_id_from_part(item) for item in value]
        if len(value) >= target_len and all(item is not None for item in part_ids[:target_len]):
            return [int(item) for item in part_ids[:target_len] if item is not None]
    return []


def _find_int_lists_by_key(obj: Any, needles: Sequence[str], *, max_len: int = 16) -> List[int]:
    if isinstance(obj, Mapping):
        for key, value in obj.items():
            if _interesting_key(key, needles):
                seq = _compact_int_list(value, max_len=max_len)
                if seq:
                    return seq
        for value in obj.values():
            seq = _find_int_lists_by_key(value, needles, max_len=max_len)
            if seq:
                return seq
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            seq = _find_int_lists_by_key(item, needles, max_len=max_len)
            if seq:
                return seq
    return []


def _compact_int_list(value: Any, *, max_len: int = 16) -> List[int]:
    if not isinstance(value, (list, tuple)):
        return []
    out: list[int] = []
    for item in value[:max_len]:
        ivalue = _extract_id_from_part(item)
        if ivalue is None:
            return []
        out.append(int(ivalue))
    return out


def _coordinate_segment(obj: Any, index: int) -> Any:
    if isinstance(obj, (list, tuple)):
        if index == 0:
            for item in obj:
                if _looks_like_clothes_segment(item):
                    return item
        if index == 1:
            for item in obj:
                if _looks_like_accessory_segment(item):
                    return item
    if isinstance(obj, (list, tuple)) and 0 <= index < len(obj):
        return obj[index]
    return obj


def _looks_like_clothes_segment(value: Any) -> bool:
    if not isinstance(value, Mapping):
        return False
    parts = value.get("parts")
    if not isinstance(parts, (list, tuple)) or len(parts) < 9:
        return False
    if "subPartsId" in value or "hideBraOpt" in value or "hideShortsOpt" in value:
        return True
    return all(isinstance(item, Mapping) and "id" in item for item in parts[:9])


def _looks_like_accessory_segment(value: Any) -> bool:
    if not isinstance(value, Mapping):
        return False
    parts = value.get("parts")
    if not isinstance(parts, (list, tuple)) or len(parts) < 10:
        return False
    for item in parts:
        if isinstance(item, Mapping) and ("type" in item or "parentKey" in item):
            return True
    return False


def _extract_coordinate_clothes(obj: Any) -> List[int]:
    clothes_obj = _coordinate_segment(obj, 0)
    if isinstance(clothes_obj, Mapping):
        parts = clothes_obj.get("parts")
        seq = _sequence_from_value(parts, target_len=9)
        if seq:
            return seq[:9]
    return _pick_sequence(obj, target_len=9, needles=("clothes", "cloth", "parts"))


def _extract_coordinate_sub_parts(obj: Any) -> List[int]:
    clothes_obj = _coordinate_segment(obj, 0)
    if isinstance(clothes_obj, Mapping):
        seq = _find_int_lists_by_key(clothes_obj, ("subpartsid", "subpart", "sub", "kind"), max_len=16)
        if seq:
            return seq
    return _find_int_lists_by_key(obj, ("subpartsid", "subpart", "sub", "kind"), max_len=16)


def _extract_coordinate_clothes_colors(obj: Any) -> List[List[ParsedColorInfo]]:
    clothes_obj = _coordinate_segment(obj, 0)
    if isinstance(clothes_obj, Mapping):
        parts = clothes_obj.get("parts")
        if isinstance(parts, (list, tuple)):
            return [_extract_part_color_info(item) for item in parts[:9]]
    colors = _find_color_info_lists(obj)
    return colors[:9]


def _extract_part_color_info(part_obj: Any) -> List[ParsedColorInfo]:
    if isinstance(part_obj, Mapping):
        for key in ("colorInfo", "colorInfos", "colors", "colourInfo"):
            value = part_obj.get(key)
            parsed = _parse_color_info_list(value)
            if parsed:
                return parsed
        for key, value in part_obj.items():
            if "color" in _key_text(key).lower() or "colour" in _key_text(key).lower():
                parsed = _parse_color_info_list(value)
                if parsed:
                    return parsed
    return []


def _find_color_info_lists(obj: Any) -> List[List[ParsedColorInfo]]:
    found: list[list[ParsedColorInfo]] = []
    if isinstance(obj, Mapping):
        for key, value in obj.items():
            key_lower = _key_text(key).lower()
            if "colorinfo" in key_lower or "colourinfo" in key_lower:
                parsed = _parse_color_info_list(value)
                if parsed:
                    found.append(parsed)
            found.extend(_find_color_info_lists(value))
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            found.extend(_find_color_info_lists(item))
    return found


def _parse_color_info_list(value: Any) -> List[ParsedColorInfo]:
    if not isinstance(value, (list, tuple)):
        return []
    out: list[ParsedColorInfo] = []
    for item in value[:8]:
        parsed = _parse_color_info(item)
        if parsed is not None:
            out.append(parsed)
    return out


def _parse_color_info(value: Any) -> Optional[ParsedColorInfo]:
    if isinstance(value, Mapping):
        base = _rgba_from_value(value.get("baseColor") or value.get("color") or value.get("mainColor"))
        pattern_color = _rgba_from_value(value.get("patternColor") or value.get("subColor"))
        tiling = _tiling_from_value(value.get("tiling"))
        pattern = _to_int(value.get("pattern"))
        if base is None and pattern_color is None:
            return None
        return ParsedColorInfo(
            base_color=base or (1.0, 1.0, 1.0, 1.0),
            pattern_color=pattern_color or (1.0, 1.0, 1.0, 1.0),
            pattern=0 if pattern is None else int(pattern),
            tiling=tiling or (0.0, 0.0),
        )
    rgba = _rgba_from_value(value)
    if rgba is not None:
        return ParsedColorInfo(base_color=rgba)
    return None


def _rgba_from_value(value: Any) -> Optional[Tuple[float, float, float, float]]:
    if isinstance(value, Mapping):
        lower = {_key_text(key).lower(): item for key, item in value.items()}
        if all(key in lower for key in ("r", "g", "b")):
            return _coerce_rgba([lower.get("r"), lower.get("g"), lower.get("b"), lower.get("a", 1.0)])
    if isinstance(value, (list, tuple)) and len(value) >= 3:
        return _coerce_rgba(value[:4])
    return None


def _coerce_rgba(values: Sequence[Any]) -> Optional[Tuple[float, float, float, float]]:
    out: list[float] = []
    for item in list(values)[:4]:
        try:
            out.append(float(item))
        except Exception:
            return None
    if len(out) < 3:
        return None
    while len(out) < 4:
        out.append(1.0)
    if any(value > 1.01 for value in out[:4]):
        out = [value / 255.0 for value in out]
    return tuple(max(0.0, min(1.0, value)) for value in out[:4])  # type: ignore[return-value]


def _tiling_from_value(value: Any) -> Optional[Tuple[float, float]]:
    if not isinstance(value, (list, tuple)) or len(value) < 2:
        return None
    try:
        return (float(value[0]), float(value[1]))
    except Exception:
        return None


def _extract_accessory_slots(obj: Any) -> List[ParsedAccessorySlot]:
    accessory_obj = _coordinate_segment(obj, 1)
    if not isinstance(accessory_obj, Mapping):
        return []
    parts = accessory_obj.get("parts")
    if not isinstance(parts, (list, tuple)):
        return []
    slots: list[ParsedAccessorySlot] = []
    for slot_index, item in enumerate(parts[:20]):
        if not isinstance(item, Mapping):
            continue
        type_id = _to_int(item.get("type"))
        item_id = _to_int(item.get("id"))
        parent_key = item.get("parentKey", "")
        add_pos, add_rot, add_scale = _parse_accessory_add_move(item.get("addMove"))
        slots.append(
            ParsedAccessorySlot(
                slot_index=slot_index,
                type_id=120 if type_id is None else int(type_id),
                item_id=0 if item_id is None else int(item_id),
                parent_key=str(parent_key or ""),
                add_move_position=add_pos,
                add_move_rotation=add_rot,
                add_move_scale=add_scale,
            )
        )
    return [slot for slot in slots if slot.occupied]


def _parse_accessory_add_move(value: Any) -> Tuple[Tuple[float, float, float], Tuple[float, float, float], Tuple[float, float, float]]:
    pos = (0.0, 0.0, 0.0)
    rot = (0.0, 0.0, 0.0)
    scale = (1.0, 1.0, 1.0)
    moves: Any = None
    if isinstance(value, Mapping):
        moves = value.get("values") or value.get("moves") or value.get("move") or value.get("data")
        pos = _float3(value.get("pos") or value.get("position") or value.get("p"), default=pos)
        rot = _float3(value.get("rot") or value.get("rotation") or value.get("r"), default=rot)
        scale = _float3(value.get("scale") or value.get("s"), default=scale)
    elif isinstance(value, (list, tuple)):
        moves = value[2] if len(value) >= 3 else value
    if isinstance(moves, (list, tuple)) and moves:
        pos = _float3(moves[0] if len(moves) > 0 else None, default=pos)
        rot = _float3(moves[1] if len(moves) > 1 else None, default=rot)
        scale = _float3(moves[2] if len(moves) > 2 else None, default=scale)
    return pos, rot, scale


def _parse_more_accessories_xml(xml_text: str) -> dict[int, list[ParsedAccessorySlot]]:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return {}
    if root.tag != "additionalAccessories":
        return {}
    by_coordinate: dict[int, list[ParsedAccessorySlot]] = {}
    for accessory_set in root.findall("accessorySet"):
        coordinate_index = _xml_int(accessory_set.attrib.get("type"))
        if coordinate_index is None:
            continue
        slots: list[ParsedAccessorySlot] = []
        for xml_slot_index, accessory in enumerate(accessory_set.findall("accessory")):
            type_id = _xml_int(accessory.attrib.get("type"), default=120)
            item_id = _xml_int(accessory.attrib.get("id"), default=0)
            parent_key = accessory.attrib.get("parentKey", "")
            if (type_id is None or type_id == 120) and not item_id and not parent_key:
                continue
            slots.append(
                ParsedAccessorySlot(
                    slot_index=20 + xml_slot_index,
                    type_id=120 if type_id is None else int(type_id),
                    item_id=0 if item_id is None else int(item_id),
                    parent_key=str(parent_key or ""),
                    add_move_position=_xml_float3(accessory.attrib, "addMove00", default=(0.0, 0.0, 0.0)),
                    add_move_rotation=_xml_float3(accessory.attrib, "addMove01", default=(0.0, 0.0, 0.0)),
                    add_move_scale=_xml_float3(accessory.attrib, "addMove02", default=(1.0, 1.0, 1.0)),
                )
            )
        if slots:
            by_coordinate[int(coordinate_index)] = slots
    return by_coordinate


def _xml_int(value: Any, *, default: Optional[int] = None) -> Optional[int]:
    if value is None or value == "":
        return default
    try:
        return int(value)
    except Exception:
        return default


def _xml_float3(attrs: Mapping[str, str], prefix: str, *, default: Tuple[float, float, float]) -> Tuple[float, float, float]:
    values: list[float] = []
    for axis in ("x", "y", "z"):
        raw = attrs.get(f"{prefix}{axis}")
        if raw is None:
            return default
        try:
            values.append(float(raw))
        except Exception:
            return default
    return (values[0], values[1], values[2])


def _extract_more_accessories_xml(value: Any) -> Optional[str]:
    value = _decode_nested_msgpack(value)
    if isinstance(value, Mapping):
        for key, item in value.items():
            key_text = _key_text(key)
            if key_text == "additionalAccessories" and isinstance(item, str):
                return item
            found = _extract_more_accessories_xml(item)
            if found:
                return found
    elif isinstance(value, (list, tuple)):
        for item in value:
            found = _extract_more_accessories_xml(item)
            if found:
                return found
    return None


def _extract_more_accessories_from_kkex(raw: bytes) -> dict[int, list[ParsedAccessorySlot]]:
    kkex = _decode_nested_msgpack(_try_unpack(raw))
    if not isinstance(kkex, Mapping):
        return {}
    for key, value in kkex.items():
        if _key_text(key).lower() != "moreaccessories":
            continue
        xml_text = _extract_more_accessories_xml(value)
        if not xml_text:
            return {}
        return _parse_more_accessories_xml(xml_text)
    return {}


def _merge_more_accessories(parsed: ParsedCoordinate, extra_slots: Mapping[int, list[ParsedAccessorySlot]]) -> None:
    if not extra_slots:
        return
    for coordinate_set in parsed.sets:
        additions = extra_slots.get(coordinate_set.index)
        if not additions:
            continue
        coordinate_set.accessory_slots.extend(additions)
        coordinate_set.accessory_ids = [slot.item_id for slot in coordinate_set.accessory_slots]
        coordinate_set.warnings.append(f"MoreAccessories: merged {len(additions)} extension accessory slots.")


def _float3(value: Any, *, default: Tuple[float, float, float]) -> Tuple[float, float, float]:
    if not isinstance(value, (list, tuple)) or len(value) < 3:
        return default
    out: list[float] = []
    for item in value[:3]:
        try:
            out.append(float(item))
        except Exception:
            return default
    return (out[0], out[1], out[2])


def parse_custom_block(raw: bytes) -> ParsedCustom:
    chunks = _read_prefixed_chunks(raw, expected=3)
    result = ParsedCustom(chunk_count=len(chunks))
    if len(chunks) >= 1:
        result.face_raw = chunks[0]
        result.face_style = parse_face_style(result.face_raw)
    if len(chunks) >= 2:
        result.body_raw = chunks[1]
    if len(chunks) >= 3:
        result.hair = parse_custom_hair(chunks[2])
    else:
        result.warnings.append(tr("report.parse_custom_block.text_b172c34747"))
        direct = _try_unpack(raw)
        if direct is not None:
            result.hair = parse_custom_hair(direct)
    return result


def parse_custom_hair(hair_obj: Any) -> ParsedHair:
    part_ids = _pick_sequence(hair_obj, target_len=4, needles=("hair", "part", "parts"))
    hair = ParsedHair(part_ids=part_ids, raw_object=hair_obj)
    if not part_ids:
        hair.warnings.append(tr("report.parse_custom_hair.text_22f64b9366"))
    return hair


def parse_coordinate_block(raw: bytes) -> ParsedCoordinate:
    parsed = ParsedCoordinate()
    direct = _decode_nested_msgpack(_try_unpack(raw))
    candidates: list[Any] = []
    if direct is not None:
        candidates = _normalise_coordinate_sets(direct)
    if not candidates:
        chunks = _read_prefixed_chunks(raw, expected=7)
        if chunks:
            chunks = [_decode_nested_msgpack(chunk) for chunk in chunks]
            candidates = chunks if len(chunks) >= 2 else _normalise_coordinate_sets(chunks[0])
    if not candidates:
        parsed.warnings.append(tr("report.parse_coordinate_block.text_38d5d13d93"))
        return parsed
    for index, item in enumerate(candidates[:7]):
        parsed.sets.append(parse_coordinate_set(item, index=index))
    return parsed


def _normalise_coordinate_sets(obj: Any) -> List[Any]:
    obj = _decode_nested_msgpack(obj)
    if isinstance(obj, Mapping):
        for key in ("coordinate", "coordinates", "coordinateList", "lstCoordinate", "clothesInfo", "clothes"):
            for raw_key, value in obj.items():
                if _key_text(raw_key).lower() == key.lower() and isinstance(value, (list, tuple)):
                    return list(value)
        # Some maps are {0: coordinate, 1: coordinate, ...}
        numeric_items = []
        for key, value in obj.items():
            try:
                numeric_items.append((int(key), value))
            except Exception:
                pass
        if len(numeric_items) >= 2:
            return [value for _, value in sorted(numeric_items, key=lambda item: item[0])]
    if isinstance(obj, (list, tuple)):
        if len(obj) == 7:
            return list(obj)
        # Avoid treating a clothes-part list as seven coordinate sets.
        if obj and not all(_to_int(item) is not None for item in obj[: min(len(obj), 9)]):
            return list(obj)
    return []


def parse_coordinate_set(obj: Any, *, index: int = 0) -> ParsedCoordinateSet:
    obj = _decode_nested_msgpack(obj)
    clothes = _extract_coordinate_clothes(obj)
    sub_parts = _extract_coordinate_sub_parts(obj)
    clothes_colors = _extract_coordinate_clothes_colors(obj)
    accessory_slots = _extract_accessory_slots(obj)
    accessories = [slot.item_id for slot in accessory_slots]
    if not accessories:
        accessories = _find_int_lists_by_key(obj, ("accessory", "accessories", "accessoriesparts", "acs"), max_len=20)
    parsed = ParsedCoordinateSet(
        index=index,
        clothes_part_ids=clothes,
        sub_part_ids=sub_parts,
        clothes_colors=clothes_colors,
        accessory_ids=accessories,
        accessory_slots=accessory_slots,
        raw_object=obj,
    )
    if not clothes:
        parsed.warnings.append(tr("report.parse_coordinate_set.text_9910520840"))
    if clothes and not clothes_colors:
        parsed.warnings.append(tr("report.parse_coordinate_set.text_ea48c486f1"))
    return parsed


def parse_character_card_ids(path: str | Path, *, game: str = "auto") -> ParsedCharacterIds:
    card = KoiCharacterData.load(path)
    # When the caller explicitly chooses KK/KKS, respect that choice.  Auto mode
    # uses the role-card header as a hint.  This keeps the parser suitable for
    # cross-checking KK samples against a KKS profile without silently snapping
    # back to the header-detected profile.
    if str(game or "auto").lower() == "auto":
        profile: KoiGameProfile = detect_profile_from_header(card.header, default="kk")
    else:
        profile = get_game_profile(game)
    result = ParsedCharacterIds(
        source_path=str(path),
        product_no=card.product_no,
        header=card.header,
        version=card.version,
        profile_key=profile.key,
        profile_title=profile.title,
        warnings=list(card.warnings),
    )
    custom_block = card.blocks.get("Custom")
    if custom_block:
        result.custom = parse_custom_block(custom_block.raw)
    else:
        result.warnings.append(tr("report.parse_character_card_ids.text_4a3a2618df"))
    coord_block = card.blocks.get("Coordinate")
    if coord_block:
        result.coordinate = parse_coordinate_block(coord_block.raw)
        kkex_block = card.blocks.get("KKEx")
        if kkex_block:
            _merge_more_accessories(result.coordinate, _extract_more_accessories_from_kkex(kkex_block.raw))
    else:
        result.warnings.append(tr("report.parse_character_card_ids.text_0c3e8c03f7"))
    return result


def _preview_value(value: Any, *, depth: int = 0) -> Any:
    if depth > 2:
        return "..."
    if isinstance(value, Mapping):
        out: dict[str, Any] = {}
        for index, (key, item) in enumerate(value.items()):
            if index >= 12:
                out["..."] = f"+{len(value) - index}"
                break
            out[_key_text(key)] = _preview_value(item, depth=depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        items = [_preview_value(item, depth=depth + 1) for item in list(value)[:16]]
        if len(value) > 16:
            items.append(f"+{len(value) - 16}")
        return items
    if isinstance(value, bytes):
        return f"<bytes {len(value)}>"
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)
