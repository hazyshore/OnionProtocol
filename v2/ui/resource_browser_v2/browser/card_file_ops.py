# 卡片浏览器卡片文件操作：协调删除、重命名、移动和索引刷新。
from __future__ import annotations


from app.i18n import tr
from pathlib import Path

from PySide6.QtCore import QByteArray, QMimeData, QObject, Qt, QThread, QTimer, QUrl, Slot
from PySide6.QtWidgets import QApplication, QDialog, QInputDialog, QMenu, QMessageBox

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_v2.browser.detail_helpers import _safe_detail_filename
from ui.resource_browser_v2.browser.image_utils import _path_key
from ui.resource_browser_v2.browser.models import ResourceBrowserEntry
from ui.resource_browser_v2.browser.moved_folder import MovedFolderCandidate, find_moved_folder_candidate
from ui.resource_browser_v2.browser.operation_dialogs import (
    BatchRenameOptionsDialog,
    BulkRenamePreviewDialog,
    DependencyReportDialog,
)
from ui.qt_lifecycle import qt_is_valid
from ui.resource_browser_v2.browser.index_sync import ResourceIndexSyncRequest, coalesce_resource_index_sync_requests
from ui.resource_browser_v2.browser.stale_index_worker import StaleResourceIndexRepairWorker
from ui.resource_browser_v2.browser.view_state import OperationViewPolicy


# 这个类块封装资源浏览器过期索引RepairUI桥接，集中维护浏览器 UI 核心的状态和回调。
class _ResourceBrowserStaleIndexRepairUiBridge(QObject):
    """Deliver stale-index repair results on the browser GUI thread."""

    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(self, page, thread: QThread) -> None:
        super().__init__(page)
        self.page = page
        self.thread = thread

    # 这个函数块负责处理完成事件或后台回调，把外部信号落到当前对象状态。
    @Slot(object)
    def on_finished(self, result: object) -> None:
        page = self.page
        if page is None or not qt_is_valid(page):
            return
        page._finish_stale_cached_folder_index_repair(result)

    # 这个函数块负责处理进度事件或后台回调，把外部信号落到当前对象状态。
    @Slot(object)
    def on_progress(self, payload: object) -> None:
        page = self.page
        if page is None or not qt_is_valid(page):
            return
        page._on_cached_index_sync_progress(payload)

    # 这个函数块负责处理线程完成事件或后台回调，把外部信号落到当前对象状态。
    @Slot()
    def on_thread_finished(self) -> None:
        page = self.page
        if page is not None and qt_is_valid(page):
            page._clear_stale_cached_folder_index_repair_refs(self.thread)
        self.deleteLater()


