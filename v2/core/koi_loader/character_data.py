from __future__ import annotations


from app.i18n import tr
import json
import re
import struct
import unicodedata
from dataclasses import dataclass, field as dataclass_field
from pathlib import Path
from typing import Any, Dict, Optional

from .errors import KoiLoaderError, SafeWriteError
from .png_reader import read_png_payload
from .safe_writer import atomic_write_bytes, backup_file
from .personality import coerce_personality_id, game_label, is_personality_id_allowed, normalize_game_key, personality_name as resolve_personality_name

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
    (0, tr("editor.option.club.0")),
    (1, tr("editor.option.club.1")),
    (2, tr("editor.option.club.2")),
    (3, tr("editor.option.club.3")),
    (4, tr("editor.option.club.4")),
    (5, tr("editor.option.club.5")),
)

WEAK_POINT_OPTIONS: tuple[tuple[int, str], ...] = (
    (-1, tr("editor.option.weak_point.-1")),
    (0, tr("editor.option.weak_point.0")),
    (1, tr("editor.option.weak_point.1")),
    (2, tr("editor.option.weak_point.2")),
    (3, tr("editor.option.weak_point.3")),
    (4, tr("card_editor.module.text_03b8e7c8c0")),
    (5, tr("editor.option.weak_point.5")),
)

ANSWER_FIELDS: tuple[tuple[str, str], ...] = (
    ("animal", tr("editor.option.answer.animal")),
    ("eat", tr("editor.option.answer.eat")),
    ("cook", tr("editor.option.answer.cook")),
    ("exercise", tr("editor.option.answer.exercise")),
    ("study", tr("editor.option.answer.study")),
    ("fashionable", tr("editor.option.answer.fashionable")),
    ("blackCoffee", tr("editor.option.answer.blackCoffee")),
    ("spicy", tr("editor.option.answer.spicy")),
    ("sweet", tr("editor.option.answer.sweet")),
)

ATTRIBUTE_FIELDS: tuple[tuple[str, str], ...] = (
    ("hinnyo", tr("editor.option.attribute.hinnyo")),
    ("choroi", tr("card_editor.module.text_7c5477b95e")),
    ("dokusyo", tr("editor.option.attribute.dokusyo")),
    ("ukemi", tr("editor.option.attribute.ukemi")),
    ("taida", tr("editor.option.attribute.taida")),
    ("undo", tr("editor.option.attribute.undo")),
    ("harapeko", tr("editor.option.attribute.harapeko")),
    ("bitch", tr("card_editor.module.text_48396737a8")),
    ("ongaku", tr("editor.option.attribute.ongaku")),
    ("friendly", tr("card_editor.module.text_c2f4e40c79")),
    ("sinsyutu", tr("editor.option.attribute.sinsyutu")),
    ("majime", tr("editor.option.attribute.majime")),
    ("donkan", tr("editor.option.attribute.donkan")),
    ("mutturi", tr("editor.option.attribute.mutturi")),
    ("kappatu", tr("editor.option.attribute.kappatu")),
    ("kireizuki", tr("editor.option.attribute.kireizuki")),
    ("hitori", tr("editor.option.attribute.hitori")),
    ("likeGirls", tr("editor.option.attribute.likeGirls")),
)

DENIAL_FIELDS: tuple[tuple[str, str], ...] = (
    ("kiss", tr("editor.option.denial.kiss")),
    ("aibu", tr("editor.option.denial.aibu")),
    ("anal", tr("editor.option.denial.anal")),
    ("massage", tr("editor.option.denial.massage")),
    ("notCondom", tr("editor.option.denial.notCondom")),
)

