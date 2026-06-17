from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QThread, QTimer, Qt, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QMessageBox,
    QProgressDialog,
    QSizePolicy,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from core.koi_tools import build_character_smart_preview, character_smart_preview_report_to_text, detect_card
from ui.pages.koi_card_manage_preview import _load_manage_preview_now
from ui.pages.koi_card_manage_context import (
    _paths_for_game,
    _selected_game,
    update_manage_organize_button_state,
)
from ui.pages.koi_card_manage_table import (
    _COLUMNS,
    _FILE_COLUMN,
    _PERSONALITY_COLUMN,
    _DEPENDENCY_COLUMNS,
    _STATUS_COLUMN,
    _COMPACT_DEPENDENCY_COLUMN_WIDTH,
    _FILE_COLUMN_WIDTH,
    _NAME_COLUMN_WIDTH,
    _NICKNAME_COLUMN_WIDTH,
    _PERSONALITY_COLUMN_WIDTH,
    _STATUS_COLUMN_WIDTH,
    _DEFAULT_ROW_HEIGHT,
)
from ui.pages.koi_card_browser_action_context import selected_card_path as _selected_manage_card_path
from ui.pages.koi_card_manage_selection import (
    clear_manage_table_selection,
    on_manage_table_selection_changed,
    send_selected_scene_to_scene_tool,
    update_manage_selection_state,
    update_manage_send_scene_button_state,
)
from ui.pages.koi_card_manage_browser_embed import (
    setup_manage_resource_browser_host,
    _remove_manage_embedded_resource_browser,
    _show_manage_resource_browser_placeholder,
    _sync_manage_visible_filter_to_resource_browser,
    _on_manage_visible_filter_changed,
    _refresh_manage_embedded_resource_browser,
)
from ui.pages.koi_card_manage_scan import (
    _activate_recent_manage_folder,
    _forget_manage_recent_folder,
    _refresh_manage_recent_folder_combo,
    _scan_manage_dropped_folder,
    choose_game_userdata_folder,
    choose_manage_folder,
    scan_manage_folder,
)
from ui.pages.koi_card_manage_actions import (
    check_selected_card_mods,
    copy_available_mods_from_manage,
    export_manage_batch_report,
    log_selected_card_detail,
    open_manage_resource_browser,
    open_selected_card_folder,
    open_selected_card_in_editor,
    send_selected_cards_to_editor_queue,
    import_selected_cards_to_game,
    rename_selected_cards_by_card_name,
    send_selected_cards_to_share_center,
)
from ui.pages.koi_card_manage_organize_command import organize_current_manage_folder
from ui.floating_scrollbars import FloatingScrollBars
from ui.preview_dock_editor import get_or_create_preview_dock_editor_window
from ui.dialogs import configure_total_progress_dialog, fix_progress_dialog_width


_TYPE_COLUMN_WIDTH = 60


class _ManageFolderComboBox(QComboBox):
    def eventFilter(self, source, event) -> bool:
        if source is self.lineEdit() and self.count() > 0:
            if event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
                self.showPopup()
                return True
        return super().eventFilter(source, event)

    def text(self) -> str:
        return self.currentText()

    def setText(self, text: str) -> None:
        value = str(text or "")
        index = self.findText(value)
        if index >= 0:
            self.setCurrentIndex(index)
        elif self.lineEdit() is not None:
            self.lineEdit().setText(value)

    def mousePressEvent(self, event) -> None:
        super().mousePressEvent(event)
        if event.button() == Qt.MouseButton.LeftButton and self.count() > 0:
            self.showPopup()


class _ManageFolderDropFilter(QObject):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner

    def _folder_from_event(self, event) -> str:
        mime = event.mimeData() if event is not None else None
        if mime is None or not mime.hasUrls():
            return ""
        for url in mime.urls():
            path = url.toLocalFile()
            if path and Path(path).is_dir():
                return path
        return ""

    def eventFilter(self, source, event) -> bool:
        event_type = event.type()
        if event_type in (QEvent.Type.DragEnter, QEvent.Type.DragMove):
            if self._folder_from_event(event):
                event.acceptProposedAction()
                return True
        if event_type == QEvent.Type.Drop:
            folder = self._folder_from_event(event)
            if folder:
                _scan_manage_dropped_folder(self.owner, folder)
                event.acceptProposedAction()
                return True
        return super().eventFilter(source, event)


