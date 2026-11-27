from __future__ import annotations


from app.i18n import tr
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


BUILTIN_GUID_BASELINE_MARKER = "__builtin_g_pack_baseline__"


@dataclass(frozen=True)
class GuidBaselineHit:
    requested_guid: str
    matched_guid: str
    primary_guid: str
    match_method: str
    name: str = ""
    version: str = ""
    file_name: str = ""
    relative_path: str = ""


@dataclass
class GuidBaseline:
    path: str
    name: str = tr("report.baseline_hit_manifest.text_e6f0d7b85d")
    version: str = ""
    schema: str = ""
    primary: dict[str, dict[str, Any]] = field(default_factory=dict)
    aliases: dict[str, dict[str, Any]] = field(default_factory=dict)

    @property
    def total_guids(self) -> int:
        return len(self.primary)

    @property
    def total_aliases(self) -> int:
        return len(self.aliases)

    def lookup(self, raw_guid: str) -> GuidBaselineHit | None:
        requested = normalize_guid(raw_guid)
        for candidate, method in guid_lookup_candidate_details(raw_guid):
            entry = self.primary.get(candidate)
            if entry is not None:
                return GuidBaselineHit(
                    requested_guid=requested,
                    matched_guid=candidate,
                    primary_guid=candidate,
                    match_method=method or "exact",
                    name=str(entry.get("name", "") or ""),
                    version=str(entry.get("version", "") or ""),
                    file_name=str(entry.get("file_name", "") or ""),
                    relative_path=str(entry.get("relative_path", "") or ""),
                )
            alias_entry = self.aliases.get(candidate)
            if alias_entry is not None:
                primary_guid = normalize_guid(alias_entry.get("primary_guid") or alias_entry.get("new_guid") or candidate)
                return GuidBaselineHit(
                    requested_guid=requested,
                    matched_guid=candidate,
                    primary_guid=primary_guid,
                    match_method=_baseline_alias_method(method),
                    name=str(alias_entry.get("name", "") or ""),
                    version=str(alias_entry.get("version", "") or ""),
                    file_name=str(alias_entry.get("file_name", "") or ""),
                    relative_path=str(alias_entry.get("relative_path", "") or ""),
                )
        return None


def normalize_guid(value: object) -> str:
    return str(value or "").strip().lower()


def guid_lookup_candidate_details(raw_guid: str) -> list[tuple[str, str]]:
    text = normalize_guid(raw_guid)
    if not text:
        return []

    candidates: list[tuple[str, str]] = []

    def add(value: str, method: str) -> None:
        value = normalize_guid(value)
        if not value:
            return
        if any(old == value for old, _ in candidates):
            return
        candidates.append((value, method))

    add(text, "exact")

    stripped_known = text.lstrip("!&").strip()
    if stripped_known != text:
        add(stripped_known, "strip_known_marker")

    if len(stripped_known) > 1 and stripped_known != text:
        add(stripped_known[1:], "trim_first_after_marker")
    if len(text) > 1:
        add(text[1:], "trim_first")

    return candidates


def _baseline_alias_method(method: str) -> str:
    method = str(method or "exact").strip() or "exact"
    return "g_pack_alias" if method == "exact" else f"{method}+g_pack_alias"


def _guid_entry_from_value(value: Any) -> tuple[str, dict[str, Any]]:
    if isinstance(value, str):
        guid = normalize_guid(value)
        return guid, {"guid": guid}
    if isinstance(value, dict):
        guid = normalize_guid(value.get("guid") or value.get("modid") or value.get("mod_id"))
        entry = dict(value)
        entry["guid"] = guid
        return guid, entry
    return "", {}


def builtin_guid_baseline_label() -> str:
    try:
        from .g_pack_baseline_embedded import (
            BUILTIN_G_PACK_BASELINE_NAME,
            BUILTIN_G_PACK_BASELINE_VERSION,
        )
        from .hf_pack_baseline_embedded import (
            BUILTIN_HF_PACK_BASELINE_NAME,
            BUILTIN_HF_PACK_BASELINE_VERSION,
        )

        g_version = f" {BUILTIN_G_PACK_BASELINE_VERSION}" if BUILTIN_G_PACK_BASELINE_VERSION else ""
        hf_version = f" {BUILTIN_HF_PACK_BASELINE_VERSION}" if BUILTIN_HF_PACK_BASELINE_VERSION else ""
        return tr("report.builtin_guid_baseline_label.text_c0b4fcc34c", value1=BUILTIN_G_PACK_BASELINE_NAME, value2=g_version, value3=BUILTIN_HF_PACK_BASELINE_NAME, value4=hf_version)
    except Exception:
        return tr("report.builtin_guid_baseline_label.text_40bde1adf0")


