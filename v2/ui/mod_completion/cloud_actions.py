"""Cloud completion queries, candidate selection, and downloads."""

from __future__ import annotations


from app.i18n import tr
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import re
from threading import Lock

import time

from PySide6.QtCore import QThread, Signal

from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
)

from ui.dialogs import ThemedDialog
from ui.rounded_tables import wrap_table

from ui.resource_browser_v2.file_ops import _path_match_key

from core.koi_tools import (
    add_zipmods_to_global_index,
)

from core.koi_loader.cloud_mirror import (
    CloudMirrorEntry,
    CloudMirrorDownloadResult,
    CloudMirrorHttpClient,
    download_cloud_mirror_entry,
    normalize_cloud_config,
    resolve_cloud_mirror_v2,
)


from ui.mod_completion.dependency_table import (
    CLOUD_AVAILABLE,
    CLOUD_DOWNLOADED,
    CLOUD_MULTI_CANDIDATE,
    CLOUD_NOT_LISTED,
    CLOUD_SHADER_AVAILABLE,
    CLOUD_GUID_QUERY_LOCAL_STATUSES,
    LOCAL_DOWNLOADED,
    LOCAL_DOWNLOADED_TO_REPOSITORY,
    LOCAL_GUID_ONLY,
    LOCAL_NOT_FOUND,
    LOCAL_REPOSITORY_AVAILABLE,
    LOCAL_SHADER_UNMATCHED,
    LOCAL_VERSION_MISMATCH,
    _mod_usage_rows_for_current_scope,
    normalize_cloud_status,
    normalize_local_status,
    refresh_mod_usage_table,
    shader_unmatched_counts,
)

from ui.mod_repository.state import (
    _configured_mod_repositories,
    _invalidate_zipmod_status_cache,
    _set_zipmod_repository_busy,
    _zipmod_repository_busy,
)


def check_mod_usage_cloud_status(self) -> None:
    if _zipmod_repository_busy(self):
        QMessageBox.information(self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), tr("modrepo.check_mod_usage_cloud_status.text_8ca77ffd36"))
        return
    rows, has_selection = _mod_usage_rows_for_current_scope(self)
    requirements: list[dict[str, str]] = []
    seen_reqs: set[tuple[str, str, str, str]] = set()
    for row in rows:
        if (
            normalize_local_status(row.get("local_status"))
            not in CLOUD_GUID_QUERY_LOCAL_STATUSES
        ):
            continue
        guid = str(row.get("guid", "") or "").strip().lower()
        if not guid:
            continue
        category = str(row.get("category", "") or "").strip()
        slot = str(row.get("slot", "") or "").strip()
        property_name = str(row.get("property_name", "") or "").strip()
        key = (guid, category, slot, property_name)
        if key in seen_reqs:
            continue
        seen_reqs.add(key)
        requirements.append(
            {
                "guid": guid,
                "category": category,
                "slot": slot,
                "property_name": property_name,
            }
        )
    shaders = sorted(
        {
            str(row.get("shader_name", "") or "").strip()
            for row in rows
            if normalize_local_status(row.get("local_status")) == LOCAL_SHADER_UNMATCHED
            and str(row.get("card_type", "") or "").strip().lower() != "scene"
            and str(row.get("shader_name", "") or "").strip()
        },
        key=str.lower,
    )
    if not requirements and not shaders:
        scope = tr("modrepo.check_mod_usage_cloud_status.text_5b0db25674") if has_selection else tr("modrepo.check_mod_usage_cloud_status.text_cf3d3e9e4e")
        QMessageBox.information(
            self,
            tr("modrepo.check_mod_check_queue.text_ab3656a956"),
            tr("modrepo.check_mod_usage_cloud_status.text_6fad2ef466", value1=scope),
        )
        return
    cfg = getattr(self, "koi_paths", {}) or {}
    config = normalize_cloud_config(
        cfg.get("cloud_mirror", {})
        if isinstance(cfg.get("cloud_mirror", {}), dict)
        else {}
    )
    if not config.is_ready:
        QMessageBox.information(
            self, tr("modrepo.check_mod_usage_cloud_status.text_e412c4c65c"), tr("modrepo.check_mod_usage_cloud_status.text_499c9d788d")
        )
        return
    scope_text = tr("modrepo.check_mod_usage_cloud_status.text_a85b0e899c") if has_selection else tr("modrepo.filter.all")
    total_targets = len(requirements) + len(shaders)
    _set_cloud_download_progress(
        self,
        0,
        max(
            1,
            (total_targets + max(1, int(config.max_guids_per_request or 80)) - 1)
            // max(1, int(config.max_guids_per_request or 80)),
        ),
        tr("modrepo.check_mod_usage_cloud_status.text_f20eee8067", value1=scope_text, value2=len(requirements), value3=len(shaders)),
    )
    _set_zipmod_repository_busy(
        self, True, tr("modrepo.check_mod_usage_cloud_status.text_c4322175a6", value1=scope_text, value2=total_targets)
    )
    worker = _CloudStatusCheckWorker(requirements, shaders, config)
    self.koi_zipmod_cloud_status_worker = worker
    worker.progress.connect(
        lambda current, total, message: _set_cloud_download_progress(
            self, current, total, message
        )
    )
    worker.finishedResult.connect(
        lambda result: _finish_cloud_status_check(self, result)
    )
    worker.finished.connect(worker.deleteLater)
    worker.start()


