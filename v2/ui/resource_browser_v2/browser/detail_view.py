# 卡片浏览器详情视图：构建资源详情面板的具体 Qt 控件。
from __future__ import annotations


from app.i18n import tr
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QLabel, QMessageBox

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_v2.browser.detail_helpers import (
    _open_path_parent_in_explorer,
    _select_path_in_explorer,
    _select_path_in_explorer_fallback,
)
from ui.resource_browser_v2.browser.detail_loader import DetailLoadRequest, DetailLoadResult, ResourceDetailLoader
from ui.resource_browser_v2.browser.image_utils import (
    _detail_info_html,
    _format_bytes,
    _format_mtime,
    _hex_to_color,
    _path_key,
    _resource_type_text,
)
from ui.themes import default_theme, theme_color
from ui.resource_browser_v2.browser.models import ResourceBrowserEntry


# 这个类块封装资源浏览器详情视图Mixin，集中维护浏览器 UI 核心的状态和回调。
class ResourceBrowserDetailViewMixin:
    # 这个函数块负责懒加载详情后台worker，避免单选点击时在主线程读大图。
    def _detail_loader_instance(self) -> ResourceDetailLoader:
        loader = getattr(self, "_detail_loader", None)
        if not isinstance(loader, ResourceDetailLoader):
            loader = ResourceDetailLoader(self)
            loader.ready.connect(self._apply_loaded_entry_detail)
            self._detail_loader = loader
        return loader

    # 这个函数块负责关闭详情后台worker，窗口关闭时不再回调已销毁控件。
    def _shutdown_detail_loader(self) -> None:
        loader = getattr(self, "_detail_loader", None)
        if isinstance(loader, ResourceDetailLoader):
            loader.shutdown()
        self._detail_loader = None

    # 这个函数块负责合并连续点击产生的详情刷新请求，只让最后一次选择进入预览解码。
    def _schedule_current_selection_detail(self) -> None:
        token = int(getattr(self, "_detail_update_token", 0) or 0) + 1
        self._detail_update_token = token
        self._detail_update_pending_token = token
        timer = getattr(self, "_detail_update_timer", None)
        if timer is None or not callable(getattr(timer, "start", None)):
            self._show_current_selection_detail()
            return
        try:
            timer.start()
        except RuntimeError:
            return

    # 这个函数块负责执行被合并后的详情刷新，并丢弃已经过期的点击请求。
    def _flush_scheduled_selection_detail(self) -> None:
        if getattr(self, "_resource_browser_closing", False):
            return
        token = int(getattr(self, "_detail_update_pending_token", 0) or 0)
        if token != int(getattr(self, "_detail_update_token", 0) or 0):
            return
        self._show_current_selection_detail()

    # 这个函数块负责设置详情preview尺寸用于条目状态，确保相关控件和缓存同步变化。
    def _set_detail_preview_size_for_entry(self, entry: ResourceBrowserEntry | None = None) -> None:
        file_type = str(getattr(entry, "file_type", "") or "").strip().lower() if entry is not None else ""
        if file_type == "scene":
            self.detail_preview.setFixedSize(216, 122)
            return
        self.detail_preview.setFixedSize(216, 302)

    # 这个函数块负责处理详情infothemehtml，服务浏览器网格、侧栏或详情的当前运行路径。
    def _detail_info_theme_html(self, rows: list[tuple[str, str]]) -> str:
        theme_getter = getattr(self, "_theme", None)
        theme = theme_getter() if callable(theme_getter) else default_theme()
        return _detail_info_html(
            rows,
            heading_color=theme_color(theme, "text_soft"),
            label_color=theme_color(theme, "text"),
            value_color=theme_color(theme, "text_value"),
        )

    # 这个函数块负责处理show空结果详情，服务浏览器网格、侧栏或详情的当前运行路径。
    def _show_empty_detail(self) -> None:
        self._cancel_entry_detail_load()
        self._close_detail_tag_picker()
        self._set_detail_mode(folder=False)
        self._set_detail_preview_size_for_entry(None)
        self.selected_folder_path = None
        self.selected_folder_key = None
        self.detail_preview.setPixmap(QPixmap())
        self.detail_preview.setText(tr("card_browser.show_empty_detail.text_291a5c63e6"))
        self.detail_palette.set_colors([])
        self._set_detail_tag_panel_visible(False)
        self._set_detail_name_text("-", editable=False)
        self.detail_multi_panel.setVisible(False)
        self.detail_text.setVisible(True)
        self.detail_text.setText("")
        if hasattr(self, "_update_action_toolbar_state"):
            self._update_action_toolbar_state()

    # 这个函数块负责处理show当前选择详情，服务浏览器网格、侧栏或详情的当前运行路径。
    def _show_current_selection_detail(self) -> None:
        if getattr(self, "_index_mode", False) and len(getattr(self, "selected_entry_keys", set()) or set()) > 200:
            self._show_large_index_selection_detail(len(self.selected_entry_keys))
            return
        entries = self._selected_entries()
        if len(entries) > 1:
            self._show_multi_selection_detail(entries)
        elif self.selected_entry is not None:
            self._show_entry_detail(self.selected_entry)
        else:
            self._show_empty_detail()

    # 这个函数块负责处理showlarge索引选择详情，服务浏览器网格、侧栏或详情的当前运行路径。
    def _show_large_index_selection_detail(self, count: int) -> None:
        self._cancel_entry_detail_load()
        self._set_detail_mode(folder=False)
        self.btn_open.setVisible(False)
        self.selected_folder_path = None
        self.selected_folder_key = None
        self.detail_preview.clear_stack()
        self.detail_preview.setPixmap(QPixmap())
        self.detail_preview.setText(tr("card_browser.show_large_index_selection_detail.text_0ad7675536"))
        self.detail_palette.set_colors([])
        self._set_detail_name_text(tr("card_browser.show_large_index_selection_detail.text_7d51d3e12f", value1=int(count)), editable=False)
        self._set_detail_tag_panel_visible(False)
        self.detail_text.setVisible(False)
        self.detail_multi_panel.setVisible(True)
        self._populate_multi_detail_rows([
            (tr("card_browser.show_large_index_selection_detail.text_c7160f8730"), str(int(count))),
        ])
        self.detail_text.setText("")
        if hasattr(self, "_update_action_toolbar_state"):
            self._update_action_toolbar_state()

    # 这个函数块负责处理showmulti选择详情，服务浏览器网格、侧栏或详情的当前运行路径。
    def _show_multi_selection_detail(self, entries: list[ResourceBrowserEntry]) -> None:
        self._cancel_entry_detail_load()
        self._set_detail_mode(folder=False)
        self.btn_open.setVisible(False)
        self.selected_folder_path = None
        self.selected_folder_key = None
        paths = [entry.path for entry in entries]
        file_types = [str(getattr(entry, "file_type", "") or "") for entry in entries]
        if hasattr(self.detail_preview, "set_stack_entries"):
            self.detail_preview.set_stack_entries(paths, len(entries), file_types=file_types)
        self.detail_palette.set_colors([])
        total_size = 0
        for entry in entries:
            try:
                total_size += Path(entry.path).stat().st_size
            except Exception:
                pass
        multi_rows = [
            (tr("card_browser.show_multi_selection_detail.text_b498db17f2"), _format_bytes(total_size)),
        ]
        self._set_detail_name_text(tr("card_browser.show_large_index_selection_detail.text_7d51d3e12f", value1=len(entries)), editable=False)
        self._set_detail_tag_panel_visible(True)
        self._update_detail_tags(entries)
        self.detail_text.setVisible(False)
        self.detail_multi_panel.setVisible(True)
        self._populate_multi_detail_rows(multi_rows)
        self.detail_text.setText("")
        if hasattr(self, "_update_action_toolbar_state"):
            self._update_action_toolbar_state()

    # 这个函数块负责处理populatemulti详情行，服务浏览器网格、侧栏或详情的当前运行路径。
    def _populate_multi_detail_rows(self, rows: list[tuple[str, str]]) -> None:
        self._clear_layout(self.detail_multi_layout)
        title = QLabel(tr("card_browser.populate_multi_detail_rows.text_b122f813d5"))
        title.setObjectName("ResourceBrowserDetailSection")
        self.detail_multi_layout.addWidget(title, 0, 0, 1, 2)
        for row, (label, value) in enumerate(rows, start=1):
            key = QLabel(label)
            key.setObjectName("ResourceBrowserDetailKey")
            key.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            self.detail_multi_layout.addWidget(key, row, 0)

            val = QLabel(value)
            val.setObjectName("ResourceBrowserDetailValue")
            val.setWordWrap(True)
            val.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)
            self.detail_multi_layout.addWidget(val, row, 1)

    # 这个函数块负责设置详情mode状态，确保相关控件和缓存同步变化。
    def _set_detail_mode(self, *, folder: bool) -> None:
        self.detail_preview.setVisible(not folder)
        self.detail_palette.setVisible(not folder)
        self.btn_open.setVisible(True)
        self._set_detail_tag_panel_visible(False)
        self.btn_open.setText(tr("card_browser.folder_ops.show_folder_tree_context_menu.text_3120403417"))
        self.detail_title.setStyleSheet("")
        self.detail_multi_panel.setVisible(False)
        self.detail_text.setVisible(True)

    # 这个函数块负责处理show文件夹详情，服务浏览器网格、侧栏或详情的当前运行路径。
    def _show_folder_detail(self, folder_key: str, entries: list[ResourceBrowserEntry]) -> None:
        self._cancel_entry_detail_load()
        self._close_detail_tag_picker()
        self.selected_entry = None
        self.selected_entry_keys.clear()
        self.selected_entry_order = []
        self.selection_anchor_key = ""
        for card in self.cards:
            card.set_selected(False)
        self._set_detail_mode(folder=True)
        folder_path = self._folder_path_from_key(folder_key)
        self.selected_folder_path = folder_path
        self.selected_folder_key = folder_key
        remember_recent = getattr(self, "_remember_recent_folder", None)
        if callable(remember_recent) and folder_path:
            remember_recent(folder_path)
        title = folder_path.name if str(folder_path) else tr("card_browser.show_folder_detail.text_46ecac2910")
        if not title and self.folder:
            title = Path(self.folder).name or tr("card_browser.show_folder_detail.text_46ecac2910")
        total_size = 0
        if not getattr(self, "_index_mode", False):
            for entry in entries:
                try:
                    total_size += Path(entry.path).stat().st_size
                except Exception:
                    pass
        is_root = bool(getattr(self, "_is_folder_tree_root_key", lambda _key: not bool(_key))(folder_key))
        self._set_detail_name_text(title, editable=bool(folder_key) and not is_root, folder=True)
        self.detail_palette.set_colors([])
        entry_count = max(0, int(getattr(self, "_index_total_count", 0) or 0)) if getattr(self, "_index_mode", False) else len(entries)
        rows = [
            (tr("card_browser.show_folder_detail.text_6aadb2e37a"), str(entry_count)),
        ]
        if not getattr(self, "_index_mode", False):
            rows.append((tr("card_browser.show_multi_selection_detail.text_b498db17f2"), _format_bytes(total_size)))
        rows.append((tr("card_browser.show_folder_detail.text_e92f489432"), _format_mtime(folder_path)))
        self.detail_text.setText(self._detail_info_theme_html(rows))
        if hasattr(self, "_update_action_toolbar_state"):
            self._update_action_toolbar_state()

    # 这个函数块负责选择条目目标，统一维护选择集合和视觉状态。
    def _select_entry(self, entry: ResourceBrowserEntry) -> None:
        key = _path_key(entry.path)
        self.selection_anchor_key = key
        self._set_selected_keys({key}, current_entry=entry)
        self._show_entry_detail(entry)

    # 这个函数块负责生成详情加载token，连续点击时只有最新token允许回填UI。
    def _next_entry_detail_load_token(self) -> int:
        token = int(getattr(self, "_entry_detail_load_token", 0) or 0) + 1
        self._entry_detail_load_token = token
        return token

    # 这个函数块负责取消当前单选详情慢任务，避免空详情或多选详情被旧结果覆盖。
    def _cancel_entry_detail_load(self) -> None:
        self._next_entry_detail_load_token()
        loader = getattr(self, "_detail_loader", None)
        if isinstance(loader, ResourceDetailLoader):
            loader.cancel()

    # 这个函数块负责把缓存中的调色盘转换为控件可绘制的颜色，不触碰图片文件。
    def _cached_entry_palette_colors(self, entry: ResourceBrowserEntry) -> list:
        palette_key = _path_key(entry.path)
        colors = self._palette_cache.get(palette_key)
        if colors is not None:
            return colors
        if entry.palette_hex:
            colors = [color for color in (_hex_to_color(value) for value in entry.palette_hex) if color.isValid()]
            self._palette_cache[palette_key] = colors
            return colors
        return []

    # 这个函数块负责构建基础信息HTML，初始点击和后台回填共用同一套文案。
    def _set_entry_detail_info_rows(
        self,
        entry: ResourceBrowserEntry,
        *,
        image_size: str = "",
        file_size: int | None = None,
        modified_text: str = "",
    ) -> None:
        resource_type = _resource_type_text(entry)
        entry.cached_resource_type = resource_type
        size_text = image_size or entry.image_size or "-"
        file_size_text = _format_bytes(int(file_size)) if file_size is not None else "-"
        mtime_text = modified_text or "-"
        self.detail_text.setText(self._detail_info_theme_html([
            (tr("card_browser.set_entry_detail_info_rows.text_e4e46c7235"), resource_type),
            (tr("card_browser.set_entry_detail_info_rows.text_94a6711f24"), size_text),
            (tr("card_browser.set_entry_detail_info_rows.text_2ad8b0b96f"), file_size_text),
            (tr("card_browser.set_entry_detail_info_rows.text_f1ec63ea51"), mtime_text),
        ]))

    # 这个函数块负责处理show条目详情，服务浏览器网格、侧栏或详情的当前运行路径。
    def _show_entry_detail(self, entry: ResourceBrowserEntry) -> None:
        token = self._next_entry_detail_load_token()
        self._set_detail_mode(folder=False)
        self._set_detail_preview_size_for_entry(entry)
        self.selected_entry = entry
        self.selected_folder_path = None
        self.selected_folder_key = None
        self.detail_preview.setPixmap(QPixmap())
        self.detail_preview.setText(tr("card_browser.show_entry_detail.text_ebb36ae2ca"))
        self._set_detail_name_text(self._detail_filename_text(entry), editable=True)
        self._set_detail_tag_panel_visible(True)
        self._update_detail_tags(entry)
        self.detail_palette.set_colors(self._cached_entry_palette_colors(entry))
        self._set_entry_detail_info_rows(entry)
        if hasattr(self, "_update_action_toolbar_state"):
            self._update_action_toolbar_state()

        preview_bg = self._preview_background_color() if hasattr(self, "_preview_background_color") else None
        self._detail_loader_instance().request(DetailLoadRequest(
            token=token,
            path=str(entry.path),
            width=self.detail_preview.width(),
            height=self.detail_preview.height(),
            background_color=str(preview_bg or "#1f2029"),
            palette_hex=tuple(entry.palette_hex or ()),
            image_size=str(entry.image_size or ""),
        ))

    # 这个函数块负责回填后台详情结果，严格校验token和路径以保护快速点击场景。
    def _apply_loaded_entry_detail(self, result: DetailLoadResult) -> None:
        if getattr(self, "_resource_browser_closing", False):
            return
        if int(getattr(result, "token", 0) or 0) != int(getattr(self, "_entry_detail_load_token", 0) or 0):
            return
        entry = getattr(self, "selected_entry", None)
        if entry is None or _path_key(getattr(entry, "path", "")) != _path_key(getattr(result, "path", "")):
            return
        image = getattr(result, "image", None)
        if image is None or image.isNull():
            self.detail_preview.setPixmap(QPixmap())
            self.detail_preview.setText(tr("card_browser.apply_loaded_entry_detail.text_6fd0592e68"))
        else:
            self.detail_preview.setText("")
            self.detail_preview.setPixmap(QPixmap.fromImage(image))
        entry.image_size = str(getattr(result, "image_size", "") or entry.image_size or "")
        palette_hex = [str(value) for value in getattr(result, "palette_hex", ()) if str(value or "").strip()]
        if palette_hex:
            entry.palette_hex = palette_hex
            colors = [color for color in (_hex_to_color(value) for value in palette_hex) if color.isValid()]
            self._palette_cache[_path_key(entry.path)] = colors
            self.detail_palette.set_colors(colors)
        self._set_entry_detail_info_rows(
            entry,
            image_size=entry.image_size,
            file_size=int(getattr(result, "file_size", 0) or 0),
            modified_text=str(getattr(result, "modified_text", "") or _format_mtime(Path(entry.path))),
        )
        if self._resource_cache_conn is not None:
            try:
                rb_cache.put_file_record(
                    self._resource_cache_conn,
                    entry.path,
                    width=entry.image_width,
                    height=entry.image_height,
                    image_size=entry.image_size,
                    palette=entry.palette_hex,
                    resource_type=entry.cached_resource_type,
                )
            except Exception:
                pass

    # 这个函数块负责处理打开已选文件夹，服务浏览器网格、侧栏或详情的当前运行路径。
    def _open_selected_folder(self) -> None:
        path = Path(self.selected_entry.path) if self.selected_entry is not None else self.selected_folder_path
        if path is None:
            return
        if path.exists() and path.is_file():
            if _select_path_in_explorer(path):
                return
            native = str(path.resolve(strict=False))
            if _select_path_in_explorer_fallback(path):
                return
            if _open_path_parent_in_explorer(path):
                return
            QMessageBox.warning(self, tr("card_browser.open_selected_folder.text_6cfc43eedd"), tr("card_browser.open_selected_folder.text_0cb435409a", value1=native))
        elif path.exists():
            if _open_path_parent_in_explorer(path):
                return
            QMessageBox.warning(self, tr("card_browser.open_selected_folder.text_6cfc43eedd"), tr("card_browser.folder_ops.open_folder_from_tree.text_c274eb0c7b", value1=path))
        else:
            QMessageBox.warning(self, tr("card_browser.open_selected_folder.text_6cfc43eedd"), tr("card_browser.open_selected_folder.text_c311fefb89", value1=path))

    # 这个函数块负责处理send已选到分享队列，服务浏览器网格、侧栏或详情的当前运行路径。
    def _send_selected_to_share_queue(self) -> None:
        entries = self._selected_entries()
        if not entries and self.selected_entry is not None:
            entries = [self.selected_entry]
        if not entries:
            QMessageBox.information(self, tr("card_browser.organize_current_manage_folder.text_ab3656a956"), tr("card_browser.send_selected_to_share_queue.text_46b8c10b4c"))
            return

        owner = self.owner_window
        if owner is None:
            QMessageBox.warning(self, tr("card_browser.send_card_paths_to_share_center.text_e767d34c78"), tr("card_browser.send_selected_to_share_queue.text_7cc26daee1"))
            return

        try:
            from ui.pages.koi_share_page import add_cards_to_share_queue
        except Exception as exc:
            QMessageBox.warning(self, tr("card_browser.send_card_paths_to_share_center.text_e767d34c78"), tr("card_browser.send_selected_to_share_queue.text_e2b3e98219", value1=exc))
            return

        paths = [entry.path for entry in entries]
        card_metadata: dict[str, dict[str, object]] = {}
        for entry in entries:
            metadata = {
                "game": str(entry.game or "").strip().lower(),
                "file_type": str(entry.file_type or "").strip().lower(),
            }
            path = str(Path(entry.path))
            card_metadata[path] = metadata
            card_metadata[path.lower()] = metadata
            card_metadata[Path(path).name] = metadata

        accepted, rejected = add_cards_to_share_queue(
            owner,
            paths,
            source_label=tr("card_browser.send_selected_to_share_queue.text_4a28c95496"),
            card_metadata=card_metadata,
        )
        if accepted and hasattr(owner, "switch_page"):
            owner.switch_page(4)
        if accepted:
            if rejected:
                QMessageBox.information(self, tr("card_browser.send_card_paths_to_share_center.text_afb62932a7"), tr("card_browser.send_selected_to_share_queue.text_db10d7ccb5", value1=len(accepted), value2=len(rejected)))
            else:
                QMessageBox.information(self, tr("card_browser.send_card_paths_to_share_center.text_afb62932a7"), tr("card_browser.send_selected_to_share_queue.text_dc7ed63a70", value1=len(accepted)))
            return

        message = tr("card_browser.send_card_paths_to_share_center.text_21a4205f59")
        if rejected:
            message += "\n\n" + "\n".join(rejected[:12])
        QMessageBox.information(self, tr("card_browser.send_card_paths_to_share_center.text_1701af83bd"), message)
