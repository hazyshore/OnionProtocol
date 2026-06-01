from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Mapping, Sequence


@dataclass
class ParsedFacePupil:
    id: int = 0
    base_color: tuple[float, float, float, float] = (1.0, 1.0, 1.0, 1.0)
    sub_color: tuple[float, float, float, float] = (1.0, 1.0, 1.0, 1.0)
    grad_mask_id: int = 0
    grad_blend: float = 0.0
    grad_offset_y: float = 0.0
    grad_scale: float = 0.0
    raw_object: Any = None

    def to_dict(self) -> dict:
        data = asdict(self)
        data["base_color"] = list(self.base_color)
        data["sub_color"] = list(self.sub_color)
        data["raw_preview"] = _preview_value(self.raw_object)
        data.pop("raw_object", None)
        return data


@dataclass
class ParsedFaceMakeup:
    version: str = ""
    eyeshadow_id: int = 0
    eyeshadow_color: tuple[float, float, float, float] = (1.0, 1.0, 1.0, 1.0)
    cheek_id: int = 0
    cheek_color: tuple[float, float, float, float] = (1.0, 1.0, 1.0, 1.0)
    lip_id: int = 0
    lip_color: tuple[float, float, float, float] = (1.0, 1.0, 1.0, 1.0)
    paint_ids: list[int] = field(default_factory=list)
    paint_colors: list[tuple[float, float, float, float]] = field(default_factory=list)
    paint_layout: list[tuple[float, float, float, float]] = field(default_factory=list)
    raw_object: Any = None

    def to_dict(self) -> dict:
        data = asdict(self)
        data["eyeshadow_color"] = list(self.eyeshadow_color)
        data["cheek_color"] = list(self.cheek_color)
        data["lip_color"] = list(self.lip_color)
        data["paint_colors"] = [list(color) for color in self.paint_colors]
        data["paint_layout"] = [list(layout) for layout in self.paint_layout]
        data["raw_preview"] = _preview_value(self.raw_object)
        data.pop("raw_object", None)
        return data