def _mod_usage_cloud_scope_summary(
    rows: list[dict[str, str]], checked_items: int
) -> list[str]:
    missing_rows = [
        row
        for row in rows
        if normalize_local_status(row.get("local_status"))
        in {LOCAL_REPOSITORY_AVAILABLE, LOCAL_NOT_FOUND, LOCAL_GUID_ONLY, LOCAL_VERSION_MISMATCH, LOCAL_SHADER_UNMATCHED}
    ]
    repo_available_rows = [row for row in rows if normalize_local_status(row.get("local_status")) == LOCAL_REPOSITORY_AVAILABLE]
    repo_guid_only_rows = [
        row for row in rows if normalize_local_status(row.get("local_status")) == LOCAL_GUID_ONLY
    ]
    repo_mismatch_rows = [
        row for row in rows if normalize_local_status(row.get("local_status")) == LOCAL_VERSION_MISMATCH
    ]
    repo_not_found_rows = [
        row for row in rows if normalize_local_status(row.get("local_status")) == LOCAL_NOT_FOUND
    ]
    shader_names, shader_references = shader_unmatched_counts(rows)
    lines = [
        "",
        tr("modrepo.mod_usage_cloud_scope_summary.text_e03d577417", value1=len(missing_rows)),
        tr("modrepo.mod_usage_cloud_scope_summary.text_ac08512098", value1=len(repo_available_rows)),
        tr("modrepo.mod_usage_cloud_scope_summary.text_8ace6867c8", value1=len(repo_guid_only_rows)),
        tr("modrepo.mod_usage_cloud_scope_summary.text_a808f09e10", value1=len(repo_mismatch_rows)),
        tr("modrepo.mod_usage_cloud_scope_summary.text_8b40b59250", value1=len(repo_not_found_rows)),
        tr(
            "modrepo.mod_usage_cloud_scope_summary.text_1fa6c0fd87",
            value1=shader_names,
            value2=shader_references,
        ),
    ]
    if shader_references:
        lines.append(tr("modrepo.mod_usage_cloud_scope_summary.text_shader_provider_note"))
    lines.append(tr("modrepo.mod_usage_cloud_scope_summary.text_34c899b40f", value1=checked_items))
    return lines


def _cloud_candidate_entry_from_dict(
    parent: object, candidate: dict[str, object]
) -> CloudMirrorEntry:
    parent_kind = str(getattr(parent, "kind", "guid") or "guid").strip().lower()
    parent_guid = str(getattr(parent, "guid", "") or "").strip().lower()
    parent_shader = str(getattr(parent, "shader_name", "") or "")
    migrations = candidate.get("migration_guids") or []
    if not isinstance(migrations, list):
        migrations = []
    status = str(candidate.get("status") or "").strip().lower()
    if not status and (
        candidate.get("ticket")
        or candidate.get("download_url")
        or candidate.get("url")
        or candidate.get("sha256")
    ):
        status = "available"
    return CloudMirrorEntry(
        guid=str(candidate.get("guid") or candidate.get("expected_guid") or parent_guid)
        .strip()
        .lower(),
        status=status or "not_found",
        kind=str(candidate.get("kind") or parent_kind or "guid").strip().lower(),
        shader_name=str(
            candidate.get("shader_name")
            or candidate.get("shader")
            or candidate.get("expected_shader")
            or parent_shader
        ),
        name=str(candidate.get("name") or ""),
        version=str(candidate.get("version") or ""),
        author=str(candidate.get("author") or ""),
        size=int(candidate.get("size") or 0),
        sha256=str(candidate.get("sha256") or "").strip().lower(),
        ticket=str(candidate.get("ticket") or ""),
        download_url=str(candidate.get("download_url") or candidate.get("url") or ""),
        primary_guid=str(
            candidate.get("primary_guid") or candidate.get("guid") or parent_guid
        )
        .strip()
        .lower(),
        migration_guids=[
            str(item or "").strip().lower()
            for item in migrations
            if str(item or "").strip()
        ],
        match_confidence=str(
            candidate.get("match_confidence")
            or candidate.get("confidence")
            or getattr(parent, "match_confidence", "")
            or ""
        )
        .strip()
        .lower(),
        expected_guid=str(
            candidate.get("expected_guid") or parent_guid or candidate.get("guid") or ""
        )
        .strip()
        .lower(),
        expected_category=str(
            candidate.get("expected_category")
            or getattr(parent, "expected_category", "")
            or ""
        ).strip(),
        expected_slot=str(
            candidate.get("expected_slot")
            or getattr(parent, "expected_slot", "")
            or ""
        ).strip(),
        expected_property_name=str(
            candidate.get("expected_property_name")
            or getattr(parent, "expected_property_name", "")
            or ""
        ).strip(),
        expected_shader=str(
            candidate.get("expected_shader")
            or parent_shader
            or candidate.get("shader_name")
            or ""
        ),
        expires_at=float(
            candidate.get("expires_at") or getattr(parent, "expires_at", 0.0) or 0.0
        ),
    )


def _cloud_candidate_entries_for_row(row: dict[str, object]) -> list[CloudMirrorEntry]:
    parent = row.get("_cloud_multi_entry") or row.get("_cloud_entry")
    entries: list[CloudMirrorEntry] = []
    for candidate in list(row.get("_cloud_candidates") or []):
        if isinstance(candidate, CloudMirrorEntry):
            entries.append(candidate)
        elif isinstance(candidate, dict):
            entries.append(_cloud_candidate_entry_from_dict(parent, candidate))
    return _dedupe_cloud_candidate_entries(entries)


def _dedupe_cloud_candidate_entries(
    entries: list[CloudMirrorEntry],
) -> list[CloudMirrorEntry]:
    out: list[CloudMirrorEntry] = []
    by_key: dict[str, CloudMirrorEntry] = {}
    for entry in entries:
        key = str(entry.sha256 or "").strip().lower()
        if not key:
            key = "|".join(
                [
                    str(entry.guid or "").strip().lower(),
                    str(entry.shader_name or "").strip().lower(),
                    str(entry.name or "").strip().lower(),
                    str(entry.version or "").strip().lower(),
                    str(entry.author or "").strip().lower(),
                ]
            )
        if not key:
            out.append(entry)
            continue
        existing = by_key.get(key)
        if existing is None:
            by_key[key] = entry
            out.append(entry)
            continue
        if not existing.ticket and entry.ticket:
            existing.ticket = entry.ticket
        if not existing.download_url and entry.download_url:
            existing.download_url = entry.download_url
        for attr in (
            "guid",
            "kind",
            "shader_name",
            "name",
            "version",
            "author",
            "primary_guid",
            "match_confidence",
            "expected_guid",
            "expected_category",
            "expected_slot",
            "expected_property_name",
            "expected_shader",
        ):
            if not getattr(existing, attr, "") and getattr(entry, attr, ""):
                setattr(existing, attr, getattr(entry, attr))
        if not existing.size and entry.size:
            existing.size = entry.size
        if not existing.migration_guids and entry.migration_guids:
            existing.migration_guids = list(entry.migration_guids)
        if not existing.expires_at and entry.expires_at:
            existing.expires_at = entry.expires_at
    return out


def _row_cloud_available_label(row: dict[str, object]) -> str:
    return (
        CLOUD_SHADER_AVAILABLE
        if str(row.get("shader_name", "") or "").strip()
        else CLOUD_AVAILABLE
    )


