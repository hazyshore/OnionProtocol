from __future__ import annotations

import json
import re
import struct
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional

from .errors import KoiLoaderError, SafeWriteError
from .png_reader import read_png_payload
from .safe_writer import atomic_write_bytes, backup_file
from .personality import coerce_personality_id, game_label, is_personality_id_allowed, normalize_game_key, personality_display, personality_name as resolve_personality_name

try:
    import msgpack  # type: ignore
    HAS_MSGPACK = True
except Exception:  # pragma: no cover - depends on user environment
    msgpack = None  # type: ignore
    HAS_MSGPACK = False


_TEXT_FIELD_ALIASES: Dict[str, tuple[str, ...]] = {
    "lastname": ("lastname", "lastName", "familyName", "familyname"),
    "firstname": ("firstname", "firstName", "givenName", "givenname"),
    "nickname": ("nickname", "nickName"),
    # fullname is treated as read-only display text.  Do not fall back to a loose
    # key like "name" because real cards can contain non-display fields with that
    # name and the UI may show binary-ish dots.
    "fullname": ("fullname", "fullName"),
    "comment": ("comment", "Comment", "comments", "Comments", "memo", "description", "Desc"),
    "personality": ("personality", "personalityId", "personalityID"),
}

_DATE_FIELD_ALIASES: Dict[str, tuple[str, ...]] = {
    "birth_month": ("birthMonth", "birth_month", "month"),
    "birth_day": ("birthDay", "birth_day", "day"),
}

BLOOD_TYPE_OPTIONS: tuple[tuple[int, str], ...] = (
    (0, "A"),
    (1, "B"),
    (2, "O"),
    (3, "AB"),
)

CLUB_ACTIVITY_OPTIONS: tuple[tuple[int, str], ...] = (
    (0, "归宅部"),
    (1, "游泳部"),
    (2, "漫研部"),
    (3, "拉拉队部"),
    (4, "茶道部"),
    (5, "田径部"),
)

WEAK_POINT_OPTIONS: tuple[tuple[int, str], ...] = (
    (-1, "无"),
    (0, "嘴唇"),
    (1, "胸部"),
    (2, "股间"),
    (3, "肛门"),
    (4, "屁股"),
    (5, "乳头"),
)

ANSWER_FIELDS: tuple[tuple[str, str], ...] = (
    ("animal", "喜欢小动物"),
    ("eat", "喜欢美食"),
    ("cook", "擅长料理"),
    ("exercise", "擅长运动"),
    ("study", "擅长学习"),
    ("fashionable", "擅长化妆"),
    ("blackCoffee", "喜欢无糖咖啡"),
    ("spicy", "喜欢吃辣"),
    ("sweet", "喜欢吃甜食"),
)

ATTRIBUTE_FIELDS: tuple[tuple[str, str], ...] = (
    ("hinnyo", "尿频"),
    ("choroi", "好骗"),
    ("dokusyo", "喜欢读书"),
    ("ukemi", "被动"),
    ("taida", "懒惰"),
    ("undo", "喜欢运动"),
    ("harapeko", "容易饥饿"),
    ("bitch", "婊子"),
    ("ongaku", "喜欢音乐"),
    ("friendly", "友善的"),
    ("sinsyutu", "神出鬼没"),
    ("majime", "认真"),
    ("donkan", "迟钝"),
    ("mutturi", "闷骚"),
    ("kappatu", "活泼"),
    ("kireizuki", "喜欢干净"),
    ("hitori", "喜欢独处"),
    ("likeGirls", "喜欢女孩子"),
)

DENIAL_FIELDS: tuple[tuple[str, str], ...] = (
    ("kiss", "接受接吻"),
    ("aibu", "接受激烈爱抚"),
    ("anal", "接受肛交"),
    ("massage", "接受振动棒"),
    ("notCondom", "接受无套性交"),
)

SKIN_EFFECT_FIELDS: tuple[tuple[str, str], ...] = (
    ("StretchedHymen", "伸展处女膜"),
    ("HymenRegen", "处女膜再生"),
    ("FragileVag", "脆弱的阴道"),
)

# Control / private-use characters are a strong signal that we decoded the wrong
# value.  Keep common whitespace out of single-line fields too.
_UNSAFE_TEXT_CATEGORIES = {"Cc", "Cs", "Co", "Cn"}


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
        raise KoiLoaderError("缺少 msgpack 依赖，无法深度读取或写回角色卡。")