class _SmartOneKeyPreviewWorker(QObject):
    """Build the one-click zipmod approximate preview off the GUI thread.

    The worker only calls pure parsing/export helpers.  All widget updates are
    performed by _SmartOneKeyPreviewUiBridge on the main thread.
    """

    status = Signal(str)
    finished = Signal(object, str, str)
    failed = Signal(str)

    def __init__(self, card_path: str, game: str, mods: str, repo: str, game_root: str, output_dir: str):
        super().__init__()
        self.card_path = card_path
        self.game = game
        self.mods = mods
        self.repo = repo
        self.game_root = game_root
        self.output_dir = output_dir

    @Slot()
    def run(self):
        try:
            self.status.emit("正在分析角色卡依赖与本地 zipmod...")
            report = build_character_smart_preview(
                self.card_path,
                self.mods,
                self.repo,
                self.output_dir,
                game_root=self.game_root,
                game=self.game,
                max_components=24,
                export_glb=True,
            )
            self.status.emit("正在整理预览报告...")
            self.finished.emit(report, self.card_path, self.game)
        except Exception as exc:  # pragma: no cover - UI safety net
            self.failed.emit(str(exc))


class _SmartOneKeyPreviewUiBridge(QObject):
    def __init__(self, page, progress: QProgressDialog, thread: QThread):
        super().__init__(page)
        self.page = page
        self.progress = progress
        self.thread = thread
        self._done = False

    def _finish_thread(self) -> None:
        if self._done:
            return
        self._done = True
        try:
            if self.thread is not None and self.thread.isRunning():
                self.thread.quit()
        except RuntimeError:
            pass

    def _close_progress(self) -> None:
        try:
            self.progress.close()
        except RuntimeError:
            pass

    @Slot(str)
    def on_status(self, message: str):
        self.progress.setLabelText(message)

    @Slot(object, str, str)
    def on_finished(self, report, card_path: str, game: str):
        try:
            self._close_progress()
            apply_one_key_preview_report(self.page, report, card_path, game)
        finally:
            self._finish_thread()

    @Slot(str)
    def on_failed(self, error: str):
        try:
            self._close_progress()
            QMessageBox.warning(self.page, "一键 3D 预览失败", error)
        finally:
            self._finish_thread()


def _set_path_line(line, placeholder: str):
    if isinstance(line, QComboBox):
        line.setObjectName("PathComboBox")
        line.setEditable(True)
        line.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        if line.lineEdit() is not None:
            line.lineEdit().setObjectName("PathLineEdit")
            line.lineEdit().setReadOnly(True)
            line.lineEdit().setPlaceholderText(placeholder)
            line.lineEdit().installEventFilter(line)
        return
    line.setObjectName("PathLineEdit")
    line.setReadOnly(True)
    line.setPlaceholderText(placeholder)


