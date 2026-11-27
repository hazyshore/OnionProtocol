from __future__ import annotations


from app.i18n import tr
import time
from dataclasses import dataclass, replace
from pathlib import Path
import re
from typing import Callable

from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import QMenu, QMessageBox

from core.koi_loader import resource_browser_cache as rb_cache
from core.koi_loader.png_reader import file_sha256
from ui.dialogs import ThemedProgressDialog, configure_total_progress_dialog
from ui.resource_browser_v2.browser.image_utils import _path_key
from ui.resource_browser_v2.browser.models import ResourceBrowserEntry
from ui.resource_browser_v2.browser.view_state import OperationViewPolicy


@dataclass
class DuplicateScanItem:
    path: str
    key: str = ""
    file_size: int = 0
    mtime_ns: int = 0
    game: str = ""
    file_type: str = ""

    def __post_init__(self) -> None:
        if not self.key:
            self.key = _path_key(self.path)


@dataclass
class DuplicateGroup:
    group_id: str
    sha256: str
    items: list[DuplicateScanItem]
    keep_key: str


_RANDOM_NAME_RE = re.compile(r"^[a-z0-9]{7,}$", re.IGNORECASE)


def _looks_like_random_card_name(stem: str) -> bool:
    text = str(stem or "").strip()
    if len(text) < 7 or not _RANDOM_NAME_RE.match(text):
        return False
    has_digit = any(ch.isdigit() for ch in text)
    has_lower = any(ch.islower() for ch in text)
    has_upper = any(ch.isupper() for ch in text)
    return (has_digit and (has_lower or has_upper)) or (has_lower and has_upper)


def _duplicate_filename_quality_score(path: str) -> int:
    stem = Path(str(path or "")).stem.strip()
    lowered = stem.casefold()
    score = 0
    if lowered.startswith("koikatu_f"):
        score += 1000
    elif "koikatu_f" in lowered:
        score += 900
    if lowered.startswith(("kk_", "kk ", "kk-", "kk.")) or lowered == "kk":
        score += 650
    if any(separator in stem for separator in ("_", " ", "-", ".")):
        score += 40
    if any(ord(ch) > 127 for ch in stem):
        score += 30
    if _looks_like_random_card_name(stem):
        score -= 300
    return score


def _candidate_sort_key(item: DuplicateScanItem) -> tuple[int, int, str]:
    return (
        -_duplicate_filename_quality_score(item.path),
        -int(item.mtime_ns or 0),
        str(item.path or "").casefold(),
    )


def choose_duplicate_keep_item(items: list[DuplicateScanItem]) -> DuplicateScanItem | None:
    candidates = [item for item in list(items or []) if str(item.key or "")]
    if not candidates:
        return None
    return sorted(candidates, key=_candidate_sort_key)[0]


def build_duplicate_groups(
    raw_items: list[dict[str, object] | DuplicateScanItem],
    *,
    hash_file: Callable[[Path], str] | None = None,
    progress_callback: Callable[[int, int, str], bool] | None = None,
) -> list[DuplicateGroup]:
    hash_file = hash_file or file_sha256
    records: list[DuplicateScanItem] = []
    for raw in list(raw_items or []):
        if isinstance(raw, DuplicateScanItem):
            item = raw
        else:
            path = str(raw.get("path") or "")
            item = DuplicateScanItem(
                path=path,
                key=str(raw.get("key") or ""),
                file_size=int(raw.get("file_size") or 0),
                mtime_ns=int(raw.get("mtime_ns") or 0),
                game=str(raw.get("game") or ""),
                file_type=str(raw.get("file_type") or ""),
            )
        path = Path(item.path)
        if not item.key or not path.is_file():
            continue
        try:
            stat = path.stat()
        except Exception:
            continue
        item.file_size = int(stat.st_size)
        item.mtime_ns = int(stat.st_mtime_ns)
        if item.file_size <= 0:
            continue
        records.append(item)

    by_size: dict[int, list[DuplicateScanItem]] = {}
    for item in records:
        by_size.setdefault(int(item.file_size or 0), []).append(item)
    candidates = [item for bucket in by_size.values() if len(bucket) > 1 for item in bucket]
    total = max(1, len(candidates))
    done = 0
    by_hash: dict[str, list[DuplicateScanItem]] = {}
    for item in candidates:
        done += 1
        if progress_callback is not None and progress_callback(done, total, item.path) is False:
            raise InterruptedError("duplicate scan cancelled")
        digest = str(hash_file(Path(item.path)) or "").strip().lower()
        if not digest:
            continue
        by_hash.setdefault(digest, []).append(item)

    groups: list[DuplicateGroup] = []
    for digest, items in sorted(by_hash.items(), key=lambda pair: pair[0]):
        unique_by_key = {str(item.key): item for item in items if str(item.key or "")}
        unique_items = list(unique_by_key.values())
        if len(unique_items) < 2:
            continue
        unique_items = sorted(unique_items, key=lambda item: str(item.path or "").casefold())
        keep = choose_duplicate_keep_item(unique_items)
        if keep is None:
            continue
        groups.append(DuplicateGroup(
            group_id=f"dup-{len(groups) + 1}",
            sha256=digest,
            items=unique_items,
            keep_key=keep.key,
        ))
    return groups