def _unpack_msgpack(data: bytes) -> Any:
    _require_msgpack()
    return msgpack.unpackb(data, raw=False, strict_map_key=False)  # type: ignore[union-attr]


def _pack_msgpack(value: Any) -> bytes:
    _require_msgpack()
    return msgpack.packb(value, use_single_float=True, use_bin_type=True)  # type: ignore[union-attr]


def _read_exact(stream, size: int, label: str) -> bytes:
    data = stream.read(size)
    if len(data) != size:
        raise KoiLoaderError(f"读取 {label} 失败，数据长度不足。")
    return data


def _read_int32(stream, label: str) -> int:
    return struct.unpack("<i", _read_exact(stream, 4, label))[0]


def _read_len_prefixed(stream, fmt: str, label: str) -> bytes:
    size = struct.calcsize(fmt)
    length = struct.unpack(fmt, _read_exact(stream, size, f"{label} 长度"))[0]
    if length < 0:
        raise KoiLoaderError(f"{label} 长度异常：{length}")
    return _read_exact(stream, int(length), label)


def _safe_decode(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace")


def _is_safe_single_line_text(text: str) -> bool:
    if not text:
        return False
    if "\x00" in text or "\ufffd" in text:
        return False
    if len(text) > 240:
        return False
    if any(ch in text for ch in "\r\n\t"):
        return False
    visible = 0
    unsafe = 0
    for ch in text:
        cat = unicodedata.category(ch)
        if cat in _UNSAFE_TEXT_CATEGORIES:
            unsafe += 1
        elif not ch.isspace():
            visible += 1
    if unsafe:
        return False
    # Strings made almost entirely of punctuation are usually parsing garbage.
    alnum_or_cjk = sum(ch.isalnum() or "\u4e00" <= ch <= "\u9fff" or "\u3040" <= ch <= "\u30ff" for ch in text)
    punctuation = sum(unicodedata.category(ch).startswith("P") or unicodedata.category(ch).startswith("S") for ch in text)
    if visible and punctuation / max(visible, 1) > 0.75 and alnum_or_cjk == 0:
        return False
    return True


def _normalise_text(value: Any) -> str:
    """Return UI-safe text only.

    The previous implementation converted arbitrary bytes/objects with ``str()``.
    On real cards that can surface msgpack bytes or complex values as dotted gibberish
    in QLineEdit.  Character editor fields are deliberately conservative: if the
    value is not a normal scalar text value, the field is left blank.
    """
    if value is None:
        return ""
    if isinstance(value, bytes):
        try:
            text = value.decode("utf-8", errors="strict")
        except Exception:
            return ""
    elif isinstance(value, (str, int, float)):
        text = str(value)
    else:
        return ""
    text = text.strip()
    return text if _is_safe_single_line_text(text) else ""


def _pick_text(data: Dict[str, Any], key: str) -> str:
    aliases = _TEXT_FIELD_ALIASES.get(key, (key,))
    for alias in aliases:
        if alias in data and data[alias] is not None:
            text = _normalise_text(data[alias])
            if text:
                return text
    return ""


def _get_existing_key(data: Dict[str, Any], aliases: tuple[str, ...]) -> Optional[str]:
    for alias in aliases:
        if alias in data:
            return alias
    return None


def _set_existing_or_default(data: Dict[str, Any], key: str, value: str, *, allow_create: bool = True) -> bool:
    aliases = _TEXT_FIELD_ALIASES.get(key, (key,))
    chosen = _get_existing_key(data, aliases)
    if chosen is None:
        if not allow_create:
            return False
        chosen = aliases[0]
    old = data.get(chosen)
    data[chosen] = value
    return old != value


def _pick_int(data: Dict[str, Any], key: str, default: int = 0) -> int:
    aliases = _DATE_FIELD_ALIASES.get(key, (key,))
    for alias in aliases:
        if alias not in data or data[alias] is None:
            continue
        raw = data[alias]
        try:
            value = int(raw)
        except Exception:
            continue
        if 0 <= value <= 31:
            return value
    return default


def _set_int_field(data: Dict[str, Any], key: str, value: Optional[int], *, min_value: int, max_value: int) -> bool:
    if value is None:
        return False
    if value < min_value or value > max_value:
        raise SafeWriteError(f"{key} 数值超出范围：{value}")
    aliases = _DATE_FIELD_ALIASES.get(key, (key,))
    chosen = _get_existing_key(data, aliases) or aliases[0]
    old = data.get(chosen)
    data[chosen] = int(value)
    return old != int(value)


def _pick_named_int(data: Dict[str, Any], key: str, default: int = -1) -> int:
    if key not in data or data.get(key) is None:
        return default
    try:
        return int(data.get(key))
    except Exception:
        return default


def _set_named_int(data: Dict[str, Any], key: str, value: Any, *, min_value: int, max_value: int) -> bool:
    if value is None or value == "":
        return False
    if key not in data:
        return False
    try:
        int_value = int(value)
    except Exception as exc:
        raise SafeWriteError(f"{key} 必须是数字：{value}") from exc
    if int_value < min_value or int_value > max_value:
        raise SafeWriteError(f"{key} 数值超出范围：{int_value}")
    old = data.get(key)
    data[key] = int_value
    return old != int_value


def _pick_bool_dict(data: Dict[str, Any], key: str, fields: tuple[tuple[str, str], ...]) -> dict[str, bool]:
    source = data.get(key)
    if not isinstance(source, dict):
        return {}
    return {field: bool(source.get(field, False)) for field, _label in fields if field in source}


def _set_bool_dict(data: Dict[str, Any], key: str, values: Any, fields: tuple[tuple[str, str], ...]) -> bool:
    if values is None:
        return False
    source = data.get(key)
    if not isinstance(source, dict):
        return False
    if not isinstance(values, dict):
        raise SafeWriteError(f"{key} 必须是布尔字典。")
    changed = False
    allowed = {field for field, _label in fields}
    for field, value in values.items():
        if field not in allowed or field not in source:
            continue
        new_value = bool(value)
        if source.get(field) != new_value:
            source[field] = new_value
            changed = True
    return changed


def _option_label(options: tuple[tuple[int, str], ...], value: int, *, fallback: str) -> str:
    for option_value, label in options:
        if int(option_value) == int(value):
            return label
    return f"{fallback} {value}" if value >= 0 else "未读取"


def _kkex_skin_effect_dict(card: "KoiCharacterData") -> dict[str, bool]:
    block = card.blocks.get("KKEx")
    data = block.data if block is not None else None
    if not isinstance(data, dict):
        return {}
    effects = data.get("Marco.SkinEffects")
    if not isinstance(effects, list):
        return {}
    result: dict[str, bool] = {}
    for item in effects:
        if not isinstance(item, dict):
            continue
        for field, _label in SKIN_EFFECT_FIELDS:
            if field in item:
                result[field] = bool(item.get(field))
    return result


def _set_kkex_skin_effect_dict(card: "KoiCharacterData", values: Any) -> bool:
    if values is None:
        return False
    if not isinstance(values, dict):
        raise SafeWriteError("skin_effects 必须是布尔字典。")
    block = card.blocks.get("KKEx")
    data = block.data if block is not None else None
    if not isinstance(data, dict):
        return False
    effects = data.get("Marco.SkinEffects")
    if not isinstance(effects, list):
        return False
    allowed = {field for field, _label in SKIN_EFFECT_FIELDS}
    changed = False
    for item in effects:
        if not isinstance(item, dict):
            continue
        for field, value in values.items():
            if field not in allowed or field not in item:
                continue
            new_value = bool(value)
            if item.get(field) != new_value:
                item[field] = new_value
                changed = True
    if changed:
        block.changed = True
    return changed


def _format_birthday(month: int, day: int) -> str:
    if month > 0 and day > 0:
        return f"{month:02d}-{day:02d}"
    if month > 0:
        return f"{month:02d}-??"
    if day > 0:
        return f"??-{day:02d}"
    return ""


@dataclass
class KoiBlock:
    name: str
    version: str
    raw: bytes
    data: Any = None
    parse_error: str = ""
    changed: bool = False

    @property
    def can_pack(self) -> bool:
        return self.data is not None and not self.parse_error

    def to_bytes(self) -> bytes:
        if self.changed and self.can_pack:
            return _pack_msgpack(self.data)
        return self.raw


@dataclass
class KoiCharacterEditInfo:
    source_path: str
    product_no: int
    header: str
    version: str
    game_key: str = "kk"
    game_label: str = "KK / Koikatu"
    blocks: list[str] = field(default_factory=list)
    lastname: str = ""
    firstname: str = ""
    nickname: str = ""
    fullname: str = ""
    birthday: str = ""
    birth_month: int = 0
    birth_day: int = 0
    personality: str = ""
    personality_id: Optional[int] = None
    personality_name: str = ""
    comment: str = ""
    blood_type: int = -1
    blood_type_name: str = ""
    club_activities: int = -1
    club_activities_name: str = ""
    weak_point: int = -1
    weak_point_name: str = ""
    answers: dict[str, bool] = field(default_factory=dict)
    attributes: dict[str, bool] = field(default_factory=dict)
    denials: dict[str, bool] = field(default_factory=dict)
    skin_effects: dict[str, bool] = field(default_factory=dict)
    has_parameter: bool = False
    has_about: bool = False
    has_kkex: bool = False
    warnings: list[str] = field(default_factory=list)

    @property
    def display_name(self) -> str:
        name = " ".join(part for part in (self.lastname, self.firstname) if part).strip()
        return self.fullname or name


@dataclass
class SaveCharacterResult:
    output_path: str
    backup_path: str = ""
    verified: bool = False
    message: str = ""


class KoiCharacterData:
    """Minimal KK/KKS character-card reader/writer owned by OnionProtocol.

    Unknown blocks are preserved as raw bytes.  Low-risk edits are performed only
    on the Parameter block, then the whole card is re-serialized with the original
    PNG image, face thumbnail and plugin data intact.
    """

    def __init__(self) -> None:
        self.source_path: str = ""
        self.png_bytes: bytes = b""
        self.product_no: int = 0
        self.header_bytes: bytes = b""
        self.version_bytes: bytes = b""
        self.face_image: bytes = b""
        self.blocks: Dict[str, KoiBlock] = {}
        self.original_order: list[str] = []
        self.serialized_order: list[str] = []
        self.index_versions: Dict[str, str] = {}
        self.warnings: list[str] = []

    @property
    def header(self) -> str:
        return _safe_decode(self.header_bytes)

    @property
    def version(self) -> str:
        return _safe_decode(self.version_bytes)

    @classmethod
    def load(cls, path: str | Path) -> "KoiCharacterData":
        _require_msgpack()
        path = Path(path)
        payload = read_png_payload(path)
        if not payload.is_png or not payload.extra_bytes:
            raise KoiLoaderError("不是有效的 KK/KKS PNG 角色卡，或未检测到卡片附加数据。")
        if not any(marker in payload.extra_bytes for marker in (b"KoiKatuChara", b"KoiKatuCharaS", b"KoiKatuCharaSP", b"KoiKatuCharaSun")):
            raise KoiLoaderError("当前文件未识别为 KK/KKS 人物卡，暂不支持编辑写回。")

        import io

        self = cls()
        self.source_path = str(path)
        self.png_bytes = payload.png_bytes
        stream = io.BytesIO(payload.extra_bytes)
        try:
            self.product_no = _read_int32(stream, "product_no")
            self.header_bytes = _read_len_prefixed(stream, "<b", "header")
            self.version_bytes = _read_len_prefixed(stream, "<b", "version")
            self.face_image = _read_len_prefixed(stream, "<i", "face_image")
            index_bytes = _read_len_prefixed(stream, "<i", "block index")
            block_index = _unpack_msgpack(index_bytes)
            raw_blocks = _read_len_prefixed(stream, "<q", "block payload")
        except Exception as exc:
            if isinstance(exc, KoiLoaderError):
                raise
            raise KoiLoaderError(f"角色卡结构解析失败：{exc}") from exc

        lst_info = block_index.get("lstInfo") if isinstance(block_index, dict) else None
        if not isinstance(lst_info, list):
            raise KoiLoaderError("角色卡 block index 缺少 lstInfo。")

        sortable: list[tuple[int, str]] = []
        for item in lst_info:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name", ""))
            version = str(item.get("version", "0.0.0"))
            pos = int(item.get("pos", 0))
            size = int(item.get("size", 0))
            if not name:
                continue
            self.original_order.append(name)
            sortable.append((pos, name))
            self.index_versions[name] = version
            raw = raw_blocks[pos : pos + size]
            block = KoiBlock(name=name, version=version, raw=raw)
            if name in {"Parameter", "About", "Status", "KKEx"}:
                try:
                    block.data = _unpack_msgpack(raw)
                except Exception as exc:
                    block.parse_error = str(exc)
                    self.warnings.append(f"{name} 块无法深度解析，写回时将原样保留。")
            self.blocks[name] = block

        self.serialized_order = [name for _, name in sorted(sortable, key=lambda pair: pair[0])]
        return self

    def parameter(self) -> Dict[str, Any]:
        block = self.blocks.get("Parameter")
        if not block or not isinstance(block.data, dict):
            raise KoiLoaderError("角色卡缺少可编辑的 Parameter 数据。")
        return block.data

    def get_edit_info(self) -> KoiCharacterEditInfo:
        try:
            param = self.parameter()
        except Exception:
            param = {}
        birth_month = _pick_int(param, "birth_month")
        birth_day = _pick_int(param, "birth_day")
        lastname = _pick_text(param, "lastname")
        firstname = _pick_text(param, "firstname")
        nickname = _pick_text(param, "nickname")
        fullname = _pick_text(param, "fullname") or " ".join(part for part in (lastname, firstname) if part).strip()
        personality_key = _get_existing_key(param, _TEXT_FIELD_ALIASES.get("personality", ("personality",))) or "personality"
        personality_id = coerce_personality_id(param.get(personality_key))
        game_key = normalize_game_key(header=self.header)
        personality_label = personality_display(personality_id, game=game_key, header=self.header)
        personality_text = resolve_personality_name(personality_id, game=game_key, header=self.header)
        if personality_text in {"Unknown", "Invalid"}:
            personality_text = ""
        blood_type = _pick_named_int(param, "bloodType")
        club_activities = _pick_named_int(param, "clubActivities")
        weak_point = _pick_named_int(param, "weakPoint")
        info = KoiCharacterEditInfo(
            source_path=self.source_path,
            product_no=self.product_no,
            header=self.header,
            version=self.version,
            game_key=game_key,
            game_label=game_label(game=game_key, header=self.header),
            blocks=list(self.original_order),
            lastname=lastname,
            firstname=firstname,
            nickname=nickname,
            fullname=fullname,
            birth_month=birth_month,
            birth_day=birth_day,
            birthday=_format_birthday(birth_month, birth_day),
            personality=personality_text or (str(personality_id) if personality_id is not None else ""),
            personality_id=personality_id,
            personality_name=personality_text,
            comment=_pick_text(param, "comment"),
            blood_type=blood_type,
            blood_type_name=_option_label(BLOOD_TYPE_OPTIONS, blood_type, fallback="血型"),
            club_activities=club_activities,
            club_activities_name=_option_label(CLUB_ACTIVITY_OPTIONS, club_activities, fallback="社团"),
            weak_point=weak_point,
            weak_point_name=_option_label(WEAK_POINT_OPTIONS, weak_point, fallback="敏感部位"),
            answers=_pick_bool_dict(param, "awnser", ANSWER_FIELDS),
            attributes=_pick_bool_dict(param, "attribute", ATTRIBUTE_FIELDS),
            denials=_pick_bool_dict(param, "denial", DENIAL_FIELDS),
            skin_effects=_kkex_skin_effect_dict(self),
            has_parameter="Parameter" in self.blocks,
            has_about="About" in self.blocks,
            has_kkex="KKEx" in self.blocks,
            warnings=list(self.warnings),
        )
        return info

    def update_low_risk_fields(
        self,
        *,
        lastname: Optional[str] = None,
        firstname: Optional[str] = None,
        nickname: Optional[str] = None,
        birth_month: Optional[int] = None,
        birth_day: Optional[int] = None,
        personality: Optional[str] = None,
        comment: Optional[str] = None,
        blood_type: Any = None,
        club_activities: Any = None,
        weak_point: Any = None,
        answers: Any = None,
        attributes: Any = None,
        denials: Any = None,
        skin_effects: Any = None,
    ) -> bool:
        param = self.parameter()
        changed = False
        for key, value in (
            ("lastname", lastname),
            ("firstname", firstname),
            ("nickname", nickname),
        ):
            if value is None:
                continue
            safe_value = _normalise_text(str(value)) if value else ""
            changed = _set_existing_or_default(param, key, safe_value) or changed
        if personality is not None:
            personality_id = coerce_personality_id(personality)
            if personality_id is None:
                raise SafeWriteError(f"personality 不是有效数字 ID：{personality}")
            aliases = _TEXT_FIELD_ALIASES.get("personality", ("personality",))
            chosen = _get_existing_key(param, aliases) or aliases[0]
            old = param.get(chosen)
            old_id = coerce_personality_id(old)
            if old_id != int(personality_id):
                if not is_personality_id_allowed(personality_id, header=self.header, include_story_only=True):
                    label = game_label(header=self.header)
                    raise SafeWriteError(f"personality ID {personality_id} 不属于当前卡片类型 {label} 的可选范围。")
            param[chosen] = int(personality_id)
            changed = (old != int(personality_id)) or changed
        changed = _set_int_field(param, "birth_month", birth_month, min_value=0, max_value=12) or changed
        changed = _set_int_field(param, "birth_day", birth_day, min_value=0, max_value=31) or changed
        if comment is not None:
            # Comments are not guaranteed to be a standard Parameter field in KK/KKS.
            # Only edit it if the original card already has a known comment-like key.
            safe_comment = _normalise_text(str(comment)) if comment else ""
            changed = _set_existing_or_default(param, "comment", safe_comment, allow_create=False) or changed
        changed = _set_named_int(param, "bloodType", blood_type, min_value=0, max_value=3) or changed
        changed = _set_named_int(param, "clubActivities", club_activities, min_value=0, max_value=64) or changed
        changed = _set_named_int(param, "weakPoint", weak_point, min_value=-1, max_value=64) or changed
        changed = _set_bool_dict(param, "awnser", answers, ANSWER_FIELDS) or changed
        changed = _set_bool_dict(param, "attribute", attributes, ATTRIBUTE_FIELDS) or changed
        changed = _set_bool_dict(param, "denial", denials, DENIAL_FIELDS) or changed
        kkex_changed = _set_kkex_skin_effect_dict(self, skin_effects)
        if changed:
            self.blocks["Parameter"].changed = True
        return changed or kkex_changed

    def to_bytes(self) -> bytes:
        raw_parts: list[bytes] = []
        index_items: list[Dict[str, Any]] = []
        position = 0
        for name in self.serialized_order:
            block = self.blocks.get(name)
            if block is None:
                continue
            raw = block.to_bytes()
            index_items.append({"name": name, "version": block.version, "pos": position, "size": len(raw)})
            raw_parts.append(raw)
            position += len(raw)

        by_name = {item["name"]: item for item in index_items}
        ordered_index = [by_name[name] for name in self.original_order if name in by_name]
        index_bytes = _pack_msgpack({"lstInfo": ordered_index})
        block_payload = b"".join(raw_parts)

        if len(self.header_bytes) > 127 or len(self.version_bytes) > 127:
            raise SafeWriteError("header/version 长度超出可写范围。")

        chunks = [
            self.png_bytes,
            struct.pack("<i", self.product_no),
            struct.pack("<b", len(self.header_bytes)),
            self.header_bytes,
            struct.pack("<b", len(self.version_bytes)),
            self.version_bytes,
            struct.pack("<i", len(self.face_image)),
            self.face_image,
            struct.pack("<i", len(index_bytes)),
            index_bytes,
            struct.pack("<q", len(block_payload)),
            block_payload,
        ]
        return b"".join(chunks)

    def save_as(self, target: str | Path, verify: bool = True) -> SaveCharacterResult:
        target = Path(target)
        data = self.to_bytes()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        result = SaveCharacterResult(output_path=str(target), message="已另存为新角色卡。")
        if verify:
            loaded = KoiCharacterData.load(target)
            result.verified = loaded.header == self.header and "Parameter" in loaded.blocks
            if not result.verified:
                raise SafeWriteError("另存后验证失败，目标文件可能不是有效角色卡。")
        return result

    def overwrite_with_backup(self, verify: bool = True) -> SaveCharacterResult:
        source = Path(self.source_path)
        if not source.is_file():
            raise SafeWriteError("覆盖失败，源文件不存在。")
        data = self.to_bytes()
        backup = backup_file(source)
        try:
            atomic_write_bytes(source, data, backup=False)
            result = SaveCharacterResult(output_path=str(source), backup_path=str(backup), message="已覆盖原角色卡，并创建备份。")
            if verify:
                loaded = KoiCharacterData.load(source)
                result.verified = loaded.header == self.header and "Parameter" in loaded.blocks
                if not result.verified:
                    raise SafeWriteError("覆盖后验证失败。")
            return result
        except Exception as exc:
            try:
                source.write_bytes(Path(backup).read_bytes())
            except Exception:
                pass
            if isinstance(exc, SafeWriteError):
                raise
            raise SafeWriteError(f"覆盖失败，已尝试恢复备份：{exc}") from exc

    def export_summary_json(self) -> str:
        info = self.get_edit_info()
        return json.dumps(info.__dict__, ensure_ascii=False, indent=2)

    def block_overview(self) -> list[dict[str, Any]]:
        from .inspector import character_block_overview
        return character_block_overview(self)

    def export_inspection_json(self) -> str:
        from .inspector import character_inspection_json
        return character_inspection_json(self)


def _edit_info_from_parameter(
    *,
    source_path: str,
    product_no: int,
    header: str,
    version: str,
    blocks: list[str],
    param: Dict[str, Any],
    warnings: list[str] | None = None,
) -> KoiCharacterEditInfo:
    birth_month = _pick_int(param, "birth_month")
    birth_day = _pick_int(param, "birth_day")
    lastname = _pick_text(param, "lastname")
    firstname = _pick_text(param, "firstname")
    nickname = _pick_text(param, "nickname")
    fullname = _pick_text(param, "fullname") or " ".join(part for part in (lastname, firstname) if part).strip()
    personality_key = _get_existing_key(param, _TEXT_FIELD_ALIASES.get("personality", ("personality",))) or "personality"
    personality_id = coerce_personality_id(param.get(personality_key))
    game_key = normalize_game_key(header=header)
    personality_text = resolve_personality_name(personality_id, game=game_key, header=header)
    if personality_text in {"Unknown", "Invalid"}:
        personality_text = ""
    blood_type = _pick_named_int(param, "bloodType")
    club_activities = _pick_named_int(param, "clubActivities")
    weak_point = _pick_named_int(param, "weakPoint")
    return KoiCharacterEditInfo(
        source_path=source_path,
        product_no=product_no,
        header=header,
        version=version,
        game_key=game_key,
        game_label=game_label(game=game_key, header=header),
        blocks=list(blocks),
        lastname=lastname,
        firstname=firstname,
        nickname=nickname,
        fullname=fullname,
        birth_month=birth_month,
        birth_day=birth_day,
        birthday=_format_birthday(birth_month, birth_day),
        personality=personality_text or (str(personality_id) if personality_id is not None else ""),
        personality_id=personality_id,
        personality_name=personality_text,
        comment=_pick_text(param, "comment"),
        blood_type=blood_type,
        blood_type_name=_option_label(BLOOD_TYPE_OPTIONS, blood_type, fallback="血型"),
        club_activities=club_activities,
        club_activities_name=_option_label(CLUB_ACTIVITY_OPTIONS, club_activities, fallback="社团"),
        weak_point=weak_point,
        weak_point_name=_option_label(WEAK_POINT_OPTIONS, weak_point, fallback="敏感部位"),
        answers=_pick_bool_dict(param, "awnser", ANSWER_FIELDS),
        attributes=_pick_bool_dict(param, "attribute", ATTRIBUTE_FIELDS),
        denials=_pick_bool_dict(param, "denial", DENIAL_FIELDS),
        has_parameter="Parameter" in blocks,
        has_about="About" in blocks,
        has_kkex="KKEx" in blocks,
        warnings=list(warnings or []),
    )


def load_character_edit_info_fast(path: str | Path) -> KoiCharacterEditInfo:
    """Read only the Parameter block needed by the card browser scan."""
    _require_msgpack()
    path = Path(path)
    payload = read_png_payload(path, keep_png_bytes=False, extra_read_limit=0)
    if not payload.is_png or payload.png_size <= 0:
        raise KoiLoaderError("不是有效的 KK/KKS PNG 角色卡，或未检测到卡片附加数据。")

    with path.open("rb") as stream:
        stream.seek(payload.png_size)
        product_no = _read_int32(stream, "product_no")
        header_bytes = _read_len_prefixed(stream, "<b", "header")
        version_bytes = _read_len_prefixed(stream, "<b", "version")
        face_size = struct.unpack("<i", _read_exact(stream, 4, "face_image 长度"))[0]
        if face_size < 0:
            raise KoiLoaderError(f"face_image 长度异常：{face_size}")
        stream.seek(face_size, 1)
        index_bytes = _read_len_prefixed(stream, "<i", "block index")
        block_index = _unpack_msgpack(index_bytes)
        raw_blocks_size = struct.unpack("<q", _read_exact(stream, 8, "block payload 长度"))[0]
        if raw_blocks_size < 0:
            raise KoiLoaderError(f"block payload 长度异常：{raw_blocks_size}")
        raw_blocks_start = stream.tell()

        lst_info = block_index.get("lstInfo") if isinstance(block_index, dict) else None
        if not isinstance(lst_info, list):
            raise KoiLoaderError("角色卡 block index 缺少 lstInfo。")

        blocks: list[str] = []
        parameter_info = None
        for item in lst_info:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name", ""))
            if not name:
                continue
            blocks.append(name)
            if name == "Parameter":
                parameter_info = item
        if parameter_info is None:
            raise KoiLoaderError("角色卡缺少 Parameter 数据。")

        pos = int(parameter_info.get("pos", 0))
        size = int(parameter_info.get("size", 0))
        if pos < 0 or size < 0 or pos + size > raw_blocks_size:
            raise KoiLoaderError("Parameter 块位置或大小异常。")
        stream.seek(raw_blocks_start + pos)
        param = _unpack_msgpack(_read_exact(stream, size, "Parameter"))

    return _edit_info_from_parameter(
        source_path=str(path),
        product_no=product_no,
        header=_safe_decode(header_bytes),
        version=_safe_decode(version_bytes),
        blocks=blocks,
        param=param if isinstance(param, dict) else {},
    )


def load_character_edit_info(path: str | Path) -> KoiCharacterEditInfo:
    return KoiCharacterData.load(path).get_edit_info()


def _coerce_optional_int(value: Any) -> Optional[int]:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except Exception as exc:
        raise SafeWriteError(f"生日字段必须是数字：{value}") from exc


def _parse_legacy_birthday(value: str) -> tuple[Optional[int], Optional[int]]:
    text = (value or "").strip()
    if not text:
        return None, None
    numbers = [int(item) for item in re.findall(r"\d+", text)[:2]]
    if len(numbers) >= 2:
        return numbers[0], numbers[1]
    if len(numbers) == 1:
        return None, numbers[0]
    return None, None


def save_low_risk_character_fields(
    source: str | Path,
    target: str | Path | None = None,
    *,
    overwrite: bool = False,
    lastname: str = "",
    firstname: str = "",
    nickname: str = "",
    fullname: str = "",  # kept for API compatibility; full name is computed/read-only now.
    birthday: str = "",  # legacy API compatibility.
    birth_month: Any = None,
    birth_day: Any = None,
    personality: Any = None,
    comment: str = "",
    blood_type: Any = None,
    club_activities: Any = None,
    weak_point: Any = None,
    answers: Any = None,
    attributes: Any = None,
    denials: Any = None,
    skin_effects: Any = None,
) -> SaveCharacterResult:
    card = KoiCharacterData.load(source)
    parsed_month, parsed_day = _parse_legacy_birthday(birthday)
    month_value = _coerce_optional_int(birth_month) if birth_month not in (None, "") else parsed_month
    day_value = _coerce_optional_int(birth_day) if birth_day not in (None, "") else parsed_day
    card.update_low_risk_fields(
        lastname=lastname,
        firstname=firstname,
        nickname=nickname,
        birth_month=month_value,
        birth_day=day_value,
        personality=personality,
        comment=comment,
        blood_type=blood_type,
        club_activities=club_activities,
        weak_point=weak_point,
        answers=answers,
        attributes=attributes,
        denials=denials,
        skin_effects=skin_effects,
    )
    if overwrite:
        return card.overwrite_with_backup(verify=True)
    if target is None:
        source_path = Path(source)
        target = source_path.with_name(f"{source_path.stem}_edited{source_path.suffix}")
    return card.save_as(target, verify=True)