def _cloud_requirement_key(
    guid: object,
    category: object = "",
    slot: object = "",
    property_name: object = "",
) -> tuple[str, str, str, str]:
    return (
        str(guid or "").strip().lower(),
        str(category or "").strip(),
        str(slot or "").strip(),
        str(property_name or "").strip().lower(),
    )


def _cloud_requirement_key_for_row(row: dict[str, object]) -> tuple[str, str, str, str]:
    return _cloud_requirement_key(
        row.get("guid"),
        row.get("category"),
        row.get("slot"),
        row.get("property_name"),
    )


def _cloud_requirement_key_for_entry(entry: object) -> tuple[str, str, str, str]:
    return _cloud_requirement_key(
        getattr(entry, "expected_guid", "") or getattr(entry, "guid", ""),
        getattr(entry, "expected_category", ""),
        getattr(entry, "expected_slot", ""),
        getattr(entry, "expected_property_name", ""),
    )


def _finish_cloud_status_check(self, result: dict[str, object]) -> None:
    rows = list(getattr(self, "koi_zipmod_mod_usage_rows", []) or [])
    entries = list(result.get("entries") or [])
    by_requirement = {
        _cloud_requirement_key_for_entry(item): item
        for item in entries
        if str(getattr(item, "kind", "guid") or "guid").lower() != "shader"
    }
    by_guid = {
        str(getattr(item, "guid", "") or "").strip().lower(): item
        for item in entries
        if str(getattr(item, "kind", "guid") or "guid").lower() != "shader"
    }
    by_shader = {
        str(getattr(item, "shader_name", "") or "").strip().lower(): item
        for item in entries
        if str(getattr(item, "kind", "") or "").lower() == "shader"
    }
    for row in rows:
        entry = None
        if (
            normalize_local_status(row.get("local_status"))
            in CLOUD_GUID_QUERY_LOCAL_STATUSES
        ):
            guid = str(row.get("guid", "") or "").strip().lower()
            entry = by_requirement.get(_cloud_requirement_key_for_row(row))
            if entry is None:
                entry = by_guid.get(guid)
            available_label = CLOUD_AVAILABLE
        elif normalize_local_status(row.get("local_status")) == LOCAL_SHADER_UNMATCHED:
            shader = str(row.get("shader_name", "") or "").strip().lower()
            entry = by_shader.get(shader)
            available_label = CLOUD_SHADER_AVAILABLE
        else:
            continue
        if entry and getattr(entry, "available", False):
            row["cloud_status"] = available_label
            row["cloud_name"] = getattr(entry, "name", "") or ""
            row["_cloud_entry"] = entry
            row["_cloud_multi_entry"] = None
            row["_cloud_candidates"] = []
            if getattr(entry, "name", "") and not row.get("mod_name"):
                row["mod_name"] = getattr(entry, "name", "")
            row["diagnostic"] = str(
                getattr(entry, "match_confidence", "") or row.get("diagnostic", "")
            )
        elif (
            entry
            and str(getattr(entry, "status", "") or "").lower() == "multi_candidate"
        ):
            row["cloud_status"] = CLOUD_MULTI_CANDIDATE
            row["cloud_name"] = ""
            row["_cloud_entry"] = None
            row["_cloud_multi_entry"] = entry
            row["_cloud_candidates"] = list(getattr(entry, "candidates", []) or [])
            candidate_count = len(_cloud_candidate_entries_for_row(row))
            row["diagnostic"] = tr("modrepo.finish_cloud_status_check.text_6b0af4fd35", value1=candidate_count)
        else:
            row["cloud_status"] = CLOUD_NOT_LISTED
            row["_cloud_entry"] = None
            row["_cloud_multi_entry"] = None
            row["_cloud_candidates"] = []
            if str(row.get("shader_name", "") or "").strip():
                row["diagnostic"] = tr(
                    "modrepo.finish_cloud_status_check.text_shader_provider_unmatched"
                )
    self.koi_zipmod_mod_usage_rows = rows
    refresh_mod_usage_table(self)
    available_count = sum(1 for item in entries if getattr(item, "available", False))
    total_items = int(result.get("total_items") or 0)
    errors = list(result.get("errors") or [])
    _set_cloud_download_progress(self, 1, 1, tr("modrepo.finish_cloud_status_check.text_685e99631e"))
    _set_zipmod_repository_busy(self, False)
    self.koi_zipmod_cloud_status_worker = None
    message = tr("modrepo.finish_cloud_status_check.text_99777cffd4", value1=available_count, value2=total_items)
    if result.get("cancelled"):
        message = tr("modrepo.finish_cloud_status_check.text_37bf45486e", value1=available_count, value2=total_items)
    message += "\n".join(_mod_usage_cloud_scope_summary(rows, total_items))
    if errors:
        message += tr("modrepo.finish_cloud_status_check.text_63f3facd6a") + "\n".join(str(item) for item in errors[:6])
    if hasattr(self, "log"):
        self.log(tr("modrepo.finish_cloud_status_check.text_0caceaf74d") + message.replace("\n", "\n  "))
    QMessageBox.information(self, tr("modrepo.column.cloud"), message)


def _cloud_download_destination_for_usage_row(self, row: dict[str, str]) -> Path:
    cfg = getattr(self, "koi_paths", {}) or {}
    game = str(row.get("game", "") or "KK").strip().lower()
    mods = str(cfg.get(f"{game}_mods", "") or "").strip()
    # KKS is compatible with KK zipmods, so a KKS-only setup is also a valid
    # destination for downloads requested by KK cards.
    if game == "kk" and not mods:
        mods = str(cfg.get("kks_mods", "") or "").strip()
    if mods and Path(mods).is_dir():
        return Path(mods)
    repos = _configured_mod_repositories(cfg)
    if repos:
        return Path(str(repos[0].get("root", "") or ""))
    card_path = str(row.get("card_path", "") or "").strip()
    return Path(card_path).parent if card_path else Path.cwd()


def _download_path_is_in_repository(self, path: str | Path) -> bool:
    path_key = _path_match_key(path).rstrip("/")
    if not path_key:
        return False
    for repo in _configured_mod_repositories((getattr(self, "koi_paths", {}) or {})):
        root_key = _path_match_key(repo.get("root", "")).rstrip("/")
        if root_key and (path_key == root_key or path_key.startswith(root_key + "/")):
            return True
    return False


