"""Shared Mod repository source, index, and busy-state access."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from app.i18n import tr
from ui.resource_browser_v2.file_ops import _path_match_key

from core.koi_tools import (
    load_global_zipmod_status,
)


from ui.mod_repository.common import _set_zipmod_preview_info


MOD_REPOSITORY_CONFIGS = (
    ("mod_repository", tr("modrepo.parsed_card_job.text_2be34e432b")),
    ("mod_repository_2", tr("modrepo.module.text_c0f7da6b9d")),
)


class ModRepositoryEvents(QObject):
    """GUI-thread notifications shared without importing either page module."""

    busyChanged = Signal(bool, str)
    indexChanged = Signal(object)
    indexBuildFailed = Signal(str)


def ensure_mod_repository_events(window) -> ModRepositoryEvents:
    events = getattr(window, "mod_repository_events", None)
    if isinstance(events, ModRepositoryEvents):
        return events
    events = ModRepositoryEvents(window)
    window.mod_repository_events = events
    return events


def _configured_mod_repositories(cfg: dict[str, object] | None) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    seen: set[str] = set()
    cfg = cfg or {}
    for source_key, source_label in MOD_REPOSITORY_CONFIGS:
        root = str(cfg.get(source_key, "") or "").strip()
        if not root:
            continue
        root_key = _path_match_key(root)
        if root_key in seen:
            continue
        seen.add(root_key)
        items.append(
            {
                "source_key": source_key,
                "source_label": source_label,
                "game": "repository",
                "root": root,
            }
        )
    return items


def _repository_source_label(source_key: str) -> str:
    key = str(source_key or "").strip()
    for candidate_key, label in MOD_REPOSITORY_CONFIGS:
        if candidate_key == key:
            return label
    return key or tr("modrepo.parsed_card_job.text_2be34e432b")


def _source_path(self, source: str):
    cfg = getattr(self, "koi_paths", {}) or {}
    if source == "repository":
        return cfg.get("mod_repository", ""), tr("modrepo.parsed_card_job.text_2be34e432b")
    if source == "kk":
        return cfg.get("kk_mods", ""), "KK Mods"
    return cfg.get("kks_mods", ""), "KKS Mods"


def _global_zipmod_sources(self) -> list[dict[str, object]]:
    cfg = getattr(self, "koi_paths", {}) or {}
    sources = [
        {
            "source_key": "kk_mods",
            "source_label": "KK Mods",
            "game": "kk",
            "root": str(cfg.get("kk_mods", "") or ""),
        },
        {
            "source_key": "kks_mods",
            "source_label": "KKS Mods",
            "game": "kks",
            "root": str(cfg.get("kks_mods", "") or ""),
        },
    ]
    sources.extend(_configured_mod_repositories(cfg))
    return sources


def _status_rows_from_global_index_result(result) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for source in getattr(result, "sources", []) or []:
        scan = getattr(source, "scan", None)
        if not scan:
            continue
        rows.append(
            {
                "source_key": getattr(source, "source_key", "") or "",
                "source_label": getattr(source, "source_label", "")
                or getattr(source, "source_key", "")
                or "",
                "game": getattr(source, "game", "") or "",
                "source_root": getattr(source, "root", "") or "",
                "total_valid": len(getattr(scan, "index", {}) or {}),
                "duplicate_count": len(getattr(scan, "duplicates", []) or []),
                "bad_file_count": len(getattr(scan, "bad_files", []) or []),
                "updated_at": float(getattr(result, "updated_at", 0.0) or 0.0),
            }
        )
    return rows


def _zipmod_repository_busy(self) -> bool:
    return bool(getattr(self, "koi_zipmod_operation_busy", False))


def _set_zipmod_status_cache(self, rows: list[dict[str, object]] | None):
    self.koi_zipmod_status_cache = list(rows or [])
    self.koi_zipmod_status_cache_loaded = True


def _invalidate_zipmod_status_cache(self):
    self.koi_zipmod_status_cache = []
    self.koi_zipmod_status_cache_loaded = False


def _global_zipmod_status_rows(self, *, force: bool = False) -> list[dict[str, object]]:
    if not force and bool(getattr(self, "koi_zipmod_status_cache_loaded", False)):
        return list(getattr(self, "koi_zipmod_status_cache", []) or [])
    rows = load_global_zipmod_status()
    _set_zipmod_status_cache(self, rows)
    return rows


def _global_zipmod_index_available(self, *, force: bool = False) -> bool:
    try:
        return any(
            int(row.get("total_valid", 0) or 0) > 0
            for row in _global_zipmod_status_rows(self, force=force)
        )
    except Exception:
        return False


def _update_zipmod_author_organize_button_state(self):
    button = getattr(self, "koi_zipmod_author_sort_button", None)
    if button is None:
        _update_zipmod_move_unused_button_state(self)
        return
    if _zipmod_repository_busy(self):
        button.setEnabled(False)
        button.setToolTip(tr("modrepo.update_zipmod_author_organize_button_state.text_2ecc5ec296"))
        _update_zipmod_move_unused_button_state(self)
        return
    available = _global_zipmod_index_available(self)
    button.setEnabled(available)
    _update_zipmod_move_unused_button_state(self)
    if available:
        button.setToolTip(tr("modrepo.update_zipmod_author_organize_button_state.text_96be4704f0"))
    else:
        button.setToolTip(tr("modrepo.update_zipmod_author_organize_button_state.text_3f1bc8374e"))


def _update_zipmod_move_unused_button_state(self):
    button = getattr(self, "koi_zipmod_move_unused_button", None)
    if button is None:
        return
    if _zipmod_repository_busy(self):
        button.setEnabled(False)
        return
    available = _global_zipmod_index_available(self)
    button.setEnabled(available)
    if available:
        button.setToolTip(
            tr("modrepo.update_zipmod_move_unused_button_state.text_2e470d4f76")
        )
    else:
        button.setToolTip(tr("modrepo.update_zipmod_move_unused_button_state.text_3243c13723"))


def _set_zipmod_repository_busy(
    self,
    busy: bool,
    message: str = "",
    *,
    refresh_queue_status: bool = True,
):
    from ui.mod_repository.preview import _update_zipmod_reveal_button_state

    self.koi_zipmod_operation_busy = bool(busy)
    ensure_mod_repository_events(self).busyChanged.emit(
        bool(busy), str(message or "")
    )
    if busy:
        self.koi_zipmod_preview_query_seq = (
            int(getattr(self, "koi_zipmod_preview_query_seq", 0) or 0) + 1
        )
    for widget in getattr(self, "koi_zipmod_busy_controls", []) or []:
        try:
            widget.setEnabled(not busy)
        except Exception:
            pass
    search = getattr(self, "koi_zipmod_guid_search", None)
    if search is not None:
        search.setEnabled(not busy)
    label = getattr(self, "koi_zipmod_preview_info", None)
    if label is not None:
        if busy:
            _set_zipmod_preview_info(
                self, message or tr("modrepo.set_zipmod_repository_busy.text_4375d15345"), tr("modrepo.set_zipmod_repository_busy.text_0e953f0581")
            )
        elif not getattr(self, "koi_zipmod_preview_rows", None):
            _set_zipmod_preview_info(
                self,
                tr("modrepo.preview.empty"),
                tr("modrepo.apply_zipmod_preview_filter.text_f268531140"),
            )
    _update_zipmod_author_organize_button_state(self)
    _update_zipmod_reveal_button_state(self)


global_zipmod_index_available = _global_zipmod_index_available
zipmod_repository_busy = _zipmod_repository_busy