def setup_koi_card_manage_page(window):
    self = window
    layout = QVBoxLayout(self.tab_koi_manage)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    self.tab_koi_manage.setAcceptDrops(True)
    self.koi_manage_folder_drop_filter = _ManageFolderDropFilter(self)
    self.tab_koi_manage.installEventFilter(self.koi_manage_folder_drop_filter)
    self.koi_manage_choose_userdata_folder = lambda game: choose_game_userdata_folder(self, game)
    self.koi_manage_forget_recent_folder = lambda folder: _forget_manage_recent_folder(self, folder)
    self.koi_manage_scan_dropped_folder = lambda folder: _scan_manage_dropped_folder(self, folder)

    self.koi_manage_folder_line = _ManageFolderComboBox()
    _set_path_line(self.koi_manage_folder_line, "请选择卡片所在文件夹")
    self.koi_manage_folder_line.setToolTip("显示最近选择过的 10 个卡片文件夹")
    self.koi_manage_folder_line.activated[int].connect(
        lambda index: _activate_recent_manage_folder(self, self.koi_manage_folder_line.itemText(index))
    )
    _refresh_manage_recent_folder_combo(self)
    self.koi_manage_organize_folder_button = None
    self.koi_manage_current_game = "kk"
    self.koi_manage_recursive_check = QCheckBox("递归扫描子目录")
    self.koi_manage_recursive_check.setChecked(True)
    self.koi_manage_organize_fill_mods_check = QCheckBox("整理时补齐 Mod")
    self.koi_manage_organize_fill_mods_check.setToolTip(
        "勾选后，整理当前文件夹时会尝试从游戏 Mods / Mod 仓库补齐角色依赖；默认会排除 G大整合中已有的 Mod。"
    )
    self.koi_manage_organize_move_sources_check = QCheckBox("整理时移动源文件")
    self.koi_manage_organize_move_sources_check.setChecked(False)
    self.koi_manage_organize_move_sources_check.setToolTip(
        "勾选后，整理成功的角色卡、服装卡、场景卡会移动到输出目录；zipmod 仍复制不移动，避免多角色共用时破坏 Mod 仓库。"
    )
    self.koi_manage_filter_combo = QComboBox()
    self.koi_manage_filter_combo.setObjectName("ValueComboBox")
    self.koi_manage_filter_combo.addItem("全部", "all")
    self.koi_manage_filter_combo.addItem("角色卡", "character")
    self.koi_manage_filter_combo.addItem("服装卡", "coordinate")
    self.koi_manage_filter_combo.addItem("场景卡", "scene")
    self.koi_manage_filter_combo.addItem("只看缺失 Mod", "missing")
    self.koi_manage_filter_combo.addItem("只看仓库可补", "available")
    self.koi_manage_filter_combo.addItem("只看仓库未找到", "not_found")
    self.koi_manage_filter_combo.currentIndexChanged.connect(lambda *_: _on_manage_visible_filter_changed(self))
    self.koi_manage_search_line = QLineEdit()
    self.koi_manage_search_line.setObjectName("PathLineEdit")
    self.koi_manage_search_line.setPlaceholderText("搜索文件名 / 角色名 / 昵称 / 性格")
    self.koi_manage_search_line.setMinimumWidth(180)
    self.koi_manage_search_line.setMaximumWidth(280)
    self.koi_manage_search_line.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    self.koi_manage_search_line.textChanged.connect(lambda *_: _on_manage_visible_filter_changed(self))
    self.koi_manage_select_card = None
    update_manage_organize_button_state(self)

    browser_page = QWidget()
    browser_page.setObjectName("KoiManageResourceBrowserPage")
    browser_page.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    preview_layout = QVBoxLayout(browser_page)
    preview_layout.setContentsMargins(0, 0, 0, 0)
    preview_layout.setSpacing(0)
    self.koi_manage_selection_count_label = None
    self.koi_manage_send_scene_button = None
    self.koi_manage_import_game_button = None
    self.koi_manage_selection_required_buttons = []
    self.koi_manage_single_selection_buttons = []
    update_manage_organize_button_state(self)
    self.koi_manage_legacy_header_layout = None

    body = QHBoxLayout()
    body.setContentsMargins(0, 0, 0, 0)
    body.setSpacing(0)

    self.koi_manage_preview_label = None

    self.koi_manage_table = QTableWidget(0, len(_COLUMNS))
    self.koi_manage_table.setObjectName("KoiCardTable")
    self.koi_manage_table.setHorizontalHeaderLabels(_COLUMNS)
    self.koi_manage_table.setAlternatingRowColors(True)
    self.koi_manage_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    self.koi_manage_table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
    self.koi_manage_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    self.koi_manage_table.setSortingEnabled(True)
    self.koi_manage_table.setWordWrap(False)
    self.koi_manage_table.setTextElideMode(Qt.TextElideMode.ElideRight)
    self.koi_manage_table.verticalHeader().setVisible(False)
    self.koi_manage_table.verticalHeader().setDefaultSectionSize(_DEFAULT_ROW_HEIGHT)
    self.koi_manage_table.verticalHeader().setMinimumSectionSize(_DEFAULT_ROW_HEIGHT)

    header_view = self.koi_manage_table.horizontalHeader()
    header_view.setStretchLastSection(False)
    header_view.setSectionResizeMode(_FILE_COLUMN, QHeaderView.ResizeMode.Interactive)
    self.koi_manage_table.setColumnWidth(_FILE_COLUMN, _FILE_COLUMN_WIDTH)
    header_view.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
    self.koi_manage_table.setColumnWidth(1, _TYPE_COLUMN_WIDTH)
    header_view.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
    self.koi_manage_table.setColumnWidth(2, _NAME_COLUMN_WIDTH)
    header_view.setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)
    self.koi_manage_table.setColumnWidth(3, _NICKNAME_COLUMN_WIDTH)
    header_view.setSectionResizeMode(_PERSONALITY_COLUMN, QHeaderView.ResizeMode.Interactive)
    self.koi_manage_table.setColumnWidth(_PERSONALITY_COLUMN, _PERSONALITY_COLUMN_WIDTH)
    for i in _DEPENDENCY_COLUMNS:
        header_view.setSectionResizeMode(i, QHeaderView.ResizeMode.Fixed)
        self.koi_manage_table.setColumnWidth(i, _COMPACT_DEPENDENCY_COLUMN_WIDTH)
    header_view.setSectionResizeMode(_STATUS_COLUMN, QHeaderView.ResizeMode.Interactive)
    self.koi_manage_table.setColumnWidth(_STATUS_COLUMN, _STATUS_COLUMN_WIDTH)
    self.koi_manage_table.itemSelectionChanged.connect(lambda: on_manage_table_selection_changed(self))
    self.koi_manage_table_floating_scrollbars = FloatingScrollBars(self.koi_manage_table)
    self.koi_manage_table.hide()
    body.addWidget(self.koi_manage_table, 0)

    setup_manage_resource_browser_host(self, body)
    preview_layout.addLayout(body, 1)
    layout.addWidget(browser_page, 1)

    self.koi_manage_last_report = None
    self.koi_manage_selected_dependency_report = None
    self._koi_manage_filter_ordinary_png = True
    self._koi_manage_card_type_filter = "all"
    self.koi_manage_preview_cache = {}
    self.koi_manage_preview_pending_path = ""
    self.koi_manage_preview_timer = QTimer(self)
    self.koi_manage_preview_timer.setSingleShot(True)
    self.koi_manage_preview_timer.timeout.connect(lambda: _load_manage_preview_now(self))
    update_manage_selection_state(self)
    _refresh_manage_embedded_resource_browser(self)