# 这个类块封装资源浏览器卡片文件OpsMixin，集中维护浏览器 UI 核心的状态和回调。
class ResourceBrowserCardFileOpsMixin:

    def _show_card_dependencies(self, entry: ResourceBrowserEntry) -> None:
        """Parse one card with the existing resolver and show its full report."""
        path = Path(str(getattr(entry, "path", "") or ""))
        if not path.is_file():
            QMessageBox.warning(
                self,
                tr("card_browser.dependency_dialog.title"),
                tr("card_browser.dependency_dialog.missing_file", value1=path),
            )
            return

        owner = getattr(self, "owner_window", None) or self
        try:
            app = QApplication.instance()
            if app is not None:
                QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                from core.koi_loader import (
                    analyze_card_mod_dependencies,
                    analyze_scene_mod_dependencies,
                )
                from ui.resource_browser_v2.dependency_report import dependency_report_to_text
                from ui.resource_browser_v2.shared import _paths_for_game, _selected_game

                game = str(getattr(entry, "game", "") or "").strip().lower()
                if game not in {"kk", "kks"}:
                    game = _selected_game(owner, path=str(path))
                mods, repo = _paths_for_game(owner, game)
                file_type = str(getattr(entry, "file_type", "") or "").strip().lower()
                if file_type == "scene":
                    report = analyze_scene_mod_dependencies(path, mods, repo, game=game)
                else:
                    # Character and coordinate/clothes cards share the generic card
                    # dependency extractor; it already handles UAR/ModID/plugin and
                    # MaterialEditor shader clues.
                    report = analyze_card_mod_dependencies(path, mods, repo, game=game)
                text = dependency_report_to_text(report, include_all=True)
            finally:
                if app is not None:
                    QApplication.restoreOverrideCursor()
        except Exception as exc:
            QMessageBox.warning(
                self,
                tr("card_browser.dependency_dialog.title"),
                tr("card_browser.dependency_dialog.failed", value1=exc),
            )
            return

        title = tr("card_browser.dependency_dialog.window_title", value1=path.name)
        dialog = DependencyReportDialog(title, text, self)
        dialog.exec()

    # 这个函数块负责处理移动dropped卡片到文件夹，服务浏览器网格、侧栏或详情的当前运行路径。
    @Slot(list, str, bool)
    def _move_dropped_cards_to_folder(self, paths: list[str], folder_key: str, move: bool = True) -> None:
        QTimer.singleShot(
            0,
            lambda moved_paths=list(paths or []), target_key=str(folder_key or ""), move_items=bool(move): self._perform_dropped_cards_to_folder(moved_paths, target_key, move_items),
        )

    # 这个函数块负责处理performdropped卡片到文件夹，服务浏览器网格、侧栏或详情的当前运行路径。
    def _perform_dropped_cards_to_folder(self, paths: list[str], folder_key: str, move: bool) -> None:
        target_folder = self._folder_path_from_key(str(folder_key or ""))
        entries = self._paths_to_entries(paths)
        if not entries:
            QMessageBox.information(self, tr("card_browser.perform_dropped_cards_to_folder.text_3ee34b90d3"), tr("card_browser.perform_dropped_cards_to_folder.text_01a18d3b4c"))
            return
        sources = [Path(entry.path) for entry in entries if Path(entry.path).is_file()]
        self._start_file_operation_to_folder(
            sources,
            target_folder,
            mode="move" if move else "copy",
            title=tr("card_browser.perform_dropped_cards_to_folder.text_23ec9cb1a6") if move else tr("card_browser.perform_dropped_cards_to_folder.text_d79e007169"),
        )

    # 这个函数块负责处理卡片drag路径，服务浏览器网格、侧栏或详情的当前运行路径。
    def _card_drag_paths(self, entry: ResourceBrowserEntry) -> list[str]:
        key = _path_key(entry.path)
        if key in self.selected_entry_keys and len(self.selected_entry_keys) > 1:
            return [entry.path for entry in self._selected_action_entries()]
        return [entry.path]

    # 这个函数块负责处理复制卡片路径到clipboard，服务浏览器网格、侧栏或详情的当前运行路径。
    def _copy_card_paths_to_clipboard(self, paths: list[str], *, cut: bool) -> None:
        files = [Path(path) for path in paths if Path(path).is_file()]
        if not files:
            return
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(path.resolve(strict=False))) for path in files])
        mime.setText("\n".join(str(path.resolve(strict=False)) for path in files))
        effect = 2 if cut else 1
        mime.setData(
            'application/x-qt-windows-mime;value="Preferred DropEffect"',
            QByteArray(int(effect).to_bytes(4, "little")),
        )
        QApplication.clipboard().setMimeData(mime)

    # 这个函数块负责处理删除卡片条目，服务浏览器网格、侧栏或详情的当前运行路径。
    def _delete_card_entries(self, entries: list[ResourceBrowserEntry]) -> None:
        if not entries:
            return
        ret = QMessageBox.question(
            self,
            tr("card_browser.delete_card_entries.text_97055fecc6"),
            tr("card_browser.delete_card_entries.text_90bc71f22f", value1=len(entries)),
        )
        if ret != QMessageBox.StandardButton.Yes:
            return
        paths = [entry.path for entry in entries if Path(entry.path).exists()]
        self._start_delete_operation(
            paths,
            title=tr("card_browser.delete_card_entries.text_97055fecc6"),
            view_policy=OperationViewPolicy.preserve(),
        )

    # 这个函数块负责处理重命名single卡片条目，服务浏览器网格、侧栏或详情的当前运行路径。
    def _rename_single_card_entry(self, entry: ResourceBrowserEntry) -> None:
        source = Path(entry.path)
        if not source.is_file():
            QMessageBox.warning(self, tr("card_browser.folder_ops.start_rename_operation.text_1664ff6027"), tr("card_browser.rename_single_card_entry.text_66002944d3", value1=source))
            return
        name, ok = QInputDialog.getText(self, tr("card_browser.rename_single_card_entry.text_cd39a644a5"), tr("card_browser.rename_single_card_entry.text_22f7f98e91"), text=source.name)
        if not ok:
            return
        filename, error = _safe_detail_filename(name, source.suffix)
        if error:
            QMessageBox.warning(self, tr("card_browser.folder_ops.start_rename_operation.text_1664ff6027"), error)
            return
        target = source.with_name(filename)
        if _path_key(source) != _path_key(target) and target.exists():
            QMessageBox.warning(self, tr("card_browser.folder_ops.start_rename_operation.text_1664ff6027"), tr("card_browser.rename_single_card_entry.text_484efd9c9f", value1=target))
            return
        self._start_rename_operation(
            source,
            target,
            title=tr("card_browser.rename_single_card_entry.text_cd39a644a5"),
            is_dir=False,
            select_folder=target.parent,
            view_policy=OperationViewPolicy.preserve(),
        )

    # 这个函数块负责处理bulk重命名卡片条目，服务浏览器网格、侧栏或详情的当前运行路径。
    def _bulk_rename_card_entries(self, entries: list[ResourceBrowserEntry]) -> None:
        entries = [entry for entry in entries if Path(entry.path).is_file()]
        if len(entries) < 2:
            return
        options_dialog = BatchRenameOptionsDialog(self)
        if options_dialog.exec() != QDialog.DialogCode.Accepted:
            return
        options = options_dialog.options()
        targets: list[tuple[Path, Path]] = []
        reserved: set[str] = set()
        for index, entry in enumerate(entries, 1):
            source = Path(entry.path)
            try:
                raw_name = self._bulk_rename_name_for_source(source, index, options)
            except Exception as exc:
                QMessageBox.warning(self, tr("card_browser.bulk_rename_card_entries.text_947a6a1fbf"), tr("card_browser.bulk_rename_card_entries.text_ce76bb4ee4", value1=exc))
                return
            filename, error = _safe_detail_filename(raw_name, source.suffix)
            if error:
                QMessageBox.warning(self, tr("card_browser.bulk_rename_card_entries.text_947a6a1fbf"), f"{source.name}\uff1a{error}")
                return
            target = source.with_name(filename)
            key = _path_key(target)
            if key in reserved:
                QMessageBox.warning(self, tr("card_browser.bulk_rename_card_entries.text_947a6a1fbf"), tr("card_browser.bulk_rename_card_entries.text_e7dcd307fd", value1=target.name))
                return
            reserved.add(key)
            if _path_key(source) != key and target.exists():
                QMessageBox.warning(self, tr("card_browser.bulk_rename_card_entries.text_947a6a1fbf"), tr("card_browser.rename_single_card_entry.text_484efd9c9f", value1=target))
                return
            if _path_key(source) != key or source.name != target.name:
                targets.append((source, target))
        if not targets:
            QMessageBox.information(self, tr("card_browser.show_card_context_menu.text_ee0e3d62a1"), tr("card_browser.bulk_rename_card_entries.text_f2c544f0be"))
            return
        preview = BulkRenamePreviewDialog(targets, self)
        if preview.exec() != QDialog.DialogCode.Accepted:
            return
        self._start_rename_operation(
            title=tr("card_browser.bulk_rename_card_entries.text_7152206f93"),
            select_folder=targets[0][1].parent,
            operations=[
                {"source": source, "target": target, "is_dir": False}
                for source, target in targets
            ],
            view_policy=OperationViewPolicy.preserve(),
        )

    # 这个函数块负责处理bulk重命名name用于数据源，服务浏览器网格、侧栏或详情的当前运行路径。
    def _bulk_rename_name_for_source(self, source: Path, index: int, options: dict) -> str:
        mode = str(options.get("mode") or "template")
        stem = source.stem
        if mode == "template":
            template = str(options.get("template") or "").strip()
            if not template:
                raise ValueError(tr("card_browser.bulk_rename_name_for_source.text_037dc91fb2"))
            start = int(options.get("start") or 1)
            step = int(options.get("step") or 1)
            pad = int(options.get("pad") or 0)
            number = start + (index - 1) * step
            number_text = str(number).zfill(pad) if pad > 0 else str(number)
            return template.format(n=number, number=number_text, stem=stem, name=source.name)
        if mode == "replace":
            find_text = str(options.get("find") or "")
            if not find_text:
                raise ValueError(tr("card_browser.bulk_rename_name_for_source.text_cec29b2532"))
            return stem.replace(find_text, str(options.get("replace") or ""))
        if mode == "affix":
            return f"{options.get('prefix') or ''}{stem}{options.get('suffix') or ''}"
        if mode == "case":
            case_mode = str(options.get("case") or "lower")
            if case_mode == "upper":
                return stem.upper()
            if case_mode == "title":
                return stem.title()
            return stem.lower()
        return stem

    # 这个函数块负责处理show卡片context菜单，服务浏览器网格、侧栏或详情的当前运行路径。
    @Slot(object, object)
    def _show_card_context_menu(self, entry: ResourceBrowserEntry, global_pos) -> None:
        key = _path_key(entry.path)
        if key not in self.selected_entry_keys:
            self.selection_anchor_key = key
            self._set_selected_keys({key}, current_entry=entry)
            self._show_current_selection_detail()
        entries = self._selected_action_entries()
        paths = [entry.path for entry in entries]
        menu = QMenu(self)
        menu.setObjectName("ResourceBrowserTagContextMenu")
        open_action = menu.addAction(tr("card_browser.show_card_context_menu.text_ba54ce3c46"))
        dependency_action = menu.addAction(tr("card_browser.dependency_dialog.menu"))
        dependency_action.setEnabled(
            str(getattr(entry, "file_type", "") or "").strip().lower()
            in {"character", "coordinate", "scene"}
        )
        plugin_check_action = menu.addAction(tr("card_browser.plugin_check.send"))
        plugin_check_action.setEnabled(
            bool(entries) and all(
                str(getattr(item, "file_type", "") or "").strip().lower()
                in {"character", "coordinate", "scene"}
                for item in entries
            )
        )
        rename_action = menu.addAction(tr("card_browser.folder_ops.show_folder_tree_context_menu.text_1cd80fd7a8"))
        rename_action.setEnabled(len(entries) == 1)
        bulk_rename_action = menu.addAction(tr("card_browser.show_card_context_menu.text_ee0e3d62a1"))
        bulk_rename_action.setEnabled(len(entries) > 1)
        paste_action = menu.addAction(tr("card_browser.show_card_context_menu.text_8f4252a385"))
        clipboard_reader = getattr(self, "_clipboard_paths_for_paste", None)
        clipboard_paths = clipboard_reader()[0] if callable(clipboard_reader) else []
        paste_action.setEnabled(bool(clipboard_paths))
        history_action = menu.addAction(tr("card_browser.folder_ops.show_folder_tree_context_menu.text_5995e6480c"))
        keep_duplicate_action = None
        if bool(getattr(self, "_duplicate_view_active", False)) and str(getattr(entry, "duplicate_group_id", "") or ""):
            menu.addSeparator()
            keep_duplicate_action = menu.addAction(tr("card_browser.show_card_context_menu.text_d640894983"))
            keep_duplicate_action.setEnabled(str(getattr(entry, "duplicate_role", "") or "") != "keep")
        menu.addSeparator()
        copy_action = menu.addAction(tr("card_browser.folder_ops.show_folder_tree_context_menu.text_4edd1d0087"))
        cut_action = menu.addAction(tr("card_browser.folder_ops.show_folder_tree_context_menu.text_29b653b40e"))
        delete_action = menu.addAction(tr("card_browser.folder_ops.show_folder_tree_context_menu.text_3755f56f2f"))
        action = menu.exec(global_pos)
        if action is None:
            return
        if action == open_action:
            self._open_selected_folder()
        elif action == dependency_action:
            self._show_card_dependencies(entry)
        elif action == plugin_check_action:
            self._run_send_selected_to_plugin_check_queue()
        elif action == rename_action and entries:
            self._rename_single_card_entry(entries[-1])
        elif action == bulk_rename_action:
            self._bulk_rename_card_entries(entries)
        elif action == paste_action:
            paste = getattr(self, "_paste_clipboard_to_folder", None)
            if callable(paste):
                paste(Path(entry.path).parent)
        elif action == history_action:
            self._show_operation_history_dialog()
        elif keep_duplicate_action is not None and action == keep_duplicate_action:
            setter = getattr(self, "_set_duplicate_keep_entry", None)
            if callable(setter):
                setter(entry)
        elif action == copy_action:
            self._copy_card_paths_to_clipboard(paths, cut=False)
        elif action == cut_action:
            self._copy_card_paths_to_clipboard(paths, cut=True)
        elif action == delete_action:
            self._delete_card_entries(entries)

    # 这个函数块负责处理扫描文件夹来源侧栏，服务浏览器网格、侧栏或详情的当前运行路径。
    def _scan_folder_from_sidebar(self, folder: str) -> None:
        QTimer.singleShot(0, lambda value=str(folder or ""): self._perform_scan_folder_from_sidebar(value))

    # 这个函数块负责记住管理页最近路径文件夹来源侧栏状态，供后续恢复和最近路径使用。
    def _remember_manage_recent_folder_from_sidebar(self, folder: str) -> None:
        owner = getattr(self, "owner_window", None)
        if owner is None:
            return
        try:
            from ui.resource_browser_v2.indexing.scan import _remember_manage_recent_folder
        except Exception:
            return
        try:
            _remember_manage_recent_folder(owner, folder)
        except Exception:
            pass

    # 这个函数块负责处理确认moved文件夹候选，服务浏览器网格、侧栏或详情的当前运行路径。
    def _confirm_moved_folder_candidate(self, candidate: MovedFolderCandidate) -> bool:
        percent = int(round(float(candidate.score or 0.0) * 100))
        loose_percent = int(round(float(candidate.loose_score or 0.0) * 100))
        text = (
            tr("card_browser.confirm_moved_folder_candidate.text_09e6929635", value1=candidate.old_root, value2=candidate.new_root, value3=candidate.matched_count, value4=candidate.compared_count, value5=percent, value6=candidate.loose_matched_count, value7=candidate.compared_count, value8=loose_percent)
        )
        reply = QMessageBox.question(
            self,
            tr("card_browser.confirm_moved_folder_candidate.text_eae1487d52"),
            text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        return reply == QMessageBox.StandardButton.Yes

    # 这个函数块负责处理replaceowner最近路径文件夹after移动，服务浏览器网格、侧栏或详情的当前运行路径。
    def _replace_owner_recent_folder_after_move(self, old_folder: str, new_folder: str) -> bool:
        owner = getattr(self, "owner_window", None)
        if owner is None:
            return False
        try:
            from ui.resource_browser_v2.indexing.scan import _replace_manage_recent_folder
        except Exception:
            return False
        try:
            return bool(_replace_manage_recent_folder(owner, old_folder, new_folder))
        except Exception:
            return False

    # 这个函数块负责处理declinemoved文件夹候选，服务浏览器网格、侧栏或详情的当前运行路径。
    def _decline_moved_folder_candidate(self, candidate: MovedFolderCandidate) -> None:
        declined = getattr(self, "_declined_moved_folder_candidates", None)
        if not isinstance(declined, set):
            declined = set()
            self._declined_moved_folder_candidates = declined
        decline_key = (rb_cache._folder_key(candidate.old_root), rb_cache._folder_key(candidate.new_root))
        declined.add(decline_key)

    # 这个函数块负责处理moved文件夹候选wasdeclined，服务浏览器网格、侧栏或详情的当前运行路径。
    def _moved_folder_candidate_was_declined(self, candidate: MovedFolderCandidate) -> bool:
        declined = getattr(self, "_declined_moved_folder_candidates", None)
        if not isinstance(declined, set):
            return False
        decline_key = (rb_cache._folder_key(candidate.old_root), rb_cache._folder_key(candidate.new_root))
        return decline_key in declined

    # 这个函数块负责应用moved文件夹候选结果，把后台数据转换为当前 UI 状态。
    def _apply_moved_folder_candidate(
        self,
        candidate: MovedFolderCandidate,
        *,
        recursive: bool,
        refresh_manifest: bool = True,
    ) -> bool:
        conn = getattr(self, "_index_cache_conn", None)
        if conn is None:
            return False
        if candidate is None:
            return False
        if self._moved_folder_candidate_was_declined(candidate):
            return False
        if candidate.requires_confirmation and not self._confirm_moved_folder_candidate(candidate):
            self._decline_moved_folder_candidate(candidate)
            return False
        tag_changes = 0
        index_changes = 0
        folder_meta_changes: dict[str, int] = {}
        recent_changed = False
        try:
            tag_changes = rb_cache.rename_resource_user_tag_folder(conn, candidate.old_root, candidate.new_root)
        except Exception as exc:
            self._log_cached_index_debug(f"moved folder tag migration failed: {exc}")
        try:
            index_changes = rb_cache.rename_resource_index_folder(conn, candidate.old_root, candidate.new_root)
        except Exception as exc:
            self._log_cached_index_debug(f"moved folder index migration failed: {exc}")
        migrator = getattr(self, "_migrate_folder_metadata_after_move", None)
        if callable(migrator):
            try:
                folder_meta_changes = dict(migrator(candidate.old_root, candidate.new_root) or {})
            except Exception as exc:
                self._log_cached_index_debug(f"moved folder metadata migration failed: {exc}")
        recent_changed = self._replace_owner_recent_folder_after_move(candidate.old_root, candidate.new_root)
        if tag_changes or index_changes or any(int(value or 0) for value in folder_meta_changes.values()) or recent_changed:
            replacer = getattr(self, "_replace_index_root", None)
            if callable(replacer):
                replacer(candidate.old_root, candidate.new_root)
            if refresh_manifest:
                try:
                    rb_cache.refresh_resource_index_manifest(candidate.new_root, recursive=bool(recursive), conn=conn)
                except Exception:
                    pass
            if hasattr(self, "log"):
                self.log(
                    tr("card_browser.apply_moved_folder_candidate.text_06a2256cfc", value1=index_changes, value2=tag_changes, value3=int(folder_meta_changes.get('marks') or 0))
                )
            return True
        return False

    # 这个函数块负责处理migrateexternalmoved文件夹ifconfirmed，服务浏览器网格、侧栏或详情的当前运行路径。
    def _migrate_external_moved_folder_if_confirmed(self, folder: str, *, recursive: bool) -> bool:
        conn = getattr(self, "_index_cache_conn", None)
        if conn is None:
            return False
        folder_text = str(folder or "").strip()
        if not folder_text:
            return False
        try:
            if rb_cache.count_resource_index(conn, root=folder_text) > 0:
                return False
        except Exception:
            pass
        try:
            candidate = find_moved_folder_candidate(conn, new_root=folder_text, recursive=recursive)
        except Exception as exc:
            self._log_cached_index_debug(f"moved folder detection failed: {exc} folder={folder_text}")
            return False
        if candidate is None:
            return False
        return self._apply_moved_folder_candidate(candidate, recursive=recursive)

    # 这个函数块负责处理log缓存索引debug，服务浏览器网格、侧栏或详情的当前运行路径。
    def _log_cached_index_debug(self, message: str) -> None:
        watcher_log = getattr(self, "_log_watcher_debug", None)
        if callable(watcher_log):
            watcher_log(message)
            return
        logger = getattr(getattr(self, "owner_window", None), "log", None)
        if not callable(logger):
            logger = getattr(self, "log", None)
        if callable(logger):
            try:
                logger(tr("card_browser.log_cached_index_debug.text_14863400d4", value1=message))
            except Exception:
                pass

    # 这个函数块负责处理缓存文件夹索引missreason，服务浏览器网格、侧栏或详情的当前运行路径。
    def _cached_folder_index_miss_reason(self, folder: str, *, recursive: bool) -> str:
        try:
            manifest_path = rb_cache.scan_manifest_path(folder)
        except Exception:
            manifest_path = None
        try:
            manifest = rb_cache.get_resource_index_manifest(folder)
        except Exception as exc:
            return tr("card_browser.cached_folder_index_miss_reason.text_9044d3f3f0", value1=exc, value2=manifest_path)
        if not manifest:
            return tr("card_browser.cached_folder_index_miss_reason.text_98639c4689", value1=manifest_path)
        if bool(manifest.get("dirty", False)):
            return f"manifest dirty：reason={manifest.get('dirty_reason', '')} path={manifest_path}"
        version = int(manifest.get("version", 0) or 0)
        if version != rb_cache.RESOURCE_INDEX_VERSION:
            return tr("card_browser.cached_folder_index_miss_reason.text_d757ab249c", value1=version, value2=rb_cache.RESOURCE_INDEX_VERSION)
        manifest_recursive = bool(manifest.get("recursive", True))
        if manifest_recursive != bool(recursive):
            return tr("card_browser.cached_folder_index_miss_reason.text_5408873460", value1=manifest_recursive, value2=bool(recursive))
        index_count = int(manifest.get("index_count", 0) or 0)
        if index_count <= 0:
            return tr("card_browser.cached_folder_index_miss_reason.text_b38ef4bdda", value1=index_count)
        try:
            current_signature = rb_cache.resource_index_signature(folder, recursive=bool(recursive))
        except Exception as exc:
            return tr("card_browser.cached_folder_index_miss_reason.text_3f60db8a4e", value1=exc)
        manifest_signature = str(manifest.get("signature", "") or "")
        if manifest_signature != str(current_signature or ""):
            return (
                tr("card_browser.cached_folder_index_miss_reason.text_3cc9076f15", value1=manifest_signature[:12], value2=str(current_signature or '')[:12], value3=index_count, value4=manifest_path)
            )
        return tr("card_browser.cached_folder_index_miss_reason.text_a043b7b983", value1=manifest_path, value2=index_count)

    # 这个函数块负责处理过期缓存文件夹索引is可用，服务浏览器网格、侧栏或详情的当前运行路径。
    def _stale_cached_folder_index_is_usable(self, folder: str, *, recursive: bool) -> bool:
        try:
            manifest = rb_cache.get_resource_index_manifest(folder)
        except Exception:
            return True
        if not manifest:
            return True
        version = int(manifest.get("version", 0) or 0)
        if version and version != rb_cache.RESOURCE_INDEX_VERSION:
            return False
        if "recursive" in manifest and bool(manifest.get("recursive", True)) != bool(recursive):
            return False
        return True

    # 这个函数块负责处理缓存文件夹索引打开状态，服务浏览器网格、侧栏或详情的当前运行路径。
    def _cached_folder_index_open_state(self, folder: str, *, recursive: bool) -> tuple[bool, bool, str]:
        try:
            manifest = rb_cache.get_resource_index_manifest(folder)
        except Exception as exc:
            return True, True, f"manifest read failed: {exc}"
        if not manifest:
            return True, True, "manifest missing"
        if bool(manifest.get("dirty", False)):
            return True, True, f"manifest dirty: {manifest.get('dirty_reason', '')}"
        version = int(manifest.get("version", 0) or 0)
        if version != rb_cache.RESOURCE_INDEX_VERSION:
            return False, False, f"manifest version mismatch: manifest={version} current={rb_cache.RESOURCE_INDEX_VERSION}"
        manifest_recursive = bool(manifest.get("recursive", True))
        if manifest_recursive != bool(recursive):
            return False, False, f"recursive mismatch: manifest={manifest_recursive} current={bool(recursive)}"
        index_count = int(manifest.get("index_count", 0) or 0)
        if index_count <= 0:
            return True, True, f"manifest index_count invalid: {index_count}"
        try:
            current_signature = rb_cache.resource_index_signature(folder, recursive=bool(recursive))
        except Exception as exc:
            return True, True, f"manifest signature failed: {exc}"
        manifest_signature = str(manifest.get("signature", "") or "")
        if manifest_signature != str(current_signature or ""):
            return True, True, "manifest signature mismatch"
        return True, False, "manifest is clean"

    # 这个函数块负责处理repair过期缓存文件夹索引，服务浏览器网格、侧栏或详情的当前运行路径。
    def _repair_stale_cached_folder_index(
        self,
        folder: str,
        *,
        recursive: bool,
        root: str | Path | None = None,
        previous_filter: tuple[str, object] | None = None,
        reason: str = "",
        priority: int = 50,
    ) -> None:
        if not qt_is_valid(self) or getattr(self, "_resource_browser_closing", False):
            return
        if getattr(self, "_index_cache_conn", None) is None:
            return
        target = Path(folder)
        if not target.is_dir():
            return
        root_path = Path(root).resolve(strict=False) if root else target.resolve(strict=False)
        request = ResourceIndexSyncRequest.create(
            root=root_path,
            folder=target,
            recursive=bool(recursive),
            reason=reason,
            priority=priority,
        )
        thread = getattr(self, "_stale_index_repair_thread", None)
        if thread is not None and thread.isRunning():
            self._queue_cached_index_sync_request(request, previous_filter=previous_filter)
            self._log_cached_index_debug(
                f"index sync queued: worker already running, folder={folder} root={root or folder}"
            )
            return
        self._log_cached_index_debug(
            f"index sync start: folder={folder} root={root_path} recursive={recursive} reason={reason or ''}"
        )
        self._show_stale_index_sync_status(tr("card_browser.repair_stale_cached_folder_index.text_40f5cd0386"), state="cache", priority=65, visible_ms=0)

        thread = QThread(self)
        worker = StaleResourceIndexRepairWorker(request=request)
        worker.moveToThread(thread)
        bridge = _ResourceBrowserStaleIndexRepairUiBridge(self, thread)
        self._stale_index_repair_thread = thread
        self._stale_index_repair_worker = worker
        self._stale_index_repair_bridge = bridge
        self._stale_index_repair_filter = previous_filter
        thread.started.connect(worker.run)
        worker.progress.connect(bridge.on_progress, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(bridge.on_finished, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(thread.quit)
        worker.finished.connect(worker.deleteLater)
        thread.finished.connect(bridge.on_thread_finished, Qt.ConnectionType.QueuedConnection)
        thread.finished.connect(thread.deleteLater)
        thread.start()

    # 这个函数块负责清理过期缓存文件夹索引repairrefs状态，避免旧数据影响下一次渲染。
    def _clear_stale_cached_folder_index_repair_refs(self, thread: QThread) -> None:
        try:
            if getattr(self, "_stale_index_repair_thread", None) is thread:
                self._stale_index_repair_thread = None
                self._stale_index_repair_worker = None
                self._stale_index_repair_bridge = None
                self._stale_index_repair_filter = None
        except RuntimeError:
            return
        self._start_next_cached_index_sync_if_needed()
        if getattr(self, "_stale_index_close_pending", False) and qt_is_valid(self):
            self._stale_index_close_pending = False
            QTimer.singleShot(0, self.close)

    # 这个函数块负责加入缓存索引同步请求队列，延后处理以避免阻塞滚动和渲染。
    def _queue_cached_index_sync_request(
        self,
        request: ResourceIndexSyncRequest,
        *,
        previous_filter: tuple[str, object] | None = None,
    ) -> None:
        pending = list(getattr(self, "_pending_cached_index_diff_requests", []) or [])
        payload = request.to_dict()
        payload["previous_filter"] = previous_filter
        pending.append(payload)
        raw_requests = [
            ResourceIndexSyncRequest.from_dict(dict(item))
            for item in pending
            if isinstance(item, dict)
        ]
        coalesced = coalesce_resource_index_sync_requests(raw_requests)
        previous_by_key = {
            ResourceIndexSyncRequest.from_dict(dict(item)).folder_key: item.get("previous_filter")
            for item in pending
            if isinstance(item, dict)
        }
        self._pending_cached_index_diff_requests = [
            {
                **request_item.to_dict(),
                "previous_filter": previous_by_key.get(request_item.folder_key),
            }
            for request_item in coalesced
        ]

    # 这个函数块负责启动next缓存索引同步ifneeded流程，准备线程、信号或临时状态。
    def _start_next_cached_index_sync_if_needed(self) -> None:
        if not qt_is_valid(self) or getattr(self, "_resource_browser_closing", False):
            return
        thread = getattr(self, "_stale_index_repair_thread", None)
        if thread is not None and thread.isRunning():
            return
        pending = list(getattr(self, "_pending_cached_index_diff_requests", []) or [])
        if not pending:
            return
        request_payload = dict(pending.pop(0))
        self._pending_cached_index_diff_requests = pending
        previous_filter = request_payload.pop("previous_filter", None)
        request = ResourceIndexSyncRequest.from_dict(request_payload)
        QTimer.singleShot(
            0,
            lambda req=request, current_filter=previous_filter: self._repair_stale_cached_folder_index(
                req.folder,
                root=req.root,
                recursive=req.recursive,
                previous_filter=current_filter,
                reason=req.reason,
                priority=req.priority,
            ),
        )

    # 这个函数块负责收尾过期缓存文件夹索引repair流程，释放临时状态并触发后续刷新。
    def _finish_stale_cached_folder_index_repair(self, result: object) -> None:
        if not qt_is_valid(self) or getattr(self, "_resource_browser_closing", False):
            return
        if getattr(self, "_stale_index_close_pending", False):
            self._log_cached_index_debug("stale cache repair finished while close is pending; UI refresh skipped")
            return
        if getattr(self, "_index_cache_conn", None) is None:
            return
        data = dict(result or {}) if isinstance(result, dict) else {}
        previous_filter = getattr(self, "_stale_index_repair_filter", None)
        error = str(data.get("error") or "")
        if bool(data.get("cancelled", False)):
            self._log_cached_index_debug(f"index sync cancelled: folder={data.get('folder', '')}")
            self._show_stale_index_sync_status(tr("card_browser.finish_stale_cached_folder_index_repair.text_870128091d"), state="normal", priority=55, visible_ms=1600)
            return
        if error:
            self._log_cached_index_debug(f"stale cache repair failed: folder={data.get('folder', '')} error={error}")
            self._show_stale_index_sync_status(tr("card_browser.finish_stale_cached_folder_index_repair.text_9f539fa3dd"), state="error", priority=80, visible_ms=2600)
            return
        changed = int(data.get("changed") or 0)
        refresh_view = getattr(self, "_refresh_index_view_after_diff", None)
        if changed > 0 and callable(refresh_view):
            refresh_view(previous_filter)
        self._show_stale_index_sync_status(tr("card_browser.finish_stale_cached_folder_index_repair.text_6c15764a78"), state="normal", priority=55, visible_ms=1600)
        self._log_cached_index_debug(
            "stale cache repair done: "
            f"folder={data.get('folder', '')} changed={changed} "
            f"stale={int(data.get('stale') or 0)} upserted={int(data.get('upserted') or 0)} "
            f"total={int(data.get('total') or 0)} manifest_written={bool(data.get('manifest_written'))} "
            f"metrics={data.get('metrics') or {}}"
        )

    # 这个函数块负责处理缓存索引同步进度事件或后台回调，把外部信号落到当前对象状态。
    def _on_cached_index_sync_progress(self, payload: object) -> None:
        if not qt_is_valid(self) or getattr(self, "_resource_browser_closing", False):
            return
        data = dict(payload or {}) if isinstance(payload, dict) else {}
        stage = str(data.get("stage") or "")
        if stage in {"done", "cancelled"}:
            return
        label = {
            "start": tr("card_browser.on_cached_index_sync_progress.text_8a165b924c"),
            "index": tr("card_browser.on_cached_index_sync_progress.text_d873f79cdb"),
            "disk": tr("card_browser.on_cached_index_sync_progress.text_1d200cdaac"),
            "diff": tr("card_browser.on_cached_index_sync_progress.text_4b84268182"),
            "apply": tr("card_browser.on_cached_index_sync_progress.text_f798d6a028"),
            "manifest": tr("card_browser.on_cached_index_sync_progress.text_e716de577f"),
            "parse": tr("card_browser.on_cached_index_sync_progress.text_3060dae640"),
        }.get(stage, tr("card_browser.folder_ops.run.text_c0e4692dc8"))
        current = int(data.get("current") or 0)
        total = int(data.get("total") or 0)
        suffix = f" {current}/{total}" if total > 0 else ""
        self._set_browser_title_status(f"{label}{suffix}", "cache", source="index-sync", priority=65)

    # 这个函数块负责处理show过期索引同步状态，服务浏览器网格、侧栏或详情的当前运行路径。
    def _show_stale_index_sync_status(
        self,
        text: str,
        *,
        state: str = "cache",
        priority: int = 65,
        visible_ms: int = 0,
    ) -> None:
        if not qt_is_valid(self) or getattr(self, "_resource_browser_closing", False):
            return
        source = "index-sync"
        if visible_ms <= 0:
            clear_status = getattr(self, "_clear_browser_title_status", None)
            if callable(clear_status):
                try:
                    clear_status(source=source)
                except Exception:
                    pass
        status = getattr(self, "_set_browser_title_status", None)
        if not callable(status):
            return
        try:
            token = status(
                str(text or ""),
                str(state or "cache"),
                source=source,
                priority=int(priority),
                role="background",
                min_visible_ms=max(0, int(visible_ms)),
            )
        except Exception:
            return
        self._stale_index_sync_status_token = str(token or "")
        if visible_ms > 0:
            self._schedule_stale_index_sync_status_clear(max(0, int(visible_ms)), str(token or ""))

    # 这个函数块负责安排过期索引同步状态清理延迟任务，合并短时间内的重复刷新。
    def _schedule_stale_index_sync_status_clear(self, visible_ms: int, token: str) -> None:
        if not qt_is_valid(self) or getattr(self, "_resource_browser_closing", False):
            return
        timer = QTimer(self)
        timer.setSingleShot(True)

        # 这个函数块负责清理状态状态，避免旧数据影响下一次渲染。
        def clear_status(expected_token: str = str(token or ""), current_timer: QTimer = timer) -> None:
            try:
                current_timer.deleteLater()
            except RuntimeError:
                pass
            if not qt_is_valid(self) or getattr(self, "_resource_browser_closing", False):
                return
            self._clear_stale_index_sync_status(expected_token)

        timer.timeout.connect(clear_status)
        timer.start(max(0, int(visible_ms)))

    # 这个函数块负责清理过期索引同步状态状态，避免旧数据影响下一次渲染。
    def _clear_stale_index_sync_status(self, expected_token: str = "") -> None:
        if not qt_is_valid(self) or getattr(self, "_resource_browser_closing", False):
            return
        current_token = str(getattr(self, "_stale_index_sync_status_token", "") or "")
        if str(expected_token or "") and current_token != str(expected_token or ""):
            return
        clear_status = getattr(self, "_clear_browser_title_status", None)
        if callable(clear_status):
            try:
                clear_status(source="index-sync")
            except Exception:
                pass
        self._stale_index_sync_status_token = ""

    # 这个函数块负责处理perform扫描文件夹来源侧栏，服务浏览器网格、侧栏或详情的当前运行路径。
    def _perform_scan_folder_from_sidebar(self, folder: str) -> None:
        folder = str(folder or "").strip()
        if not folder:
            return
        if not Path(folder).is_dir():
            QMessageBox.warning(self, tr("card_browser.perform_scan_folder_from_sidebar.text_f48b70154d"), tr("card_browser.perform_scan_folder_from_sidebar.text_fd0596055a"))
            return
        if self._folder_add_thread is not None and self._folder_add_thread.isRunning():
            QMessageBox.information(self, tr("card_browser.perform_scan_folder_from_sidebar.text_76fb9b9f94"), tr("card_browser.perform_scan_folder_from_sidebar.text_7f4c6369a8"))
            return
        owner = getattr(self, "owner_window", None)
        recursive_check = getattr(owner, "koi_manage_recursive_check", None)
        recursive = bool(recursive_check.isChecked()) if recursive_check is not None else True
        self._remember_manage_recent_folder_from_sidebar(folder)
        start_preflight = getattr(self, "_start_add_folder_preflight", None)
        if not callable(start_preflight):
            if self._try_activate_cached_folder_index(folder):
                sync = getattr(getattr(self, "owner_window", None), "_sync_card_browser_title_toolbar", None)
                if callable(sync):
                    sync()
                return
            self._start_add_folder_scan(folder)
            return
        try:
            from ui.resource_browser_v2.indexing.scan import _manage_scan_cache_options
            options = _manage_scan_cache_options(owner, folder, False)
            options["streaming_index"] = True
        except Exception as exc:
            QMessageBox.warning(self, tr("card_browser.perform_scan_folder_from_sidebar.text_f48b70154d"), tr("card_browser.perform_scan_folder_from_sidebar.text_6a761040e2", value1=exc))
            return
        start_preflight(folder, recursive=recursive, options=options)

    # 这个函数块负责尝试激活缓存文件夹索引流程，失败时允许上层回退到完整路径。
    def _try_activate_cached_folder_index(self, folder: str) -> bool:
        if self._index_cache_conn is None:
            self._log_cached_index_debug(tr("card_browser.try_activate_cached_folder_index.text_88b892a268", value1=folder))
            return False
        owner = getattr(self, "owner_window", None)
        recursive_check = getattr(owner, "koi_manage_recursive_check", None)
        recursive = bool(recursive_check.isChecked()) if recursive_check is not None else True
        stale_cache = False
        stale_reason = ""
        usable_cache, stale_cache, stale_reason = self._cached_folder_index_open_state(folder, recursive=recursive)
        if not usable_cache:
            self._log_cached_index_debug(f"cached index unusable: {stale_reason} folder={folder}")
            return False
        return self._activate_cached_folder_index(
            folder,
            recursive=recursive,
            stale_cache=stale_cache,
            stale_reason=stale_reason,
        )

    # 这个函数块负责处理激活缓存文件夹索引，服务浏览器网格、侧栏或详情的当前运行路径。
    def _activate_cached_folder_index(
        self,
        folder: str,
        *,
        recursive: bool,
        stale_cache: bool = False,
        stale_reason: str = "",
        total: int | None = None,
        cache_root: str | Path | None = None,
    ) -> bool:
        if self._index_cache_conn is None:
            self._log_cached_index_debug(tr("card_browser.try_activate_cached_folder_index.text_88b892a268", value1=folder))
            return False
        index_root = str(cache_root or folder or "").strip()
        select_folder = str(folder or "").strip()
        try:
            if total is not None:
                resolved_total = int(total)
            elif index_root and select_folder and self._root_key(index_root) != self._root_key(select_folder):
                resolved_total = rb_cache.count_resource_index(
                    self._index_cache_conn,
                    root=index_root,
                    folder=select_folder,
                    folder_recursive=bool(recursive),
                )
            else:
                resolved_total = rb_cache.count_resource_index(self._index_cache_conn, root=index_root)
        except Exception as exc:
            self._log_cached_index_debug(tr("card_browser.activate_cached_folder_index.text_5cb20a1c5b", value1=exc, value2=folder, value3=index_root))
            return False
        if resolved_total <= 0:
            self._log_cached_index_debug(tr("card_browser.activate_cached_folder_index.text_0bac0efd5c", value1=folder, value2=index_root))
            return False

        self._log_cached_index_debug(
            tr("card_browser.activate_cached_folder_index.text_8293af01ad", value1=folder, value2=index_root, value3=resolved_total, value4=recursive)
        )
        self._add_index_root(index_root)
        self.report = None
        self._index_mode = True
        self._index_total_count = int(resolved_total)
        self._index_loaded_count = 0
        self._index_pruned_stale_paths = False
        self._load_index_sidebars()
        self._populate_categories()
        roots = self._index_query_roots()
        if select_folder and self._root_key(index_root) != self._root_key(select_folder):
            target_key = _path_key(Path(select_folder).resolve(strict=False))
            self._folder_filter_recursive = bool(recursive)
            update_recursive_button = getattr(self, "_update_folder_filter_recursive_button", None)
            if callable(update_recursive_button):
                update_recursive_button()
        elif len(roots) > 1:
            target_key = self._root_key(Path(index_root).resolve(strict=False))
        else:
            target_key = ""
        if not self._set_current_filter(("folder", target_key)):
            self._set_current_filter(("category", "all"))
        self._apply_filters()
        self._schedule_personality_backfill()
        self._update_folder_watcher()
        try:
            previous_filter = self._current_filter_data()
        except Exception:
            previous_filter = ("folder", target_key)
        # Only run the parse-heavy full diff when the cache is genuinely stale
        # (manifest dirty or signature mismatch \u2014 i.e. external changes). A clean
        # hit was already validated by the stat-only signature walk inside
        # _cached_folder_index_open_state, so scheduling a diff here would be the
        # wasteful "empty truck" re-scan.
        if stale_cache:
            self._schedule_cached_folder_index_diff(
                select_folder or index_root,
                root=index_root,
                recursive=recursive,
                previous_filter=previous_filter,
                reason=stale_reason or "stale-cache",
            )
        if hasattr(self, "log"):
            self.log(tr("card_browser.activate_cached_folder_index.text_d05f59673c", value1=folder))
        return True

    # 这个函数块负责安排过期缓存文件夹索引repair延迟任务，合并短时间内的重复刷新。
    def _schedule_stale_cached_folder_index_repair(
        self,
        folder: str,
        *,
        recursive: bool,
        root: str | Path | None = None,
        previous_filter: tuple[str, object] | None = None,
        reason: str = "",
        priority: int = 50,
    ) -> None:
        if not qt_is_valid(self) or getattr(self, "_resource_browser_closing", False):
            return
        timer = QTimer(self)
        timer.setSingleShot(True)

        # 这个函数块负责启动repair流程，准备线程、信号或临时状态。
        def start_repair(
            value: str = str(folder),
            root_value: str = str(root or ""),
            rec: bool = bool(recursive),
            current_filter: tuple[str, object] | None = previous_filter,
            sync_reason: str = str(reason or ""),
            sync_priority: int = int(priority),
            current_timer: QTimer = timer,
        ) -> None:
            try:
                current_timer.deleteLater()
            except RuntimeError:
                pass
            if not qt_is_valid(self) or getattr(self, "_resource_browser_closing", False):
                return
            if getattr(self, "_index_cache_conn", None) is None:
                return
            self._repair_stale_cached_folder_index(
                value,
                root=root_value or None,
                recursive=rec,
                previous_filter=current_filter,
                reason=sync_reason,
                priority=sync_priority,
            )

        timer.timeout.connect(start_repair)
        timer.start(1200)

    # 这个函数块负责安排缓存文件夹索引diff延迟任务，合并短时间内的重复刷新。
    def _schedule_cached_folder_index_diff(
        self,
        folder: str,
        *,
        recursive: bool,
        root: str | Path | None = None,
        previous_filter: tuple[str, object] | None = None,
        reason: str = "",
    ) -> None:
        if not folder:
            return
        self._log_cached_index_debug(
            "cached index diff scheduled: "
            f"folder={folder} root={root or folder} recursive={recursive} reason={reason or 'verify'}"
        )
        self._schedule_stale_cached_folder_index_repair(
            folder,
            root=root,
            recursive=recursive,
            previous_filter=previous_filter,
            reason=reason,
            priority=65 if reason in {"watcher", "manual-refresh"} else 50,
        )