def _global_index_source_for_download_destination(
    self, destination: Path, row: dict[str, str]
) -> tuple[str, str, str, Path] | None:
    cfg = getattr(self, "koi_paths", {}) or {}
    destination_key = _path_match_key(destination)
    candidates = [
        ("kk_mods", "KK Mods", "kk", str(cfg.get("kk_mods", "") or "")),
        ("kks_mods", "KKS Mods", "kks", str(cfg.get("kks_mods", "") or "")),
    ]
    candidates.extend(
        (
            str(repo.get("source_key", "") or ""),
            str(repo.get("source_label", "") or ""),
            "repository",
            str(repo.get("root", "") or ""),
        )
        for repo in _configured_mod_repositories(cfg)
    )
    for source_key, source_label, game, root_text in candidates:
        if not root_text:
            continue
        root = Path(root_text)
        if _path_match_key(root) == destination_key:
            return source_key, source_label, game, root
    game = str(row.get("game", "") or "").strip().lower()
    if game in {"kk", "kks"}:
        root_text = str(cfg.get(f"{game}_mods", "") or "").strip()
        if root_text:
            return f"{game}_mods", f"{game.upper()} Mods", game, Path(root_text)
    repos = _configured_mod_repositories(cfg)
    if repos:
        repo = repos[0]
        return (
            str(repo.get("source_key", "") or "mod_repository"),
            str(repo.get("source_label", "") or tr("modrepo.parsed_card_job.text_2be34e432b")),
            "repository",
            Path(str(repo.get("root", "") or "")),
        )
    return None


def _short_sha256(value: object) -> str:
    text = str(value or "").strip().lower()
    if len(text) <= 18:
        return text
    return f"{text[:12]}...{text[-6:]}"


def _choose_cloud_candidate_for_row(
    self, row: dict[str, object]
) -> CloudMirrorEntry | list[CloudMirrorEntry] | None:
    candidates = _cloud_candidate_entries_for_row(row)
    if not candidates:
        QMessageBox.information(
            self, tr("modrepo.choose_cloud_candidate_for_row.text_fd7fb46339"), tr("modrepo.choose_cloud_candidate_for_row.text_ac34c8a641")
        )
        return None

    target_name = str(
        row.get("guid") or row.get("shader_name") or row.get("mod_name") or ""
    ).strip()
    dialog = ThemedDialog(self, title=tr("modrepo.choose_cloud_candidate_for_row.text_f65f8867e3"))
    dialog.setObjectName("CloudCandidateDialog")
    dialog.resize(860, 440)

    layout = dialog.content_layout
    layout.setContentsMargins(16, 14, 16, 14)
    layout.setSpacing(10)

    title = QLabel(tr("modrepo.choose_cloud_candidate_for_row.text_4eb8319044", value1=target_name or tr("modrepo.choose_cloud_candidate_for_row.text_d67584ef18")))
    title.setObjectName("SectionTitleLabel")
    layout.addWidget(title)

    hint = QLabel(
        tr("modrepo.choose_cloud_candidate_for_row.text_c0abff90ea")
    )
    hint.setObjectName("ToolHintLabel")
    hint.setWordWrap(True)
    layout.addWidget(hint)

    table = QTableWidget(len(candidates), 7, dialog)
    table.setObjectName("CloudCandidateTable")
    table.setHorizontalHeaderLabels(
        [tr("modrepo.column.name"), tr("modrepo.column.version"), tr("modrepo.column.author"), tr("modrepo.choose_cloud_candidate_for_row.text_fd20702c73"), "SHA256", tr("modrepo.choose_cloud_candidate_for_row.text_bcff8e1583"), tr("modrepo.choose_cloud_candidate_for_row.text_794df236e1")]
    )
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setAlternatingRowColors(True)
    table.verticalHeader().setVisible(False)
    table.verticalHeader().setDefaultSectionSize(28)
    header = table.horizontalHeader()
    for column in range(table.columnCount()):
        header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
    table.setColumnWidth(0, 220)
    table.setColumnWidth(1, 78)
    table.setColumnWidth(2, 120)
    table.setColumnWidth(3, 82)
    table.setColumnWidth(4, 145)
    table.setColumnWidth(5, 150)
    table.setColumnWidth(6, 105)

    for index, entry in enumerate(candidates):
        values = [
            entry.name or entry.primary_guid or entry.guid or entry.shader_name,
            entry.version,
            entry.author,
            _format_mod_size(entry.size),
            _short_sha256(entry.sha256),
            entry.primary_guid or entry.guid,
            entry.match_confidence,
        ]
        tip = "\n".join(
            part
            for part in [
                tr("modrepo.choose_cloud_candidate_for_row.text_c76f4b9104", value1=entry.name or '-'),
                f"GUID：{entry.guid or '-'}",
                tr("modrepo.choose_cloud_candidate_for_row.text_d2142df64a", value1=entry.primary_guid or '-'),
                f"Shader：{entry.shader_name or '-'}",
                f"SHA256：{entry.sha256 or '-'}",
                tr("modrepo.choose_cloud_candidate_for_row.text_b8ef6b06a0", value1=_format_mod_size(entry.size)),
                tr("modrepo.choose_cloud_candidate_for_row.text_2bf0d2b2db", value1=tr("modrepo.choose_cloud_candidate_for_row.text_269cd52eaf") if entry.available else tr("modrepo.choose_cloud_candidate_for_row.text_7ec38d2d39")),
            ]
            if part
        )
        for column, value in enumerate(values):
            item = QTableWidgetItem(str(value or ""))
            item.setToolTip(tip)
            table.setItem(index, column, item)
        table.setRowHeight(index, 28)

    layout.addWidget(wrap_table(table, dialog), 1)

    button_row = QHBoxLayout()
    button_row.addStretch(1)
    cancel_button = QPushButton(tr("modrepo.check_mod_check_queue.text_4d0b4688c7"))
    all_button = QPushButton(tr("modrepo.choose_cloud_candidate_for_row.text_9b3e535fca"))
    choose_button = QPushButton(tr("modrepo.choose_cloud_candidate_for_row.text_8f684ebfd7"))
    choose_button.setObjectName("PrimaryActionButton")
    button_row.addWidget(cancel_button)
    button_row.addWidget(all_button)
    button_row.addWidget(choose_button)
    layout.addLayout(button_row)

    selected: dict[str, CloudMirrorEntry | list[CloudMirrorEntry] | None] = {
        "entry": None
    }

    def current_entry() -> CloudMirrorEntry | None:
        index = int(table.currentRow())
        if index < 0 or index >= len(candidates):
            return None
        return candidates[index]

    def refresh_choice_state() -> None:
        entry = current_entry()
        choose_button.setEnabled(bool(entry and entry.available))
        if entry and not entry.available:
            choose_button.setToolTip(
                tr("modrepo.refresh_choice_state.text_ab81b8b97c")
            )
        else:
            choose_button.setToolTip("")

    def accept_choice() -> None:
        entry = current_entry()
        if not entry:
            return
        if not entry.available:
            QMessageBox.information(
                dialog,
                tr("modrepo.choose_cloud_candidate_for_row.text_fd7fb46339"),
                tr("modrepo.accept_choice.text_705fcb0e57"),
            )
            return
        selected["entry"] = entry
        dialog.accept()

    def accept_all() -> None:
        available = [entry for entry in candidates if entry.available]
        if not available:
            QMessageBox.information(
                dialog,
                tr("modrepo.choose_cloud_candidate_for_row.text_fd7fb46339"),
                tr("modrepo.accept_all.text_1346e269ae"),
            )
            return
        selected["entry"] = available
        dialog.accept()

    cancel_button.clicked.connect(dialog.reject)
    all_button.clicked.connect(accept_all)
    choose_button.clicked.connect(accept_choice)
    table.itemSelectionChanged.connect(refresh_choice_state)
    table.itemDoubleClicked.connect(lambda _item: accept_choice())
    first_available = next(
        (index for index, item in enumerate(candidates) if item.available), 0
    )
    table.selectRow(first_available)
    refresh_choice_state()
    all_button.setEnabled(any(item.available for item in candidates))

    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return selected["entry"]