def duplicate_summary(groups: list[DuplicateGroup]) -> tuple[int, int, int]:
    group_count = len([group for group in list(groups or []) if len(group.items) >= 2])
    item_count = sum(len(group.items) for group in list(groups or []) if len(group.items) >= 2)
    delete_count = sum(max(0, len(group.items) - 1) for group in list(groups or []) if len(group.items) >= 2)
    return group_count, item_count, delete_count


def set_duplicate_group_keep(groups: list[DuplicateGroup], group_id: str, keep_key: str) -> bool:
    group_id = str(group_id or "")
    keep_key = _path_key(keep_key)
    for group in list(groups or []):
        if group.group_id != group_id:
            continue
        keys = {_path_key(item.key) for item in group.items}
        if keep_key not in keys:
            return False
        group.keep_key = keep_key
        return True
    return False


def duplicate_role_for_item(group: DuplicateGroup, item: DuplicateScanItem) -> str:
    return "keep" if _path_key(item.key) == _path_key(group.keep_key) else "delete"


def copy_entry_with_duplicate(entry: ResourceBrowserEntry, group: DuplicateGroup, item: DuplicateScanItem) -> ResourceBrowserEntry:
    return replace(
        entry,
        duplicate_group_id=str(group.group_id or ""),
        duplicate_sha256=str(group.sha256 or ""),
        duplicate_role=duplicate_role_for_item(group, item),
    )


class DuplicateScanWorker(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, items: list[dict[str, object]]) -> None:
        super().__init__()
        self.items = list(items or [])
        self._cancelled = False

    @Slot()
    def request_cancel(self) -> None:
        self._cancelled = True

    def _progress(self, current: int, total: int, path: str) -> bool:
        self.progress.emit(int(current), int(total), str(path or ""))
        return not self._cancelled

    @Slot()
    def run(self) -> None:
        try:
            groups = build_duplicate_groups(self.items, progress_callback=self._progress)
        except InterruptedError:
            self.cancelled.emit()
            return
        except Exception as exc:
            if self._cancelled:
                self.cancelled.emit()
            else:
                self.failed.emit(str(exc))
            return
        if self._cancelled:
            self.cancelled.emit()
            return
        self.finished.emit(groups)


