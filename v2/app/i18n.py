from __future__ import annotations

import json
import logging
import os
import re
import string
import sys
import threading
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping


DEFAULT_LOCALE = "zh-CN"
FALLBACK_LOCALE = DEFAULT_LOCALE
LANGUAGE_CONFIG_KEY = "language"
_HTML_RE = re.compile(r"<\s*/?\s*[A-Za-z][^>]*>")
_FORMATTER = string.Formatter()
_LOG = logging.getLogger(__name__)


def _contains_html(value: str) -> bool:
    """Treat the documented <GUID> filename token as plain text, not markup."""
    return bool(_HTML_RE.search(str(value).replace("<GUID>", "")))


class CatalogError(ValueError):
    pass


@dataclass(frozen=True)
class LocaleInfo:
    locale: str
    name: str
    english_name: str
    files: tuple[str, ...]


@dataclass(frozen=True)
class _Catalog:
    strings: Mapping[str, str]
    plurals: Mapping[str, Mapping[str, str]]
    rich_text: Mapping[str, tuple[Mapping[str, Any], ...]]
    theme_rich_text: Mapping[str, Mapping[str, tuple[Mapping[str, Any], ...]]]


_lock = threading.RLock()
_resource_root: Path | None = None
_locale_infos: tuple[LocaleInfo, ...] = ()
_catalogs: dict[str, _Catalog] = {}
_current_locale = DEFAULT_LOCALE
_missing_keys: set[tuple[str, str]] = set()


def normalize_locale(value: Any) -> str:
    text = str(value or "").strip().replace("_", "-")
    if not text:
        return DEFAULT_LOCALE
    lowered = text.lower()
    aliases = {
        "zh": "zh-CN",
        "zh-cn": "zh-CN",
        "zh-hans": "zh-CN",
        "zh-hans-cn": "zh-CN",
        "zh-sg": "zh-CN",
        "cn": "zh-CN",
        "zh-tw": "zh-TW",
        "zh-hant": "zh-TW",
        "zh-hant-tw": "zh-TW",
        "zh-hk": "zh-TW",
        "zh-mo": "zh-TW",
        "en": "en-US",
        "en-us": "en-US",
        "en-gb": "en-US",
        "us": "en-US",
        "ja": "ja-JP",
        "ja-jp": "ja-JP",
        "jp": "ja-JP",
        "ko": "ko-KR",
        "ko-kr": "ko-KR",
        "kr": "ko-KR",
        "ru": "ru-RU",
        "ru-ru": "ru-RU",
    }
    if lowered in aliases:
        return aliases[lowered]
    if lowered.startswith("zh-hant-"):
        return "zh-TW"
    if lowered.startswith("zh-hans-"):
        return "zh-CN"
    regional_fallbacks = {
        "en-": "en-US",
        "ja-": "ja-JP",
        "ko-": "ko-KR",
        "ru-": "ru-RU",
    }
    for prefix, locale in regional_fallbacks.items():
        if lowered.startswith(prefix):
            return locale
    return text


def detect_system_locale(value: Any = None) -> str:
    if value is None:
        try:
            from PySide6.QtCore import QLocale

            value = QLocale.system().name()
        except Exception:
            value = ""
    normalized = str(value or "").strip().replace("_", "-").lower()
    if normalized:
        detected = normalize_locale(normalized)
        if detected in {"zh-CN", "zh-TW", "en-US", "ja-JP", "ko-KR", "ru-RU"}:
            return detected
    return "en-US"


def startup_locale_from_config(
    config_paths: list[str | Path] | tuple[str | Path, ...],
    *,
    system_locale: Any = None,
) -> str:
    """Read the first valid persisted locale without importing any UI modules."""
    for raw_path in config_paths:
        path = Path(raw_path)
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            continue
        if not isinstance(payload, dict):
            continue
        value = payload.get(LANGUAGE_CONFIG_KEY)
        if value:
            return normalize_locale(value)
    return detect_system_locale(system_locale)


def default_startup_config_paths(app_dir: str | Path) -> tuple[Path, ...]:
    candidates = [
        Path(app_dir) / "OnionProtocol_config.json",
        Path.cwd() / "OnionProtocol_config.json",
    ]
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    user_root = Path(base) if base else Path.home() / "AppData" / "Local"
    candidates.append(user_root / "OnionProtocol" / "OnionProtocol_config.json")
    unique: list[tuple[str, Path]] = []
    for candidate in candidates:
        try:
            key = str(candidate.resolve(strict=False)).casefold()
        except OSError:
            key = str(candidate).casefold()
        if not any(existing_key == key for existing_key, _path in unique):
            unique.append((key, candidate))
    return tuple(path for _key, path in unique)


