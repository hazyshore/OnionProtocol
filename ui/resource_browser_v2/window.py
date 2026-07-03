# 卡片浏览器 v2 主窗口：组合旧外壳兼容入口和新的浏览器核心 mixin。
from __future__ import annotations

import ctypes
import ctypes.wintypes
import os
from collections import deque
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QRectF, QSize, Qt, QThread, QTimer
from PySide6.QtGui import QColor, QCursor, QPainter, QPainterPath, QPen, QPixmap, QRegion
from PySide6.QtWidgets import (
    QFrame,
    QFileDialog,
    QLineEdit,
    QMainWindow,
    QMenu,
    QVBoxLayout,
    QWidget,
)

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_v2.browser.actions import ResourceBrowserActionsMixin
from ui.resource_browser_v2.browser.action_host import ResourceBrowserActionHost
from ui.resource_browser_v2.browser.detail import ResourceBrowserDetailMixin
from ui.resource_browser_v2.browser.duplicates import ResourceBrowserDuplicateMixin
from ui.resource_browser_v2.browser.file_ops import ResourceBrowserFileOpsMixin
from ui.resource_browser_v2.browser.grid import ResourceBrowserGridMixin
from ui.resource_browser_v2.browser.grid_metrics import GridMetricRecorder
from ui.resource_browser_v2.browser.index import ResourceBrowserIndexMixin
from ui.resource_browser_v2.browser.layout import ResourceBrowserLayoutMixin
from ui.resource_browser_v2.browser.loading import _ResourceBrowserInitialLoadWorker
from ui.resource_browser_v2.browser.maintenance import ResourceBrowserMaintenanceMixin
from ui.resource_browser_v2.browser.models import ResourceBrowserEntry
from ui.resource_browser_v2.browser.density import (
    DEFAULT_RESOURCE_BROWSER_THUMB_DENSITY_VALUE,
    DEFAULT_RESOURCE_BROWSER_THUMB_WIDTH,
    resource_browser_thumb_density_for_value,
    resource_browser_thumb_density_tooltip,
)
from ui.resource_browser_v2.browser.scan import ResourceBrowserScanMixin
from ui.resource_browser_v2.browser.selection import ResourceBrowserSelectionMixin
from ui.resource_browser_v2.browser.sidebar import ResourceBrowserSidebarMixin
from ui.resource_browser_v2.browser.snapshot import ResourceBrowserSnapshotMixin
from ui.resource_browser_v2.browser.sort import ResourceBrowserSortMixin
from ui.resource_browser_v2.browser.style import ResourceBrowserStyleMixin
from ui.resource_browser_v2.browser.tags import ResourceBrowserTagMixin
from ui.resource_browser_v2.browser.widgets import ResourceCard
from ui.resource_browser_v2.browser.scroll_coordinator import GridScrollCoordinator
from ui.themes import theme_color


class ResourceBrowserWindowEdgeOverlay(QWidget):
    # 独立浏览器窗口的视觉圆角层：透明窗口负责留出边缘，绘制层负责抗锯齿。
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self._corner_radius = 12.0
        self._edge_width = 2.0

    def set_edge_shape(self, radius: float, edge_width: float = 2.0) -> None:
        self._corner_radius = max(0.0, float(radius))
        self._edge_width = max(0.0, float(edge_width))
        self.update()

    def _border_color(self) -> QColor:
        parent = self.parent()
        color = QColor("#2f3142")
        theme_getter = getattr(parent, "_theme", None)
        if callable(theme_getter):
            try:
                themed = QColor(theme_color(theme_getter(), "window_border"))
                if themed.isValid():
                    color = themed
            except Exception:
                pass
        return color

    def paintEvent(self, event):
        super().paintEvent(event)
        rect = self.rect()
        if self._corner_radius <= 0 or self._edge_width <= 0 or rect.width() <= 0 or rect.height() <= 0:
            return
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            radius = min(self._corner_radius, rect.width() / 2, rect.height() / 2)
            inset = self._edge_width / 2.0
            draw_rect = QRectF(rect).adjusted(inset, inset, -inset, -inset)
            path = QPainterPath()
            path.addRoundedRect(draw_rect, radius, radius)
            color = self._border_color()
            cover = QColor(color)
            if cover.alpha() > 190:
                cover.setAlpha(190)
            cover_pen = QPen(cover)
            cover_pen.setWidthF(self._edge_width)
            cover_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(cover_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)

            border_pen = QPen(color)
            border_pen.setWidthF(1.0)
            border_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(border_pen)
            painter.drawPath(path)
        finally:
            painter.end()