def _format_mod_size(size: int | float) -> str:
    value = float(size or 0)
    if value <= 0:
        return "-"
    units = ["B", "KB", "MB", "GB", "TB"]
    index = 0
    while value >= 1024 and index < len(units) - 1:
        value /= 1024
        index += 1
    if index == 0:
        return f"{int(value)} {units[index]}"
    return f"{value:.1f} {units[index]}"


def _set_cloud_download_progress(
    self, current: int, total: int, message: str = ""
) -> None:
    label = getattr(self, "koi_zipmod_cloud_download_progress_label", None)
    bar = getattr(self, "koi_zipmod_cloud_download_progress_bar", None)
    total = max(int(total or 0), 0)
    current = max(0, min(int(current or 0), total if total else current))
    if label is not None:
        label.setVisible(True)
        label.setText(tr("modrepo.set_cloud_download_progress.text_0ff68e8272", value1=current, value2=total) if total else tr("modrepo.set_cloud_download_progress.text_fadee25c56"))
        label.setToolTip(str(message or ""))
    if bar is not None:
        bar.setVisible(True)
        bar.setMaximum(max(total, 1))
        bar.setValue(current if total else 0)
        bar.setFormat(str(message or "%p%"))


def _set_cloud_transfer_progress(
    self,
    downloaded_bytes: int,
    total_bytes: int,
    speed_bps: float,
    message: str = "",
    file_current: int = 0,
    file_total: int = 0,
) -> None:
    label = getattr(self, "koi_zipmod_cloud_download_progress_label", None)
    bar = getattr(self, "koi_zipmod_cloud_download_progress_bar", None)
    downloaded_bytes = max(int(downloaded_bytes or 0), 0)
    total_bytes = max(int(total_bytes or 0), 0)
    speed_text = f"{_format_mod_size(speed_bps)}/s" if speed_bps > 0 else "-/s"
    file_text = (
        tr("modrepo.set_cloud_transfer_progress.text_013b107242", value1=int(file_current or 0), value2=int(file_total or 0))
        if int(file_total or 0) > 0
        else ""
    )
    if label is not None:
        label.setVisible(True)
        total_text = _format_mod_size(total_bytes) if total_bytes else tr("modrepo.set_cloud_transfer_progress.text_23165c3fc3")
        label.setText(
            tr("modrepo.set_cloud_transfer_progress.text_18cd47ff42", value1=file_text, value2=_format_mod_size(downloaded_bytes), value3=total_text, value4=speed_text)
        )
        label.setToolTip(str(message or ""))
    if bar is not None:
        bar.setVisible(True)
        bar.setMaximum(10000)
        value = int((downloaded_bytes / total_bytes) * 10000) if total_bytes > 0 else 0
        bar.setValue(max(0, min(value, 10000)))
        bar.setFormat(
            str(
                message
                or f"{file_text}{_format_mod_size(downloaded_bytes)} / {_format_mod_size(total_bytes)} | {speed_text}"
            )
        )


def _finish_cloud_mod_download(self, result: dict[str, object]) -> None:
    rows = list(getattr(self, "koi_zipmod_mod_usage_rows", []) or [])
    downloaded = {
        str(key or "").strip().lower(): str(path or "")
        for key, path in dict(result.get("downloaded") or {}).items()
        if str(key or "").strip() and str(path or "").strip()
    }
    if int(result.get("indexed_files") or 0):
        _invalidate_zipmod_status_cache(self)
    for row in rows:
        entry = row.get("_cloud_entry")
        key = (
            str(
                getattr(entry, "sha256", "")
                or row.get("guid", "")
                or row.get("shader_name", "")
                or ""
            )
            .strip()
            .lower()
        )
        if key in downloaded:
            downloaded_path = downloaded[key]
            row["local_status"] = (
                LOCAL_DOWNLOADED_TO_REPOSITORY
                if _download_path_is_in_repository(self, downloaded_path)
                else LOCAL_DOWNLOADED
            )
            row["cloud_status"] = CLOUD_DOWNLOADED
            row["path"] = downloaded_path
    self.koi_zipmod_mod_usage_rows = rows
    refresh_mod_usage_table(self)
    _set_cloud_download_progress(
        self, int(result.get("total") or 0), int(result.get("total") or 0), tr("modrepo.finish_cloud_mod_download.text_4bbcf94739")
    )
    _set_zipmod_repository_busy(self, False)
    self.koi_zipmod_cloud_download_worker = None

    errors = list(result.get("errors") or [])
    index_errors = list(result.get("index_errors") or [])
    ok = int(result.get("ok") or 0)
    total = int(result.get("total") or 0)
    message = tr("modrepo.finish_cloud_mod_download.text_fc74fd44d9", value1=ok, value2=total, value3=len(errors))
    if result.get("cancelled"):
        message = tr("modrepo.finish_cloud_mod_download.text_06c4673268", value1=ok, value2=total, value3=len(errors))
    indexed_files = int(result.get("indexed_files") or 0)
    indexed_rows = int(result.get("indexed_rows") or 0)
    if indexed_files:
        message += (
            tr("modrepo.finish_cloud_mod_download.text_9b954330f7", value1=indexed_files, value2=indexed_rows)
        )
    if index_errors:
        message += tr("modrepo.finish_cloud_mod_download.text_5f0fda86da") + "\n".join(
            str(item) for item in index_errors[:8]
        )
    if errors:
        message += tr("modrepo.finish_cloud_mod_download.text_8926b106d1") + "\n".join(
            _localize_cloud_download_error(item) for item in errors[:8]
        )
    if hasattr(self, "log"):
        self.log(tr("modrepo.finish_cloud_status_check.text_0caceaf74d") + message.replace("\n", "\n  "))
    QMessageBox.information(self, tr("modrepo.finish_cloud_mod_download.text_19d6f4f107"), message)