def default_resource_root() -> Path:
    from app.paths import resource_root

    return resource_root()


def configure_i18n(locale: Any, resource_root: str | Path | None = None) -> str:
    from app.paths import SOURCE_ROOT

    root = Path(resource_root) if resource_root is not None else default_resource_root()
    if root.resolve() == SOURCE_ROOT and not (root / "locales").is_dir():
        root = default_resource_root()
    locales_root = root if root.name == "locales" else root / "locales"
    infos = _load_locale_infos(locales_root)
    catalogs = {info.locale: _load_catalog(locales_root, info) for info in infos}
    _validate_catalog_parity(catalogs)

    selected = normalize_locale(locale)
    supported = {info.locale for info in infos}
    if selected not in supported:
        selected = FALLBACK_LOCALE if FALLBACK_LOCALE in supported else infos[0].locale

    global _resource_root, _locale_infos, _catalogs, _current_locale
    with _lock:
        _resource_root = locales_root
        _locale_infos = infos
        _catalogs = catalogs
        _current_locale = selected
        _missing_keys.clear()
    return selected


def current_locale() -> str:
    with _lock:
        return _current_locale


def available_locales() -> tuple[LocaleInfo, ...]:
    _ensure_configured()
    with _lock:
        return _locale_infos


def tr(key: str, **params: Any) -> str:
    key = str(key or "").strip()
    value = _lookup_string(key)
    return _format_value(key, value, params)


def tr_for_locale(locale: Any, key: str, **params: Any) -> str:
    """Translate one value for a supported locale without changing application state."""
    key = str(key or "").strip()
    target_locale, catalog = _catalog_for_locale(locale)
    value = catalog.strings.get(key)
    if value is None and target_locale != FALLBACK_LOCALE:
        fallback = _catalogs.get(FALLBACK_LOCALE)
        value = fallback.strings.get(key) if fallback else None
    if value is None:
        value = _missing_value(key, locale=target_locale)
    return _format_value(key, value, params)


def trn(key: str, count: int | float, **params: Any) -> str:
    key = str(key or "").strip()
    params = dict(params)
    params.setdefault("count", count)
    forms = _lookup_plural(key)
    form = _plural_form(current_locale(), count)
    value = forms.get(form) or forms.get("other") or _missing_value(key)
    return _format_value(key, value, params)


def tr_rich(
    key: str, theme_id: str | None = None, **params: Any
) -> list[dict[str, Any]]:
    key = str(key or "").strip()
    catalog = _selected_catalog()
    segments = None
    theme_id = str(theme_id or "").strip()
    if theme_id:
        segments = catalog.theme_rich_text.get(theme_id, {}).get(key)
    if segments is None:
        segments = catalog.rich_text.get(key)
    if segments is None and current_locale() != FALLBACK_LOCALE:
        fallback = _catalogs.get(FALLBACK_LOCALE)
        if fallback is not None:
            if theme_id:
                segments = fallback.theme_rich_text.get(theme_id, {}).get(key)
            if segments is None:
                segments = fallback.rich_text.get(key)
    if segments is None:
        return [{"text": tr(key, **params)}]

    result: list[dict[str, Any]] = []
    for raw in segments:
        segment = dict(raw)
        segment["text"] = _format_value(key, str(segment.get("text") or ""), params)
        result.append(segment)
    return result


def has_rich_text(
    key: str, theme_id: str | None = None, *, locale: str | None = None
) -> bool:
    _ensure_configured()
    catalog = _catalogs.get(normalize_locale(locale)) if locale else _selected_catalog()
    if catalog is None:
        return False
    theme_id = str(theme_id or "").strip()
    return bool(
        (theme_id and key in catalog.theme_rich_text.get(theme_id, {}))
        or key in catalog.rich_text
    )


def has_theme_rich_text(key: str, theme_id: str, *, locale: str | None = None) -> bool:
    _ensure_configured()
    catalog = _catalogs.get(normalize_locale(locale)) if locale else _selected_catalog()
    return bool(
        catalog and key in catalog.theme_rich_text.get(str(theme_id or "").strip(), {})
    )