SKIN_EFFECT_FIELDS: tuple[tuple[str, str], ...] = (
    ("StretchedHymen", tr("editor.option.skin_effect.StretchedHymen")),
    ("HymenRegen", tr("editor.option.skin_effect.HymenRegen")),
    ("FragileVag", tr("editor.option.skin_effect.FragileVag")),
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
        raise KoiLoaderError(tr("card_editor.require_msgpack.text_7d03041a62"))


def _unpack_msgpack(data: bytes) -> Any:
    _require_msgpack()
    return msgpack.unpackb(data, raw=False, strict_map_key=False)  # type: ignore[union-attr]


def _pack_msgpack(value: Any) -> bytes:
    _require_msgpack()
    return msgpack.packb(value, use_single_float=True, use_bin_type=True)  # type: ignore[union-attr]


def _read_exact(stream, size: int, label: str) -> bytes:
    data = stream.read(size)
    if len(data) != size:
        raise KoiLoaderError(tr("card_editor.read_exact.text_f7dc93e35f", value1=label))
    return data


def _read_int32(stream, label: str) -> int:
    return struct.unpack("<i", _read_exact(stream, 4, label))[0]


def _read_len_prefixed(stream, fmt: str, label: str) -> bytes:
    size = struct.calcsize(fmt)
    length = struct.unpack(fmt, _read_exact(stream, size, tr("card_editor.read_len_prefixed.text_e2f69414eb", value1=label)))[0]
    if length < 0:
        raise KoiLoaderError(tr("card_editor.read_len_prefixed.text_b7cff43405", value1=label, value2=length))
    return _read_exact(stream, int(length), label)


def locate_card_block_from_path(
    path: str | Path,
    block_name: str,
    *,
    png_payload=None,
) -> tuple[int, int, int]:
    """Locate one character-card block without reading the block payload."""
    _require_msgpack()
    path = Path(path)
    payload = png_payload or read_png_payload(
        path,
        keep_png_bytes=False,
        extra_read_limit=0,
    )
    if not payload.is_png or int(getattr(payload, "png_size", 0) or 0) <= 0:
        raise KoiLoaderError(
            tr("card_editor.load_character_edit_info_fast.text_35853f7c7c")
        )

    extra_offset = int(payload.png_size)
    with path.open("rb") as stream:
        stream.seek(extra_offset)
        _read_int32(stream, "product_no")
        header = _read_len_prefixed(stream, "<b", "header")
        _read_len_prefixed(stream, "<b", "version")
        if not any(
            marker in header
            for marker in (
                b"KoiKatuChara",
                b"KoiKatuCharaS",
                b"KoiKatuCharaSP",
                b"KoiKatuCharaSun",
            )
        ):
            raise KoiLoaderError(tr("card_editor.load.text_02a26c2a82"))

        face_size = struct.unpack(
            "<i", _read_exact(stream, 4, "face_image length")
        )[0]
        if face_size < 0:
            raise KoiLoaderError(
                tr(
                    "card_editor.read_len_prefixed.text_b7cff43405",
                    value1="face_image",
                    value2=face_size,
                )
            )
        stream.seek(face_size, 1)
        index_bytes = _read_len_prefixed(stream, "<i", "block index")
        block_index = _unpack_msgpack(index_bytes)
        raw_size = struct.unpack(
            "<q", _read_exact(stream, 8, "block payload length")
        )[0]
        if raw_size < 0:
            raise KoiLoaderError(
                tr(
                    "card_editor.read_len_prefixed.text_b7cff43405",
                    value1="block payload",
                    value2=raw_size,
                )
            )
        raw_start = stream.tell()

        entries = block_index.get("lstInfo") if isinstance(block_index, dict) else None
        if not isinstance(entries, list):
            raise KoiLoaderError(tr("card_editor.load.text_d656a4beb6"))
        for item in entries:
            if not isinstance(item, dict) or str(item.get("name", "")) != block_name:
                continue
            position = int(item.get("pos", 0) or 0)
            size = int(item.get("size", 0) or 0)
            if position < 0 or size < 0 or position + size > raw_size:
                raise KoiLoaderError(tr("card_editor.load.text_d656a4beb6"))
            return raw_start + position, size, extra_offset
    return 0, 0, extra_offset


def read_card_block_from_path(
    path: str | Path,
    block_name: str,
    *,
    png_payload=None,
) -> tuple[Any, bytes, int]:
    """Read and decode one character-card block without copying all card data."""
    block_offset, block_size, extra_offset = locate_card_block_from_path(
        path,
        block_name,
        png_payload=png_payload,
    )
    if block_offset <= 0 or block_size <= 0:
        return None, b"", extra_offset
    with Path(path).open("rb") as stream:
        stream.seek(block_offset)
        raw = _read_exact(stream, block_size, block_name)
    return _unpack_msgpack(raw), raw, extra_offset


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
    # i18n: ignore - Unicode script ranges used by the parser's text-safety heuristic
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
        raise SafeWriteError(tr("card_editor.set_int_field.text_6cad438173", value1=key, value2=value))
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
        raise SafeWriteError(tr("card_editor.set_named_int.text_0e645c7e74", value1=key, value2=value)) from exc
    if int_value < min_value or int_value > max_value:
        raise SafeWriteError(tr("card_editor.set_int_field.text_6cad438173", value1=key, value2=int_value))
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
        raise SafeWriteError(tr("card_editor.set_bool_dict.text_4a2c73d140", value1=key))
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
    return f"{fallback} {value}" if value >= 0 else tr("editor.value.not_read")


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
        raise SafeWriteError(tr("card_editor.set_kkex_skin_effect_dict.text_75792711a5"))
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
    blocks: list[str] = dataclass_field(default_factory=list)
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
    answers: dict[str, bool] = dataclass_field(default_factory=dict)
    attributes: dict[str, bool] = dataclass_field(default_factory=dict)
    denials: dict[str, bool] = dataclass_field(default_factory=dict)
    skin_effects: dict[str, bool] = dataclass_field(default_factory=dict)
    has_parameter: bool = False
    has_about: bool = False
    has_kkex: bool = False
    warnings: list[str] = dataclass_field(default_factory=list)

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
        return cls.load_payload(payload, source_path=path)

    @classmethod
    def load_payload(
        cls,
        payload,
        *,
        source_path: str | Path = "",
    ) -> "KoiCharacterData":
        """Parse an already-read PNG payload without reopening the card file."""
        _require_msgpack()
        if not payload.is_png or not payload.extra_bytes:
            raise KoiLoaderError(tr("card_editor.load_character_edit_info_fast.text_35853f7c7c"))
        if not any(marker in payload.extra_bytes for marker in (b"KoiKatuChara", b"KoiKatuCharaS", b"KoiKatuCharaSP", b"KoiKatuCharaSun")):
            raise KoiLoaderError(tr("card_editor.load.text_02a26c2a82"))

        import io

        self = cls()
        self.source_path = str(source_path or getattr(payload, "path", "") or "")
        self.png_bytes = bytes(getattr(payload, "png_bytes", b"") or b"")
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
            raise KoiLoaderError(tr("card_editor.load.text_6535c511ef", value1=exc)) from exc

        lst_info = block_index.get("lstInfo") if isinstance(block_index, dict) else None
        if not isinstance(lst_info, list):
            raise KoiLoaderError(tr("card_editor.load.text_d656a4beb6"))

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
                    self.warnings.append(tr("card_editor.load.text_b8618b32db", value1=name))
            self.blocks[name] = block

        self.serialized_order = [name for _, name in sorted(sortable, key=lambda pair: pair[0])]
        return self

    def parameter(self) -> Dict[str, Any]:
        block = self.blocks.get("Parameter")
        if not block or not isinstance(block.data, dict):
            raise KoiLoaderError(tr("card_editor.parameter.text_90ff1b3601"))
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
            blood_type_name=_option_label(BLOOD_TYPE_OPTIONS, blood_type, fallback=tr("editor.field.blood")),
            club_activities=club_activities,
            club_activities_name=_option_label(CLUB_ACTIVITY_OPTIONS, club_activities, fallback=tr("editor.field.club")),
            weak_point=weak_point,
            weak_point_name=_option_label(WEAK_POINT_OPTIONS, weak_point, fallback=tr("editor.field.weak_point")),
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
                raise SafeWriteError(tr("card_editor.update_low_risk_fields.text_50ef628df8", value1=personality))
            aliases = _TEXT_FIELD_ALIASES.get("personality", ("personality",))
            chosen = _get_existing_key(param, aliases) or aliases[0]
            old = param.get(chosen)
            old_id = coerce_personality_id(old)
            if old_id != int(personality_id):
                if not is_personality_id_allowed(personality_id, header=self.header, include_story_only=True):
                    label = game_label(header=self.header)
                    raise SafeWriteError(tr("card_editor.update_low_risk_fields.text_09caf52f8b", value1=personality_id, value2=label))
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
            raise SafeWriteError(tr("card_editor.to_bytes.text_a6b7a38c88"))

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
        result = SaveCharacterResult(output_path=str(target), message=tr("card_editor.save_as.text_b9f6b83d77"))
        if verify:
            loaded = KoiCharacterData.load(target)
            result.verified = loaded.header == self.header and "Parameter" in loaded.blocks
            if not result.verified:
                raise SafeWriteError(tr("card_editor.save_as.text_b9c5471d06"))
        return result

    def overwrite_with_backup(self, verify: bool = True) -> SaveCharacterResult:
        source = Path(self.source_path)
        if not source.is_file():
            raise SafeWriteError(tr("card_editor.overwrite_with_backup.text_5c56832343"))
        data = self.to_bytes()
        backup = backup_file(source)
        try:
            atomic_write_bytes(source, data, backup=False)
            result = SaveCharacterResult(output_path=str(source), backup_path=str(backup), message=tr("card_editor.overwrite_with_backup.text_5ef856ec20"))
            if verify:
                loaded = KoiCharacterData.load(source)
                result.verified = loaded.header == self.header and "Parameter" in loaded.blocks
                if not result.verified:
                    raise SafeWriteError(tr("card_editor.overwrite_with_backup.text_7dfa9a0b8b"))
            return result
        except Exception as exc:
            try:
                source.write_bytes(Path(backup).read_bytes())
            except Exception:
                pass
            if isinstance(exc, SafeWriteError):
                raise
            raise SafeWriteError(tr("card_editor.overwrite_with_backup.text_8df6d09e32", value1=exc)) from exc

    def export_summary_json(self) -> str:
        info = self.get_edit_info()
        return json.dumps(info.__dict__, ensure_ascii=False, indent=2)

    def block_overview(self) -> list[dict[str, Any]]:
        from .inspector import character_block_overview
        return character_block_overview(self)

    def raw_kkex_bytes(self) -> bytes:
        """Return the original/current raw KKEx block bytes."""
        block = self.blocks.get("KKEx")
        if block is None:
            return b""
        return block.to_bytes() if block.changed else block.raw

    def apply_material_texture_replacements(self, replacements: list[Any]):
        """Apply safe MaterialEditor TextureDictionary replacements in memory."""
        from .kkex_data import apply_material_texture_replacements

        return apply_material_texture_replacements(self, replacements)

    def apply_kkex_texture_replacements(self, replacements: list[Any]):
        """Apply safe, plugin-owned KKEx texture replacements in memory."""
        from .kkex_data import apply_kkex_texture_replacements

        return apply_kkex_texture_replacements(self, replacements)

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
        blood_type_name=_option_label(BLOOD_TYPE_OPTIONS, blood_type, fallback=tr("editor.field.blood")),
        club_activities=club_activities,
        club_activities_name=_option_label(CLUB_ACTIVITY_OPTIONS, club_activities, fallback=tr("editor.field.club")),
        weak_point=weak_point,
        weak_point_name=_option_label(WEAK_POINT_OPTIONS, weak_point, fallback=tr("editor.field.weak_point")),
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
        raise KoiLoaderError(tr("card_editor.load_character_edit_info_fast.text_35853f7c7c"))

    with path.open("rb") as stream:
        stream.seek(payload.png_size)
        product_no = _read_int32(stream, "product_no")
        header_bytes = _read_len_prefixed(stream, "<b", "header")
        version_bytes = _read_len_prefixed(stream, "<b", "version")
        face_size = struct.unpack("<i", _read_exact(stream, 4, tr("card_editor.load_character_edit_info_fast.text_6f35826932")))[0]
        if face_size < 0:
            raise KoiLoaderError(tr("card_editor.load_character_edit_info_fast.text_f6c21de543", value1=face_size))
        stream.seek(face_size, 1)
        index_bytes = _read_len_prefixed(stream, "<i", "block index")
        block_index = _unpack_msgpack(index_bytes)
        raw_blocks_size = struct.unpack("<q", _read_exact(stream, 8, tr("card_editor.load_character_edit_info_fast.text_a9998c7ba8")))[0]
        if raw_blocks_size < 0:
            raise KoiLoaderError(tr("card_editor.load_character_edit_info_fast.text_01837f5379", value1=raw_blocks_size))
        raw_blocks_start = stream.tell()

        lst_info = block_index.get("lstInfo") if isinstance(block_index, dict) else None
        if not isinstance(lst_info, list):
            raise KoiLoaderError(tr("card_editor.load.text_d656a4beb6"))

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
            raise KoiLoaderError(tr("card_editor.load_character_edit_info_fast.text_17f3a3c3f9"))

        pos = int(parameter_info.get("pos", 0))
        size = int(parameter_info.get("size", 0))
        if pos < 0 or size < 0 or pos + size > raw_blocks_size:
            raise KoiLoaderError(tr("card_editor.load_character_edit_info_fast.text_6fddd54371"))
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
        raise SafeWriteError(tr("card_editor.coerce_optional_int.text_157796e8ca", value1=value)) from exc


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
    texture_replacements: Any = None,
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
    if texture_replacements:
        card.apply_kkex_texture_replacements(texture_replacements)
    if overwrite:
        return card.overwrite_with_backup(verify=True)
    if target is None:
        source_path = Path(source)
        target = source_path.with_name(f"{source_path.stem}_edited{source_path.suffix}")
    return card.save_as(target, verify=True)
