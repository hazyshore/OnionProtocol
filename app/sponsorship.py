from __future__ import annotations

from typing import Any

from app.i18n import current_locale, normalize_locale


AFDIAN_SPONSOR_URL = "https://www.ifdian.net/a/hazyshore"
KOFI_SPONSOR_URL = "https://ko-fi.com/hazyshore"
AFDIAN_CLAIM_URL = "https://mod.hazyshore.com/afdian/claim"
KOFI_CLAIM_URL = "https://mod.hazyshore.com/kofi/claim"

AFDIAN_LOCALES = frozenset({"zh-CN", "zh-TW"})
SPONSOR_CHANNEL_AFDIAN = "afdian"
SPONSOR_CHANNEL_KOFI = "kofi"


def sponsor_channel_for_locale(locale: Any = None) -> str:
    selected = current_locale() if locale is None else normalize_locale(locale)
    if selected in AFDIAN_LOCALES:
        return SPONSOR_CHANNEL_AFDIAN
    return SPONSOR_CHANNEL_KOFI


def uses_afdian_sponsor_channel(locale: Any = None) -> bool:
    return sponsor_channel_for_locale(locale) == SPONSOR_CHANNEL_AFDIAN