def localized_theme_name(theme_id: str, fallback: str) -> str:
    key = f"theme.{str(theme_id or '').replace(':', '_')}.name"
    return _optional_string(key) or str(fallback or "")


def localized_theme_description(theme_id: str, fallback: str) -> str:
    key = f"theme.{str(theme_id or '').replace(':', '_')}.description"
    return _optional_string(key) or str(fallback or "")


def install_qt_translator(app: Any) -> bool:
    locale = current_locale()
    old = getattr(app, "_onion_qt_translator", None)
    if old is not None:
        try:
            app.removeTranslator(old)
        except Exception:
            pass
        app._onion_qt_translator = None
    catalog_names = {
        "zh-CN": "qtbase_zh_CN",
        "zh-TW": "qtbase_zh_TW",
        "ja-JP": "qtbase_ja",
        "ko-KR": "qtbase_ko",
        "ru-RU": "qtbase_ru",
    }
    catalog_name = catalog_names.get(locale)
    if not catalog_name:
        return True
    try:
        from PySide6.QtCore import QLibraryInfo, QTranslator

        translator = QTranslator(app)
        directory = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
        loaded = translator.load(catalog_name, directory)
        if loaded:
            app.installTranslator(translator)
            app._onion_qt_translator = translator
        else:
            _LOG.warning(
                "Qt translation catalog %s was not found in %s", catalog_name, directory
            )
        return bool(loaded)
    except Exception as exc:
        _LOG.warning("Unable to install Qt translator: %s", exc)
        return False


def catalog_diagnostics() -> dict[str, Any]:
    with _lock:
        return {
            "locale": _current_locale,
            "resource_root": str(_resource_root or ""),
            "missing_keys": sorted(f"{locale}:{key}" for locale, key in _missing_keys),
        }


def _ensure_configured() -> None:
    if _catalogs:
        return
    configure_i18n(DEFAULT_LOCALE)


def _selected_catalog() -> _Catalog:
    _ensure_configured()
    with _lock:
        return _catalogs[_current_locale]


def _catalog_for_locale(locale: Any) -> tuple[str, _Catalog]:
    _ensure_configured()
    target = normalize_locale(locale)
    with _lock:
        catalog = _catalogs.get(target)
        if catalog is None:
            target = FALLBACK_LOCALE if FALLBACK_LOCALE in _catalogs else _current_locale
            catalog = _catalogs[target]
        return target, catalog


def _lookup_string(key: str) -> str:
    catalog = _selected_catalog()
    value = catalog.strings.get(key)
    if value is None and current_locale() != FALLBACK_LOCALE:
        fallback = _catalogs.get(FALLBACK_LOCALE)
        value = fallback.strings.get(key) if fallback else None
    return value if value is not None else _missing_value(key)


def _optional_string(key: str) -> str | None:
    catalog = _selected_catalog()
    value = catalog.strings.get(key)
    if value is None and current_locale() != FALLBACK_LOCALE:
        fallback = _catalogs.get(FALLBACK_LOCALE)
        value = fallback.strings.get(key) if fallback else None
    return value


def _lookup_plural(key: str) -> Mapping[str, str]:
    catalog = _selected_catalog()
    value = catalog.plurals.get(key)
    if value is None and current_locale() != FALLBACK_LOCALE:
        fallback = _catalogs.get(FALLBACK_LOCALE)
        value = fallback.plurals.get(key) if fallback else None
    return value or {}


def _missing_value(key: str, *, locale: str | None = None) -> str:
    marker = f"[[{key}]]"
    target_locale = normalize_locale(locale) if locale else current_locale()
    with _lock:
        token = (target_locale, key)
        if token not in _missing_keys:
            _missing_keys.add(token)
            _LOG.error("Missing translation key %s for %s", key, target_locale)
    return marker


def _format_value(key: str, value: str, params: Mapping[str, Any]) -> str:
    try:
        return value.format_map(dict(params))
    except (KeyError, ValueError, IndexError) as exc:
        _LOG.error("Failed to format translation %s: %s", key, exc)
        return value


