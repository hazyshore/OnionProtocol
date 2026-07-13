from __future__ import annotations

import copy
import os
import shutil
import sys
import threading
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QByteArray, QThread, Qt, Signal
from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import (
    QDockWidget,
    QFileDialog,
    QFormLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.koi_mod_studio import (
    BuildDiagnostic,
    TaskEvent,
    BundlePreviewResult,
    ModAsset,
    ModListEntry,
    ModManifest,
    ModProject,
    build_zipmod,
    create_mod_project,
    export_imported_bundle_preview,
    import_zipmod,
    inspect_zipmod,
    analyze_imported_bundle,
    install_zipmod_copy,
    load_mod_project,
    parse_chalist_csv,
    run_unity_build,
    run_unity_analysis,
    save_mod_project,
    validate_project,
    validate_sideloader_logs,
    validate_unity_environment,
)
from core.koi_mod_studio import MaterialValueEdit, SafeEditOperation, TextureReplacement, apply_safe_unity_edits
from core.koi_mod_studio.project import copy_asset_into_project, sha256_file
from ui.preview_scene_view.viewer import Enhanced3DViewer

from .dialogs import ModListEditorDialog, NewModProjectDialog, ThumbnailEditorDialog
from .dark_style import MOD_STUDIO_FILE_DIALOG_OPTIONS, apply_mod_studio_dark_style
from .workflow import WorkflowShell


class _CallableThread(QThread):
    status = Signal(object)
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, callback: Callable, parent=None):
        super().__init__(parent)
        self.callback = callback
        self.cancel_event = threading.Event()

    def run(self):
        try:
            result = self.callback(self.status.emit, self.cancel_event)
            if self.cancel_event.is_set():
                self.failed.emit("任务已取消。")
            else:
                self.succeeded.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))

    def cancel(self):
        self.cancel_event.set()