@dataclass
class ParsedFaceStyle:
    version: str = ""
    head_id: int = 0
    eyebrow_id: int = 0
    eyebrow_color: tuple[float, float, float, float] = (1.0, 1.0, 1.0, 1.0)
    pupil: list[ParsedFacePupil] = field(default_factory=list)
    hl_up_id: int = 0
    hl_up_color: tuple[float, float, float, float] = (1.0, 1.0, 1.0, 1.0)
    hl_down_id: int = 0
    hl_down_color: tuple[float, float, float, float] = (1.0, 1.0, 1.0, 1.0)
    white_id: int = 0
    white_base_color: tuple[float, float, float, float] = (1.0, 1.0, 1.0, 1.0)
    white_sub_color: tuple[float, float, float, float] = (1.0, 1.0, 1.0, 1.0)
    eyeline_up_id: int = 0
    eyeline_down_id: int = 0
    eyeline_color: tuple[float, float, float, float] = (1.0, 1.0, 1.0, 1.0)
    lip_line_id: int = 0
    lip_line_color: tuple[float, float, float, float] = (1.0, 1.0, 1.0, 1.0)
    foreground_eyes: int = 0
    foreground_eyebrow: int = 0
    nose_id: int = 0
    skin_id: int = 0
    detail_id: int = 0
    detail_power: float = 0.0
    cheek_gloss_power: float = 0.0
    lip_gloss_power: float = 0.0
    mole_id: int = 0
    mole_color: tuple[float, float, float, float] = (1.0, 1.0, 1.0, 1.0)
    mole_layout: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    shape_value_face: list[float] = field(default_factory=list)
    base_makeup: ParsedFaceMakeup = field(default_factory=ParsedFaceMakeup)
    raw_object: Any = None
    warnings: list[str] = field(default_factory=list)

    @property
    def primary_pupil_id(self) -> int:
        for pupil in self.pupil:
            if pupil.id:
                return int(pupil.id)
        return 0

    @property
    def pupil_ids(self) -> list[int]:
        seen: set[int] = set()
        out: list[int] = []
        for pupil in self.pupil:
            pid = int(pupil.id or 0)
            if pid and pid not in seen:
                seen.add(pid)
                out.append(pid)
        return out

    def texture_hints(self) -> dict[str, list[str]]:
        hints: dict[str, list[str]] = {
            "eyebrow": [],
            "eye": [],
            "eye_highlight_up": [],
            "eye_highlight_down": [],
            "eyeline_up": [],
            "eyeline_down": [],
        }
        if self.eyebrow_id:
            hints["eyebrow"].extend(_texture_name_variants("cw_t_mayuge", self.eyebrow_id, digits=3))
            hints["eyebrow"].extend(_texture_name_variants("thumb_mayuge", self.eyebrow_id, digits=3))
            hints["eyebrow"].extend(_texture_name_variants("cm_t_mayu", self.eyebrow_id))
        if self.eyeline_up_id:
            hints["eyeline_up"].extend(_texture_name_variants("cw_t_eyeline_up", self.eyeline_up_id, digits=3))
            hints["eyeline_up"].extend(_texture_name_variants("thumb_eyeline_up", self.eyeline_up_id, digits=3))
            hints["eyeline_up"].extend(_texture_name_variants("cm_t_eyeline_up", self.eyeline_up_id))
        if self.eyeline_down_id:
            hints["eyeline_down"].extend(_texture_name_variants("cw_t_eyeline_down", self.eyeline_down_id, digits=3))
            hints["eyeline_down"].extend(_texture_name_variants("thumb_eyeline_down", self.eyeline_down_id, digits=3))
            hints["eyeline_down"].extend(_texture_name_variants("cm_t_eyeline_low", self.eyeline_down_id))
        if self.hl_up_id:
            hints["eye_highlight_up"].extend(_texture_name_variants("cw_t_hitomi_hi_u", self.hl_up_id, digits=3))
            hints["eye_highlight_up"].extend(_texture_name_variants("thumb_hitomi_hi_u", self.hl_up_id, digits=3))
        if self.hl_down_id:
            hints["eye_highlight_down"].extend(_texture_name_variants("cw_t_hitomi_hi_d", self.hl_down_id, digits=3))
            hints["eye_highlight_down"].extend(_texture_name_variants("thumb_hitomi_hi_d", self.hl_down_id, digits=3))
        pupil_ids = self.pupil_ids or ([self.primary_pupil_id] if self.primary_pupil_id else [])
        for pupil_id in pupil_ids:
            hints["eye"].extend(_texture_name_variants("cw_t_hitomi", pupil_id, digits=3))
            hints["eye"].extend(_texture_name_variants("thumb_hitomi", pupil_id, digits=3))
            hints["eye"].extend(_texture_name_variants("cm_t_hitomi", pupil_id))
            hints["eye"].extend(_texture_name_variants("cw_t_hitomigrad", pupil_id, digits=3))
            hints["eye"].extend(_texture_name_variants("thumb_hitomigrad", pupil_id, digits=3))
            hints["eye"].extend(_texture_name_variants("cm_t_hitomigrad", pupil_id))
        return {key: _dedupe(values) for key, values in hints.items() if values}

    def to_dict(self) -> dict:
        data = asdict(self)
        data["eyebrow_color"] = list(self.eyebrow_color)
        data["hl_up_color"] = list(self.hl_up_color)
        data["hl_down_color"] = list(self.hl_down_color)
        data["white_base_color"] = list(self.white_base_color)
        data["white_sub_color"] = list(self.white_sub_color)
        data["eyeline_color"] = list(self.eyeline_color)
        data["lip_line_color"] = list(self.lip_line_color)
        data["mole_color"] = list(self.mole_color)
        data["mole_layout"] = list(self.mole_layout)
        data["pupil"] = [item.to_dict() for item in self.pupil]
        data["base_makeup"] = self.base_makeup.to_dict()
        data["texture_hints"] = self.texture_hints()
        data["raw_preview"] = _preview_value(self.raw_object)
        data.pop("raw_object", None)
        return data


