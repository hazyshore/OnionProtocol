from __future__ import annotations


from app.i18n import tr
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional

from .errors import KoiLoaderError

try:
    import msgpack  # type: ignore
    HAS_MSGPACK = True
except Exception:  # pragma: no cover
    msgpack = None  # type: ignore
    HAS_MSGPACK = False


@dataclass
class ChaListEntry:
    list_name: str
    id: int
    category_no: int = -1
    name: str = ""
    main_ab: str = ""
    main_data: str = ""
    thumb_ab: str = ""
    thumb_tex: str = ""
    source_path: str = ""
    raw_info: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ChaListData:
    list_name: str
    category_no: int = -1
    source_path: str = ""
    lst_key: List[str] = field(default_factory=list)
    entries: List[ChaListEntry] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


# i18n: exclude-start - source field names from Japanese ChaListData payloads
_FIELD_ALIASES: Dict[str, tuple[str, ...]] = {
    "id": ("id", "Id", "ID", "no", "No", "番号"),
    "category_no": ("categoryNo", "CategoryNo", "category", "Category", "category_no"),
    "name": ("Name", "name", "名前", "表示名"),
    "main_ab": ("MainAB", "mainAB", "main_ab", "MainAb", "MainABName"),
    "main_data": ("MainData", "mainData", "main_data", "MainDataName"),
    "thumb_ab": ("ThumbAB", "thumbAB", "thumb_ab", "ThumbnailAB"),
    "thumb_tex": ("ThumbTex", "thumbTex", "thumb_tex", "ThumbnailTex"),
}
# i18n: exclude-end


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
        raise KoiLoaderError(tr("report.require_msgpack.text_84ad6aec9d"))


def _unpack(data: bytes) -> Any:
    _require_msgpack()
    return msgpack.unpackb(data, raw=False, strict_map_key=False)  # type: ignore[union-attr]


def _key_text(key: Any) -> str:
    if isinstance(key, bytes):
        return key.decode("utf-8", errors="replace")
    return str(key)


def _as_int(value: Any, default: int = -1) -> int:
    if isinstance(value, bool):
        return int(value)
    try:
        return int(value)
    except Exception:
        return default


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace").strip()
    return str(value).strip()


def _normalise_mapping(obj: Any) -> Dict[str, Any]:
    if not isinstance(obj, Mapping):
        return {}
    return {_key_text(k): v for k, v in obj.items()}


def _get_any(mapping: Mapping[str, Any], *names: str, default: Any = None) -> Any:
    lowered = {str(k).lower(): v for k, v in mapping.items()}
    for name in names:
        if name in mapping:
            return mapping[name]
        value = lowered.get(name.lower())
        if value is not None:
            return value
    return default


def _field(mapping: Mapping[str, Any], canonical: str, default: Any = None) -> Any:
    return _get_any(mapping, *_FIELD_ALIASES.get(canonical, (canonical,)), default=default)


def _list_keys(root: Mapping[str, Any]) -> List[str]:
    raw = _get_any(root, "lstKey", "lstKeys", "keys", "listKeys", default=[])
    if not isinstance(raw, (list, tuple)):
        return []
    return [_as_text(item) for item in raw]


def _dict_info_to_fields(dict_info: Any, lst_key: List[str]) -> Dict[str, Any]:
    if not isinstance(dict_info, Mapping):
        return {}
    out: dict[str, Any] = {}
    for raw_key, value in dict_info.items():
        key_text = _key_text(raw_key)
        key_name = key_text
        try:
            key_index = int(raw_key)
            if 0 <= key_index < len(lst_key) and lst_key[key_index]:
                key_name = lst_key[key_index]
        except Exception:
            pass
        out[key_name] = value
    return out


def _positional_info_to_fields(items: Any, lst_key: List[str]) -> Dict[str, Any]:
    if not isinstance(items, (list, tuple)):
        return {}
    out: dict[str, Any] = {}
    for index, value in enumerate(items):
        key_name = lst_key[index] if 0 <= index < len(lst_key) and lst_key[index] else str(index)
        out[key_name] = value
    return out


