import os
import re

from app.constants import (
    DEFAULT_PACK_COMPRESSION_LEVEL,
    DEFAULT_PACK_DICTIONARY_SIZE,
    DEFAULT_PACK_METHOD,
    DEFAULT_PACK_SOLID_BLOCK_SIZE,
    DEFAULT_PACK_THREAD_COUNT,
    DEFAULT_PACK_WORD_SIZE,
    PACK_COMPRESSION_LEVEL_OPTIONS,
    PACK_DICTIONARY_OPTIONS,
    PACK_LEVEL_PRESETS,
    PACK_METHOD_OPTIONS,
    PACK_THREAD_METHOD_LIMITS,
    PACK_SOLID_BLOCK_OPTIONS,
    PACK_WORD_SIZE_OPTIONS,
)


def parse_pack_layers(text):
    match = re.search(r"\d+", str(text))
    return max(1, min(9, int(match.group(0)))) if match else 1


def normalize_pack_dictionary_size(text):
    """Normalize UI/config dictionary size text to one of the supported combo values."""
    raw = str(text or "").strip().lstrip("*").strip()
    if not raw:
        return DEFAULT_PACK_DICTIONARY_SIZE
    compact = re.sub(r"\s+", "", raw).upper()
    aliases = {}
    for option in PACK_DICTIONARY_OPTIONS:
        option_compact = re.sub(r"\s+", "", option).upper()
        aliases[option_compact] = option
        aliases[option_compact.replace("KB", "K")] = option
        aliases[option_compact.replace("MB", "M")] = option
        aliases[option_compact.replace("GB", "G")] = option
    return aliases.get(compact, DEFAULT_PACK_DICTIONARY_SIZE)


def normalize_pack_compression_level(text):
    raw = str(text or "").strip()
    if not raw:
        return DEFAULT_PACK_COMPRESSION_LEVEL
    match = re.search(r"\d+", raw)
    if not match:
        return DEFAULT_PACK_COMPRESSION_LEVEL
    value = max(0, min(9, int(match.group(0))))
    return str(value)


def pack_compression_level_value(text):
    normalized = normalize_pack_compression_level(text)
    match = re.search(r"\d+", normalized)
    return int(match.group(0)) if match else 5


def normalize_pack_method(text):
    raw = str(text or "").strip().lstrip("*").strip().upper()
    for option in PACK_METHOD_OPTIONS:
        if raw == option.upper():
            return option
    return DEFAULT_PACK_METHOD


def normalize_pack_word_size(text):
    raw = str(text or "").strip().lstrip("*").strip()
    return raw if raw in PACK_WORD_SIZE_OPTIONS else DEFAULT_PACK_WORD_SIZE


def pack_thread_option_limit(method=None, hardware_threads=None):
    """Match 7-Zip GUI thread options: min(hardware threads * 2, method limit)."""
    if hardware_threads is None:
        hardware_threads = os.cpu_count() or 1
    try:
        hardware_threads = max(1, int(hardware_threads))
    except (TypeError, ValueError):
        hardware_threads = 1
    method_name = normalize_pack_method(method or DEFAULT_PACK_METHOD)
    method_limit = PACK_THREAD_METHOD_LIMITS.get(method_name, hardware_threads * 2)
    return max(1, min(hardware_threads * 2, method_limit))


def pack_thread_options(method=None, hardware_threads=None):
    return tuple(str(value) for value in range(1, pack_thread_option_limit(method, hardware_threads) + 1))


def default_pack_thread_count(method=None, hardware_threads=None):
    options = pack_thread_options(method, hardware_threads)
    return DEFAULT_PACK_THREAD_COUNT if DEFAULT_PACK_THREAD_COUNT in options else options[-1]


def normalize_pack_thread_count(text, method=None, hardware_threads=None):
    raw = str(text or "").strip()
    options = pack_thread_options(method, hardware_threads)
    return raw if raw in options else default_pack_thread_count(method, hardware_threads)


def normalize_pack_solid_block_size(text):
    raw = str(text or "").strip().lstrip("*").strip()
    if not raw:
        return DEFAULT_PACK_SOLID_BLOCK_SIZE
    stable_aliases = {"non_solid": "non_solid", "solid": "solid"}
    # i18n: exclude-start - legacy persisted solid-mode aliases remain readable
    legacy_aliases = {"非固实": "non_solid", "固实": "solid"}
    # i18n: exclude-end
    if raw in legacy_aliases:
        return legacy_aliases[raw]
    if raw.lower() in stable_aliases:
        return stable_aliases[raw.lower()]
    if raw in PACK_SOLID_BLOCK_OPTIONS:
        return raw
    compact = re.sub(r"\s+", "", raw).upper()
    aliases = {}
    for option in PACK_SOLID_BLOCK_OPTIONS:
        option_compact = re.sub(r"\s+", "", option).upper()
        aliases[option_compact] = option
        aliases[option_compact.replace("MB", "M")] = option
        aliases[option_compact.replace("GB", "G")] = option
    return aliases.get(compact, DEFAULT_PACK_SOLID_BLOCK_SIZE)


def pack_tool_size(text, default="32m"):
    normalized = str(text or "").strip()
    match = re.fullmatch(r"(\d+)\s*(KB|MB|GB)", normalized, re.IGNORECASE)
    if not match:
        return default
    number, unit = match.groups()
    suffix = {"KB": "k", "MB": "m", "GB": "g"}.get(unit.upper(), "m")
    return f"{number}{suffix}"


def pack_dictionary_tool_size(text):
    return pack_tool_size(normalize_pack_dictionary_size(text), default="32m")


def pack_dictionary_7z_switch(text):
    return f"-md={pack_dictionary_tool_size(text)}"


def pack_7z_compression_switch(text=None):
    return f"-mx={pack_compression_level_value(text or DEFAULT_PACK_COMPRESSION_LEVEL)}"


def pack_solid_block_7z_switch(text):
    normalized = normalize_pack_solid_block_size(text)
    if normalized == "non_solid":
        return "-ms=off"
    if normalized == "solid":
        return "-ms=on"
    return f"-ms={pack_tool_size(normalized, default='8g')}"


def pack_level_preset(text):
    level = pack_compression_level_value(text)
    return dict(PACK_LEVEL_PRESETS.get(level, PACK_LEVEL_PRESETS[5]))


def pack_7z_option_switches(level, method, dictionary_size, word_size, solid_block_size, thread_count=None):
    level_value = pack_compression_level_value(level)
    method_name = normalize_pack_method(method)
    switches = [f"-mx={level_value}"]
    if thread_count is not None:
        switches.append(f"-mmt={normalize_pack_thread_count(thread_count, method_name)}")
    if level_value == 0:
        return switches
    switches.append(f"-m0={method_name.lower()}")
    if method_name in {"LZMA", "LZMA2"}:
        switches.append(pack_dictionary_7z_switch(dictionary_size))
        switches.append(f"-mfb={normalize_pack_word_size(word_size)}")
    switches.append(pack_solid_block_7z_switch(solid_block_size))
    return switches