def parse_face_style(face_raw: Any) -> ParsedFaceStyle:
    face = ParsedFaceStyle(raw_object=face_raw)
    if not isinstance(face_raw, Mapping):
        face.warnings.append("Face block is not a mapping.")
        return face

    face.version = str(face_raw.get("version") or "")
    face.head_id = _to_int(face_raw.get("headId")) or 0
    face.eyebrow_id = _to_int(face_raw.get("eyebrowId")) or 0
    face.eyebrow_color = _rgba(face_raw.get("eyebrowColor")) or face.eyebrow_color
    face.hl_up_id = _to_int(face_raw.get("hlUpId")) or 0
    face.hl_up_color = _rgba(face_raw.get("hlUpColor")) or face.hl_up_color
    face.hl_down_id = _to_int(face_raw.get("hlDownId")) or 0
    face.hl_down_color = _rgba(face_raw.get("hlDownColor")) or face.hl_down_color
    face.white_id = _to_int(face_raw.get("whiteId")) or 0
    face.white_base_color = _rgba(face_raw.get("whiteBaseColor")) or face.white_base_color
    face.white_sub_color = _rgba(face_raw.get("whiteSubColor")) or face.white_sub_color
    face.eyeline_up_id = _to_int(face_raw.get("eyelineUpId")) or 0
    face.eyeline_down_id = _to_int(face_raw.get("eyelineDownId")) or 0
    face.eyeline_color = _rgba(face_raw.get("eyelineColor")) or face.eyeline_color
    face.lip_line_id = _to_int(face_raw.get("lipLineId")) or 0
    face.lip_line_color = _rgba(face_raw.get("lipLineColor")) or face.lip_line_color
    face.foreground_eyes = _to_int(face_raw.get("foregroundEyes")) or 0
    face.foreground_eyebrow = _to_int(face_raw.get("foregroundEyebrow")) or 0
    face.nose_id = _to_int(face_raw.get("noseId")) or 0
    face.skin_id = _to_int(face_raw.get("skinId")) or 0
    face.detail_id = _to_int(face_raw.get("detailId")) or 0
    face.detail_power = _to_float(face_raw.get("detailPower")) or 0.0
    face.cheek_gloss_power = _to_float(face_raw.get("cheekGlossPower")) or 0.0
    face.lip_gloss_power = _to_float(face_raw.get("lipGlossPower")) or 0.0
    face.mole_id = _to_int(face_raw.get("moleId")) or 0
    face.mole_color = _rgba(face_raw.get("moleColor")) or face.mole_color
    face.mole_layout = _vec4(face_raw.get("moleLayout")) or face.mole_layout
    face.shape_value_face = _float_list(face_raw.get("shapeValueFace"))
    face.pupil = _parse_pupils(face_raw.get("pupil"))
    face.base_makeup = _parse_base_makeup(face_raw.get("baseMakeup"))
    if not face.pupil:
        face.warnings.append("No pupil entries were found in face data.")
    return face


def _parse_pupils(value: Any) -> list[ParsedFacePupil]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)):
        return []
    out: list[ParsedFacePupil] = []
    for item in value:
        if not isinstance(item, Mapping):
            continue
        out.append(
            ParsedFacePupil(
                id=_to_int(item.get("id")) or 0,
                base_color=_rgba(item.get("baseColor")) or (1.0, 1.0, 1.0, 1.0),
                sub_color=_rgba(item.get("subColor")) or (1.0, 1.0, 1.0, 1.0),
                grad_mask_id=_to_int(item.get("gradMaskId")) or 0,
                grad_blend=_to_float(item.get("gradBlend")) or 0.0,
                grad_offset_y=_to_float(item.get("gradOffsetY")) or 0.0,
                grad_scale=_to_float(item.get("gradScale")) or 0.0,
                raw_object=item,
            )
        )
    return out