def _entry_fields(item: Any, lst_key: List[str]) -> Dict[str, Any]:
    if isinstance(item, (bytes, bytearray)):
        try:
            item = _unpack(bytes(item))
        except Exception:
            return {}
    if isinstance(item, (list, tuple)):
        return _positional_info_to_fields(item, lst_key)
    if not isinstance(item, Mapping):
        return {}
    item_map = _normalise_mapping(item)
    dict_info = _get_any(item_map, "dictInfo", "dict", "info", "rawInfo", default=None)
    fields = _dict_info_to_fields(dict_info, lst_key)
    if not fields:
        fields = _positional_info_to_fields(dict_info, lst_key)
    # Entry-level fields should win when they are explicit.
    for key, value in item_map.items():
        if key == "dictInfo":
            continue
        fields.setdefault(key, value)
    return fields


def _iter_dict_list(root: Mapping[str, Any]) -> Iterable[tuple[Any, Any]]:
    raw = _get_any(root, "dictList", "list", "entries", "items", default=None)
    if raw is None:
        # Some dumped samples are already {id: entry} style.
        candidates = [(k, v) for k, v in root.items() if str(k).isdigit()]
        if candidates:
            yield from candidates
        return
    if isinstance(raw, Mapping):
        yield from raw.items()
        return
    if isinstance(raw, (list, tuple)):
        for index, item in enumerate(raw):
            yield index, item


def parse_chalist_bytes(data: bytes, *, list_name: str = "", source_path: str = "") -> ChaListData:
    """Parse a KK/KKS ChaListData TextAsset exported as .bytes.

    Supported shape is the common msgpack object containing ``categoryNo``,
    ``lstKey`` and ``dictList``.  The parser is deliberately tolerant and keeps
    raw fields so later game-specific adapters can refine edge cases.
    """

    if not data:
        raise KoiLoaderError(tr("report.parse_chalist_bytes.text_9084fab1ed"))
    try:
        root_obj = _unpack(data)
    except Exception as exc:
        raise KoiLoaderError(tr("report.parse_chalist_bytes.text_94410493b2", value1=exc)) from exc
    if not isinstance(root_obj, Mapping):
        raise KoiLoaderError(tr("report.parse_chalist_bytes.text_fcede2cb08", value1=type(root_obj).__name__))

    root = _normalise_mapping(root_obj)
    category_no = _as_int(_get_any(root, "categoryNo", "CategoryNo", "category", default=-1), -1)
    lst_key = _list_keys(root)
    result = ChaListData(list_name=list_name, category_no=category_no, source_path=source_path, lst_key=lst_key)

    for raw_id, raw_entry in _iter_dict_list(root):
        fields = _entry_fields(raw_entry, lst_key)
        entry_id = _as_int(_field(fields, "id", default=raw_id), _as_int(raw_id, -1))
        if entry_id < 0:
            continue
        entry_category = _as_int(_field(fields, "category_no", default=category_no), category_no)
        entry = ChaListEntry(
            list_name=list_name,
            id=entry_id,
            category_no=entry_category,
            name=_as_text(_field(fields, "name", default="")),
            main_ab=_as_text(_field(fields, "main_ab", default="")),
            main_data=_as_text(_field(fields, "main_data", default="")),
            thumb_ab=_as_text(_field(fields, "thumb_ab", default="")),
            thumb_tex=_as_text(_field(fields, "thumb_tex", default="")),
            source_path=source_path,
            raw_info={str(k): _jsonable(v) for k, v in fields.items()},
        )
        result.entries.append(entry)

    if not result.entries:
        result.warnings.append(tr("report.parse_chalist_bytes.text_0ebae41927"))
    return result


def parse_chalist_file(path: str | Path, *, list_name: str | None = None) -> ChaListData:
    path = Path(path)
    name = list_name or path.stem
    return parse_chalist_bytes(path.read_bytes(), list_name=name, source_path=str(path))


def _jsonable(value: Any) -> Any:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, Mapping):
        return {str(_jsonable(k)): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def chalist_to_json(data: ChaListData) -> str:
    return json.dumps(data.to_dict(), ensure_ascii=False, indent=2)