def _load_locale_infos(locales_root: Path) -> tuple[LocaleInfo, ...]:
    manifest_path = locales_root / "locales.json"
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise CatalogError(
            f"Unable to read locale manifest {manifest_path}: {exc}"
        ) from exc
    entries = raw.get("locales") if isinstance(raw, dict) else None
    if not isinstance(entries, list) or not entries:
        raise CatalogError("locales.json must define a non-empty locales array")
    infos: list[LocaleInfo] = []
    seen: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise CatalogError("Each locale entry must be an object")
        locale = normalize_locale(entry.get("id"))
        files = entry.get("files")
        if locale in seen or not isinstance(files, list) or not files:
            raise CatalogError(f"Invalid or duplicate locale entry: {locale}")
        seen.add(locale)
        infos.append(
            LocaleInfo(
                locale=locale,
                name=str(entry.get("name") or locale),
                english_name=str(entry.get("english_name") or locale),
                files=tuple(str(item) for item in files),
            )
        )
    if FALLBACK_LOCALE not in seen:
        raise CatalogError(f"Fallback locale {FALLBACK_LOCALE} is not declared")
    return tuple(infos)


def _load_catalog(locales_root: Path, info: LocaleInfo) -> _Catalog:
    strings: dict[str, str] = {}
    plurals: dict[str, dict[str, str]] = {}
    rich_text: dict[str, tuple[Mapping[str, Any], ...]] = {}
    theme_rich_text: dict[str, dict[str, tuple[Mapping[str, Any], ...]]] = {}
    for relative in info.files:
        path = locales_root / info.locale / relative
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise CatalogError(f"Unable to read catalog {path}: {exc}") from exc
        if not isinstance(payload, dict):
            raise CatalogError(f"Catalog {path} must contain an object")
        inherited_locale = str(payload.get("inherit") or "").strip()
        if inherited_locale:
            inherited_path = locales_root / normalize_locale(inherited_locale) / relative
            try:
                inherited = json.loads(inherited_path.read_text(encoding="utf-8"))
            except Exception as exc:
                raise CatalogError(f"Unable to read inherited catalog {inherited_path}: {exc}") from exc
            if not isinstance(inherited, dict) or inherited.get("inherit"):
                raise CatalogError(f"Invalid inherited catalog {inherited_path}")
            merged = dict(inherited)
            for section in ("strings", "plurals", "rich_text", "theme_rich_text"):
                base_values = inherited.get(section, {})
                override_values = payload.get(section, {})
                if not isinstance(base_values, dict) or not isinstance(override_values, dict):
                    raise CatalogError(f"Inherited section {section} in {path} must be an object")
                merged[section] = {**base_values, **override_values}
            payload = merged
        _merge_strings(strings, payload.get("strings", {}), path)
        _merge_plurals(plurals, payload.get("plurals", {}), path)
        _merge_rich(rich_text, payload.get("rich_text", {}), path)
        raw_themes = payload.get("theme_rich_text", {})
        if not isinstance(raw_themes, dict):
            raise CatalogError(f"theme_rich_text in {path} must be an object")
        for theme_id, values in raw_themes.items():
            target = theme_rich_text.setdefault(str(theme_id), {})
            _merge_rich(target, values, path)
    return _Catalog(strings, plurals, rich_text, theme_rich_text)


def _merge_strings(target: dict[str, str], values: Any, path: Path) -> None:
    if not isinstance(values, dict):
        raise CatalogError(f"strings in {path} must be an object")
    for key, value in values.items():
        key = str(key).strip()
        if key in target:
            raise CatalogError(f"Duplicate translation key {key} in {path}")
        if not isinstance(value, str) or _contains_html(value):
            raise CatalogError(f"Translation {key} in {path} must be plain text")
        target[key] = value


def _merge_plurals(target: dict[str, dict[str, str]], values: Any, path: Path) -> None:
    if not isinstance(values, dict):
        raise CatalogError(f"plurals in {path} must be an object")
    for key, forms in values.items():
        key = str(key).strip()
        if key in target or not isinstance(forms, dict) or "other" not in forms:
            raise CatalogError(f"Invalid or duplicate plural {key} in {path}")
        cleaned: dict[str, str] = {}
        for form, value in forms.items():
            if (
                form not in {"zero", "one", "few", "many", "other"}
                or not isinstance(value, str)
                or _contains_html(value)
            ):
                raise CatalogError(f"Invalid plural form {key}.{form} in {path}")
            cleaned[str(form)] = value
        target[key] = cleaned