class ResourceBrowserDuplicateMixin:
    def _show_cleanup_menu(self) -> None:
        button = getattr(self, "resource_btn_cleanup", None)
        menu = QMenu(self)
        menu.setObjectName("ResourceBrowserTagContextMenu")
        find_action = menu.addAction(tr("card_browser.show_cleanup_menu.text_c0987e55e9"))
        exit_action = None
        if bool(getattr(self, "_duplicate_view_active", False)):
            menu.addSeparator()
            exit_action = menu.addAction(tr("card_browser.show_cleanup_menu.text_d21be418b4"))
        if button is not None:
            action = menu.exec(button.mapToGlobal(button.rect().bottomRight()))
        else:
            action = menu.exec()
        if action == find_action:
            self._start_duplicate_card_scan()
        elif exit_action is not None and action == exit_action:
            self._exit_duplicate_view()

    def _duplicate_current_scan_items(self) -> tuple[list[dict[str, object]], dict[str, ResourceBrowserEntry]]:
        entry_by_key: dict[str, ResourceBrowserEntry] = {}
        if bool(getattr(self, "_duplicate_view_active", False)):
            source_items = list(getattr(self, "_duplicate_source_items", []) or [])
            source_entries = dict(getattr(self, "_duplicate_source_entries_by_key", {}) or {})
            if source_items:
                return source_items, source_entries
        if getattr(self, "_index_mode", False) and getattr(self, "_index_cache_conn", None) is not None:
            query = self._index_query_for_current_filter() if hasattr(self, "_index_query_for_current_filter") else None
            if query is None:
                query = dict(getattr(self, "_index_current_query", {}) or {})
            if not query:
                return [], {}
            rows = rb_cache.query_resource_index_path_metadata_for_query(
                self._index_cache_conn,
                **dict(query),
                ordered=True,
            )
            items = [
                {
                    "path": str(row.get("path") or ""),
                    "key": str(row.get("path_key") or ""),
                    "game": str(row.get("game") or ""),
                    "file_type": str(row.get("file_type") or ""),
                }
                for row in list(rows or [])
                if str(row.get("path") or "")
            ]
            return items, {}

        entries = list(getattr(self, "filtered_entries", []) or [])
        items: list[dict[str, object]] = []
        for entry in entries:
            path = str(getattr(entry, "path", "") or "")
            key = _path_key(path)
            if not path or not key:
                continue
            entry_by_key[key] = entry
            items.append({
                "path": path,
                "key": key,
                "game": str(getattr(entry, "game", "") or ""),
                "file_type": str(getattr(entry, "file_type", "") or ""),
            })
        return items, entry_by_key

    def _start_duplicate_card_scan(self) -> None:
        items, entry_by_key = self._duplicate_current_scan_items()
        if len(items) < 2:
            QMessageBox.information(self, tr("card_browser.start_duplicate_card_scan.text_845986a1b2"), tr("card_browser.start_duplicate_card_scan.text_661eec5e11"))
            return
        if getattr(self, "_duplicate_scan_thread", None) is not None:
            QMessageBox.information(self, tr("card_browser.start_duplicate_card_scan.text_d4a4410ddc"), tr("card_browser.start_duplicate_card_scan.text_a39549cdcd"))
            return
        from PySide6.QtCore import QThread

        progress = ThemedProgressDialog(tr("card_browser.start_duplicate_card_scan.text_feb30a834b"), tr("card_browser.folder_ops.start_file_operation_to_folder.text_4d0b4688c7"), 0, 0, self)
        progress.setWindowTitle(tr("card_browser.start_duplicate_card_scan.text_845986a1b2"))
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        configure_total_progress_dialog(progress)

        thread = QThread(self)
        worker = DuplicateScanWorker(items)
        worker.moveToThread(thread)
        self._duplicate_scan_thread = thread
        self._duplicate_scan_worker = worker
        self._duplicate_scan_progress = progress
        self._duplicate_scan_outcome = ""
        self._duplicate_scan_payload = None
        self._duplicate_scan_last_progress_at = 0.0
        self._duplicate_source_items = list(items)
        self._duplicate_source_entries_by_key = dict(entry_by_key)

        thread.started.connect(worker.run)
        worker.progress.connect(self._on_duplicate_scan_progress, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(self._mark_duplicate_scan_finished, Qt.ConnectionType.QueuedConnection)
        worker.failed.connect(self._mark_duplicate_scan_failed, Qt.ConnectionType.QueuedConnection)
        worker.cancelled.connect(self._mark_duplicate_scan_cancelled, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.cancelled.connect(thread.quit)
        worker.finished.connect(worker.deleteLater)
        worker.failed.connect(worker.deleteLater)
        worker.cancelled.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._finish_duplicate_scan_after_thread, Qt.ConnectionType.QueuedConnection)
        progress.canceled.connect(worker.request_cancel, Qt.ConnectionType.QueuedConnection)
        progress.show()
        thread.start()

    @Slot(int, int, str)
    def _on_duplicate_scan_progress(self, current: int, total: int, path: str) -> None:
        progress = getattr(self, "_duplicate_scan_progress", None)
        if progress is None:
            return
        now = time.monotonic()
        last = float(getattr(self, "_duplicate_scan_last_progress_at", 0.0) or 0.0)
        is_final = int(current or 0) >= int(total or 0)
        if last > 0.0 and not is_final and now - last < 0.05:
            return
        self._duplicate_scan_last_progress_at = now
        try:
            progress.setRange(0, max(1, int(total or 1)))
            progress.setValue(max(0, min(int(current or 0), progress.maximum())))
            progress.setLabelText(tr("card_browser.on_duplicate_scan_progress.text_a830a454a6", value1=Path(path).name if path else ''))
        except RuntimeError:
            pass

    def _close_duplicate_scan_progress(self) -> None:
        progress = getattr(self, "_duplicate_scan_progress", None)
        if progress is None:
            return
        try:
            progress.close()
            progress.deleteLater()
        except RuntimeError:
            pass
        self._duplicate_scan_progress = None

    def _clear_duplicate_scan_refs(self, thread) -> None:
        if getattr(self, "_duplicate_scan_thread", None) is thread:
            self._duplicate_scan_thread = None
            self._duplicate_scan_worker = None
        self._close_duplicate_scan_progress()

    @Slot()
    def _clear_current_duplicate_scan_refs(self) -> None:
        self._clear_duplicate_scan_refs(getattr(self, "_duplicate_scan_thread", None))

    @Slot(object)
    def _mark_duplicate_scan_finished(self, groups: object) -> None:
        self._duplicate_scan_outcome = "finished"
        self._duplicate_scan_payload = groups

    @Slot(str)
    def _mark_duplicate_scan_failed(self, message: str) -> None:
        self._duplicate_scan_outcome = "failed"
        self._duplicate_scan_payload = str(message or tr("card_browser.mark_duplicate_scan_failed.text_5f76edc5de"))

    @Slot()
    def _mark_duplicate_scan_cancelled(self) -> None:
        self._duplicate_scan_outcome = "cancelled"
        self._duplicate_scan_payload = None

    @Slot()
    def _finish_duplicate_scan_after_thread(self) -> None:
        thread = getattr(self, "_duplicate_scan_thread", None)
        outcome = str(getattr(self, "_duplicate_scan_outcome", "") or "")
        payload = getattr(self, "_duplicate_scan_payload", None)
        self._duplicate_scan_thread = None
        self._duplicate_scan_worker = None
        self._duplicate_scan_outcome = ""
        self._duplicate_scan_payload = None
        self._close_duplicate_scan_progress()
        QTimer.singleShot(0, lambda: self._handle_duplicate_scan_outcome(outcome, payload, thread))

    def _handle_duplicate_scan_outcome(self, outcome: str, payload: object, thread=None) -> None:
        if outcome == "finished":
            self._finish_duplicate_scan(payload)
        elif outcome == "failed":
            self._fail_duplicate_scan(str(payload or tr("card_browser.mark_duplicate_scan_failed.text_5f76edc5de")))
        elif outcome == "cancelled":
            self._cancel_duplicate_scan()

    @Slot(str)
    def _fail_duplicate_scan(self, message: str) -> None:
        QMessageBox.warning(self, tr("card_browser.fail_duplicate_scan.text_e992fcb6c0"), str(message or tr("card_browser.mark_duplicate_scan_failed.text_5f76edc5de")))

    @Slot()
    def _cancel_duplicate_scan(self) -> None:
        self._show_duplicate_status_text(tr("card_browser.cancel_duplicate_scan.text_e994606080"))

    @Slot(object)
    def _finish_duplicate_scan(self, groups: object) -> None:
        duplicate_groups = [group for group in list(groups or []) if isinstance(group, DuplicateGroup) and len(group.items) >= 2]
        if not duplicate_groups:
            self._exit_duplicate_view(silent=True)
            QMessageBox.information(self, tr("card_browser.start_duplicate_card_scan.text_845986a1b2"), tr("card_browser.finish_duplicate_scan.text_ead4e38eba"))
            return
        self._enter_duplicate_view(duplicate_groups)

    def _entry_for_duplicate_record(self, item: DuplicateScanItem) -> ResourceBrowserEntry | None:
        key = _path_key(item.key or item.path)
        entry = dict(getattr(self, "_duplicate_source_entries_by_key", {}) or {}).get(key)
        if entry is not None:
            return entry
        if getattr(self, "_index_cache_conn", None) is None:
            return None
        try:
            raw = rb_cache.get_resource_index_item(self._index_cache_conn, item.path)
        except Exception:
            raw = None
        if raw is None:
            return None
        maker = getattr(self, "_entry_from_index_raw_item", None)
        if callable(maker):
            return maker(raw)
        return None

    def _duplicate_entries_from_groups(self) -> list[ResourceBrowserEntry]:
        entries: list[ResourceBrowserEntry] = []
        for group in list(getattr(self, "_duplicate_groups", []) or []):
            for item in sorted(group.items, key=lambda record: (record.key != group.keep_key, str(record.path).casefold())):
                entry = self._entry_for_duplicate_record(item)
                if entry is None:
                    continue
                entries.append(copy_entry_with_duplicate(entry, group, item))
        return entries

    def _enter_duplicate_view(self, groups: list[DuplicateGroup]) -> None:
        self._duplicate_groups = list(groups or [])
        self._duplicate_view_active = True
        self._duplicate_only_delete = False
        self._duplicate_entries_all = self._duplicate_entries_from_groups()
        self.selected_entry = None
        self.selected_entry_keys.clear()
        self.selected_entry_order = []
        self.selection_anchor_key = ""
        bar = getattr(self, "duplicate_bar", None)
        if bar is not None:
            bar.show()
        only_button = getattr(self, "duplicate_btn_only_delete", None)
        if only_button is not None:
            only_button.setChecked(False)
            only_button.setText(tr("card_browser.enter_duplicate_view.text_e64b867ed1"))
        self._apply_duplicate_view_filter()

    def _exit_duplicate_view(self, *, silent: bool = False) -> None:
        was_active = bool(getattr(self, "_duplicate_view_active", False))
        self._duplicate_view_active = False
        self._duplicate_groups = []
        self._duplicate_entries_all = []
        self._duplicate_only_delete = False
        bar = getattr(self, "duplicate_bar", None)
        if bar is not None:
            bar.hide()
        if was_active or not silent:
            self.selected_entry = None
            self.selected_entry_keys.clear()
            self.selected_entry_order = []
            self.selection_anchor_key = ""
            self._apply_filters()

    def _duplicate_entry_matches_search(self, entry: ResourceBrowserEntry, search: str) -> bool:
        if not search:
            return True
        item = getattr(entry, "item", None)
        haystack = " ".join([
            str(getattr(entry, "title", "") or ""),
            str(getattr(entry, "subtitle", "") or ""),
            str(getattr(entry, "path", "") or ""),
            str(getattr(item, "name", "") or "") if item is not None else "",
            str(getattr(item, "nickname", "") or "") if item is not None else "",
            str(getattr(entry, "duplicate_sha256", "") or ""),
        ]).casefold()
        return search.casefold() in haystack

    def _apply_duplicate_view_filter(self) -> None:
        entries = list(getattr(self, "_duplicate_entries_all", []) or [])
        if bool(getattr(self, "_duplicate_only_delete", False)):
            entries = [entry for entry in entries if str(getattr(entry, "duplicate_role", "") or "") == "delete"]
        search = self.search_line.text().strip() if hasattr(self, "search_line") else ""
        if search:
            entries = [entry for entry in entries if self._duplicate_entry_matches_search(entry, search)]
        if hasattr(self, "_path_is_pending_delete"):
            entries = [entry for entry in entries if not self._path_is_pending_delete(entry.path)]
        self.filtered_entries = entries
        self._sync_selection_to_filtered()
        group_count, item_count, delete_count = duplicate_summary(list(getattr(self, "_duplicate_groups", []) or []))
        label = getattr(self, "duplicate_label", None)
        if label is not None:
            label.setText(tr("card_browser.apply_duplicate_view_filter.text_b2549787a7", value1=group_count, value2=item_count, value3=delete_count))
        count_label = getattr(self, "count_label", None)
        if count_label is not None:
            count_label.setText(tr("card_browser.folder_ops.refresh_optimistic_delete_view.text_ef89d81cfd", value1=len(entries), value2=item_count))
        if hasattr(self, "library_label"):
            self.library_label.setText(tr("card_browser.apply_duplicate_view_filter.text_304779502f"))
        self._reset_grid_scroll_on_rebuild = True
        self._rebuild_grid()
        if self.selected_entry is None:
            self._show_empty_detail()
        owner = getattr(self, "owner_window", None)
        sync = getattr(owner, "_sync_card_browser_title_toolbar", None)
        if callable(sync):
            sync()

    def _toggle_duplicate_only_delete(self) -> None:
        self._duplicate_only_delete = not bool(getattr(self, "_duplicate_only_delete", False))
        button = getattr(self, "duplicate_btn_only_delete", None)
        if button is not None:
            button.setChecked(bool(getattr(self, "_duplicate_only_delete", False)))
            button.setText(tr("card_browser.toggle_duplicate_only_delete.text_7a3727f268") if self._duplicate_only_delete else tr("card_browser.enter_duplicate_view.text_e64b867ed1"))
        self._apply_duplicate_view_filter()

    def _duplicate_group_for_entry(self, entry: ResourceBrowserEntry) -> DuplicateGroup | None:
        group_id = str(getattr(entry, "duplicate_group_id", "") or "")
        if not group_id:
            return None
        for group in list(getattr(self, "_duplicate_groups", []) or []):
            if group.group_id == group_id:
                return group
        return None

    def _set_duplicate_keep_entry(self, entry: ResourceBrowserEntry) -> None:
        group = self._duplicate_group_for_entry(entry)
        if group is None:
            return
        if set_duplicate_group_keep(self._duplicate_groups, group.group_id, _path_key(entry.path)):
            self._duplicate_entries_all = self._duplicate_entries_from_groups()
            self._apply_duplicate_view_filter()

    def _delete_suggested_duplicate_cards(self) -> None:
        entries = [
            entry
            for entry in list(getattr(self, "_duplicate_entries_all", []) or [])
            if str(getattr(entry, "duplicate_role", "") or "") == "delete" and Path(entry.path).is_file()
        ]
        if not entries:
            QMessageBox.information(self, tr("card_browser.delete_suggested_duplicate_cards.text_7010dccba3"), tr("card_browser.delete_suggested_duplicate_cards.text_f4123e857c"))
            return
        ret = QMessageBox.question(
            self,
            tr("card_browser.delete_suggested_duplicate_cards.text_7010dccba3"),
            tr("card_browser.delete_suggested_duplicate_cards.text_584644c660", value1=len(entries)),
        )
        if ret != QMessageBox.StandardButton.Yes:
            return
        self._start_delete_operation(
            [entry.path for entry in entries],
            title=tr("card_browser.delete_suggested_duplicate_cards.text_7010dccba3"),
            view_policy=OperationViewPolicy.preserve(),
        )

    def _on_duplicate_deleted_paths(self, paths: list[str]) -> None:
        if not bool(getattr(self, "_duplicate_view_active", False)):
            return
        deleted = {_path_key(path) for path in list(paths or []) if str(path or "").strip()}
        if not deleted:
            return
        new_groups: list[DuplicateGroup] = []
        for group in list(getattr(self, "_duplicate_groups", []) or []):
            items = [item for item in group.items if _path_key(item.key or item.path) not in deleted and Path(item.path).is_file()]
            if len(items) < 2:
                continue
            keep_key = group.keep_key if group.keep_key in {_path_key(item.key or item.path) for item in items} else ""
            if not keep_key:
                keep = choose_duplicate_keep_item(items)
                keep_key = keep.key if keep is not None else ""
            new_groups.append(DuplicateGroup(group.group_id, group.sha256, items, keep_key))
        self._duplicate_groups = new_groups
        self._duplicate_entries_all = self._duplicate_entries_from_groups()
        if not new_groups:
            self._apply_duplicate_view_filter()
            self._show_duplicate_status_text(tr("card_browser.on_duplicate_deleted_paths.text_da15871500"))
            return
        self._apply_duplicate_view_filter()

    def _show_duplicate_status_text(self, text: str) -> None:
        status = getattr(self, "_show_folder_operation_status", None)
        if callable(status):
            status(str(text or ""))
