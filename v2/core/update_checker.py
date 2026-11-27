from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from urllib import error, request

from app.i18n import current_locale, tr
from app.version import APP_NAME, APP_RELEASE_CHANNEL, APP_VERSION, UPDATE_FALLBACK_MANIFEST_URLS, UPDATE_MANIFEST_URLS


UPDATE_CHECK_CONFIG_KEY = "update_check"
UPDATE_STATUS_DISABLED = "disabled"
UPDATE_STATUS_UNCONFIGURED = "unconfigured"
UPDATE_STATUS_AVAILABLE = "available"
UPDATE_STATUS_UP_TO_DATE = "up_to_date"
UPDATE_STATUS_ERROR = "error"

DEFAULT_UPDATE_TIMEOUT_SECONDS = 8


@dataclass(frozen=True)
class ParsedVersion:
    numbers: tuple[int, ...] = ()
    prerelease: tuple[Any, ...] = ()
    raw: str = ""


@dataclass
class UpdateManifest:
    version: str
    display_version: str = ""
    channel: str = ""
    release_date: str = ""
    title: str = ""
    notes: list[str] = field(default_factory=list)
    download_url: str = ""
    page_url: str = ""
    mandatory: bool = False
    sha256: str = ""
    min_supported_version: str = ""

    @property
    def shown_version(self) -> str:
        return self.display_version or self.version

    @property
    def action_url(self) -> str:
        return self.download_url or self.page_url


@dataclass
class UpdateCheckResult:
    status: str
    current_version: str = APP_VERSION
    channel: str = APP_RELEASE_CHANNEL
    manifest: UpdateManifest | None = None
    checked_url: str = ""
    checked_at: str = ""
    error: str = ""
    attempted_urls: list[str] = field(default_factory=list)

    @property
    def has_update(self) -> bool:
        return self.status == UPDATE_STATUS_AVAILABLE and self.manifest is not None


def default_update_check_config() -> dict[str, Any]:
    return {
        "enabled": True,
        "channel": APP_RELEASE_CHANNEL,
        "manifest_url": UPDATE_MANIFEST_URLS.get(APP_RELEASE_CHANNEL, ""),
        "skipped_version": "",
        "use_builtin_fallbacks": True,
    }


def normalize_update_check_config(value: Any) -> dict[str, Any]:
    config = default_update_check_config()
    if isinstance(value, dict):
        config["enabled"] = _parse_bool(value.get("enabled"), config["enabled"])
        channel = str(value.get("channel") or config["channel"] or APP_RELEASE_CHANNEL).strip().lower()
        config["channel"] = channel or APP_RELEASE_CHANNEL
        default_url = UPDATE_MANIFEST_URLS.get(config["channel"], "")
        raw_manifest_url = str(value.get("manifest_url") or "").strip()
        builtin_urls = _builtin_manifest_urls(config["channel"])
        is_builtin_url = bool(raw_manifest_url and raw_manifest_url in builtin_urls)
        is_custom_url = bool(raw_manifest_url and not is_builtin_url)
        config["manifest_url"] = (raw_manifest_url if is_custom_url else default_url) or ""
        config["use_builtin_fallbacks"] = bool(
            not is_custom_url and _parse_bool(value.get("use_builtin_fallbacks"), config["use_builtin_fallbacks"])
        )
        config["skipped_version"] = str(value.get("skipped_version") or "").strip()
    return config


def parse_version(value: str) -> ParsedVersion:
    raw = str(value or "").strip()
    text = raw.lower().lstrip("v").replace("_", "-")
    if not text:
        return ParsedVersion(raw=raw)

    main_text, prerelease_text = _split_prerelease(text)
    numbers = tuple(int(part) for part in re.findall(r"\d+", main_text)[:4])
    prerelease = _parse_prerelease(prerelease_text)
    return ParsedVersion(numbers=numbers, prerelease=prerelease, raw=raw)


def compare_versions(left: str, right: str) -> int | None:
    a = parse_version(left)
    b = parse_version(right)
    if not a.numbers or not b.numbers:
        return None

    size = max(len(a.numbers), len(b.numbers), 3)
    left_numbers = a.numbers + (0,) * (size - len(a.numbers))
    right_numbers = b.numbers + (0,) * (size - len(b.numbers))
    if left_numbers < right_numbers:
        return -1
    if left_numbers > right_numbers:
        return 1
    return _compare_prerelease(a.prerelease, b.prerelease)


def is_newer_version(remote_version: str, current_version: str = APP_VERSION) -> bool:
    cmp_result = compare_versions(remote_version, current_version)
    return bool(cmp_result is not None and cmp_result > 0)