_CLOUD_DOWNLOAD_ERROR_KEYS = {
    "download_daily_quota_exceeded": "modrepo.cloud_download_error.quota",
    "download_rate_limited": "modrepo.cloud_download_error.rate_limited",
    "ticket_expired": "modrepo.cloud_download_error.ticket_expired",
    "ticket_invalid": "modrepo.cloud_download_error.ticket_invalid",
    "invalid_ticket": "modrepo.cloud_download_error.ticket_invalid",
    "invalid_ticket_signature": "modrepo.cloud_download_error.ticket_invalid",
    "invalid_ticket_payload": "modrepo.cloud_download_error.ticket_invalid",
    "ticket_token_mismatch": "modrepo.cloud_download_error.ticket_invalid",
    "ticket_guid_mismatch": "modrepo.cloud_download_error.ticket_invalid",
    "ticket_shader_mismatch": "modrepo.cloud_download_error.ticket_invalid",
    "ticket_sha256_mismatch": "modrepo.cloud_download_error.ticket_invalid",
    "object_not_found": "modrepo.cloud_download_error.object_not_found",
}


def _localize_cloud_download_error(error: object) -> str:
    """Translate cloud error codes while retaining the affected Mod label."""
    raw = " ".join(str(error or "").split())
    if not raw:
        return tr("modrepo.cloud_download_error.unknown")
    parts = raw.split(" | ", 2)
    prefix = " | ".join(parts[:2]) if len(parts) == 3 else ""
    detail = parts[2] if len(parts) == 3 else raw
    code = detail.rsplit(":", 1)[-1].strip().lower()
    key = _CLOUD_DOWNLOAD_ERROR_KEYS.get(code)
    if key:
        translated = tr(key)
    else:
        match = re.match(r"HTTP Error (\d+):\s*(.*)$", detail, re.IGNORECASE)
        if match:
            translated = tr(
                "modrepo.cloud_download_error.http",
                value1=match.group(1),
                value2=match.group(2),
            )
        else:
            translated = tr("modrepo.cloud_download_error.unknown_detail", value1=detail)
    return f"{prefix} | {translated}" if prefix else translated