def _merge_rich(
    target: dict[str, tuple[Mapping[str, Any], ...]], values: Any, path: Path
) -> None:
    if not isinstance(values, dict):
        raise CatalogError(f"rich_text in {path} must be an object")
    allowed = {"text", "role", "color", "effect", "font_weight", "italic", "underline"}
    for key, segments in values.items():
        key = str(key).strip()
        if key in target or not isinstance(segments, list) or not segments:
            raise CatalogError(f"Invalid or duplicate rich text {key} in {path}")
        cleaned: list[Mapping[str, Any]] = []
        for index, segment in enumerate(segments):
            if not isinstance(segment, dict) or not isinstance(
                segment.get("text"), str
            ):
                raise CatalogError(f"Invalid segment {key}[{index}] in {path}")
            unknown = set(segment) - allowed
            if unknown or _contains_html(segment["text"]):
                raise CatalogError(
                    f"Invalid rich segment fields {key}[{index}] in {path}: {sorted(unknown)}"
                )
            cleaned.append(deepcopy(segment))
        target[key] = tuple(cleaned)


def _validate_catalog_parity(catalogs: Mapping[str, _Catalog]) -> None:
    baseline = catalogs[FALLBACK_LOCALE]
    base_sets = {
        "strings": set(baseline.strings),
        "plurals": set(baseline.plurals),
        "rich_text": set(baseline.rich_text),
    }
    for locale, catalog in catalogs.items():
        current_sets = {
            "strings": set(catalog.strings),
            "plurals": set(catalog.plurals),
            "rich_text": set(catalog.rich_text),
        }
        for section, expected in base_sets.items():
            if current_sets[section] != expected:
                missing = sorted(expected - current_sets[section])
                extra = sorted(current_sets[section] - expected)
                raise CatalogError(
                    f"{locale} {section} key mismatch; missing={missing}, extra={extra}"
                )
        for key, value in baseline.strings.items():
            if _placeholders(value) != _placeholders(catalog.strings[key]):
                raise CatalogError(f"Placeholder mismatch for {locale}:{key}")
        for key, forms in baseline.plurals.items():
            expected_params = set().union(
                *(_placeholders(value) for value in forms.values())
            )
            actual_params = set().union(
                *(_placeholders(value) for value in catalog.plurals[key].values())
            )
            if expected_params != actual_params:
                raise CatalogError(f"Plural placeholder mismatch for {locale}:{key}")
        for key, segments in baseline.rich_text.items():
            expected_params = set().union(
                *(_placeholders(str(item["text"])) for item in segments)
            )
            actual_params = set().union(
                *(_placeholders(str(item["text"])) for item in catalog.rich_text[key])
            )
            if expected_params != actual_params:
                raise CatalogError(f"Rich-text placeholder mismatch for {locale}:{key}")
    expected_themes = set(baseline.theme_rich_text)
    for locale, catalog in catalogs.items():
        if set(catalog.theme_rich_text) != expected_themes:
            raise CatalogError(f"{locale} theme_rich_text theme mismatch")
        for theme_id in expected_themes:
            if set(catalog.theme_rich_text[theme_id]) != set(
                baseline.theme_rich_text[theme_id]
            ):
                raise CatalogError(
                    f"{locale} theme rich-text key mismatch for {theme_id}"
                )
            for key, segments in baseline.theme_rich_text[theme_id].items():
                expected_params = set().union(
                    *(_placeholders(str(item["text"])) for item in segments)
                )
                actual_params = set().union(
                    *(
                        _placeholders(str(item["text"]))
                        for item in catalog.theme_rich_text[theme_id][key]
                    )
                )
                if expected_params != actual_params:
                    raise CatalogError(
                        f"Theme rich-text placeholder mismatch for {locale}:{theme_id}:{key}"
                    )


def _placeholders(value: str) -> set[str]:
    result: set[str] = set()
    try:
        for _literal, field_name, _format_spec, _conversion in _FORMATTER.parse(value):
            if field_name:
                result.add(field_name.split(".", 1)[0].split("[", 1)[0])
    except ValueError as exc:
        raise CatalogError(f"Invalid format string {value!r}: {exc}") from exc
    return result


def _plural_form(locale: str, count: int | float) -> str:
    if locale == "ru-RU" and float(count).is_integer():
        value = abs(int(count))
        mod10 = value % 10
        mod100 = value % 100
        if mod10 == 1 and mod100 != 11:
            return "one"
        if 2 <= mod10 <= 4 and not 12 <= mod100 <= 14:
            return "few"
        if mod10 == 0 or 5 <= mod10 <= 9 or 11 <= mod100 <= 14:
            return "many"
    if locale.startswith("en") and count == 1:
        return "one"
    return "other"