def _parse_base_makeup(value: Any) -> ParsedFaceMakeup:
    if not isinstance(value, Mapping):
        return ParsedFaceMakeup(raw_object=value)
    paint_ids = _int_list(value.get("paintId"))
    paint_colors = _rgba_list(value.get("paintColor"))
    paint_layout = _vec4_list(value.get("paintLayout"))
    return ParsedFaceMakeup(
        version=str(value.get("version") or ""),
        eyeshadow_id=_to_int(value.get("eyeshadowId")) or 0,
        eyeshadow_color=_rgba(value.get("eyeshadowColor")) or (1.0, 1.0, 1.0, 1.0),
        cheek_id=_to_int(value.get("cheekId")) or 0,
        cheek_color=_rgba(value.get("cheekColor")) or (1.0, 1.0, 1.0, 1.0),
        lip_id=_to_int(value.get("lipId")) or 0,
        lip_color=_rgba(value.get("lipColor")) or (1.0, 1.0, 1.0, 1.0),
        paint_ids=paint_ids,
        paint_colors=paint_colors,
        paint_layout=paint_layout,
        raw_object=value,
    )


def _to_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return int(value)
    try:
        return int(value)
    except Exception:
        return None


def _to_float(value: Any) -> float | None:
    try:
        return float(value)
    except Exception:
        return None


def _rgba(value: Any) -> tuple[float, float, float, float] | None:
    if isinstance(value, Mapping):
        lower = {str(key).lower(): item for key, item in value.items()}
        if all(key in lower for key in ("r", "g", "b")):
            return _coerce_rgba([lower.get("r"), lower.get("g"), lower.get("b"), lower.get("a", 1.0)])
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        if len(value) >= 3:
            return _coerce_rgba(value[:4])
    return None


def _vec4(value: Any) -> tuple[float, float, float, float] | None:
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)) and len(value) >= 4:
        try:
            return tuple(float(item) for item in value[:4])  # type: ignore[return-value]
        except Exception:
            return None
    return None


def _float_list(value: Any) -> list[float]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)):
        return []
    out: list[float] = []
    for item in value:
        try:
            out.append(float(item))
        except Exception:
            continue
    return out


def _int_list(value: Any) -> list[int]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)):
        return []
    out: list[int] = []
    for item in value:
        ivalue = _to_int(item)
        if ivalue is not None:
            out.append(ivalue)
    return out


def _rgba_list(value: Any) -> list[tuple[float, float, float, float]]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)):
        return []
    out: list[tuple[float, float, float, float]] = []
    for item in value:
        parsed = _rgba(item)
        if parsed is not None:
            out.append(parsed)
    return out


def _vec4_list(value: Any) -> list[tuple[float, float, float, float]]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)):
        return []
    out: list[tuple[float, float, float, float]] = []
    for item in value:
        parsed = _vec4(item)
        if parsed is not None:
            out.append(parsed)
    return out


def _coerce_rgba(values: Sequence[Any]) -> tuple[float, float, float, float] | None:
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
    if any(item > 1.01 for item in out):
        out = [item / 255.0 for item in out]
    return tuple(max(0.0, min(1.0, item)) for item in out[:4])  # type: ignore[return-value]


def _texture_name_variants(prefix: str, value: int, *, digits: int = 2) -> list[str]:
    if value <= 0:
        return []
    formatted = f"{value:0{max(1, int(digits))}d}"
    return [
        f"{prefix}_{formatted}",
        f"{prefix}_{formatted}.png",
        f"{prefix}_{formatted}.tex",
    ]


def _dedupe(values: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        key = str(value).lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(str(value))
    return out


def _preview_value(value: Any, *, depth: int = 0) -> Any:
    if depth > 2:
        return "..."
    if isinstance(value, Mapping):
        out: dict[str, Any] = {}
        for index, (key, item) in enumerate(value.items()):
            if index >= 12:
                out["..."] = f"+{len(value) - index}"
                break
            out[str(key)] = _preview_value(item, depth=depth + 1)
        return out
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        items = [_preview_value(item, depth=depth + 1) for item in list(value)[:16]]
        if len(value) > 16:
            items.append(f"+{len(value) - 16}")
        return items
    if isinstance(value, bytes):
        return f"<bytes {len(value)}>"
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)