def load_update_manifest(data: dict[str, Any], channel: str = APP_RELEASE_CHANNEL, locale: str | None = None) -> UpdateManifest:
    payload = _select_manifest_payload(data, channel)
    version = str(payload.get("version") or "").strip()
    if not version:
        raise ValueError(tr("update.error.version_missing"))

    locale = locale or current_locale()
    title = _localized_manifest_value(payload.get("title"), locale)
    notes_value = _localized_manifest_value(payload.get("notes") or payload.get("changelog"), locale)

    return UpdateManifest(
        version=version,
        display_version=str(payload.get("display_version") or payload.get("version_name") or "").strip(),
        channel=str(payload.get("channel") or channel or "").strip().lower(),
        release_date=str(payload.get("release_date") or payload.get("date") or "").strip(),
        title=str(title or "").strip(),
        notes=_normalize_notes(notes_value),
        download_url=str(payload.get("download_url") or "").strip(),
        page_url=str(payload.get("page_url") or payload.get("release_url") or "").strip(),
        mandatory=bool(payload.get("mandatory") or payload.get("required")),
        sha256=str(payload.get("sha256") or "").strip().lower(),
        min_supported_version=str(payload.get("min_supported_version") or "").strip(),
    )


def fetch_update_manifest(
    manifest_url: str,
    *,
    channel: str = APP_RELEASE_CHANNEL,
    timeout: int = DEFAULT_UPDATE_TIMEOUT_SECONDS,
    urlopen=None,
) -> UpdateManifest:
    url = str(manifest_url or "").strip()
    if not url:
        raise ValueError(tr("update.error.url_missing"))

    opener = urlopen or request.urlopen
    req = request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": f"{APP_NAME} UpdateChecker/{APP_VERSION}",
        },
    )
    with opener(req, timeout=max(1, int(timeout or DEFAULT_UPDATE_TIMEOUT_SECONDS))) as response:
        raw = response.read(1024 * 1024)
    payload = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(payload, dict):
        raise ValueError(tr("update.error.invalid_json"))
    return load_update_manifest(payload, channel)


def check_for_updates(
    config: dict[str, Any] | None = None,
    *,
    current_version: str = APP_VERSION,
    timeout: int = DEFAULT_UPDATE_TIMEOUT_SECONDS,
    urlopen=None,
) -> UpdateCheckResult:
    normalized = normalize_update_check_config(config)
    channel = normalized["channel"]
    manifest_url = normalized["manifest_url"]
    manifest_urls = _candidate_manifest_urls(normalized)
    checked_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    if not normalized["enabled"]:
        return UpdateCheckResult(
            status=UPDATE_STATUS_DISABLED,
            current_version=current_version,
            channel=channel,
            checked_url=manifest_url,
            checked_at=checked_at,
            attempted_urls=manifest_urls,
        )

    if not manifest_urls:
        return UpdateCheckResult(
            status=UPDATE_STATUS_UNCONFIGURED,
            current_version=current_version,
            channel=channel,
            checked_url="",
            checked_at=checked_at,
            attempted_urls=[],
            error=tr("update.error.url_missing"),
        )

    errors = []
    manifest = None
    checked_url = ""
    try:
        for candidate_url in manifest_urls:
            try:
                manifest = fetch_update_manifest(candidate_url, channel=channel, timeout=timeout, urlopen=urlopen)
                checked_url = candidate_url
                break
            except (ValueError, json.JSONDecodeError, error.URLError, OSError) as exc:
                errors.append(f"{candidate_url}: {exc}")
        if manifest is None:
            raise ValueError("; ".join(errors) if errors else tr("update.error.unreadable"))
    except ValueError as exc:
        return UpdateCheckResult(
            status=UPDATE_STATUS_ERROR,
            current_version=current_version,
            channel=channel,
            checked_url=manifest_url,
            checked_at=checked_at,
            attempted_urls=manifest_urls,
            error=str(exc),
        )

    status = UPDATE_STATUS_AVAILABLE if is_newer_version(manifest.version, current_version) else UPDATE_STATUS_UP_TO_DATE
    return UpdateCheckResult(
        status=status,
        current_version=current_version,
        channel=channel,
        manifest=manifest,
        checked_url=checked_url or manifest_url,
        checked_at=checked_at,
        attempted_urls=manifest_urls,
    )