# 这个类块封装资源浏览器窗口，集中管理卡片浏览器 v2 的相关状态。
class ResourceBrowserWindow(
    ResourceBrowserSelectionMixin,
    ResourceBrowserActionsMixin,
    ResourceBrowserStyleMixin,
    ResourceBrowserLayoutMixin,
    ResourceBrowserDuplicateMixin,
    ResourceBrowserGridMixin,
    ResourceBrowserSortMixin,
    ResourceBrowserSnapshotMixin,
    ResourceBrowserIndexMixin,
    ResourceBrowserMaintenanceMixin,
    ResourceBrowserScanMixin,
    ResourceBrowserFileOpsMixin,
    ResourceBrowserTagMixin,
    ResourceBrowserSidebarMixin,
    ResourceBrowserDetailMixin,
    QMainWindow,
):
    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(
        self,
        *,
        report=None,
        folder: str = "",
        selected_path: str = "",
        parent=None,
        owner_window=None,
        embedded: bool = False,
    ):
        super().__init__(parent)
        self._embedded = bool(embedded)
        if self._embedded:
            self.setWindowFlags(Qt.WindowType.Widget)
            if parent is not None:
                self.setParent(parent)
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
            self.setAcceptDrops(True)
        else:
            self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowTitle("\u8d44\u6e90\u6d4f\u89c8\u5668")
        if self._embedded:
            self.setMinimumHeight(420)
        else:
            self.resize(1320, 820)
        self._resize_border_width = 7
        self._corner_radius = 12
        self._window_edge_overlay: ResourceBrowserWindowEdgeOverlay | None = None
        self.report = report
        self.folder = folder
        self.owner_window = owner_window
        self._action_host = ResourceBrowserActionHost(owner_window)
        self._pending_selected_path = selected_path
        self.selected_entry: ResourceBrowserEntry | None = None
        self.selected_entry_keys: set[str] = set()
        self.selected_entry_order: list[str] = []
        self.selection_anchor_key = ""
        self._multi_select_mode = False
        self.selected_folder_path: Path | None = None
        self.selected_folder_key: str | None = None
        self.entries: list[ResourceBrowserEntry] = []
        self.filtered_entries: list[ResourceBrowserEntry] = []
        self.cards: list[ResourceCard] = []
        self._thumb_density_value = DEFAULT_RESOURCE_BROWSER_THUMB_DENSITY_VALUE
        self.thumb_width = DEFAULT_RESOURCE_BROWSER_THUMB_WIDTH
        self._sort_key = "name"
        self._sort_descending = False
        self._folder_filter_recursive = False
        self._duplicate_view_active = False
        self._duplicate_only_delete = False
        self._duplicate_groups = []
        self._duplicate_entries_all: list[ResourceBrowserEntry] = []
        self._duplicate_source_items = []
        self._duplicate_source_entries_by_key = {}
        self._duplicate_scan_thread = None
        self._duplicate_scan_worker = None
        self._duplicate_scan_progress = None
        self._pending_delete_scope = None
        self._thumb_cache: dict[str, QPixmap] = {}
        self._persistent_thumb_miss_cache: set[str] = set()
        self._painted_thumb_failed_keys: set[str] = set()
        self._palette_cache: dict[str, list[QColor]] = {}
        self._resource_cache_base = ""
        self._resource_cache_context = None
        self._index_cache_context = None
        self._index_cache_conn = None
        self._index_mode = False
        self._index_roots: list[str] = []
        self._index_root_order: list[str] = []
        self._index_offline_roots: set[str] = set()
        self._index_total_count = 0
        self._index_loaded_count = 0
        self._index_current_query: dict[str, object] = {}
        self._index_category_counts_dirty = False
        self._index_pruned_stale_paths = False
        self._stream_scan_active = False
        self._stream_scan_root = ""
        self._stream_scan_seen_keys: set[str] = set()
        self._stream_scan_select_folder = ""
        self._stream_scan_needs_first_selection = False
        self._stream_scan_view_dirty = False
        self._resource_thumbnail_dir: Path | None = None
        self._initial_load_thread: QThread | None = None
        self._initial_load_worker: _ResourceBrowserInitialLoadWorker | None = None
        self._initial_load_bridge = None
        self._initial_load_progress = None
        self._folder_add_thread: QThread | None = None
        self._folder_add_worker = None
        self._folder_add_bridge = None
        self._folder_add_progress = None
        self._folder_add_pending_folder = ""
        self._folder_add_pending_select_folder = ""
        self._folder_add_refresh_mode = False
        self._folder_add_auto_refresh = False
        self._folder_watch_dirty_paths: set[str] = set()
        self._folder_watch_pending_paths: deque[str] = deque()
        self._folder_watch_pending_keys: set[str] = set()
        self._folder_watch_suspended_until = 0.0
        self._folder_watcher = QFileSystemWatcher(self)
        self._folder_watcher.directoryChanged.connect(self._on_watched_folder_changed)
        self._folder_watch_timer = QTimer(self)
        self._folder_watch_timer.setSingleShot(True)
        self._folder_watch_timer.setInterval(1400)
        self._folder_watch_timer.timeout.connect(self._refresh_current_folder_from_watcher)
        self._maintenance_thread: QThread | None = None
        self._maintenance_worker = None
        self._maintenance_bridge = None
        self._personality_backfill_roots: set[str] = set()
        self._stale_index_repair_thread: QThread | None = None
        self._stale_index_repair_worker = None
        self._stale_index_repair_bridge = None
        self._stale_index_repair_filter = None
        self._pending_cached_index_diff_requests: list[dict[str, object]] = []
        self._stale_index_close_pending = False
        self._resource_browser_closing = False
        self._stream_ui_update_timer = QTimer(self)
        self._stream_ui_update_timer.setSingleShot(True)
        self._stream_ui_update_timer.setInterval(140)
        self._stream_ui_update_timer.timeout.connect(self._flush_stream_scan_ui)
        cache_base = ""
        owner_paths = getattr(owner_window, "koi_paths", {}) if owner_window is not None else {}
        if isinstance(owner_paths, dict):
            cache_base = str(owner_paths.get("resource_browser_cache_dir", "") or "").strip()
        self._resource_cache_base = cache_base
        rb_cache.configure_resource_browser_cache_dir(cache_base or None)
        try:
            self._resource_cache_context = rb_cache.connect_for_folder(self.folder, cache_base=cache_base or None)
            self._resource_cache_conn = self._resource_cache_context.conn
            self._resource_thumbnail_dir = self._resource_cache_context.thumbnail_dir
        except Exception:
            self._resource_cache_conn = None
        try:
            self._index_cache_context = rb_cache.connect_resource_index()
            self._index_cache_conn = self._index_cache_context.conn
        except Exception:
            self._index_cache_conn = None
        self._resource_folder_marks: dict[str, dict[str, object]] = {}
        self._resource_favorite_folders: list[str] = []
        self._resource_recent_folders: list[str] = []
        self._thumb_queue: deque[ResourceCard] = deque()
        self._thumb_queued_keys: set[str] = set()
        self._tag_metadata = self._load_tag_metadata()
        self._migrate_loaded_tag_metadata_to_user_store()
        self.detail_tag_picker_popup: QFrame | None = None
        self.detail_tag_picker_search: QLineEdit | None = None
        self.detail_tag_picker_list: QVBoxLayout | None = None
        self._folder_paths_by_key: dict[str, Path] = {}
        self._folder_counts_by_key: dict[str, int] = {}
        self._manual_folder_paths: set[str] = set()
        self._resource_folder_marks = dict(getattr(self, "_resource_folder_marks", {}) or {})
        self._resource_favorite_folders = list(getattr(self, "_resource_favorite_folders", []) or [])
        self._resource_recent_folders = list(getattr(self, "_resource_recent_folders", []) or [])
        self._category_counts: dict[str, int] = {}
        self._updating_detail_name_edit = False
        self._grid_entries: list[ResourceBrowserEntry] = []
        self._grid_rows: list[tuple[list[tuple[ResourceBrowserEntry, QSize]], int]] = []
        self._grid_row_widgets: list[QWidget] = []
        self._grid_row_by_key: dict[str, int] = {}
        self._grid_row_pool: list[QWidget] = []
        self._grid_card_pool: list[ResourceCard] = []
        self._grid_placeholder_pool: list[QWidget] = []
        self._grid_row_height = 0
        self._grid_visible_start = -1
        self._grid_visible_end = -1
        self._grid_entry_index = 0
        self._grid_row_layout = None
        self._grid_row_width = 0
        self._grid_available_width = 0
        self._grid_spacing = 12
        self._grid_row_gap = 18
        self._index_grid_columns = 1
        self._index_grid_target_columns = resource_browser_thumb_density_for_value(
            self._thumb_density_value
        ).target_columns
        self._index_grid_card_width = 0
        self._index_grid_thumb_size_cache = QSize()
        self._resource_index_window = None
        try:
            self._index_window_cache_limit = max(
                900,
                min(12000, int(os.environ.get("ONION_RESOURCE_BROWSER_INDEX_WINDOW_CACHE", "7200") or 7200)),
            )
        except ValueError:
            self._index_window_cache_limit = 7200
        self._startup_index_diff_scheduled_roots: set[str] = set()
        self._rendering_visible_grid = False
        self._grid_metrics = GridMetricRecorder()
        self._grid_scroll_generation = 0
        self._grid_last_scroll_value = 0
        self._grid_scroll_direction = 0
        self._grid_background_block_until = 0.0
        self._grid_scroll_coordinator = GridScrollCoordinator()
        self._rebuild_timer = QTimer(self)
        self._rebuild_timer.setSingleShot(True)
        self._rebuild_timer.timeout.connect(self._rebuild_grid)
        self._visible_grid_timer = QTimer(self)
        self._visible_grid_timer.setSingleShot(True)
        self._visible_grid_timer.setInterval(16)
        self._visible_grid_timer.timeout.connect(self._render_visible_grid)
        self._detail_update_token = 0
        self._detail_update_pending_token = 0
        self._entry_detail_load_token = 0
        self._detail_loader = None
        self._detail_update_timer = QTimer(self)
        self._detail_update_timer.setSingleShot(True)
        self._detail_update_timer.setInterval(45)
        self._detail_update_timer.timeout.connect(self._flush_scheduled_selection_detail)
        self._grid_scroll_active = False
        self._grid_scroll_idle_timer = QTimer(self)
        self._grid_scroll_idle_timer.setSingleShot(True)
        self._grid_scroll_idle_timer.setInterval(180)
        self._grid_scroll_idle_timer.timeout.connect(self._finish_grid_scroll_interaction)
        self._grid_background_resume_timer = QTimer(self)
        self._grid_background_resume_timer.setSingleShot(True)
        self._grid_background_resume_timer.timeout.connect(self._run_post_scroll_background_work)
        self._index_prefetch_timer = QTimer(self)
        self._index_prefetch_timer.setSingleShot(True)
        self._index_prefetch_timer.setInterval(120)
        self._index_prefetch_timer.timeout.connect(self._prefetch_index_grid_window)
        self._grid_timer = QTimer(self)
        self._grid_timer.setInterval(0)
        self._grid_timer.timeout.connect(self._append_grid_batch)
        self._thumb_timer = QTimer(self)
        self._thumb_timer.setInterval(16)
        self._thumb_timer.timeout.connect(self._load_thumbnail_batch)
        self._pruning_missing_entries = False
        self._missing_entry_timer = QTimer(self)
        self._missing_entry_timer.setInterval(2500)
        self._missing_entry_timer.timeout.connect(self._check_missing_entries)
        self._missing_entry_timer.start()

        self._setup_ui()
        self._apply_style()
        self._update_window_mask()
        self._sync_window_edge_overlay_geometry()
        if self._embedded:
            self._install_embedded_drop_targets()
        if self.report is None and self._embedded and not self.folder:
            self.count_label.setText("\u62d6\u5165\u6587\u4ef6\u5939\u5f00\u59cb\u6d4f\u89c8")
            self._set_detail_name_text("\u7b49\u5f85\u6587\u4ef6\u5939", editable=False)
            self.detail_text.setText("\u628a\u5361\u7247\u6587\u4ef6\u5939\u62d6\u5230\u8fd9\u4e2a\u7a97\u53e3\u5373\u53ef\u81ea\u52a8\u626b\u63cf\u3002")
            self._populate_categories()
            self._apply_filters()
        else:
            self.count_label.setText("\u6b63\u5728\u52a0\u8f7d\u8d44\u6e90...")
            self._set_detail_name_text("\u6b63\u5728\u52a0\u8f7d", editable=False)
            self.detail_text.setText("\u6b63\u5728\u51c6\u5907\u6587\u4ef6\u5939\u6811\u548c\u7f29\u7565\u56fe...")
            QTimer.singleShot(30, self._start_initial_load)

    # 这个函数块负责处理激活with选择，供卡片浏览器 v2 调用链复用。
    def activate_with_selection(self, selected_path: str = "") -> None:
        self._pending_selected_path = selected_path or ""
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()
        if selected_path:
            self._select_by_path(selected_path)

    # 这个函数块负责请求UserData扫描动作，把 UI 入口转换为宿主或后台调用。
    def _request_userdata_scan(self, game: str) -> None:
        self._action_host.request_userdata_scan(game)

    # 这个函数块负责处理配置UserData文件夹，供卡片浏览器 v2 调用链复用。
    def _configured_userdata_folder(self, game: str) -> str:
        return self._action_host.configured_userdata_folder(game)

    # 这个函数块负责处理添加UserData文件夹动作，供卡片浏览器 v2 调用链复用。
    def _add_userdata_folder_action(self, menu: QMenu, game: str, label: str) -> None:
        userdata = self._configured_userdata_folder(game)
        action = menu.addAction(label)
        if userdata:
            action.setToolTip(userdata)
            action.triggered.connect(lambda _checked=False, value=game: self._request_userdata_scan(value))
            return
        action.setEnabled(False)
        action.setToolTip(f"未配置 {label} 路径，请先到软件设置里选择游戏根目录。")

    # 这个函数块负责处理最近路径文件夹路径，供卡片浏览器 v2 调用链复用。
    def _recent_folder_paths(self) -> list[str]:
        return self._action_host.recent_folders(limit=10)

    # 这个函数块负责忘记最近路径文件夹来源侧栏状态，把用户移除动作同步到缓存。
    def _forget_recent_folder_from_sidebar(self, folder: str) -> None:
        self._action_host.forget_recent_folder(folder)
        self.category_tree.viewport().update()

    # 这个函数块负责处理最近路径文件夹提示文本，供卡片浏览器 v2 调用链复用。
    def _recent_folder_tooltip_text(self) -> str:
        return "\u9009\u62e9\u6700\u8fd1\u6216\u65b0\u7684\u6587\u4ef6\u5939"

    # 这个函数块负责请求添加文件夹来源侧栏动作，把 UI 入口转换为宿主或后台调用。
    def _request_add_folder_from_sidebar(self) -> None:
        recent = self._recent_folder_paths()
        menu = QMenu(self)
        menu.setObjectName("ResourceBrowserTagContextMenu")
        title = menu.addAction("\u6700\u8fd1\u9009\u62e9\u8fc7\u7684\u8def\u5f84")
        title.setEnabled(False)
        menu.addSeparator()
        self._add_userdata_folder_action(menu, "kk", "KK UserData")
        self._add_userdata_folder_action(menu, "kks", "KKS UserData")
        menu.addSeparator()
        if recent:
            for path in recent:
                action = menu.addAction(path)
                action.triggered.connect(lambda _checked=False, value=path: self._scan_folder_from_sidebar(value))
            menu.addSeparator()
        else:
            empty = menu.addAction("\u6682\u65e0\u6700\u8fd1\u8def\u5f84")
            empty.setEnabled(False)
            menu.addSeparator()
        delete_menu = menu.addMenu("\u5220\u9664\u6700\u8fd1\u8def\u5f84")
        delete_menu.setObjectName("ResourceBrowserTagContextMenu")
        delete_menu.setEnabled(bool(recent))
        for path in recent:
            action = delete_menu.addAction(path)
            action.triggered.connect(lambda _checked=False, value=path: self._forget_recent_folder_from_sidebar(value))
        menu.addSeparator()
        browse_action = menu.addAction("\u9009\u62e9\u65b0\u6587\u4ef6\u5939...")
        browse_action.triggered.connect(self._choose_folder_from_sidebar)
        menu.exec(QCursor.pos())

    # 这个函数块负责处理choose文件夹来源侧栏，供卡片浏览器 v2 调用链复用。
    def _choose_folder_from_sidebar(self) -> None:
        recent = self._recent_folder_paths()
        start = recent[0] if recent else (self.folder or str(Path.home()))
        folder = QFileDialog.getExistingDirectory(self, "\u9009\u62e9\u5361\u7247\u6587\u4ef6\u5939", start)
        if not folder:
            return
        self._scan_folder_from_sidebar(folder)

    # 这个函数块负责处理键Press事件，供卡片浏览器 v2 调用链复用。
    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape and getattr(self, "tag_group_picker_popup", None) is not None:
            self._close_tag_group_tag_picker()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape and getattr(self, "detail_tag_picker_popup", None) is not None:
            self._close_detail_tag_picker()
            event.accept()
            return
        if event.key() == Qt.Key.Key_F5:
            self._refresh_current_folder()
            event.accept()
            return
        if event.key() == Qt.Key.Key_A and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._select_all_filtered_entries()
            event.accept()
            return
        super().keyPressEvent(event)



    # 这个函数块负责清理布局状态，避免旧数据影响下一次渲染。
    def _clear_layout(self, layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            child_layout = item.layout()
            if widget is not None:
                try:
                    widget.hide()
                except RuntimeError:
                    pass
                try:
                    widget.setParent(None)
                except RuntimeError:
                    pass
                try:
                    widget.deleteLater()
                except RuntimeError:
                    pass
            elif child_layout is not None:
                self._clear_layout(child_layout)

    # 这个函数块负责处理缩略图尺寸changed事件或后台回调，把外部信号落到当前对象状态。
    def _on_thumb_size_changed(self, value: int) -> None:
        density = resource_browser_thumb_density_for_value(int(value))
        self._thumb_density_value = density.value
        self._index_grid_target_columns = density.target_columns
        self.thumb_width = int(density.fallback_thumb_width)
        self._update_thumb_density_tooltip()
        self._rebuild_timer.start(80)
        owner = getattr(self, "owner_window", None)
        sync = getattr(owner, "_sync_card_browser_title_toolbar", None)
        if callable(sync):
            sync()

    # 这个函数块负责更新缩略图密度提示状态，避免调用方直接改多个控件。
    def _update_thumb_density_tooltip(self) -> None:
        slider = getattr(self, "thumb_slider", None)
        if slider is None:
            return
        try:
            slider.setToolTip(resource_browser_thumb_density_tooltip(getattr(self, "_thumb_density_value", 0)))
        except RuntimeError:
            pass

    # 这个函数块负责处理resize事件，供卡片浏览器 v2 调用链复用。
    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_window_mask()
        self._sync_window_edge_overlay_geometry()
        if hasattr(self, "_rebuild_timer"):
            self._rebuild_timer.start(120)
        if getattr(self, "detail_tag_picker_popup", None) is not None:
            self._position_detail_tag_picker()

    # 这个函数块负责处理change事件，供卡片浏览器 v2 调用链复用。
    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == event.Type.WindowStateChange and hasattr(self, "title_bar"):
            self.title_bar.update_window_state()
            self._update_window_mask()
            self._sync_window_edge_overlay_geometry()

    # 这个函数块负责同步独立窗口抗锯齿边缘层，避免整数窗口 mask 直接暴露锯齿。
    def _sync_window_edge_overlay_geometry(self) -> None:
        if self._embedded:
            return
        overlay = getattr(self, "_window_edge_overlay", None)
        if overlay is None:
            overlay = ResourceBrowserWindowEdgeOverlay(self)
            self._window_edge_overlay = overlay
        overlay.setGeometry(self.rect())
        radius = 0.0 if self.isMaximized() else float(getattr(self, "_corner_radius", 12))
        overlay.set_edge_shape(radius, 2.0)
        overlay.raise_()
        overlay.show()

    # 这个函数块负责更新窗口mask状态，避免调用方直接改多个控件。
    def _update_window_mask(self) -> None:
        self.clearMask()
        root = self.centralWidget()
        if root is None:
            return
        if self._embedded or self.isMaximized():
            root.clearMask()
            return
        # 顶层窗口保持透明抗锯齿；这里只裁掉贴边子控件，外层 overlay 负责视觉边缘。
        radius = float(getattr(self, "_corner_radius", 12))
        rect = root.rect()
        if radius <= 0 or rect.width() <= 0 or rect.height() <= 0:
            root.clearMask()
            return
        path = QPainterPath()
        path.addRoundedRect(QRectF(rect), radius, radius)
        root.setMask(QRegion(path.toFillPolygon().toPolygon()))

    # 这个函数块负责处理native事件，供卡片浏览器 v2 调用链复用。
    def nativeEvent(self, event_type, message):
        if os.name == "nt":
            try:
                msg = ctypes.wintypes.MSG.from_address(int(message))
                if msg.message == 0x0084 and not self.isMaximized():
                    pos = QCursor.pos()
                    rect = self.frameGeometry()
                    border = getattr(self, "_resize_border_width", 7)
                    on_left = rect.left() <= pos.x() < rect.left() + border
                    on_right = rect.right() - border < pos.x() <= rect.right()
                    on_top = rect.top() <= pos.y() < rect.top() + border
                    on_bottom = rect.bottom() - border < pos.y() <= rect.bottom()
                    if on_top and on_left:
                        return True, 13
                    if on_top and on_right:
                        return True, 14
                    if on_bottom and on_left:
                        return True, 16
                    if on_bottom and on_right:
                        return True, 17
                    if on_left:
                        return True, 10
                    if on_right:
                        return True, 11
                    if on_top:
                        return True, 12
                    if on_bottom:
                        return True, 15
            except Exception:
                pass
        return super().nativeEvent(event_type, message)

    # 这个函数块负责处理关闭事件，供卡片浏览器 v2 调用链复用。
    def closeEvent(self, event):
        try:
            thread = self._initial_load_thread
            if thread is not None and thread.isRunning():
                worker = self._initial_load_worker
                if worker is not None:
                    worker.request_cancel()
                progress = self._initial_load_progress
                if progress is not None:
                    progress.setLabelText("\u6b63\u5728\u53d6\u6d88\u6253\u5f00\uff0c\u8bf7\u7a0d\u5019...")
                elif hasattr(self, "scan_progress_label"):
                    self.scan_progress_label.setText("\u6b63\u5728\u53d6\u6d88\u6253\u5f00\uff0c\u8bf7\u7a0d\u5019...")
                event.ignore()
                return
        except RuntimeError:
            pass
        try:
            thread = self._folder_add_thread
            if thread is not None and thread.isRunning():
                worker = self._folder_add_worker
                if worker is not None and hasattr(worker, "request_cancel"):
                    worker.request_cancel()
                progress = self._folder_add_progress
                if progress is not None:
                    progress.setLabelText("\u6b63\u5728\u53d6\u6d88\u6dfb\u52a0\uff0c\u8bf7\u7a0d\u5019...")
                elif hasattr(self, "scan_progress_label"):
                    self.scan_progress_label.setText("\u6b63\u5728\u53d6\u6d88\u6dfb\u52a0\uff0c\u8bf7\u7a0d\u5019...")
                event.ignore()
                return
        except RuntimeError:
            pass
        try:
            thread = self._maintenance_thread
            if thread is not None and thread.isRunning():
                worker = self._maintenance_worker
                if worker is not None and hasattr(worker, "request_cancel"):
                    worker.request_cancel()
                if hasattr(self, "scan_progress_label"):
                    self.scan_progress_label.setText("\u6b63\u5728\u53d6\u6d88\u7ef4\u62a4\uff0c\u8bf7\u7a0d\u5019...")
                event.ignore()
                return
        except RuntimeError:
            pass
        try:
            thread = self._stale_index_repair_thread
            if thread is not None and thread.isRunning():
                self._stale_index_close_pending = True
                self._show_stale_index_sync_status(
                    "\u6b63\u5728\u540c\u6b65\u7d22\u5f15\uff0c\u7a0d\u540e\u5173\u95ed...",
                    state="cache",
                    priority=80,
                    visible_ms=0,
                )
                event.ignore()
                return
        except RuntimeError:
            pass
        self._resource_browser_closing = True
        try:
            if hasattr(self, "_missing_entry_timer"):
                self._missing_entry_timer.stop()
        except Exception:
            pass
        try:
            if hasattr(self, "_folder_watch_timer"):
                self._folder_watch_timer.stop()
            if hasattr(self, "_folder_watcher"):
                watched = self._folder_watcher.directories()
                if watched:
                    self._folder_watcher.removePaths(watched)
        except Exception:
            pass
        try:
            shutdown_painted_thumbs = getattr(self, "_shutdown_thumbnail_service", None)
            if callable(shutdown_painted_thumbs):
                shutdown_painted_thumbs()
        except Exception:
            pass
        try:
            shutdown_detail_loader = getattr(self, "_shutdown_detail_loader", None)
            if callable(shutdown_detail_loader):
                shutdown_detail_loader()
        except Exception:
            pass
        try:
            if self._resource_cache_conn is not None:
                self._resource_cache_conn.close()
                self._resource_cache_conn = None
        except Exception:
            pass
        try:
            if self._index_cache_conn is not None:
                self._index_cache_conn.close()
                self._index_cache_conn = None
        except Exception:
            pass
        super().closeEvent(event)


# 这个函数块负责处理打开资源浏览器窗口，供卡片浏览器 v2 调用链复用。
def open_resource_browser_window(parent, *, report=None, folder: str = "", selected_path: str = "") -> ResourceBrowserWindow:
    window = ResourceBrowserWindow(report=report, folder=folder, selected_path=selected_path, parent=None, owner_window=parent)
    window.setWindowFlag(Qt.WindowType.Window, True)
    window.activate_with_selection(selected_path)
    return window