def is_builtin_guid_baseline_path(path: object) -> bool:
    text = str(path or "").strip()
    return text in {BUILTIN_GUID_BASELINE_MARKER, builtin_guid_baseline_label()}


def _guid_baseline_from_data(data: Any, source_path: str) -> GuidBaseline:
    if isinstance(data, list):
        data = {"schema": "onion.g_pack_baseline.v1", "name": tr("report.guid_baseline_from_data.text_94645fcf0d"), "guids": data}
    if not isinstance(data, dict):
        raise ValueError(tr("report.guid_baseline_from_data.text_0a9c129ef5"))

    baseline = GuidBaseline(
        path=str(source_path),
        name=str(data.get("name") or tr("report.guid_baseline_from_data.text_94645fcf0d")),
        version=str(data.get("version") or ""),
        schema=str(data.get("schema") or ""),
    )

    for value in data.get("guids") or []:
        guid, entry = _guid_entry_from_value(value)
        if not guid:
            continue
        baseline.primary.setdefault(guid, entry)
        for old_guid in entry.get("migration_guids") or []:
            old = normalize_guid(old_guid)
            if old:
                alias = dict(entry)
                alias["old_guid"] = old
                alias["new_guid"] = guid
                alias["primary_guid"] = guid
                baseline.aliases.setdefault(old, alias)

    for value in data.get("aliases") or []:
        if isinstance(value, str):
            old_guid = normalize_guid(value)
            new_guid = ""
            entry: dict[str, Any] = {"old_guid": old_guid, "new_guid": new_guid}
        elif isinstance(value, dict):
            old_guid = normalize_guid(value.get("old_guid") or value.get("guidOld") or value.get("guid_old"))
            new_guid = normalize_guid(value.get("new_guid") or value.get("guidNew") or value.get("guid_new"))
            entry = dict(value)
        else:
            continue
        if not old_guid:
            continue
        primary_entry = baseline.primary.get(new_guid, {}) if new_guid else {}
        merged = dict(primary_entry)
        merged.update(entry)
        merged["primary_guid"] = new_guid or old_guid
        baseline.aliases.setdefault(old_guid, merged)

    return baseline


def _merge_guid_baselines(baselines: list[GuidBaseline], source_path: str) -> GuidBaseline:
    merged = GuidBaseline(
        path=str(source_path),
        name=tr("report.guid_baseline_from_data.text_94645fcf0d"),
        version=" + ".join(f"{baseline.name}{(' ' + baseline.version) if baseline.version else ''}" for baseline in baselines),
        schema="onion.guid_baseline.merged.v1",
    )
    for baseline in baselines:
        for guid, entry in baseline.primary.items():
            merged.primary.setdefault(guid, dict(entry))
        for guid, entry in baseline.aliases.items():
            merged.aliases.setdefault(guid, dict(entry))
    return merged


def _load_builtin_guid_baselines() -> list[GuidBaseline]:
    from .g_pack_baseline_embedded import load_builtin_g_pack_baseline_text
    from .hf_pack_baseline_embedded import load_builtin_hf_pack_baseline_text

    sources = [
        (tr("report.load_builtin_guid_baselines.text_8b37e5c632"), json.loads(load_builtin_g_pack_baseline_text())),
        (tr("report.load_builtin_guid_baselines.text_d23a0bcf6d"), json.loads(load_builtin_hf_pack_baseline_text())),
    ]
    return [_guid_baseline_from_data(data, label) for label, data in sources]


def load_guid_baseline(path: str | Path) -> GuidBaseline:
    if is_builtin_guid_baseline_path(path):
        return _merge_guid_baselines(_load_builtin_guid_baselines(), builtin_guid_baseline_label())

    baseline_path = Path(path)
    if not baseline_path.is_file():
        raise FileNotFoundError(tr("report.load_guid_baseline.text_c1fcba1acb", value1=baseline_path))
    data = json.loads(baseline_path.read_text(encoding="utf-8"))
    return _guid_baseline_from_data(data, str(baseline_path))