def download_mod_usage_cloud_available(self) -> None:
    if _zipmod_repository_busy(self):
        QMessageBox.information(self, tr("modrepo.check_mod_check_queue.text_ab3656a956"), tr("modrepo.check_mod_usage_cloud_status.text_8ca77ffd36"))
        return
    rows, has_selection = _mod_usage_rows_for_current_scope(self)
    target_rows = [
        row
        for row in rows
        if (
            normalize_cloud_status(row.get("cloud_status")) in {CLOUD_AVAILABLE, CLOUD_SHADER_AVAILABLE}
            and row.get("_cloud_entry") is not None
        )
        or (
            normalize_cloud_status(row.get("cloud_status")) == CLOUD_MULTI_CANDIDATE
            and bool(row.get("_cloud_candidates"))
        )
    ]
    if not target_rows:
        scope = tr("modrepo.download_mod_usage_cloud_available.text_569e398569") if has_selection else ""
        QMessageBox.information(
            self,
            tr("modrepo.check_mod_check_queue.text_ab3656a956"),
            tr("modrepo.download_mod_usage_cloud_available.text_060d406977", value1=scope),
        )
        return
    config = normalize_cloud_config(
        (getattr(self, "koi_paths", {}) or {}).get("cloud_mirror", {})
    )
    if not config.is_ready:
        QMessageBox.information(
            self, tr("modrepo.check_mod_usage_cloud_status.text_e412c4c65c"), tr("modrepo.check_mod_usage_cloud_status.text_499c9d788d")
        )
        return
    available_rows: list[dict[str, object]] = []
    for row in target_rows:
        if normalize_cloud_status(row.get("cloud_status")) == CLOUD_MULTI_CANDIDATE:
            selected_entry = _choose_cloud_candidate_for_row(self, row)
            if selected_entry is None:
                return
            if isinstance(selected_entry, list):
                selected_entries = [
                    entry for entry in selected_entry if entry.available
                ]
                if not selected_entries:
                    return
                row["_cloud_entry"] = selected_entries[0]
                row["cloud_status"] = _row_cloud_available_label(row)
                row["cloud_name"] = tr("modrepo.download_mod_usage_cloud_available.text_a454b2e2ae", value1=len(selected_entries))
                row["diagnostic"] = (
                    tr("modrepo.download_mod_usage_cloud_available.text_b6b0a9e342", value1=len(selected_entries))
                )
                for entry in selected_entries:
                    queued_row = dict(row)
                    queued_row["_cloud_entry"] = entry
                    queued_row["cloud_name"] = entry.name or ""
                    available_rows.append(queued_row)
                continue
            row["_cloud_entry"] = selected_entry
            row["cloud_status"] = _row_cloud_available_label(row)
            row["cloud_name"] = selected_entry.name or ""
            if selected_entry.name and not row.get("mod_name"):
                row["mod_name"] = selected_entry.name
            row["diagnostic"] = (
                tr("modrepo.download_mod_usage_cloud_available.text_e69e48c773", value1=selected_entry.match_confidence or 'manual', value2=_short_sha256(selected_entry.sha256))
            )
        available_rows.append(row)
    refresh_mod_usage_table(self)
    by_file: dict[str, dict[str, object]] = {}
    for row in available_rows:
        entry = row.get("_cloud_entry")
        key = (
            str(
                getattr(entry, "sha256", "")
                or row.get("guid", "")
                or row.get("shader_name", "")
                or ""
            )
            .strip()
            .lower()
        )
        if key and key not in by_file:
            by_file[key] = {"row": row, "entry": entry}
    destination_counts: dict[str, int] = {}
    total_size = 0
    for item in by_file.values():
        destination = _cloud_download_destination_for_usage_row(self, item["row"])
        destination_counts[str(destination)] = (
            destination_counts.get(str(destination), 0) + 1
        )
        total_size += int(getattr(item.get("entry"), "size", 0) or 0)
    scope = tr("modrepo.download_mod_usage_cloud_available.text_2e88b20f46") if has_selection else tr("modrepo.filter.all")
    lines = [
        tr("modrepo.download_mod_usage_cloud_available.text_33a08bec74", value1=scope, value2=len(by_file)),
        tr("modrepo.download_mod_usage_cloud_available.text_b2fc314df1", value1=_format_mod_size(total_size)),
        "",
    ]
    for destination, count in destination_counts.items():
        lines.append(tr("modrepo.download_mod_usage_cloud_available.text_bdcf52c6ab", value1=count, value2=destination))
    lines.extend(["", tr("modrepo.download_mod_usage_cloud_available.text_1d60c37ced")])
    if (
        QMessageBox.question(
            self,
            tr("modrepo.download_mod_usage_cloud_available.text_e31691bf68"),
            "\n".join(lines),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        != QMessageBox.StandardButton.Yes
    ):
        return

    jobs: list[dict[str, object]] = []
    for key, item in by_file.items():
        row = item["row"]
        entry = item["entry"]
        destination = _cloud_download_destination_for_usage_row(self, row)
        jobs.append(
            {
                "key": key,
                "guid": str(row.get("guid", "") or "").strip().lower(),
                "shader_name": str(row.get("shader_name", "") or "").strip(),
                "entry": entry,
                "destination": str(destination),
                "index_source": _global_index_source_for_download_destination(
                    self, destination, row
                ),
                "size": int(getattr(entry, "size", 0) or 0),
                "total_size": total_size,
            }
        )

    _set_cloud_download_progress(
        self, 0, len(jobs), tr("modrepo.download_mod_usage_cloud_available.text_c99667ecdf", value1=_format_mod_size(total_size))
    )
    _set_zipmod_repository_busy(self, True, tr("modrepo.download_mod_usage_cloud_available.text_330302ce94", value1=len(jobs)))
    worker = _CloudModDownloadWorker(jobs, config)
    self.koi_zipmod_cloud_download_worker = worker
    worker.progress.connect(
        lambda current, total, message: _set_cloud_download_progress(
            self, current, total, message
        )
    )
    worker.transferProgress.connect(
        lambda downloaded, total, speed, message, file_current, file_total: (
            _set_cloud_transfer_progress(
                self, downloaded, total, speed, message, file_current, file_total
            )
        )
    )
    worker.finishedResult.connect(
        lambda result: _finish_cloud_mod_download(self, result)
    )
    worker.finished.connect(worker.deleteLater)
    worker.start()


CLOUD_DOWNLOAD_MAX_WORKERS = 3


def _download_cloud_jobs_concurrently(
    jobs: list[dict[str, object]],
    config,
    *,
    max_workers: int = CLOUD_DOWNLOAD_MAX_WORKERS,
    is_cancelled=None,
    on_started=None,
    on_transfer=None,
    on_completed=None,
    download_entry=download_cloud_mirror_entry,
    http_client_factory=CloudMirrorHttpClient,
) -> bool:
    chosen = list(jobs or [])
    if not chosen:
        return False
    cancelled = is_cancelled or (lambda: False)
    worker_count = max(1, min(int(max_workers or 1), len(chosen)))

    with http_client_factory(max_connections=worker_count) as http_client:
        def run_one(index: int, job: dict[str, object]):
            if cancelled():
                return index, job, None
            if on_started is not None:
                on_started(index, job)
            entry = job.get("entry")
            destination = Path(str(job.get("destination") or ""))

            def report_transfer(downloaded: int, file_total: int) -> None:
                if on_transfer is not None:
                    on_transfer(index, job, downloaded, file_total)

            def post_json(url: str, payload: dict) -> dict:
                return http_client.post_json(
                    url,
                    payload,
                    token=str(getattr(config, "token", "") or ""),
                    device_hash=str(getattr(config, "device_hash", "") or ""),
                    timeout=float(getattr(config, "timeout", 30.0) or 30.0),
                )

            try:
                result = download_entry(
                    entry,
                    config,
                    destination,
                    post_json=post_json,
                    urlopen=http_client.urlopen,
                    progress_callback=report_transfer,
                )
            except Exception as exc:
                result = CloudMirrorDownloadResult(entry=entry, error=str(exc))
            return index, job, result

        with ThreadPoolExecutor(max_workers=worker_count, thread_name_prefix="cloud-mod-download") as executor:
            futures = [
                executor.submit(run_one, index, job)
                for index, job in enumerate(chosen, 1)
            ]
            skipped = False
            for future in as_completed(futures):
                index, job, result = future.result()
                if result is None:
                    skipped = True
                    continue
                if on_completed is not None:
                    on_completed(index, job, result)
    return bool(skipped or cancelled())


class _CloudModDownloadWorker(QThread):
    progress = Signal(int, int, str)
    transferProgress = Signal(object, object, object, str, int, int)
    finishedResult = Signal(dict)

    def __init__(self, jobs: list[dict[str, object]], config) -> None:
        super().__init__()
        self.jobs = list(jobs or [])
        self.config = config

    def run(self) -> None:
        total = len(self.jobs)
        total_size = sum(int(job.get("size") or 0) for job in self.jobs)
        started_at = time.monotonic()
        ok = 0
        errors: list[str] = []
        downloaded: dict[str, str] = {}
        index_jobs: dict[tuple[str, str, str, str], list[str]] = {}
        completed_count = 0
        transfer_lock = Lock()
        file_progress = {index: 0 for index in range(1, total + 1)}

        def job_details(job: dict[str, object]):
            job_key = (
                str(job.get("key") or job.get("guid") or job.get("shader_name") or "")
                .strip()
                .lower()
            )
            guid = str(job.get("guid", "") or "").strip().lower()
            shader_name = str(job.get("shader_name", "") or "").strip()
            entry = job.get("entry")
            destination = Path(str(job.get("destination") or ""))
            label = str(
                getattr(entry, "name", "") or guid or shader_name or destination.name
            )
            size_text = _format_mod_size(
                int(job.get("size") or getattr(entry, "size", 0) or 0)
            )
            total_size_text = _format_mod_size(int(job.get("total_size") or 0))
            return job_key, guid, shader_name, entry, destination, label, size_text, total_size_text

        def on_started(index: int, job: dict[str, object]) -> None:
            _job_key, _guid, _shader_name, _entry, _destination, label, size_text, total_size_text = job_details(job)
            with transfer_lock:
                current_completed = completed_count
            self.progress.emit(
                current_completed,
                total,
                tr("modrepo.run.text_14c5a87c89", value1=index, value2=total, value3=label, value4=size_text, value5=total_size_text),
            )

        def on_transfer(index: int, job: dict[str, object], current: int, _file_total: int) -> None:
            _job_key, _guid, _shader_name, _entry, _destination, label, _size_text, _total_size_text = job_details(job)
            with transfer_lock:
                file_progress[index] = max(int(current or 0), 0)
                overall = sum(file_progress.values())
                elapsed = max(time.monotonic() - started_at, 0.001)
                speed = overall / elapsed
            self.transferProgress.emit(
                overall,
                total_size,
                speed,
                tr("modrepo.on_progress.text_2d3e9304ed", value1=index, value2=total, value3=label),
                index,
                total,
            )

        def on_completed(index: int, job: dict[str, object], result: CloudMirrorDownloadResult) -> None:
            nonlocal ok, completed_count
            job_key, guid, shader_name, _entry, _destination, label, size_text, _total_size_text = job_details(job)
            if result.ok:
                ok += 1
                downloaded[job_key] = result.path
                with transfer_lock:
                    file_progress[index] = max(
                        int(job.get("size") or file_progress.get(index) or 0),
                        file_progress.get(index, 0),
                    )
                index_source = job.get("index_source")
                if index_source:
                    source_key, source_label, game, root = index_source
                    index_jobs.setdefault(
                        (str(source_key), str(source_label), str(game), str(root)), []
                    ).append(result.path)
            else:
                errors.append(
                    f"{guid or shader_name or job_key} | {label or '-'} | {result.error}"
                )
            with transfer_lock:
                completed_count += 1
                current_completed = completed_count
            self.progress.emit(
                current_completed,
                total,
                tr("modrepo.run.text_2d5c1c4e1c", value1=current_completed, value2=total, value3=label, value4=size_text),
            )

        cancelled = _download_cloud_jobs_concurrently(
            self.jobs,
            self.config,
            max_workers=CLOUD_DOWNLOAD_MAX_WORKERS,
            is_cancelled=self.isInterruptionRequested,
            on_started=on_started,
            on_transfer=on_transfer,
            on_completed=on_completed,
        )

        indexed_files = 0
        indexed_rows = 0
        index_errors: list[str] = []
        if index_jobs and not cancelled:
            self.progress.emit(total, total, tr("modrepo.run.text_aba6067740"))
        for (source_key, source_label, game, root), paths in index_jobs.items():
            if self.isInterruptionRequested():
                cancelled = True
                break
            try:
                result = add_zipmods_to_global_index(
                    paths,
                    source_key=source_key,
                    source_label=source_label,
                    game=game,
                    root=root,
                )
                indexed_files += int(result.get("indexed_files") or 0)
                indexed_rows += int(result.get("indexed_rows") or 0)
                index_errors.extend(
                    str(item) for item in result.get("bad_files", []) or []
                )
            except Exception as exc:
                index_errors.append(tr("modrepo.run.text_f6e36c8d1e", value1=source_label, value2=exc))

        self.finishedResult.emit(
            {
                "ok": ok,
                "total": total,
                "cancelled": cancelled,
                "errors": errors,
                "downloaded": downloaded,
                "indexed_files": indexed_files,
                "indexed_rows": indexed_rows,
                "index_errors": index_errors,
            }
        )


class _CloudStatusCheckWorker(QThread):
    progress = Signal(int, int, str)
    finishedResult = Signal(dict)

    def __init__(
        self, requirements: list[dict[str, str]], shaders: list[str], config
    ) -> None:
        super().__init__()
        self.requirements = list(requirements or [])
        self.shaders = list(shaders or [])
        self.config = config

    def run(self) -> None:
        limit = max(
            1, min(80, int(getattr(self.config, "max_guids_per_request", 80) or 80))
        )
        total_items = max(len(self.requirements), len(self.shaders))
        chunks = list(range(0, total_items, limit)) or [0]
        total = len(chunks)
        entries = []
        errors: list[str] = []
        cancelled = False
        for index, start in enumerate(chunks, 1):
            if self.isInterruptionRequested():
                cancelled = True
                break
            req_chunk = self.requirements[start : start + limit]
            shader_chunk = self.shaders[start : start + limit]
            self.progress.emit(
                index - 1,
                total,
                tr("modrepo.run.text_bc905f03e7", value1=index, value2=total, value3=len(req_chunk), value4=len(shader_chunk)),
            )
            result = resolve_cloud_mirror_v2(req_chunk, shader_chunk, self.config)
            guid_entries = [
                item
                for item in result.entries
                if str(getattr(item, "kind", "guid") or "guid").lower()
                != "shader"
            ]
            for requirement, entry in zip(req_chunk, guid_entries):
                entry.expected_guid = str(
                    requirement.get("guid", "") or ""
                ).strip().lower()
                entry.expected_category = str(
                    requirement.get("category", "") or ""
                ).strip()
                entry.expected_slot = str(
                    requirement.get("slot", "") or ""
                ).strip()
                entry.expected_property_name = str(
                    requirement.get("property_name", "") or ""
                ).strip()
            entries.extend(result.entries)
            errors.extend(result.errors)
            self.progress.emit(index, total, tr("modrepo.run.text_24b5cbefe1", value1=index, value2=total))
        self.finishedResult.emit(
            {
                "entries": entries,
                "errors": errors,
                "total_items": len(self.requirements) + len(self.shaders),
                "cancelled": cancelled,
            }
        )