def update_notes_text(manifest: UpdateManifest | None, limit: int = 6) -> str:
    if not manifest or not manifest.notes:
        return ""
    notes = [str(item).strip() for item in manifest.notes if str(item).strip()]
    if not notes:
        return ""
    shown = notes[: max(1, int(limit or 6))]
    suffix = "\n..." if len(notes) > len(shown) else ""
    return "\n".join(f"- {note}" for note in shown) + suffix


def _split_prerelease(text: str) -> tuple[str, str]:
    if "-" in text:
        main, rest = text.split("-", 1)
        return main, rest
    match = re.search(r"(alpha|beta|rc|preview|dev|nightly)(?:[.\-\s_]*\d+)?", text, re.IGNORECASE)
    if match:
        return text[: match.start()], text[match.start() :]
    return text, ""


def _parse_prerelease(text: str) -> tuple[Any, ...]:
    if not text:
        return ()
    tokens = [part for part in re.split(r"[.\-\s_]+", text.lower()) if part]
    parsed = []
    for token in tokens:
        if token.isdigit():
            parsed.append(int(token))
        else:
            parsed.append(token)
    return tuple(parsed)


def _compare_prerelease(left: tuple[Any, ...], right: tuple[Any, ...]) -> int:
    if not left and not right:
        return 0
    if not left:
        return 1
    if not right:
        return -1

    size = max(len(left), len(right))
    for index in range(size):
        a = left[index] if index < len(left) else 0
        b = right[index] if index < len(right) else 0
        a_key = _prerelease_key(a)
        b_key = _prerelease_key(b)
        if a_key < b_key:
            return -1
        if a_key > b_key:
            return 1
    return 0


def _prerelease_key(value: Any) -> tuple[int, Any]:
    if isinstance(value, int):
        return (10, value)
    text = str(value or "").lower()
    ranks = {
        "dev": 0,
        "nightly": 0,
        "snapshot": 0,
        "alpha": 1,
        "a": 1,
        "preview": 1,
        "beta": 2,
        "b": 2,
        "rc": 3,
        "releasecandidate": 3,
    }
    return (ranks.get(text, 1), text)


def _select_manifest_payload(data: dict[str, Any], channel: str) -> dict[str, Any]:
    channels = data.get("channels")
    if not isinstance(channels, dict):
        return data

    selected = channels.get(channel) or channels.get(str(channel or "").lower())
    if not isinstance(selected, dict):
        selected = channels.get("stable")
    if not isinstance(selected, dict):
        raise ValueError(tr("report.select_manifest_payload.text_2bce94b193", value1=channel))

    merged = {key: value for key, value in data.items() if key != "channels"}
    merged.update(selected)
    return merged


def _normalize_notes(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str):
        return [line.strip("- \t") for line in value.splitlines() if line.strip("- \t")]
    return []


def _localized_manifest_value(value: Any, locale: str) -> Any:
    if not isinstance(value, dict):
        return value
    candidates = (
        str(locale or ""),
        str(locale or "").replace("-", "_"),
        "default",
        "zh-CN",
        "zh_CN",
        "en-US",
        "en_US",
    )
    for candidate in candidates:
        if candidate and candidate in value:
            return value[candidate]
    return next(iter(value.values()), "")


def _candidate_manifest_urls(config: dict[str, Any]) -> list[str]:
    channel = str(config.get("channel") or APP_RELEASE_CHANNEL).strip().lower()
    urls = []
    primary = str(config.get("manifest_url") or "").strip()
    if primary:
        urls.append(primary)
    if config.get("use_builtin_fallbacks", True):
        for url in UPDATE_FALLBACK_MANIFEST_URLS.get(channel, []):
            text = str(url or "").strip()
            if text and text not in urls:
                urls.append(text)
    return urls


def _builtin_manifest_urls(channel: str) -> set[str]:
    value = str(channel or APP_RELEASE_CHANNEL).strip().lower()
    urls = set()
    primary = str(UPDATE_MANIFEST_URLS.get(value, "") or "").strip()
    if primary:
        urls.add(primary)
    for fallback in UPDATE_FALLBACK_MANIFEST_URLS.get(value, []):
        text = str(fallback or "").strip()
        if text:
            urls.add(text)
    return urls


def _parse_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return bool(default)
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "y", "on", tr("report.parse_bool.text_d4e9ca3dd4"), tr("report.scene_info_to_text.text_30160a21b9")}:
        return True
    if text in {"0", "false", "no", "n", "off", "disabled", tr("report.parse_bool.text_6c14bd7f6f"), tr("report.scene_info_to_text.text_8bf5c10ad9")}:
        return False
    return bool(default)