class ModStudioWorkspace(QMainWindow):
    """Embedded SB3-style workbench backed by safe Onion Mod projects."""

    def __init__(self, owner, parent=None):
        # The editor intentionally lives in its own top-level window.  The
        # main application's Mod Maker page is only a lightweight launcher.
        super().__init__(parent, Qt.WindowType.Window)
        self.setWindowFlags(Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle("Onion Mod 制作工作台")
        self.resize(1440, 900)
        apply_mod_studio_dark_style(self)
        self.owner = owner
        self.project: ModProject | None = None
        self.task_thread: _CallableThread | None = None
        self._undo_snapshots: list[dict] = []
        self._redo_snapshots: list[dict] = []
        self._last_validation_error_count: int | None = None
        self._last_game_validation_ok: bool | None = None
        self.last_diagnostics: list[BuildDiagnostic] = []
        self.current_analysis: dict = {}
        self.current_bundle_analysis = None
        self.advanced_mode = False
        self.show_internal_files = False
        self.setObjectName("ModStudioWorkspace")
        self.setDockOptions(
            QMainWindow.DockOption.AllowNestedDocks
            | QMainWindow.DockOption.AllowTabbedDocks
            | QMainWindow.DockOption.AnimatedDocks
        )
        self.setDockNestingEnabled(True)
        self._build_menu()
        self._build_toolbar()
        self._build_central_workspace()
        self._build_docks()
        self._restore_layout_state()
        self.set_advanced_mode(False)
        self._set_project_enabled(False)
        self._show_welcome()

    def _build_central_workspace(self):
        self.central_stack = QStackedWidget(self)
        self.welcome_page = QWidget(self.central_stack)
        welcome_layout = QVBoxLayout(self.welcome_page)
        welcome_layout.setContentsMargins(48, 48, 48, 48)
        welcome_layout.addStretch(2)

        title = QLabel("Mod 制作工作台")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("font-size: 28px; font-weight: 600;")
        subtitle = QLabel("创建 KK/KKS Mod 项目，或安全导入已有 zipmod 继续编辑")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle.setWordWrap(True)
        subtitle.setStyleSheet("font-size: 14px; color: #aeb6c2; margin: 8px 0 22px 0;")
        welcome_layout.addWidget(title)
        welcome_layout.addWidget(subtitle)

        for text, callback, primary in (
            ("新建 Mod 项目", self.new_project, True),
            ("打开 Onion Mod 项目", self.open_project_dialog, False),
            ("安全导入既有 zipmod", self.import_zipmod_dialog, False),
        ):
            button = QPushButton(text)
            button.setMinimumSize(300, 44)
            button.setMaximumWidth(420)
            if primary:
                button.setStyleSheet("font-size: 15px; font-weight: 600;")
            button.clicked.connect(callback)
            welcome_layout.addWidget(button, 0, Qt.AlignmentFlag.AlignHCenter)

        hint = QLabel("也可以使用上方“文件”菜单；构建前需在设置中配置匹配版本的 Unity 和合法模板工程。")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #8e98a6; margin-top: 18px;")
        welcome_layout.addWidget(hint)
        welcome_layout.addStretch(3)

        # Keep construction lazy so opening the launcher page does not pay the
        # VTK/OpenGL startup cost.  This window is a normal opaque top-level
        # editor, so the enhanced backend is safe once a preview is requested.
        self.workflow_shell = WorkflowShell(self, self.central_stack)
        self.viewer: Enhanced3DViewer | None = None
        self.central_stack.addWidget(self.welcome_page)
        self.central_stack.addWidget(self.workflow_shell)
        self.setCentralWidget(self.central_stack)

    def _ensure_viewer(self) -> Enhanced3DViewer:
        if self.viewer is None:
            self.viewer = Enhanced3DViewer(self.workflow_shell.model_page.scene_host)
            self.workflow_shell.model_page.attach_viewer(self.viewer)
        return self.viewer

    def _show_viewer(self) -> Enhanced3DViewer:
        viewer = self._ensure_viewer()
        self.central_stack.setCurrentWidget(self.workflow_shell)
        self.workflow_shell.go_to_step("model")
        self.workflow_shell.model_page.attach_viewer(viewer)
        return viewer

    def _build_menu(self):
        bar = self.menuBar()
        bar.setNativeMenuBar(False)
        file_menu = bar.addMenu("文件")
        self._action(file_menu, "新建 Mod 项目...", self.new_project, "Ctrl+N")
        self._action(file_menu, "打开项目...", self.open_project_dialog, "Ctrl+O")
        self._action(file_menu, "导入既有 zipmod...", self.import_zipmod_dialog)
        file_menu.addSeparator()
        self.save_action = self._action(file_menu, "保存项目", self.save_project, "Ctrl+S")
        self._action(file_menu, "项目另存为...", self.save_project_as)
        self.recent_menu = file_menu.addMenu("最近项目")
        self._refresh_recent_menu()

        asset_menu = bar.addMenu("资源")
        self.import_fbx_action = self._action(asset_menu, "导入 FBX...", self.import_fbx)
        self.import_texture_action = self._action(asset_menu, "导入贴图...", self.import_texture)
        self.import_thumbnail_action = self._action(asset_menu, "设置缩略图...", self.import_thumbnail)
        self._action(asset_menu, "载入预览 OBJ / GLB...", self.load_preview_file)
        asset_menu.addSeparator()
        self._action(asset_menu, "安全修改现有 Material...", self.safe_edit_material)
        self._action(asset_menu, "安全替换现有 Texture2D...", self.safe_replace_texture)
        asset_menu.addSeparator()
        self._action(asset_menu, "重新扫描项目资源", self.refresh_project_views)
        self._action(asset_menu, "导出选中资源...", self.export_selected_asset)

        mod_menu = bar.addMenu("Mod")
        self._action(mod_menu, "编辑 ChaListData...", self.edit_chalist)
        self.validate_action = self._action(mod_menu, "校验项目", self.validate_current_project, "F7")
        self.build_action = self._action(mod_menu, "构建 zipmod", self.build_current_project, "F8")
        self.install_action = self._action(mod_menu, "安装构建副本...", self.install_current_build)
        self._action(mod_menu, "游戏回读验证", self.validate_game_logs)

        edit_menu = bar.addMenu("编辑")
        self.undo_action = self._action(edit_menu, "撤销", self.undo_project_change, "Ctrl+Z")
        self.redo_action = self._action(edit_menu, "重做", self.redo_project_change, "Ctrl+Y")
        self._update_undo_actions()

        view_menu = bar.addMenu("视图")
        self.view_menu = view_menu
        display_menu = view_menu.addMenu("Scene 显示模式")
        display_group = QActionGroup(self)
        display_group.setExclusive(True)
        for label, mode, checked in (("实体", "solid", False), ("线框", "wireframe", False), ("实体与边线", "solid_wire", True)):
            action = QAction(label, self, checkable=True, checked=checked)
            action.triggered.connect(lambda _checked=False, value=mode: self._ensure_viewer().set_display_mode(value))
            display_group.addAction(action)
            display_menu.addAction(action)
        self.grid_action = QAction("显示网格", self, checkable=True, checked=True)
        self.grid_action.triggered.connect(lambda checked: self._ensure_viewer().set_grid_visible(bool(checked)))
        view_menu.addAction(self.grid_action)
        self.axes_action = QAction("显示坐标轴", self, checkable=True, checked=True)
        self.axes_action.triggered.connect(lambda checked: self._ensure_viewer().set_axes_visible(bool(checked)))
        view_menu.addAction(self.axes_action)
        view_menu.addSeparator()
        help_menu = bar.addMenu("帮助")
        self._action(help_menu, "输入模型规范", self.show_input_contract)
        self._action(help_menu, "Unity 环境检查", self.show_unity_environment)
        self._action(help_menu, "导出诊断包...", self.export_diagnostics)

    def _build_toolbar(self):
        # Workflow pages own their contextual actions.  Keep lightweight action
        # objects for task-state compatibility without a permanently visible
        # global toolbar.
        self.primary_toolbar_actions = []
        self.project_toolbar_actions = []
        self.cancel_action = QAction("取消任务", self)
        self.cancel_action.triggered.connect(self.cancel_task)
        self.cancel_action.setEnabled(False)

    def _build_docks(self):
        self.project_tree = QTreeWidget()
        self.project_tree.setHeaderLabels(["Project", "状态"])
        self.project_tree.itemSelectionChanged.connect(self._project_selection_changed)
        self.project_dock = self._dock("Project", self.project_tree, Qt.DockWidgetArea.LeftDockWidgetArea)

        self.hierarchy_tree = QTreeWidget()
        self.hierarchy_tree.setHeaderLabels(["Hierarchy", "类型"])
        self.hierarchy_tree.itemSelectionChanged.connect(self._hierarchy_selection_changed)
        self.hierarchy_dock = self._dock("Hierarchy", self.hierarchy_tree, Qt.DockWidgetArea.LeftDockWidgetArea)
        self.tabifyDockWidget(self.project_dock, self.hierarchy_dock)

        inspector = QWidget()
        form = QFormLayout(inspector)
        self.guid_edit = QLineEdit()
        self.name_edit = QLineEdit()
        self.author_edit = QLineEdit()
        self.version_edit = QLineEdit()
        self.description_edit = QLineEdit()
        self.game_label = QLabel("-")
        self.type_label = QLabel("-")
        self.selected_asset_label = QLabel("未选择资源")
        self.selected_asset_label.setWordWrap(True)
        self.asset_bundle_edit = QLineEdit()
        self.asset_prefab_edit = QLineEdit()
        self.asset_shader_edit = QLineEdit()
        self.asset_attachment_edit = QLineEdit()
        self.asset_bones_edit = QLineEdit()
        self.asset_materials_edit = QLineEdit()
        self.asset_materials_edit.setPlaceholderText("材质名=Textures/diffuse.png; *=Textures/default.png")
        self.asset_apply_button = QPushButton("应用资源设置")
        self.asset_apply_button.clicked.connect(self._apply_asset_inspector)
        form.addRow("GUID", self.guid_edit)
        form.addRow("名称", self.name_edit)
        form.addRow("作者", self.author_edit)
        form.addRow("版本", self.version_edit)
        form.addRow("描述", self.description_edit)
        form.addRow("目标游戏", self.game_label)
        form.addRow("Mod 类型", self.type_label)
        form.addRow("选中资源", self.selected_asset_label)
        form.addRow("Bundle 名称", self.asset_bundle_edit)
        form.addRow("Prefab 名称", self.asset_prefab_edit)
        form.addRow("Shader", self.asset_shader_edit)
        form.addRow("饰品挂点", self.asset_attachment_edit)
        form.addRow("必需骨骼", self.asset_bones_edit)
        form.addRow("材质贴图映射", self.asset_materials_edit)
        form.addRow("", self.asset_apply_button)
        self.inspector_dock = self._dock("Inspector", inspector, Qt.DockWidgetArea.RightDockWidgetArea)

        bottom_tabs = QTabWidget()
        self.validation_table = QTableWidget(0, 4)
        self.validation_table.setHorizontalHeaderLabels(["级别", "代码", "说明", "路径"])
        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        build_page = QWidget()
        build_layout = QVBoxLayout(build_page)
        self.build_status = QLabel("未打开项目。")
        self.build_progress = QProgressBar()
        self.build_progress.setRange(0, 1)
        self.build_progress.setValue(0)
        build_layout.addWidget(self.build_status)
        build_layout.addWidget(self.build_progress)
        bottom_tabs.addTab(build_page, "Build")
        bottom_tabs.addTab(self.validation_table, "Validation")
        bottom_tabs.addTab(self.console, "Console")
        self.bottom_dock = self._dock("Build / Validation / Console", bottom_tabs, Qt.DockWidgetArea.BottomDockWidgetArea)
        for dock in (self.project_dock, self.hierarchy_dock, self.inspector_dock, self.bottom_dock):
            self.view_menu.addAction(dock.toggleViewAction())
        self.view_menu.addSeparator()
        self.advanced_action = QAction("高级资源工作台", self, checkable=True)
        self.advanced_action.triggered.connect(self.set_advanced_mode)
        self.view_menu.addAction(self.advanced_action)
        self.internal_files_action = QAction("显示内部派生文件", self, checkable=True)
        self.internal_files_action.triggered.connect(self._set_internal_files_visible)
        self.view_menu.addAction(self.internal_files_action)
        self._action(self.view_menu, "重置 Dock 布局", self.reset_dock_layout)
        self.reset_dock_layout()

    def _action(self, menu: QMenu, text: str, callback, shortcut: str = "") -> QAction:
        action = QAction(text, self)
        if shortcut:
            action.setShortcut(shortcut)
        action.triggered.connect(callback)
        menu.addAction(action)
        return action

    def _dock(self, title: str, widget: QWidget, area: Qt.DockWidgetArea) -> QDockWidget:
        dock = QDockWidget(title, self)
        dock.setObjectName(f"ModStudioDock{title.split()[0]}")
        dock.setWidget(widget)
        dock.setAllowedAreas(Qt.DockWidgetArea.AllDockWidgetAreas)
        self.addDockWidget(area, dock)
        return dock

    def _show_welcome(self):
        self.central_stack.setCurrentWidget(self.welcome_page)

    def set_advanced_mode(self, enabled: bool):
        self.advanced_mode = bool(enabled)
        if hasattr(self, "advanced_action"):
            self.advanced_action.blockSignals(True)
            self.advanced_action.setChecked(self.advanced_mode)
            self.advanced_action.blockSignals(False)
        docks = (self.project_dock, self.hierarchy_dock, self.inspector_dock, self.bottom_dock)
        if self.advanced_mode:
            for dock in docks:
                dock.show()
            if self.project is not None:
                self.central_stack.setCurrentWidget(self.workflow_shell)
                self.workflow_shell.go_to_step("model", save=False)
                self.workflow_shell.model_page.attach_viewer(self._ensure_viewer())
        else:
            for dock in docks:
                dock.hide()
            if self.project is not None:
                self.central_stack.setCurrentWidget(self.workflow_shell)
                self.workflow_shell.go_to_step(self.project.workflow.current_step, save=False)

    def _set_internal_files_visible(self, visible: bool):
        self.show_internal_files = bool(visible)
        self.refresh_project_views()
        self.workflow_shell.refresh()

    def _set_project_enabled(self, enabled: bool):
        for action in (self.save_action, self.import_fbx_action, self.import_texture_action, self.import_thumbnail_action, self.validate_action, self.build_action, self.install_action):
            action.setEnabled(enabled)
        for action in getattr(self, "project_toolbar_actions", []):
            action.setEnabled(enabled)

    def _default_projects_root(self) -> str:
        paths = getattr(self.owner, "koi_paths", {}) or {}
        return str(paths.get("mod_projects_root") or (Path.home() / "Onion Mod Projects"))

    def _apply_config_to_project(self, project: ModProject):
        tools = getattr(self.owner, "tool_paths", {}) or {}
        paths = getattr(self.owner, "koi_paths", {}) or {}
        game = project.target_game
        if not project.unity_editor:
            project.unity_editor = str(tools.get(f"unity_{game}") or "")
        if not project.unity_template:
            project.unity_template = str(paths.get(f"{game}_mod_template") or "")
        if not project.game_root:
            project.game_root = str(paths.get(f"{game}_root") or "")
        project.build_options["conflict_roots"] = [
            value for value in (
                paths.get(f"{game}_mods"),
                paths.get("mod_repository"),
                paths.get("mod_repository_2"),
            ) if value
        ]

    def new_project(self):
        dialog = NewModProjectDialog(self, default_root=self._default_projects_root())
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        try:
            project = create_mod_project(**dialog.values())
            self._apply_config_to_project(project)
            save_mod_project(project)
            self.set_project(project)
        except Exception as exc:
            QMessageBox.warning(self, "新建项目失败", str(exc))

    def open_project_dialog(self):
        directory = QFileDialog.getExistingDirectory(
            self,
            "打开 Onion Mod 项目",
            self._default_projects_root(),
            options=MOD_STUDIO_FILE_DIALOG_OPTIONS,
        )
        if directory:
            self.open_project(directory)

    def open_project(self, path: str | Path):
        try:
            project = load_mod_project(path)
            self._apply_config_to_project(project)
            self.set_project(project)
        except Exception as exc:
            QMessageBox.warning(self, "打开项目失败", str(exc))

    def set_project(self, project: ModProject):
        self.project = project
        if not project.list_entries and (project.root / "Imported").is_dir():
            recovered = []
            for csv_path in sorted((project.root / "Imported").rglob("*.csv")):
                try:
                    recovered.append(parse_chalist_csv(csv_path.read_bytes()))
                except Exception:
                    continue
            if recovered:
                project.list_entries = recovered
                save_mod_project(project)
                self._log(f"已从 Imported 恢复 ChaListData 条目：{len(recovered)} 项。")
        self._last_validation_error_count = None
        self._last_game_validation_ok = None
        self.last_diagnostics = []
        self.current_analysis = self._load_latest_analysis(project)
        self.current_bundle_analysis = None
        self._undo_snapshots.clear()
        self._redo_snapshots.clear()
        self._update_undo_actions()
        self._set_project_enabled(True)
        self._sync_advanced_manifest()
        self.game_label.setText("KKS（实验）" if project.target_game == "kks" else "KK")
        self.type_label.setText({"accessory": "饰品", "clothing": "服装 / 鞋袜", "hair": "发型"}.get(project.mod_type, project.mod_type))
        self.build_status.setText(f"项目：{project.root}")
        self.refresh_project_views()
        self.workflow_shell.set_project(project)
        self.central_stack.setCurrentWidget(self.workflow_shell)
        self.set_advanced_mode(False)
        self._remember_recent(project.root)
        self._log(f"已打开项目：{project.root}")

    def _sync_advanced_manifest(self):
        if self.project is None:
            return
        self.guid_edit.setText(self.project.manifest.guid)
        self.name_edit.setText(self.project.manifest.name)
        self.author_edit.setText(self.project.manifest.author)
        self.version_edit.setText(self.project.manifest.version)
        self.description_edit.setText(self.project.manifest.description)

    @staticmethod
    def _load_latest_analysis(project: ModProject) -> dict:
        candidates = []
        for reference in project.analysis_cache.values():
            if reference.result_path:
                try:
                    path = project.owned_path(reference.result_path)
                    if path.is_file():
                        candidates.append(path)
                except ValueError:
                    continue
        if not candidates:
            return {}
        latest = max(candidates, key=lambda path: path.stat().st_mtime_ns)
        try:
            import json
            return dict(json.loads(latest.read_text(encoding="utf-8")).get("analysis") or {})
        except Exception:
            return {}

    def _sync_form(self):
        if self.project is None:
            return
        if not self.advanced_mode and hasattr(self, "workflow_shell"):
            page = self.workflow_shell.page_by_name["project"]
            self.project.manifest.guid = page.guid.text().strip()
            self.project.manifest.name = page.name.text().strip()
            self.project.manifest.author = page.author.text().strip()
            self.project.manifest.version = page.version.text().strip()
            self.project.manifest.description = page.description.toPlainText().strip()
            self.project.manifest.migration_guids = [item.strip() for item in page.migrations.text().split(",") if item.strip()]
            self._sync_advanced_manifest()
        else:
            self.project.manifest.guid = self.guid_edit.text().strip()
            self.project.manifest.name = self.name_edit.text().strip()
            self.project.manifest.author = self.author_edit.text().strip()
            self.project.manifest.version = self.version_edit.text().strip()
            self.project.manifest.description = self.description_edit.text().strip()

    def _manifest_form_values(self) -> tuple[str, str, str, str, str]:
        return (
            self.guid_edit.text().strip(),
            self.name_edit.text().strip(),
            self.author_edit.text().strip(),
            self.version_edit.text().strip(),
            self.description_edit.text().strip(),
        )

    def _push_undo(self):
        if self.project is None:
            return
        snapshot = copy.deepcopy(self.project.to_dict())
        if not self._undo_snapshots or self._undo_snapshots[-1] != snapshot:
            self._undo_snapshots.append(snapshot)
            self._undo_snapshots = self._undo_snapshots[-50:]
        self._redo_snapshots.clear()
        self._update_undo_actions()

    def _apply_snapshot(self, data: dict):
        if self.project is None:
            return
        self.project.schema_version = int(data.get("schema_version", self.project.schema_version))
        self.project.project_id = str(data.get("project_id") or self.project.project_id)
        self.project.target_game = str(data.get("target_game") or self.project.target_game)
        self.project.mod_type = str(data.get("mod_type") or self.project.mod_type)
        self.project.manifest = ModManifest.from_dict(data.get("manifest"))
        from core.koi_mod_studio.project import AnalysisCacheRef, SafeEditOperation, WorkflowState
        self.project.workflow = WorkflowState.from_dict(data.get("workflow"), source_zipmod=str(data.get("source_zipmod") or ""))
        self.project.unity_editor = str(data.get("unity_editor") or "")
        self.project.unity_template = str(data.get("unity_template") or "")
        self.project.game_root = str(data.get("game_root") or "")
        self.project.assets = [ModAsset.from_dict(item) for item in data.get("assets", [])]
        self.project.list_entries = [ModListEntry.from_dict(item) for item in data.get("list_entries", [])]
        self.project.thumbnail_path = str(data.get("thumbnail_path") or "")
        self.project.source_zipmod = str(data.get("source_zipmod") or "")
        self.project.source_sha256 = str(data.get("source_sha256") or "")
        self.project.build_options = dict(data.get("build_options") or {})
        self.project.analysis_cache = {str(key): AnalysisCacheRef.from_dict(value) for key, value in (data.get("analysis_cache") or {}).items()}
        self.project.safe_edit_operations = [SafeEditOperation.from_dict(item) for item in data.get("safe_edit_operations", [])]
        save_mod_project(self.project)
        self.guid_edit.setText(self.project.manifest.guid)
        self.name_edit.setText(self.project.manifest.name)
        self.author_edit.setText(self.project.manifest.author)
        self.version_edit.setText(self.project.manifest.version)
        self.description_edit.setText(self.project.manifest.description)
        self.refresh_project_views()
        self.workflow_shell.set_project(self.project)

    def undo_project_change(self):
        if self.project is None or not self._undo_snapshots:
            return
        self._redo_snapshots.append(copy.deepcopy(self.project.to_dict()))
        snapshot = self._undo_snapshots.pop()
        self._apply_snapshot(snapshot)
        self._update_undo_actions()
        self._log("已撤销上一项项目修改。")

    def redo_project_change(self):
        if self.project is None or not self._redo_snapshots:
            return
        self._undo_snapshots.append(copy.deepcopy(self.project.to_dict()))
        snapshot = self._redo_snapshots.pop()
        self._apply_snapshot(snapshot)
        self._update_undo_actions()
        self._log("已重做项目修改。")

    def _update_undo_actions(self):
        if hasattr(self, "undo_action"):
            self.undo_action.setEnabled(bool(self._undo_snapshots))
        if hasattr(self, "redo_action"):
            self.redo_action.setEnabled(bool(self._redo_snapshots))

    def save_project(self):
        if self.project is None:
            return
        try:
            before = self._manifest_form_values()
            current = (
                self.project.manifest.guid, self.project.manifest.name, self.project.manifest.author,
                self.project.manifest.version, self.project.manifest.description,
            )
            if before != current:
                self._push_undo()
            self._sync_form()
            path = save_mod_project(self.project)
            self._log(f"项目已保存：{path}")
        except Exception as exc:
            QMessageBox.warning(self, "保存失败", str(exc))

    def save_project_as(self):
        if self.project is None:
            return
        directory = QFileDialog.getExistingDirectory(
            self,
            "选择新的项目目录",
            str(self.project.root.parent),
            options=MOD_STUDIO_FILE_DIALOG_OPTIONS,
        )
        if not directory:
            return
        target = Path(directory).resolve()
        if any(target.iterdir()) if target.exists() else False:
            QMessageBox.warning(self, "目录非空", "项目另存目录必须为空。")
            return
        try:
            self.save_project()
            shutil.copytree(self.project.root, target, ignore=shutil.ignore_patterns("Library", "Temp", "Logs"), dirs_exist_ok=True)
            self.open_project(target)
        except Exception as exc:
            QMessageBox.warning(self, "另存失败", str(exc))

    def import_zipmod_dialog(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "导入既有 zipmod",
            "",
            "Sideloader Mod (*.zipmod *.zip);;所有文件 (*.*)",
            options=MOD_STUDIO_FILE_DIALOG_OPTIONS,
        )
        if not path:
            return
        if self.project is None:
            self._start_task(
                "正在安全检查 zipmod...",
                lambda status, _cancel: (status("正在读取 manifest、ChaListData 和 Bundle 清单...") or inspect_zipmod(path)),
                self._create_project_from_inspection,
            )
            return
        self._push_undo()
        self._start_task(
            "导入 zipmod",
            lambda status, _cancel: import_zipmod(self.project, path, status=status),
            lambda _result: self._task_refresh_done("zipmod 已安全导入到 Imported。"),
        )

    def _create_project_from_inspection(self, inspection):
        dialog = NewModProjectDialog(self, default_root=self._default_projects_root())
        manifest = inspection.manifest
        name = str(manifest.get("name") or Path(inspection.path).stem)
        dialog.name_edit.setText(name)
        dialog.author_edit.setText(str(manifest.get("author") or ""))
        dialog.guid_edit.setText(str(manifest.get("guid") or ""))
        game_index = dialog.game_combo.findData(inspection.inferred_game)
        type_index = dialog.type_combo.findData(inspection.inferred_mod_type)
        if game_index >= 0:
            dialog.game_combo.setCurrentIndex(game_index)
        if type_index >= 0:
            dialog.type_combo.setCurrentIndex(type_index)
        safe_name = "".join("_" if ch in '<>:"/\\|?*' else ch for ch in name).strip() or "Imported Mod"
        dialog.root_edit.setText(str(Path(self._default_projects_root()) / safe_name))
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        values = dialog.values()
        target = Path(values.pop("root")).resolve()
        if target.exists():
            QMessageBox.warning(self, "目标目录已存在", "安全导入要求使用尚不存在的新项目目录。")
            return
        pending = target.parent / f".{target.name}.onion-import-{inspection.sha256[:10]}.pending"

        def task(status, _cancel):
            try:
                if pending.exists():
                    shutil.rmtree(pending)
                project = create_mod_project(pending, **values)
                project.workflow.mode = "safe_edit"
                project.workflow.current_step = "package"
                self._apply_config_to_project(project)
                status("正在安全解包到 pending 工作区...")
                import_zipmod(project, inspection.path, status=status)
                if sha256_file(inspection.path) != inspection.sha256:
                    raise RuntimeError("来源 zipmod 在导入期间发生变化。")
                save_mod_project(project)
                target.parent.mkdir(parents=True, exist_ok=True)
                pending.replace(target)
                return target
            except Exception:
                if pending.exists():
                    shutil.rmtree(pending, ignore_errors=True)
                raise

        def finished(project_path):
            self.open_project(project_path)
            if inspection.warnings:
                self._log("导入检查提示：" + "；".join(inspection.warnings))

        self._start_task("正在创建安全编辑项目...", task, finished)

    def import_fbx(self):
        if self.project is None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "导入已绑骨 FBX", "", "FBX 模型 (*.fbx)", options=MOD_STUDIO_FILE_DIALOG_OPTIONS
        )
        if not path:
            return
        try:
            self._push_undo()
            relative = copy_asset_into_project(self.project, path, "Source")
            stem = Path(path).stem
            bundle = f"chara/onion/{self.project.project_id}/{stem.lower()}.unity3d"
            required = [] if self.project.mod_type == "accessory" else ["cf_J_Root", "cf_N_height"]
            self.project.assets.append(
                ModAsset(
                    kind="model",
                    source_path=relative,
                    name=stem,
                    bundle_name=bundle,
                    prefab_name=stem,
                    required_bones=required,
                )
            )
            save_mod_project(self.project)
            self.refresh_project_views()
        except Exception as exc:
            QMessageBox.warning(self, "导入 FBX 失败", str(exc))

    def import_texture(self):
        if self.project is None:
            return
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "导入贴图",
            "",
            "图片 (*.png *.tga *.jpg *.jpeg *.bmp *.psd)",
            options=MOD_STUDIO_FILE_DIALOG_OPTIONS,
        )
        try:
            if paths:
                self._push_undo()
            for path in paths:
                relative = copy_asset_into_project(self.project, path, "Textures")
                self.project.assets.append(ModAsset(kind="texture", source_path=relative, name=Path(path).stem))
            if paths:
                save_mod_project(self.project)
                self.refresh_project_views()
        except Exception as exc:
            QMessageBox.warning(self, "导入贴图失败", str(exc))

    def import_thumbnail(self):
        if self.project is None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "设置缩略图", "", "图片 (*.png *.jpg *.jpeg)", options=MOD_STUDIO_FILE_DIALOG_OPTIONS
        )
        if not path:
            return
        editor = ThumbnailEditorDialog(path, self)
        if editor.source.isNull():
            QMessageBox.warning(self, "缩略图无效", "无法读取所选图片。")
            return
        if editor.exec() != editor.DialogCode.Accepted:
            return
        pending = None
        try:
            self._push_undo()
            target = self.project.root / "Thumbnail" / f"{Path(path).stem}_thumbnail.png"
            pending = target.with_suffix(".pending.png")
            if not editor.processed_image().save(str(pending), "PNG"):
                raise ValueError("缩略图 PNG 写入失败。")
            os.replace(pending, target)
            self.project.thumbnail_path = target.relative_to(self.project.root).as_posix()
            thumbnail_bundle = str(
                self.project.build_options.get("thumbnail_bundle")
                or f"chara/onion/{self.project.project_id}/thumb.unity3d"
            )
            self.project.build_options["thumbnail_bundle"] = thumbnail_bundle
            for entry in self.project.list_entries:
                entry.thumb_ab = thumbnail_bundle
                entry.thumb_tex = target.stem
            save_mod_project(self.project)
            self.refresh_project_views()
            self.workflow_shell.refresh()
        except Exception as exc:
            if pending is not None:
                pending.unlink(missing_ok=True)
            QMessageBox.warning(self, "设置缩略图失败", str(exc))

    def load_preview_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "加载预览模型", "", "预览模型 (*.obj *.glb)", options=MOD_STUDIO_FILE_DIALOG_OPTIONS
        )
        if not path:
            return
        try:
            viewer = self._show_viewer()
            if Path(path).suffix.lower() == ".glb":
                viewer.load_glb(path)
            else:
                viewer.load_obj_paths([path], title=Path(path).stem)
        except Exception as exc:
            QMessageBox.warning(self, "预览加载失败", str(exc))

    def _choose_imported_bundle(self) -> str:
        if self.project is None:
            return ""
        imported = self.project.root / "Imported"
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 Imported 中的 Bundle", str(imported),
            "Unity Bundle (*.unity3d *.assetbundle *.bundle *.assets);;所有文件 (*.*)",
            options=MOD_STUDIO_FILE_DIALOG_OPTIONS,
        )
        if not path:
            return ""
        try:
            return Path(path).resolve().relative_to(imported.resolve()).as_posix()
        except ValueError:
            QMessageBox.warning(self, "路径无效", "只能编辑当前项目 Imported 目录中的安全副本。")
            return ""

    def safe_edit_material(self):
        self.stage_material_edit()

    def stage_material_edit(self):
        if self.project is None:
            return
        selected = self.workflow_shell.page_by_name["safe_edit"].selected_object("Material")
        if selected:
            bundle, object_name, path_id = selected
        else:
            bundle = self._choose_imported_bundle()
            if not bundle:
                return
            object_name, ok = QInputDialog.getText(self, "Material 对象", "现有 Material 的精确 m_Name：")
            if not ok or not object_name.strip():
                return
            path_id, ok = QInputDialog.getInt(self, "Material PathID", "PathID（0 表示按唯一名称查找）：", 0, 0, 2_147_483_647)
            if not ok:
                return
        property_name, ok = QInputDialog.getText(self, "材质属性", "现有属性名（例如 _Color）：")
        if not ok or not property_name.strip():
            return
        raw_value, ok = QInputDialog.getText(self, "属性值", "浮点数，或 RGBA（逗号分隔）：", text="1,1,1,1")
        if not ok:
            return
        try:
            values = tuple(float(part.strip()) for part in raw_value.split(","))
            value = values[0] if len(values) == 1 else values
            if isinstance(value, tuple) and len(value) not in {3, 4}:
                raise ValueError
        except ValueError:
            QMessageBox.warning(self, "属性值无效", "请输入一个浮点数或 3/4 个逗号分隔的颜色分量。")
            return
        self._push_undo()
        self.project.safe_edit_operations.append(
            SafeEditOperation(
                bundle_path=bundle,
                object_type="Material",
                object_name=object_name.strip(),
                path_id=path_id,
                property_name=property_name.strip(),
                value=list(value) if isinstance(value, tuple) else value,
            )
        )
        save_mod_project(self.project)
        self.workflow_shell.page_by_name["safe_edit"].refresh()
        self._log(f"已暂存 Material 操作：{object_name.strip()}/{property_name.strip()}")

    def safe_replace_texture(self):
        self.stage_texture_edit()

    def stage_texture_edit(self):
        if self.project is None:
            return
        selected = self.workflow_shell.page_by_name["safe_edit"].selected_object("Texture2D")
        if selected:
            bundle, object_name, path_id = selected
        else:
            bundle = self._choose_imported_bundle()
            if not bundle:
                return
            object_name, ok = QInputDialog.getText(self, "Texture2D 对象", "现有 Texture2D 的精确 m_Name：")
            if not ok or not object_name.strip():
                return
            path_id, ok = QInputDialog.getInt(self, "Texture2D PathID", "PathID（0 表示按唯一名称查找）：", 0, 0, 2_147_483_647)
            if not ok:
                return
        image_path, _ = QFileDialog.getOpenFileName(
            self,
            "选择替换图片",
            "",
            "图片 (*.png *.tga *.jpg *.jpeg *.bmp)",
            options=MOD_STUDIO_FILE_DIALOG_OPTIONS,
        )
        if not image_path:
            return
        try:
            relative = copy_asset_into_project(self.project, image_path, "Textures")
        except Exception as exc:
            QMessageBox.warning(self, "图片导入失败", str(exc))
            return
        self._push_undo()
        self.project.safe_edit_operations.append(
            SafeEditOperation(
                bundle_path=bundle,
                object_type="Texture2D",
                object_name=object_name.strip(),
                path_id=path_id,
                replacement_path=relative,
            )
        )
        save_mod_project(self.project)
        self.workflow_shell.page_by_name["safe_edit"].refresh()
        self._log(f"已暂存 Texture2D 替换：{object_name.strip()}")

    def apply_staged_edits(self):
        if self.project is None:
            return
        pending = [item for item in self.project.safe_edit_operations if not item.applied]
        if not pending:
            QMessageBox.information(self, "没有待处理操作", "安全编辑清单中没有尚未应用的操作。")
            return

        def task(status, _cancel):
            grouped: dict[str, list] = {}
            for operation in pending:
                grouped.setdefault(operation.bundle_path, []).append(operation)
            results = []
            for bundle, operations in grouped.items():
                status(f"正在安全写回并回读：{bundle}")
                material_edits = [
                    MaterialValueEdit(
                        item.object_name,
                        item.property_name,
                        tuple(item.value) if isinstance(item.value, list) else item.value,
                        item.path_id,
                    )
                    for item in operations if item.object_type == "Material"
                ]
                replacements = [
                    TextureReplacement(item.object_name, item.replacement_path, item.path_id)
                    for item in operations if item.object_type == "Texture2D"
                ]
                result = apply_safe_unity_edits(
                    self.project,
                    bundle,
                    material_edits=material_edits,
                    texture_replacements=replacements,
                )
                if not result.ok:
                    raise RuntimeError("；".join(result.errors or [f"安全写回失败：{bundle}"]))
                for item in operations:
                    item.applied = True
                results.append(result)
            save_mod_project(self.project)
            return results

        self._start_task("正在应用安全编辑操作...", task, self._staged_edits_finished)

    def _staged_edits_finished(self, results):
        self.refresh_project_views()
        self.workflow_shell.page_by_name["safe_edit"].refresh()
        self.workflow_shell.show_task(f"安全编辑完成：{len(results)} 个 Bundle 已回读验证。", running=False)
        self._log(f"安全编辑完成：{len(results)} 个 Bundle。")

    def _safe_edit_finished(self, result):
        if not result.ok:
            message = "；".join(result.errors or ["安全写回失败。"])
            self.build_status.setText(message)
            self._log(message)
            QMessageBox.warning(self, "安全写回失败", message)
            return
        self.refresh_project_views()
        self.build_status.setText(f"安全写回完成：{result.output_path}")
        self._log("安全写回完成：" + "；".join(result.applied))

    def export_selected_asset(self):
        item = self.project_tree.currentItem()
        source = Path(str(item.data(0, Qt.ItemDataRole.UserRole))) if item and item.data(0, Qt.ItemDataRole.UserRole) else None
        if source is None or not source.is_file():
            QMessageBox.information(self, "未选择资源", "请先在 Project 树中选择一个文件。")
            return
        target, _ = QFileDialog.getSaveFileName(
            self, "导出资源", source.name, options=MOD_STUDIO_FILE_DIALOG_OPTIONS
        )
        if target:
            shutil.copy2(source, target)

    def edit_chalist(self):
        if self.project is None:
            return
        dialog = ModListEditorDialog(self.project.list_entries, self, mod_type=self.project.mod_type)
        if dialog.exec() == dialog.DialogCode.Accepted:
            self._push_undo()
            self.project.list_entries = dialog.entries
            for entry in self.project.list_entries:
                matches = [
                    asset for asset in self.project.assets
                    if asset.kind == "model"
                    and asset.bundle_name.casefold() == entry.main_ab.casefold()
                    and (asset.prefab_name or asset.name).casefold() == entry.main_data.casefold()
                ]
                if len(matches) == 1:
                    entry.asset_id = matches[0].resource_id
            save_mod_project(self.project)
            self.refresh_project_views()
            self.workflow_shell.refresh()

    def validate_current_project(self):
        if self.project is None:
            return
        self.save_project()

        def task(status, _cancel):
            status("正在校验项目结构、GUID/ID 冲突和 Unity 环境...")
            return self.readiness_diagnostics()

        self._start_task("校验项目", task, self._validation_finished)

    def _validation_finished(self, diagnostics):
        self.last_diagnostics = list(diagnostics)
        self._show_diagnostics(diagnostics)
        self.workflow_shell.validation_page.show_diagnostics(diagnostics)
        self._last_validation_error_count = sum(item.severity == "error" for item in diagnostics)
        self.build_status.setText(f"校验完成：阻断 {self._last_validation_error_count}，警告 {sum(item.severity == 'warning' for item in diagnostics)}")
        self.workflow_shell.refresh_header()

    def build_current_project(self):
        if self.project is None:
            return
        self.save_project()
        readiness = self.readiness_diagnostics()
        if any(item.severity == "error" for item in readiness):
            self.last_diagnostics = readiness
            self.workflow_shell.validation_page.show_diagnostics(readiness)
            self.workflow_shell.go_to_step("validation")
            QMessageBox.warning(self, "构建已锁定", "项目仍有阻断项，请在校验页逐项修复。")
            return
        needs_unity = self.project.workflow.mode != "safe_edit" and any(asset.kind == "model" for asset in self.project.assets)
        environment = validate_unity_environment(self.project) if needs_unity else None
        if environment is not None and not environment.ok:
            self.show_unity_environment()
            return
        bridge = self._bridge_path()
        if bridge is None:
            QMessageBox.warning(self, "构建桥缺失", "未找到 tools/unity_mod_bridge/Assets/Editor/OnionModBuilder.cs。")
            return
        self._push_undo()

        def task(status, cancel):
            if needs_unity:
                unity_result = run_unity_build(self.project, bridge, status_callback=status, cancel_event=cancel)
                if not unity_result.ok:
                    raise RuntimeError("Unity 构建失败：" + "；".join(unity_result.errors or [f"退出码 {unity_result.exit_code}"]))
                status("Unity 构建完成，正在生成并回读 zipmod...")
            else:
                status("既有 zipmod 安全编辑模式：正在重新打包并回读...")
            report = build_zipmod(self.project, status=status)
            if not report.ok:
                raise RuntimeError("zipmod 构建校验失败。")
            return report

        self._start_task("构建 zipmod", task, self._build_finished)

    def _build_finished(self, report):
        self.build_status.setText(f"构建成功：{report.output_path}")
        self._show_diagnostics(report.diagnostics)
        self._log(f"构建成功：{report.output_path}")
        self.refresh_project_views()
        self.workflow_shell.refresh()
        preview_paths = [
            self.project.owned_path(path) for path in (self.project.build_options.get("preview_paths") or [])
            if self.project.owned_path(path).is_file()
        ] if self.project else []
        if preview_paths:
            try:
                self._ensure_viewer().load_obj_paths(preview_paths, title=self.project.manifest.name)
            except Exception as exc:
                self._log(f"构建成功，但预览 OBJ 加载失败：{exc}")
        QMessageBox.information(self, "构建完成", f"zipmod 已生成并回读验证：\n{report.output_path}")

    def install_current_build(self):
        if self.project is None:
            return
        last_build = self.project.build_options.get("last_successful_build") or {}
        package = Path(str(last_build.get("output_path") or ""))
        if not package.is_file():
            QMessageBox.information(self, "没有有效构建产物", "请先完成一次通过回读校验的构建。")
            return
        paths = getattr(self.owner, "koi_paths", {}) or {}
        mods_dir = str(paths.get(f"{self.project.target_game}_mods") or "")
        if not mods_dir:
            mods_dir = QFileDialog.getExistingDirectory(
                self, "选择游戏 Mods 目录", "", options=MOD_STUDIO_FILE_DIALOG_OPTIONS
            )
        if not mods_dir:
            return
        if QMessageBox.question(
            self,
            "安装构建副本",
            f"确认复制到：\n{mods_dir}\n\n不会覆盖或删除同 GUID Mod；发现冲突时，新副本会以 .disabled 安装。",
        ) != QMessageBox.StandardButton.Yes:
            return
        self._start_task(
            "安装构建副本",
            lambda status, _cancel: (
                status("正在校验并复制构建副本...")
                or install_zipmod_copy(self.project, package, mods_dir, allow_disabled_conflict=True)
            ),
            self._install_finished,
        )

    def _install_finished(self, target):
        self._log(f"已安装构建副本：{target}")
        self.build_status.setText(f"安装完成：{target}")
        try:
            from ui.mod_repository import auto_load_zipmod_index_on_startup
            auto_load_zipmod_index_on_startup(self.owner, force=True)
        except Exception as exc:
            self._log(f"安装完成，但 Mod 索引刷新失败：{exc}")
        QMessageBox.information(self, "安装完成", f"已安装：\n{target}\n\n请启动游戏并检查 Sideloader 日志与实际外观。")

    def validate_game_logs(self):
        if self.project is None:
            return
        paths = getattr(self.owner, "koi_paths", {}) or {}
        bepinex = str(paths.get(f"{self.project.target_game}_bepinex") or "")
        if not bepinex:
            bepinex = QFileDialog.getExistingDirectory(
                self,
                "选择 BepInEx 目录",
                self.project.game_root,
                options=MOD_STUDIO_FILE_DIALOG_OPTIONS,
            )
        if not bepinex:
            return
        result = validate_sideloader_logs(self.project, bepinex)
        self._last_game_validation_ok = result.ok
        lines = [
            f"GUID：{self.project.manifest.guid}",
            f"日志识别：{'是' if result.guid_found else '否'}",
            "",
            *(result.matches[:12] or result.errors),
            "",
            "日志识别不能替代游戏内外观检查。",
        ]
        self._log("游戏回读验证：" + ("通过" if result.ok else "未通过"))
        if result.ok:
            QMessageBox.information(self, "游戏回读验证通过", "\n".join(lines))
        else:
            QMessageBox.warning(self, "游戏回读验证未通过", "\n".join(lines))

    def refresh_project_views(self):
        self.project_tree.clear()
        self.hierarchy_tree.clear()
        if self.project is None:
            return
        directory_labels = (
            ("Source", "来源模型"),
            ("Textures", "贴图"),
            ("Thumbnail", "缩略图"),
            ("Imported", "Imported Bundle"),
            ("Build", "构建输出"),
            ("dist", "最终产物"),
            ("reports", "报告"),
        )
        for directory, label in directory_labels:
            root_path = self.project.root / directory
            root_item = QTreeWidgetItem([label, ""])
            self.project_tree.addTopLevelItem(root_item)
            if root_path.exists():
                files = (item for item in root_path.rglob("*") if item.is_file())
                if directory == "Build":
                    files = (item for item in files if "PreviewCache" not in item.relative_to(root_path).parts)
                    if not self.show_internal_files:
                        files = (item for item in files if item.name not in {"unity_request.json", "unity_result.json"})
                for path in sorted(files, key=lambda item: item.as_posix().casefold())[:500]:
                    child = QTreeWidgetItem([path.relative_to(root_path).as_posix(), self._file_status(path)])
                    child.setData(0, Qt.ItemDataRole.UserRole, str(path))
                    root_item.addChild(child)
        if self.show_internal_files:
            cache_root = self.project.root / "Build" / "PreviewCache"
            derived_item = QTreeWidgetItem(["派生文件 / PreviewCache", "高级"])
            self.project_tree.addTopLevelItem(derived_item)
            if cache_root.is_dir():
                for path in sorted((item for item in cache_root.rglob("*") if item.is_file()), key=lambda item: item.as_posix().casefold())[:500]:
                    child = QTreeWidgetItem([path.relative_to(cache_root).as_posix(), self._file_status(path)])
                    child.setData(0, Qt.ItemDataRole.UserRole, str(path))
                    derived_item.addChild(child)
        scene_root = QTreeWidgetItem([self.project.manifest.name, "Mod"])
        self.hierarchy_tree.addTopLevelItem(scene_root)
        for asset_index, asset in enumerate(self.project.assets):
            asset_item = QTreeWidgetItem([asset.name or Path(asset.source_path).stem, asset.kind])
            asset_item.setData(0, Qt.ItemDataRole.UserRole, asset_index)
            scene_root.addChild(asset_item)
            if asset.kind == "model":
                asset_item.addChild(QTreeWidgetItem([asset.prefab_name or asset.name, "Prefab"] ))
                asset_item.addChild(QTreeWidgetItem([asset.bundle_name, "AssetBundle"] ))
                for bone in asset.required_bones:
                    asset_item.addChild(QTreeWidgetItem([bone, "Required Bone"] ))
        if self.project.list_entries:
            list_root = QTreeWidgetItem(["ChaListData", "列表条目"])
            scene_root.addChild(list_root)
            for entry_index, entry in enumerate(self.project.list_entries):
                entry_item = QTreeWidgetItem([entry.name, entry.category])
                entry_item.setData(0, Qt.ItemDataRole.UserRole + 1, entry_index)
                list_root.addChild(entry_item)
            list_root.setExpanded(True)
        scene_root.setExpanded(True)

    @staticmethod
    def _file_status(path: Path) -> str:
        return f"{path.stat().st_size / 1024:.1f} KB"

    def _project_selection_changed(self):
        item = self.project_tree.currentItem()
        value = item.data(0, Qt.ItemDataRole.UserRole) if item else ""
        self.selected_asset_label.setText(str(value or "未选择资源"))
        if not value or self.project is None:
            return
        source = Path(str(value))
        if not source.is_file():
            return
        suffix = source.suffix.casefold()
        if suffix in {".obj", ".glb"}:
            try:
                viewer = self._show_viewer()
                if suffix == ".glb":
                    viewer.load_glb(source)
                else:
                    selected_mesh = self._scene_mesh_for_path(source)
                    if selected_mesh is None and source.parent.parent.name == "PreviewCache":
                        siblings = sorted(source.parent.glob("*.obj"), key=lambda path: path.name.casefold())
                        if siblings:
                            viewer.load_obj_paths(siblings, title=source.parent.name)
                            selected_mesh = self._scene_mesh_for_path(source)
                    if selected_mesh is None:
                        viewer.load_obj_paths([source], title=source.stem)
                        selected_mesh = self._scene_mesh_for_path(source)
                    if selected_mesh is not None:
                        viewer.set_selected_mesh(selected_mesh)
                        viewer.focus_mesh(selected_mesh)
                self.build_status.setText(f"已聚焦场景资源：{source.name}；点击“聚焦全部”返回整体视图。")
            except Exception as exc:
                self._log(f"场景预览加载失败：{exc}")
            return
        if suffix in {".unity3d", ".bundle", ".assetbundle", ".assets"}:
            matches = self._list_entries_for_bundle(source)
            root_name = matches[0].main_data if matches else ""
            if len(matches) > 1:
                self._log(
                    f"Bundle 对应 {len(matches)} 个 ChaListData 条目，默认预览 {matches[0].name}；"
                    "可在 Hierarchy 的 ChaListData 中切换。"
                )
            self._start_bundle_preview(source, root_name=root_name)

    def _start_bundle_preview(self, source: Path, *, root_name: str = ""):
        if self.project is None:
            return
        if self.task_thread is not None and self.task_thread.isRunning():
            self.build_status.setText("当前任务结束后，请重新选择 Bundle 进行预览。")
            return
        self._log(f"已选择 Bundle，正在提取可预览 Mesh：{source.name}")
        self._start_task(
            "正在解析 Bundle Mesh...",
            lambda status, cancel: export_imported_bundle_preview(
                self.project,
                source,
                status=status,
                cancel_event=cancel,
                root_name=root_name,
            ),
            self._bundle_preview_finished,
        )

    def _bundle_preview_finished(self, result: BundlePreviewResult):
        for message in result.warnings:
            self._log(f"Bundle 预览警告：{message}")
        for message in result.errors:
            self._log(f"Bundle 预览错误：{message}")
        if not result.obj_paths:
            message = "；".join(result.errors or result.warnings or ["Bundle 中没有可预览 Mesh。"])
            self._show_viewer().set_status_scene(message)
            self.build_status.setText(message)
            return
        source_name = Path(result.source_path).name
        try:
            scene = self._show_viewer().load_obj_paths(result.obj_paths, title=source_name)
            cache_label = "（缓存）" if result.cached else ""
            target_label = f"MainData {result.root_name}，" if result.root_name else ""
            message = (
                f"Bundle 预览已加载{cache_label}：{target_label}{result.exported_count} 个 Mesh，"
                f"顶点 {scene.vertex_count}，三角面 {scene.triangle_count}。"
            )
            self.build_status.setText(message)
            self._log(message)
        except Exception as exc:
            message = f"OBJ 已导出，但场景加载失败：{exc}"
            self.build_status.setText(message)
            self._log(message)

    def _hierarchy_selection_changed(self):
        if self.project is None:
            return
        item = self.hierarchy_tree.currentItem()
        entry_index = item.data(0, Qt.ItemDataRole.UserRole + 1) if item else None
        if entry_index is not None:
            try:
                entry = self.project.list_entries[int(entry_index)]
            except (IndexError, TypeError, ValueError):
                return
            bundle = self._bundle_path_for_list_entry(entry)
            self.selected_asset_label.setText(
                f"ChaListData：{entry.name}\nMainAB：{entry.main_ab}\nMainData：{entry.main_data}"
            )
            if bundle is None:
                self.build_status.setText(f"未找到列表条目引用的 MainAB：{entry.main_ab}")
                return
            self._start_bundle_preview(bundle, root_name=entry.main_data)
            return
        value = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        if value is None:
            return
        try:
            asset = self.project.assets[int(value)]
        except (IndexError, TypeError, ValueError):
            return
        self.selected_asset_label.setText(asset.source_path)
        self.asset_bundle_edit.setText(asset.bundle_name)
        self.asset_prefab_edit.setText(asset.prefab_name)
        self.asset_shader_edit.setText(asset.shader)
        self.asset_attachment_edit.setText(asset.attachment_point)
        self.asset_bones_edit.setText(", ".join(asset.required_bones))
        self.asset_materials_edit.setText("; ".join(f"{key}={value}" for key, value in asset.material_slots.items()))

    def _bundle_path_for_list_entry(self, entry: ModListEntry) -> Path | None:
        if self.project is None or not entry.main_ab:
            return None
        imported = self.project.root / "Imported"
        relative = entry.main_ab.replace("\\", "/").lstrip("/")
        for candidate in (imported / relative, imported / "abdata" / relative):
            if candidate.is_file():
                return candidate
        folded = relative.casefold()
        return next(
            (
                path
                for path in imported.rglob("*")
                if path.is_file()
                and path.relative_to(imported).as_posix().casefold() in {folded, f"abdata/{folded}"}
            ),
            None,
        )

    def _list_entries_for_bundle(self, source: Path) -> list[ModListEntry]:
        if self.project is None:
            return []
        imported = self.project.root / "Imported"
        try:
            relative = source.resolve().relative_to(imported.resolve()).as_posix().casefold()
        except ValueError:
            return []
        without_abdata = relative.removeprefix("abdata/")
        matches = [
            entry
            for entry in self.project.list_entries
            if entry.main_ab.replace("\\", "/").lstrip("/").casefold() in {relative, without_abdata}
        ]
        priority = {
            "top": 0,
            "bottom": 1,
            "bra": 2,
            "shorts": 3,
            "pantyhose": 4,
            "socks": 5,
            "shoes": 6,
            "gloves": 7,
        }
        return sorted(matches, key=lambda entry: (priority.get(entry.category, 20), entry.name.casefold()))

    def _apply_asset_inspector(self):
        if self.project is None:
            return
        item = self.hierarchy_tree.currentItem()
        value = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        try:
            asset = self.project.assets[int(value)]
        except (IndexError, TypeError, ValueError):
            QMessageBox.information(self, "未选择模型", "请在 Hierarchy 中选择模型或贴图资源。")
            return
        material_slots: dict[str, str] = {}
        for chunk in self.asset_materials_edit.text().split(";"):
            if not chunk.strip():
                continue
            if "=" not in chunk:
                QMessageBox.warning(self, "材质映射无效", f"缺少等号：{chunk.strip()}")
                return
            material_name, texture_path = chunk.split("=", 1)
            material_slots[material_name.strip()] = texture_path.strip().replace("\\", "/")
        self._push_undo()
        asset.bundle_name = self.asset_bundle_edit.text().strip().replace("\\", "/")
        asset.prefab_name = self.asset_prefab_edit.text().strip()
        asset.shader = self.asset_shader_edit.text().strip()
        asset.attachment_point = self.asset_attachment_edit.text().strip()
        asset.required_bones = [item.strip() for item in self.asset_bones_edit.text().split(",") if item.strip()]
        asset.material_slots = material_slots
        if self.project.mod_type == "accessory" and asset.attachment_point:
            for entry in self.project.list_entries:
                if entry.main_data.casefold() == (asset.prefab_name or asset.name).casefold():
                    entry.extra["Parent"] = asset.attachment_point
        save_mod_project(self.project)
        self.refresh_project_views()
        self._log(f"资源设置已更新：{asset.name}")

    def _show_diagnostics(self, diagnostics):
        self.validation_table.setRowCount(len(diagnostics))
        for row, item in enumerate(diagnostics):
            for column, value in enumerate((item.severity, item.code, item.message, item.path)):
                self.validation_table.setItem(row, column, QTableWidgetItem(str(value)))
        self.validation_table.resizeColumnsToContents()

    def show_input_contract(self):
        QMessageBox.information(
            self,
            "FBX 输入规范",
            "服装和发型必须是已完成 KK 骨骼命名与蒙皮权重的 FBX。\n"
            "饰品可使用静态 Mesh。工具不会自动绑骨，也不会静默修复缺失骨骼。\n"
            "正式构建前必须在合法模板工程中提供所选 KK Shader。",
        )

    def show_unity_environment(self):
        if self.project is None:
            QMessageBox.information(self, "Unity 环境", "请先打开项目。")
            return
        status = validate_unity_environment(self.project)
        details = [
            f"期望版本：{status.expected_version}",
            f"检测版本：{status.detected_version or '未知'}",
            f"Editor：{status.editor_path or '未配置'}",
            f"模板：{status.template_path or '未配置'}",
            f"许可证：{status.license_status}",
            "",
            *(status.messages or ["环境检查通过。"]),
        ]
        QMessageBox.information(self, "Unity 环境检查" if status.ok else "Unity 环境未就绪", "\n".join(details))

    def _bridge_path(self) -> Path | None:
        relative = Path("tools") / "unity_mod_bridge" / "Assets" / "Editor" / "OnionModBuilder.cs"
        candidates = [
            Path(getattr(sys, "_MEIPASS", "")) / relative if getattr(sys, "_MEIPASS", "") else None,
            Path(getattr(self.owner, "app_dir", "")) / relative if getattr(self.owner, "app_dir", "") else None,
            Path(__file__).resolve().parents[2] / relative,
        ]
        return next((path for path in candidates if path is not None and path.is_file()), None)

    def readiness_diagnostics(self, *, include_conflicts: bool = True) -> list[BuildDiagnostic]:
        if self.project is None:
            return []
        diagnostics = validate_project(
            self.project,
            conflict_roots=(self.project.build_options.get("conflict_roots") or ()) if include_conflicts else (),
            phase="readiness",
        )
        needs_unity = self.project.workflow.mode != "safe_edit" and any(asset.kind == "model" for asset in self.project.assets)
        if needs_unity:
            environment = validate_unity_environment(self.project)
            diagnostics.extend(
                BuildDiagnostic("error", "unity_environment", message, step="validation", fix_target="source")
                for message in environment.messages
            )
        return diagnostics

    def task_running(self) -> bool:
        return bool(self.task_thread is not None and self.task_thread.isRunning())

    def analyze_models(self):
        if self.project is None:
            return
        models = [asset for asset in self.project.assets if asset.kind == "model"]
        if not models:
            QMessageBox.information(self, "没有模型", "请先在来源步骤导入 FBX。")
            return
        environment = validate_unity_environment(self.project)
        if not environment.ok:
            self.show_unity_environment()
            return
        bridge = self._bridge_path()
        if bridge is None:
            QMessageBox.warning(self, "分析桥缺失", "未找到 OnionModBuilder.cs。")
            return

        def task(status, cancel):
            result = run_unity_analysis(self.project, bridge, status_callback=status, cancel_event=cancel)
            if not result.ok:
                raise RuntimeError("Unity 分析失败：" + "；".join(result.errors or [f"退出码 {result.exit_code}"]))
            return result

        self._start_task("正在使用匹配 Unity 分析 FBX...", task, self._analysis_finished)

    def _analysis_finished(self, result):
        self.current_analysis = dict(result.analysis or {})
        self.workflow_shell.model_page.refresh()
        preview_paths = [Path(path) for path in result.preview_paths if Path(path).is_file()]
        if preview_paths:
            self._show_viewer().load_obj_paths(preview_paths, title=self.project.manifest.name if self.project else "模型分析")
        self.workflow_shell.show_task("Unity 模型分析完成。", running=False)
        self.workflow_shell.refresh()

    def analyze_bundle(self, source: Path):
        if self.project is None:
            return
        try:
            relative = source.resolve().relative_to((self.project.root / "Imported").resolve()).as_posix()
        except ValueError:
            QMessageBox.warning(self, "路径无效", "只能分析当前项目 Imported 中的只读 Bundle。")
            return
        self._start_task(
            "正在深度分析 Imported Bundle...",
            lambda status, _cancel: (status("正在读取对象、Renderer、Mesh、Material 和 Texture2D...") or analyze_imported_bundle(self.project, relative)),
            self._bundle_analysis_finished,
        )

    def _bundle_analysis_finished(self, result):
        self.current_bundle_analysis = result
        lines = [
            f"Bundle：{result.source_path}",
            f"Unity：{', '.join(result.unity_versions) or '未知'}",
            f"对象：{sum(result.object_counts.values())}",
            "",
            *(f"{key}: {value}" for key, value in result.object_counts.items()),
        ]
        self.workflow_shell.page_by_name["source"].detail.setText("\n".join(lines))
        self.workflow_shell.model_page.detail.setPlainText("\n".join(lines))
        self.workflow_shell.page_by_name["safe_edit"].refresh()
        self._log(f"Bundle 深度分析完成：{result.source_path}，对象 {sum(result.object_counts.values())}。")
        self.workflow_shell.show_task("Bundle 深度分析完成。", running=False)

    def export_diagnostics(self):
        if self.project is None:
            return
        target, _ = QFileDialog.getSaveFileName(
            self,
            "导出诊断包",
            f"{self.project.manifest.name}_diagnostics.zip",
            "ZIP (*.zip)",
            options=MOD_STUDIO_FILE_DIALOG_OPTIONS,
        )
        if not target:
            return
        if not target.lower().endswith(".zip"):
            target += ".zip"
        import zipfile
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in [self.project.metadata_path, *(self.project.root / "reports").glob("*")]:
                if path.is_file():
                    archive.write(path, path.relative_to(self.project.root).as_posix())
        self._log(f"诊断包已导出：{target}")

    def viewer_reset(self):
        self._show_viewer().reset_view()

    def _scene_mesh_for_path(self, source: Path):
        viewer = self.viewer
        scene = getattr(viewer, "_scene", None) if viewer is not None else None
        if scene is None:
            return None
        try:
            expected = source.resolve()
        except Exception:
            expected = source
        for mesh in scene.meshes:
            try:
                if Path(mesh.source_path).resolve() == expected:
                    return mesh
            except Exception:
                continue
        return None

    def viewer_focus_selected(self):
        item = self.project_tree.currentItem()
        value = item.data(0, Qt.ItemDataRole.UserRole) if item else ""
        mesh = self._scene_mesh_for_path(Path(str(value))) if value else None
        if mesh is None:
            QMessageBox.information(self, "未选择 Mesh", "请先在 Project 中选择当前场景内的 OBJ Mesh。")
            return
        viewer = self._show_viewer()
        viewer.set_selected_mesh(mesh)
        viewer.focus_mesh(mesh)

    def viewer_focus_name(self, mesh_name: str):
        if self.viewer is None:
            return
        scene = getattr(self.viewer, "_scene", None)
        if scene is None:
            return
        wanted = str(mesh_name or "").casefold()
        mesh = next((item for item in scene.meshes if item.name.casefold() == wanted), None)
        if mesh is None:
            mesh = next((item for item in scene.meshes if wanted and wanted in item.name.casefold()), None)
        if mesh is not None:
            self.viewer.set_selected_mesh(mesh)
            self.viewer.focus_mesh(mesh)

    def reset_dock_layout(self):
        for dock in (self.project_dock, self.hierarchy_dock, self.inspector_dock, self.bottom_dock):
            dock.show()
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.project_dock)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.hierarchy_dock)
        self.tabifyDockWidget(self.project_dock, self.hierarchy_dock)
        self.project_dock.raise_()
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.inspector_dock)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.bottom_dock)
        self.resizeDocks([self.project_dock, self.inspector_dock], [280, 360], Qt.Orientation.Horizontal)
        self.resizeDocks([self.bottom_dock], [220], Qt.Orientation.Vertical)
        if not self.advanced_mode:
            for dock in (self.project_dock, self.hierarchy_dock, self.inspector_dock, self.bottom_dock):
                dock.hide()

    def _restore_layout_state(self):
        paths = getattr(self.owner, "koi_paths", {}) or {}
        encoded = str(paths.get("mod_studio_layout_state") or "")
        if encoded:
            try:
                self.restoreState(QByteArray.fromBase64(encoded.encode("ascii")))
            except Exception:
                pass

    def closeEvent(self, event):
        if self.task_thread is not None and self.task_thread.isRunning():
            self.task_thread.cancel()
            self.task_thread.wait(3000)
        paths = getattr(self.owner, "koi_paths", {}) or {}
        paths["mod_studio_layout_state"] = bytes(self.saveState().toBase64()).decode("ascii")
        self.owner.koi_paths = paths
        save = getattr(self.owner, "save_config", None)
        if callable(save):
            save()
        if self.viewer is not None:
            self.viewer.dispose()
        super().closeEvent(event)

    def save_scene_screenshot(self):
        start = str((self.project.root / "reports" / "scene.png") if self.project else (Path.home() / "onion_mod_scene.png"))
        path, _ = QFileDialog.getSaveFileName(
            self, "保存 Scene 截图", start, "PNG (*.png)", options=MOD_STUDIO_FILE_DIALOG_OPTIONS
        )
        if not path:
            return
        if not path.lower().endswith(".png"):
            path += ".png"
        if not self._show_viewer().save_screenshot(path):
            QMessageBox.warning(self, "截图失败", "Scene 截图未能保存。")

    def _start_task(self, label: str, callback: Callable, finished: Callable):
        if self.task_thread is not None and self.task_thread.isRunning():
            QMessageBox.information(self, "任务运行中", "请先等待或取消当前任务。")
            return
        self.build_progress.setRange(0, 0)
        self.build_status.setText(label)
        self.workflow_shell.show_task(label, running=True)
        self.cancel_action.setEnabled(True)
        for action in (self.build_action, self.install_action, self.import_fbx_action, self.import_texture_action, self.import_thumbnail_action):
            action.setEnabled(False)
        thread = _CallableThread(callback, self)
        self.task_thread = thread
        thread.status.connect(self._on_task_status)
        thread.succeeded.connect(lambda result, callback=finished: self._task_succeeded(result, callback))
        thread.failed.connect(self._task_failed)
        thread.finished.connect(thread.deleteLater)
        thread.start()

    def _on_task_status(self, value):
        event = value if isinstance(value, TaskEvent) else TaskEvent("task", str(value))
        text = event.message
        self.build_status.setText(text)
        self.workflow_shell.show_task(text, running=True)
        if event.total > 0:
            self.workflow_shell.progress.setRange(0, event.total)
            self.workflow_shell.progress.setValue(event.current)
        self._log(text)

    def _task_succeeded(self, result, callback: Callable):
        self._task_cleanup()
        callback(result)

    def _task_cleanup(self, *_):
        self.build_progress.setRange(0, 1)
        self.build_progress.setValue(1)
        self.cancel_action.setEnabled(False)
        self._set_project_enabled(self.project is not None)
        self.task_thread = None
        self.workflow_shell.show_task("任务完成。", running=False)
        if self.project is not None:
            self.workflow_shell.refresh_header()

    def _task_failed(self, message: str):
        self._task_cleanup()
        self.build_status.setText(message)
        self.workflow_shell.show_task(f"任务失败：{message}", running=False)
        self._log(f"任务失败：{message}")
        QMessageBox.warning(self, "任务失败", message)

    def _task_refresh_done(self, message: str):
        if self.project is not None:
            self.project = load_mod_project(self.project.root)
            self._apply_config_to_project(self.project)
        self.refresh_project_views()
        if self.project is not None:
            self.workflow_shell.set_project(self.project)
        self.build_status.setText(message)
        self._log(message)

    def cancel_task(self):
        if self.task_thread is not None:
            self.task_thread.cancel()
            self.build_status.setText("正在取消任务...")
            self.workflow_shell.show_task("正在取消任务...", running=True)

    def _log(self, text: str):
        self.console.appendPlainText(text)
        if hasattr(self, "workflow_shell"):
            self.workflow_shell.append_log(text)
        logger = getattr(self.owner, "log", None)
        if callable(logger):
            logger(f"[Mod 制作] {text}")

    def _recent_projects(self) -> list[str]:
        paths = getattr(self.owner, "koi_paths", {}) or {}
        values = paths.get("mod_studio_recent_projects") or []
        return [str(item) for item in values if Path(str(item)).exists()][:10]

    def _remember_recent(self, path: Path):
        paths = getattr(self.owner, "koi_paths", {}) or {}
        current = [str(path), *[item for item in self._recent_projects() if Path(item) != path]][:10]
        paths["mod_studio_recent_projects"] = current
        self.owner.koi_paths = paths
        save = getattr(self.owner, "save_config", None)
        if callable(save):
            save()
        self._refresh_recent_menu()

    def _refresh_recent_menu(self):
        if not hasattr(self, "recent_menu"):
            return
        self.recent_menu.clear()
        recent = self._recent_projects()
        if not recent:
            empty = self.recent_menu.addAction("无最近项目")
            empty.setEnabled(False)
            return
        for path in recent:
            action = self.recent_menu.addAction(path)
            action.triggered.connect(lambda _checked=False, value=path: self.open_project(value))
