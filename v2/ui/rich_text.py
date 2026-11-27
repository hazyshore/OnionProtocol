from __future__ import annotations

import html
from typing import Any

from app.i18n import current_locale, has_rich_text, has_theme_rich_text, tr_rich
from ui.themes import LoadedTheme, theme_color, theme_font


def resolve_text_role(theme: LoadedTheme | None, role: str) -> dict[str, Any]:
    roles = getattr(theme, "rich_text_roles", None)
    if not isinstance(roles, dict):
        return {}
    config = roles.get(str(role or "").strip())
    return dict(config) if isinstance(config, dict) else {}


def resolve_text_effect(theme: LoadedTheme | None, effect: str) -> dict[str, Any]:
    effects = getattr(theme, "text_effects", None)
    if not isinstance(effects, dict):
        return {}
    config = effects.get(str(effect or "").strip())
    return dict(config) if isinstance(config, dict) else {}


def resolve_rich_text(
    theme: LoadedTheme | None,
    key: str,
    fallback_text: str = "",
    locale: str | None = None,
) -> list[dict[str, Any]]:
    locale = locale or current_locale()
    theme_id = str(getattr(theme, "theme_id", "") or "")
    if theme_id and has_theme_rich_text(key, theme_id, locale=locale):
        return tr_rich(key, theme_id=theme_id)

    rich_text = getattr(theme, "rich_text", None)
    value = rich_text.get(str(key or "").strip()) if isinstance(rich_text, dict) else None
    if isinstance(value, dict):
        candidates = (locale, locale.replace("-", "_"))
        value = next((value.get(candidate) for candidate in candidates if value.get(candidate) is not None), None)
    elif isinstance(value, list) and locale != "zh-CN":
        value = None
    if isinstance(value, list) and value:
        return [dict(segment) for segment in value if isinstance(segment, dict)]
    if has_rich_text(key, locale=locale):
        return tr_rich(key)
    return [{"text": str(fallback_text or "")}]


def resolve_segment_style(theme: LoadedTheme | None, segment: dict[str, Any]) -> dict[str, Any]:
    role = resolve_text_role(theme, str(segment.get("role") or ""))
    style = dict(role)
    style.update({key: value for key, value in segment.items() if key != "text" and value not in (None, "")})
    color = style.get("color") or style.get("fill")
    if color:
        style["color"] = _resolve_color(theme, str(color))
    effect_name = str(style.get("effect") or "").strip()
    effect = resolve_text_effect(theme, effect_name)
    if effect:
        style["effect_config"] = effect
        if not style.get("color") and effect.get("fill"):
            style["color"] = _resolve_color(theme, str(effect.get("fill")))
    weight = style.get("font_weight")
    if weight:
        style["font_weight"] = _resolve_weight(theme, weight)
    return style


def segments_to_plain_text(segments: list[dict[str, Any]]) -> str:
    return "".join(str(segment.get("text") or "") for segment in segments)


def segments_to_safe_html(segments: list[dict[str, Any]], theme: LoadedTheme | None = None) -> str:
    parts: list[str] = []
    for segment in segments:
        text = html.escape(str(segment.get("text") or ""), quote=True)
        style = resolve_segment_style(theme, segment)
        declarations: list[str] = []
        color = style.get("color")
        if color:
            declarations.append(f"color:{html.escape(str(color), quote=True)}")
        weight = style.get("font_weight")
        if weight:
            declarations.append(f"font-weight:{int(weight)}")
        if style.get("italic"):
            declarations.append("font-style:italic")
        if style.get("underline"):
            declarations.append("text-decoration:underline")
        if declarations:
            parts.append(f"<span style=\"{';'.join(declarations)}\">{text}</span>")
        else:
            parts.append(text)
    return "".join(parts)


def _resolve_color(theme: LoadedTheme | None, value: str) -> str:
    text = str(value or "").strip()
    if text.startswith("#"):
        return text
    return theme_color(theme, text)


def _resolve_weight(theme: LoadedTheme | None, value: Any) -> int:
    if isinstance(value, str):
        text = value.strip()
        if text:
            font_value = theme_font(theme, text)
            if font_value:
                value = font_value
    try:
        return max(100, min(1000, int(round(float(value)))))
    except (TypeError, ValueError):
        return 700