def _game_root_for_preview(self, game: str) -> str:
    cfg = getattr(self, "koi_paths", {}) or {}
    return str(cfg.get(f"{game}_root", "") or "")


def _one_key_preview_output_dir(card_path: str) -> Path:
    card = Path(card_path)
    return card.parent / f"{card.stem}_koi_one_key_preview"


def one_key_preview_selected_card(self):
    """Intelligent one-click approximate 3D preview entry from the card manager.

    Stage 1 of the three-step one-click plan: it automates the existing zipmod
    approximate preview pipeline for the selected card.  It does not scan game
    base assets beyond the current experimental placeholder path, and it does
    not modify cards, zipmods, or AssetBundles.
    """
    path = _selected_manage_card_path(self)
    if not path or not Path(path).is_file():
        QMessageBox.information(self, "提示", "请先在列表中选择一张角色卡或服装卡。")
        return
    try:
        info = detect_card(path)
        if info.card_type not in {"kk_character", "kk_character_sp", "kk_character_steam", "kks_character", "kk_clothes"}:
            QMessageBox.information(self, "提示", "一键 3D 预览当前只支持角色卡和服装卡。")
            return
    except Exception:
        # Let the preview pipeline give a more useful error if lightweight
        # detection cannot classify the card.
        pass

    game = _selected_game(self, path=path)
    mods, repo = _paths_for_game(self, game)
    root = _game_root_for_preview(self, game)
    if not mods:
        ret = QMessageBox.question(
            self,
            "Mods 目录未设置",
            "当前目标游戏 Mods 目录未设置。\n\n一键预览仍可生成基础人体占位，但无法自动关联 zipmod 部件。是否继续？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ret != QMessageBox.StandardButton.Yes:
            return
    ret = QMessageBox.question(
        self,
        "一键 3D 预览",
        "将自动执行：读取角色卡依赖 -> 关联本地 zipmod -> 导出可预览 Mesh -> 打开 3D 预览。\n\n"
        "当前仍是实验性近似预览，不处理骨骼蒙皮，不复刻游戏 Shader，不修改角色卡或 zipmod。继续吗？",
        QMessageBox.StandardButton.Yes,
    )
    if ret != QMessageBox.StandardButton.Yes:
        return

    out = _one_key_preview_output_dir(path)
    progress = QProgressDialog("正在准备一键 3D 预览...", "取消", 0, 0, self)
    progress.setWindowTitle("一键 3D 预览")
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    progress.setAutoClose(False)
    progress.setAutoReset(False)
    fix_progress_dialog_width(progress)
    configure_total_progress_dialog(progress)
    progress.show()

    thread = QThread(self)
    worker = _SmartOneKeyPreviewWorker(
        card_path=path,
        game=game,
        mods=mods,
        repo=repo,
        game_root=root,
        output_dir=str(out),
    )
    worker.moveToThread(thread)
    bridge = _SmartOneKeyPreviewUiBridge(self, progress, thread)

    thread.started.connect(worker.run)
    worker.status.connect(bridge.on_status)
    worker.finished.connect(bridge.on_finished)
    worker.failed.connect(bridge.on_failed)
    thread.finished.connect(worker.deleteLater)
    thread.finished.connect(thread.deleteLater)

    thread.start()
    self.koi_onekey_preview_thread = thread
    self.koi_onekey_preview_worker = worker
    self.koi_onekey_preview_bridge = bridge


def _set_model_game_combo(self, game: str):
    combo = getattr(self, "koi_model_link_game_combo", None)
    if combo is None:
        return
    for i in range(combo.count()):
        if str(combo.itemData(i) or "") == game:
            combo.setCurrentIndex(i)
            return


def apply_one_key_preview_report(self, report, card_path: str, game: str):
    """Apply a finished intelligent one-click preview report to the model preview page."""
    from ui.pages.koi_model_page import (
        _populate_component_table,
        _populate_linked_zipmod_combo,
        refresh_loaded_mesh_table,
    )

    auto = report.auto_report
    self.koi_model_link_card_path = card_path
    _set_model_game_combo(self, game)
    if hasattr(self, "koi_model_card_path_label"):
        self.koi_model_card_path_label.setText(card_path)

    self.koi_model_smart_preview_report = report
    self.koi_model_auto_preview_report = auto
    self.koi_model_component_report = auto.component_report
    if auto.component_report:
        _populate_component_table(self, auto.component_report)
        self.koi_model_last_link_report = auto.component_report.link_report
        if auto.component_report.link_report:
            _populate_linked_zipmod_combo(self, auto.component_report.link_report)

    text = character_smart_preview_report_to_text(report)
    if hasattr(self, "koi_model_result"):
        self.koi_model_result.setPlainText(text)
    if hasattr(self, "koi_model_auto_preview_label"):
        self.koi_model_auto_preview_label.setText(
            f"智能一键预览：{report.route_label} | {auto.status_label} | 完整度 {auto.completeness_percent}% | "
            f"已加入部件 {auto.loaded_component_count} | 未找到 GUID {auto.missing_guid_count} | 缓存：{auto.output_dir}"
        )
    if hasattr(self, "koi_model_link_summary_label"):
        self.koi_model_link_summary_label.setText(
            f"智能路线：{report.route_label}。需求 {auto.linked_required_count}，已关联 {auto.linked_resolved_count}，"
            f"未找到 {auto.missing_guid_count}，可预览 Mesh {auto.preview_ready_count}。"
        )

    obj_paths = [Path(p) for p in auto.obj_paths if Path(p).exists()]
    if obj_paths and hasattr(self, "koi_mesh_viewer"):
        self.koi_mesh_viewer.load_objs(obj_paths, replace=True)
        refresh_loaded_mesh_table(self)
        summary = self.koi_mesh_viewer.scene_summary()
        if hasattr(self, "koi_mesh_viewer_label"):
            self.koi_mesh_viewer_label.setText(
                f"智能一键 3D 预览：{report.route_label} | {auto.status_label} | 完整度 {auto.completeness_percent}% | "
                f"Mesh {summary['mesh_count']}，顶点 {summary['vertex_count']}，面 {summary['face_count']}。"
            )

    enhanced_loaded = False
    if obj_paths:
        try:
            win = get_or_create_preview_dock_editor_window(self)
            scene = win.load_obj_paths(obj_paths[:64], title="OnionKoi 智能一键 3D 预览")
            enhanced_loaded = True
            if hasattr(self, "koi_enhanced_viewer_label"):
                self.koi_enhanced_viewer_label.setText(
                    f"增强预览已加载智能一键 OBJ 贴图组合：{Path(obj_paths[0]).name} | Mesh {scene.mesh_count} | "
                    f"顶点 {scene.vertex_count} | 三角面 {scene.triangle_count}"
                )
        except Exception as exc:
            auto.warnings.append(f"增强预览加载 OBJ 组合失败：{exc}")
            if auto.glb_path and Path(auto.glb_path).exists():
                try:
                    win = get_or_create_preview_dock_editor_window(self)
                    scene = win.load_glb(auto.glb_path)
                    enhanced_loaded = True
                    if hasattr(self, "koi_enhanced_viewer_label"):
                        self.koi_enhanced_viewer_label.setText(
                            f"增强预览已回退到智能一键 GLB：{Path(auto.glb_path).name} | Mesh {scene.mesh_count} | "
                            f"顶点 {scene.vertex_count} | 三角面 {scene.triangle_count}"
                        )
                except Exception as glb_exc:
                    auto.warnings.append(f"增强预览加载 GLB 失败：{glb_exc}")
    elif auto.glb_path and Path(auto.glb_path).exists():
        try:
            win = get_or_create_preview_dock_editor_window(self)
            scene = win.load_glb(auto.glb_path)
            enhanced_loaded = True
            if hasattr(self, "koi_enhanced_viewer_label"):
                self.koi_enhanced_viewer_label.setText(
                    f"增强预览已加载智能一键 GLB：{Path(auto.glb_path).name} | Mesh {scene.mesh_count} | "
                    f"顶点 {scene.vertex_count} | 三角面 {scene.triangle_count}"
                )
        except Exception as exc:
            auto.warnings.append(f"增强预览加载 GLB 失败：{exc}")

    if hasattr(self, "log"):
        no_zipmod_hint = ""
        if auto.linked_required_count == 0:
            no_zipmod_hint = "；未检测到 zipmod 依赖，已自动走本体资源/基础人体回退"
        self.log(
            f"[一键 3D 预览] 完成：{Path(card_path).name} | {auto.status_label} | 路线 {report.route_label} | "
            f"完整度 {auto.completeness_percent}% | 部件 {auto.loaded_component_count} | "
            f"增强预览：{'已加载' if enhanced_loaded else '未加载'}{no_zipmod_hint}"
        )

    if not getattr(self, "_hide_model_preview_page", False):
        self.switch_page(7)
    QMessageBox.information(
        self,
        "一键 3D 预览完成",
        f"预览路线：{report.route_label}\n预览状态：{auto.status_label}\n完整度：{auto.completeness_percent}%\n"
        f"已加入部件：{auto.loaded_component_count}\n未找到 GUID：{auto.missing_guid_count}\n"
        f"缓存目录：{auto.output_dir}\n\n建议：{report.recommended_next_action}",
    )

