from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import Slot
from PySide6.QtWidgets import QMessageBox

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_image_utils import _path_key
from ui.resource_browser_models import ResourceBrowserEntry


def _scan_progress_display_text(text: str) -> str:
    value = str(text or "").strip()
    if not value:
        return "\u51c6\u5907\u4e2d..."
    try:
        path = Path(value)
        if path.name and ("\\" in value or "/" in value):
            return path.name
    except Exception:
        pass
    return value


def _scan_progress_bar_format(text: str) -> str:
    return _scan_progress_display_text(text).replace("%", "%%")


class ResourceBrowserScanStreamMixin:

    def _set_browser_title_status(
        self,
        text: str,
        state: str = "scan",
        *,
        source: str = "browser",
        priority: int = 50,
        role: str = "",
        min_visible_ms: int = 0,
    ) -> str:
        owner = getattr(self, "owner_window", None)
        if source != "empty":
            clear_status = getattr(owner, "clear_card_browser_title_status", None)
            if callable(clear_status):
                clear_status(source="empty")
        status = getattr(owner, "set_card_browser_title_status", None)
        if callable(status):
            return status(
                str(text or ""),
                str(state or "scan"),
                source=source,
                priority=priority,
                role=role,
                min_visible_ms=min_visible_ms,
            )
        return ""

    def _clear_browser_title_status(self, source: str = "browser") -> None:
        owner = getattr(self, "owner_window", None)
        clear_status = getattr(owner, "clear_card_browser_title_status", None)
        if callable(clear_status):
            clear_status(source=source)
        sync = getattr(owner, "_sync_card_browser_title_toolbar", None)
        if callable(sync):
            sync()

    def _current_browser_folder(self) -> Path | None:
        try:
            filter_kind, filter_value = self._current_filter_data()
        except Exception:
            filter_kind, filter_value = "category", "all"
        if filter_kind == "folder":
            folder = self._folder_path_from_key(str(filter_value or ""))
            return folder if folder and folder.is_dir() else None
        roots = self._index_query_roots()
        for root in roots:
            path = Path(root)
            if path.is_dir():
                return path
        folder = Path(self.folder) if self.folder else None
        if folder is not None and folder.is_dir():
            return folder
        if self.selected_entry is not None:
            path = Path(str(getattr(self.selected_entry, "path", "") or ""))
            if path.is_file():
                return path.parent
        return None

    def _scan_root_for_folder(self, folder: str | Path) -> Path | None:
        target = Path(folder).resolve(strict=False)
        candidates = [Path(root).resolve(strict=False) for root in self._index_query_roots()]
        if self.folder:
            candidates.append(Path(self.folder).resolve(strict=False))
        best: Path | None = None
        for root in candidates:
            if not root.is_dir():
                continue
            try:
                if target == root or root in target.parents:
                    if best is None or len(str(root)) > len(str(best)):
                        best = root
            except Exception:
                continue
        return best or (target if target.is_dir() else None)

    def _build_disk_folder_tree(self, root: str | Path) -> None:
        root_path = Path(root).resolve(strict=False)
        paths: dict[str, Path] = {"": root_path}
        counts: dict[str, int] = {"": 0}
        if not root_path.is_dir():
            self._folder_paths_by_key = paths
            self._folder_counts_by_key = counts
            return
        try:
            for folder in root_path.rglob("*"):
                if not folder.is_dir():
                    continue
                if any(part.lower() == rb_cache.LOCAL_RESOURCE_CACHE_DIR for part in folder.parts):
                    continue
                key = _path_key(folder.resolve(strict=False))
                if key:
                    paths[key] = folder.resolve(strict=False)
                    counts.setdefault(key, 0)
        except Exception:
            pass
        self._folder_paths_by_key = paths
        self._folder_counts_by_key = counts

    def _begin_stream_scan_view(self, scan_root: str | Path, *, select_folder: str | Path | None = None) -> None:
        root = Path(scan_root).resolve(strict=False)
        self._stream_scan_active = True
        self._stream_scan_root = str(root)
        self._stream_scan_seen_keys = set()
        self._stream_scan_select_folder = str(Path(select_folder).resolve(strict=False)) if select_folder else str(root)
        self._stream_scan_needs_first_selection = True
        self._stream_scan_view_dirty = False
        self.report = None
        self._index_mode = True
        self._add_index_root(root)
        self.entries = []
        self.filtered_entries = []
        self.selected_entry = None
        self.selected_entry_keys.clear()
        self.selected_entry_order = []
        self.selection_anchor_key = ""
        self._category_counts = {
            "all": 0,
            "kk": 0,
            "kks": 0,
            "character": 0,
            "coordinate": 0,
            "scene": 0,
            "missing": 0,
            "available": 0,
            "not_found": 0,
        }
        self._build_disk_folder_tree(root)
        self._populate_categories()
        target_key = _path_key(self._stream_scan_select_folder)
        if target_key:
            self._set_current_filter(("folder", target_key))
        else:
            self._set_current_filter(("category", "all"))
        self._apply_filters()
        self._show_scan_progress(0, 1, "\u6b63\u5728\u626b\u63cf\u56fe\u7247...")

    def _flush_stream_scan_ui(self) -> None:
        if not getattr(self, "_stream_scan_active", False):
            return
        self._stream_scan_view_dirty = False
        try:
            current_filter = self._current_filter_data()
        except Exception:
            current_filter = ("category", "all")
        self._populate_categories()
        self._set_current_filter(current_filter)
        self._apply_filters()
        if self._stream_scan_needs_first_selection and self.filtered_entries:
            self._stream_scan_needs_first_selection = False
            self._select_entry(self.filtered_entries[0])

    def _refresh_stream_scan_sidebar_passive(self, current_filter: tuple[str, str] | None = None) -> None:
        self._stream_scan_view_dirty = False
        try:
            filter_data = current_filter or self._current_filter_data()
        except Exception:
            filter_data = ("category", "all")
        self._populate_categories()
        if isinstance(filter_data, tuple) and len(filter_data) == 2:
            self._set_current_filter((str(filter_data[0]), str(filter_data[1] or "")))

    def _increment_stream_counts(self, entry: ResourceBrowserEntry) -> None:
        self._category_counts["all"] = self._category_counts.get("all", 0) + 1
        if entry.game in {"kk", "kks"}:
            self._category_counts[entry.game] = self._category_counts.get(entry.game, 0) + 1
        if entry.file_type in {"character", "coordinate", "scene"}:
            self._category_counts[entry.file_type] = self._category_counts.get(entry.file_type, 0) + 1
        if entry.missing_count > 0:
            self._category_counts["missing"] = self._category_counts.get("missing", 0) + 1
        if entry.available_count > 0:
            self._category_counts["available"] = self._category_counts.get("available", 0) + 1
        if entry.not_found_count > 0:
            self._category_counts["not_found"] = self._category_counts.get("not_found", 0) + 1

        root = Path(self._stream_scan_root).resolve(strict=False) if self._stream_scan_root else None
        current = Path(entry.path).parent.resolve(strict=False)
        while True:
            key = "" if root is not None and current == root else _path_key(current)
            if key or root is not None:
                self._folder_paths_by_key.setdefault(key, current)
                self._folder_counts_by_key[key] = self._folder_counts_by_key.get(key, 0) + 1
            if root is not None and current == root:
                break
            parent = current.parent
            if parent == current:
                break
            if root is not None:
                try:
                    if root not in current.parents and current != root:
                        break
                except Exception:
                    break
            current = parent

    def _show_scan_progress(self, current: int, total: int, text: str = "") -> None:
        if bool(getattr(self, "_managed_embed_removing", False)):
            return
        if not hasattr(self, "scan_progress_frame"):
            return
        try:
            total = max(int(total), 1)
            current = min(max(int(current), 0), total)
            self.scan_progress_bar.setMaximum(total)
            self.scan_progress_bar.setValue(current)
            display_text = _scan_progress_display_text(text)
            self.scan_progress_bar.setFormat(_scan_progress_bar_format(display_text))
            self.scan_progress_bar.setToolTip(display_text)
            self.scan_progress_label.setText(f"\u6b63\u5728\u52a0\u8f7d {current}/{total}")
            state = "cache" if "\u7f13\u5b58" in display_text else "scan"
            self._set_browser_title_status("\u52a0\u8f7d\u8d44\u6e90", state, source="browser", priority=60)
            self.scan_progress_frame.show()
        except RuntimeError:
            return

    def _hide_scan_progress(self) -> None:
        if not hasattr(self, "scan_progress_frame"):
            return
        try:
            self.scan_progress_frame.hide()
            self._clear_browser_title_status(source="browser")
        except RuntimeError:
            return

    def _show_scan_progress_error(self, text: str) -> None:
        if not hasattr(self, "scan_progress_frame"):
            return
        try:
            self.scan_progress_frame.show()
            self.scan_progress_bar.setRange(0, 1)
            self.scan_progress_bar.setValue(0)
            self.scan_progress_bar.setFormat("\u626b\u63cf\u5931\u8d25")
            self.scan_progress_label.setText(str(text or "").strip()[:220])
            self._set_browser_title_status("\u626b\u63cf\u5931\u8d25", "error", source="browser", priority=90)
        except RuntimeError:
            return

    def _cancel_stream_scan(self) -> None:
        initial_worker = getattr(self, "_initial_load_worker", None)
        if initial_worker is not None and hasattr(initial_worker, "request_cancel"):
            try:
                initial_worker.request_cancel()
            except RuntimeError:
                pass
        worker = getattr(self, "_folder_add_worker", None)
        if worker is not None and hasattr(worker, "request_cancel"):
            try:
                worker.request_cancel()
            except RuntimeError:
                pass
        owner = getattr(self, "owner_window", None)
        owner_worker = getattr(owner, "koi_manage_worker", None)
        if owner_worker is not None and hasattr(owner_worker, "request_cancel"):
            try:
                owner_worker.request_cancel()
            except RuntimeError:
                pass
        try:
            self.scan_progress_bar.setFormat("\u6b63\u5728\u53d6\u6d88...")
            self.scan_progress_label.setText("\u6b63\u5728\u53d6\u6d88")
        except RuntimeError:
            pass

    def _refresh_current_folder(self, _checked: bool = False, *, automatic: bool = False) -> None:
        current_folder = self._current_browser_folder()
        if current_folder is None or not current_folder.is_dir():
            if not automatic:
                QMessageBox.information(self, "\u65e0\u6cd5\u5237\u65b0", "\u5f53\u524d\u6ca1\u6709\u53ef\u5237\u65b0\u7684\u6587\u4ef6\u5939\u3002")
            return
        if self._folder_add_thread is not None and self._folder_add_thread.isRunning():
            self._folder_watch_timer.start(2200)
            if not automatic:
                QMessageBox.information(self, "\u6b63\u5728\u5237\u65b0", "\u5f53\u524d\u5df2\u6709\u6587\u4ef6\u5939\u6b63\u5728\u626b\u63cf\uff0c\u8bf7\u7a0d\u540e\u518d\u5237\u65b0\u3002")
            return
        scan_root = self._scan_root_for_folder(current_folder)
        if scan_root is None or not scan_root.is_dir():
            if not automatic:
                QMessageBox.warning(self, "\u5237\u65b0\u5931\u8d25", f"\u6587\u4ef6\u5939\u4e0d\u5b58\u5728\uff1a\n{current_folder}")
            return
        self._folder_add_pending_select_folder = str(current_folder.resolve(strict=False))
        self._folder_add_refresh_mode = True
        self._folder_add_auto_refresh = bool(automatic)
        self._start_add_folder_scan(
            str(scan_root),
            title="\u5237\u65b0\u5f53\u524d\u6587\u4ef6\u5939",
            initial_label="\u51c6\u5907\u5237\u65b0\u5f53\u524d\u6587\u4ef6\u5939...",
        )

    def _watched_folder_candidates(self) -> list[str]:
        paths: list[Path] = []
        for root in self._index_query_roots():
            path = Path(root)
            if path.is_dir():
                paths.append(path)
        current = self._current_browser_folder()
        if current is not None and current.is_dir():
            paths.append(current)
        if getattr(self, "_index_mode", False):
            try:
                filter_kind, filter_value = self._current_filter_data()
            except Exception:
                filter_kind, filter_value = "", ""
            if filter_kind == "folder":
                current_key = str(filter_value or "")
                current_folder = self._folder_path_from_key(current_key)
                if current_folder.is_dir():
                    paths.append(current_folder)
                    for key, folder in list(self._folder_paths_by_key.items()):
                        in_current_tree = bool(key) and (
                            not current_key or key == current_key or key.startswith(current_key + "/")
                        )
                        if in_current_tree and Path(folder).is_dir():
                            paths.append(Path(folder))
                            if len(paths) >= 240:
                                break
        out: list[str] = []
        seen: set[str] = set()
        for path in paths:
            if any(part.lower() == rb_cache.LOCAL_RESOURCE_CACHE_DIR for part in path.parts):
                continue
            try:
                text = str(path.resolve(strict=False))
            except Exception:
                text = str(path)
            key = _path_key(text)
            if key and key not in seen:
                seen.add(key)
                out.append(text)
        return out[:260]

    def _update_folder_watcher(self) -> None:
        watcher = getattr(self, "_folder_watcher", None)
        if watcher is None:
            return
        try:
            current = set(watcher.directories())
            wanted = set(self._watched_folder_candidates())
            remove = sorted(current - wanted)
            add = sorted(path for path in wanted - current if Path(path).is_dir())
            if remove:
                watcher.removePaths(remove)
            if add:
                watcher.addPaths(add)
        except RuntimeError:
            pass

    @Slot(str)
    def _on_watched_folder_changed(self, path: str) -> None:
        if time.monotonic() < float(getattr(self, "_folder_watch_suspended_until", 0.0) or 0.0):
            return
        self._folder_watch_dirty_paths.add(str(path or ""))
        self._folder_watch_timer.start()

    def _refresh_current_folder_from_watcher(self) -> None:
        if time.monotonic() < float(getattr(self, "_folder_watch_suspended_until", 0.0) or 0.0):
            self._folder_watch_dirty_paths.clear()
            return
        self._folder_watch_dirty_paths.clear()
        self._refresh_current_folder(automatic=True)

    def _suspend_folder_watcher(self, seconds: float = 2.5) -> None:
        self._folder_watch_suspended_until = max(
            float(getattr(self, "_folder_watch_suspended_until", 0.0) or 0.0),
            time.monotonic() + float(seconds),
        )
        self._folder_watch_dirty_paths.clear()
        if hasattr(self, "_folder_watch_timer"):
            self._folder_watch_timer.stop()
