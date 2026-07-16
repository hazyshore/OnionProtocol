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
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSlider,
    QToolBar,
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
    MorphEditOperation,
    RebuildTarget,
    MeshOperation,
    RendererEditOperation,
    BoneEditOperation,
    AssetEditOperation,
    BundleAssetRef,
    TemplateRetargetOperation,
    TemplateMaterialOverride,
    ComponentReferenceBinding,
    build_zipmod,
    compare_rebuild_inventories,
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
    run_unity_rebuild_command,
    run_unity_template_command,
    run_blender_conversion,
    snapshot_rebuild_inputs,
    register_rebuild_output,
    rebuild_target_fingerprint,
    save_mod_project,
    validate_project,
    validate_sideloader_logs,
    validate_unity_environment,
    import_template_source,
    import_template_companions,
    infer_template_contract,
    validate_template_step,
    safe_template_bundle_name,
    TextureAssetRef,
    TexturePreviewResult,
    decode_texture_preview,
    extract_bundle_texture_copy,
    index_all_project_textures,
    prune_texture_cache,
    LowLevelEditOperation,
    BoneMapping,
    RendererReplacement,
    SubmeshOperation,
    inspect_bundle_document,
    create_bundle_transaction,
    apply_bundle_transaction,
    export_bundle_asset,
    create_builtin_mod_project,
    import_model_document,
    build_bundle_patch,
    import_component_donor,
    export_project_fbx,
    export_bundle_renderer_fbx,
    export_bundle_renderer_glb,
    begin_editor_transaction,
    create_macro_document,
    replay_macro_document,
)
from core.koi_mod_studio import (
    MaterialValueEdit,
    SafeEditOperation,
    TextureReplacement,
    apply_safe_unity_edits,
)
from core.koi_mod_studio.project import copy_asset_into_project, sha256_file
from core.koi_preview_engine.scene import PreviewScene, load_glb_preview_scene
from ui.preview_scene_view.viewer import Enhanced3DViewer

from .dialogs import ModListEditorDialog, NewModProjectDialog, ThumbnailEditorDialog
from .dark_style import MOD_STUDIO_FILE_DIALOG_OPTIONS, apply_mod_studio_dark_style
from .workflow import WorkflowShell
from .texture_widgets import (
    StudioSelection,
    StudioSelectionController,
    TextureBrowserWidget,
    TextureDropFilter,
    TextureInspectorWidget,
    TexturePreviewPanel,
)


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
        self.setMinimumSize(1180, 720)
        apply_mod_studio_dark_style(self)
        self.owner = owner
        self.project: ModProject | None = None
        self.task_thread: _CallableThread | None = None
        self.texture_thumbnail_thread: _CallableThread | None = None
        self._undo_snapshots: list[dict] = []
        self._redo_snapshots: list[dict] = []
        self._last_validation_error_count: int | None = None
        self._last_game_validation_ok: bool | None = None
        self.last_diagnostics: list[BuildDiagnostic] = []
        self.current_analysis: dict = {}
        self.current_bundle_analysis = None
        self.current_bundle_record = None
        self.current_rebuild_target_id = ""
        self.current_template_target_id = ""
        self.current_preview_root_name = ""
        self.current_preview_bundle_path: Path | None = None
        self.current_list_entry_index: int | None = None
        self.current_review_mesh_key = ""
        self.advanced_mode = False
        self.show_internal_files = False
        self._bottom_context_visible = True
        self.texture_assets: list[TextureAssetRef] = []
        self.texture_by_id: dict[str, TextureAssetRef] = {}
        self.current_texture: TextureAssetRef | None = None
        self.current_material_override_id = ""
        self._selected_mod_asset_index: int | None = None
        self._texture_index_ready = False
        self._texture_index_running = False
        self._texture_auto_open_requested = False
        self._pending_texture_locator: tuple[str, int] | None = None
        self._opening_texture = False
        self._showing_texture_workspace = False
        self.selection_controller = StudioSelectionController(self)
        self.texture_drop_filter = TextureDropFilter(self)
        self.texture_drop_filter.textureDropped.connect(self.bind_texture_to_scene)
        self.setObjectName("ModStudioWorkspace")
        self.setDockOptions(
            QMainWindow.DockOption.AllowNestedDocks
            | QMainWindow.DockOption.AllowTabbedDocks
            | QMainWindow.DockOption.AnimatedDocks
            | QMainWindow.DockOption.GroupedDragging
        )
        self.setDockNestingEnabled(True)
        self._build_menu()
        self._build_toolbar()
        self._build_central_workspace()
        self._build_docks()
        self._restore_layout_state()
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

        hint = QLabel(
            "新项目使用内置 KK 模板和 FBX 引擎；不要求安装 Unity、Blender 或 FBX SDK。"
        )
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
        self.editor_tabs = QTabWidget(self.central_stack)
        self.editor_tabs.setObjectName("ModStudioEditorTabs")
        self.editor_tabs.setDocumentMode(True)
        self.editor_tabs.addTab(self.workflow_shell, "场景 / 制作 Scene & Workflow")
        self.texture_preview = TexturePreviewPanel(self.editor_tabs)
        self.editor_tabs.addTab(self.texture_preview, "纹理 Texture Preview")
        self.mapping_view = QTreeWidget(self.editor_tabs)
        self.mapping_view.setHeaderLabels(
            ["映射 Mapping", "来源 Source", "状态 Status"]
        )
        self.mapping_view.setAlternatingRowColors(True)
        self.editor_tabs.addTab(self.mapping_view, "映射 Mapping")
        self.bone_weight_view = QTreeWidget(self.editor_tabs)
        self.bone_weight_view.setHeaderLabels(
            ["骨骼 Bone", "Renderer / Skin", "状态 Status"]
        )
        self.bone_weight_view.setAlternatingRowColors(True)
        self.editor_tabs.addTab(self.bone_weight_view, "骨骼/权重 Bone & Weight")
        self.morph_panel = QWidget(self.editor_tabs)
        morph_layout = QVBoxLayout(self.morph_panel)
        morph_layout.setContentsMargins(2, 2, 2, 2)
        morph_layout.setSpacing(3)
        self.morph_view = QTableWidget(0, 5, self.morph_panel)
        self.morph_view.setHorizontalHeaderLabels(
            ["Morph", "Renderer", "Frame", "FullWeight", "来源 Source"]
        )
        self.morph_view.setAlternatingRowColors(True)
        self.morph_view.setSortingEnabled(True)
        self.morph_weight_label = QLabel("预览权重 Preview Weight：0%")
        self.morph_weight_slider = QSlider(Qt.Orientation.Horizontal)
        self.morph_weight_slider.setRange(0, 100)
        self.morph_weight_slider.valueChanged.connect(self._preview_morph_weight)
        morph_buttons = QWidget(self.morph_panel)
        morph_button_layout = QHBoxLayout(morph_buttons)
        morph_button_layout.setContentsMargins(0, 0, 0, 0)
        morph_button_layout.setSpacing(2)
        self.morph_replace_button = QPushButton("替换目标 Morph")
        self.morph_rename_button = QPushButton("重命名")
        self.morph_duplicate_button = QPushButton("复制")
        self.morph_delete_button = QPushButton("删除")
        self.morph_apply_weight_button = QPushButton("写入 Frame 权重")
        self.morph_replace_button.clicked.connect(self.replace_selected_morph)
        self.morph_rename_button.clicked.connect(self.rename_selected_morph)
        self.morph_duplicate_button.clicked.connect(self.duplicate_selected_morph)
        self.morph_delete_button.clicked.connect(self.delete_selected_morph)
        self.morph_apply_weight_button.clicked.connect(self.apply_selected_morph_weight)
        for button in (
            self.morph_replace_button,
            self.morph_rename_button,
            self.morph_duplicate_button,
            self.morph_delete_button,
            self.morph_apply_weight_button,
        ):
            morph_button_layout.addWidget(button)
        morph_layout.addWidget(self.morph_view, 1)
        morph_layout.addWidget(self.morph_weight_label)
        morph_layout.addWidget(self.morph_weight_slider)
        morph_layout.addWidget(morph_buttons)
        self.editor_tabs.addTab(self.morph_panel, "形变 Morph")
        self.animation_panel = QWidget(self.editor_tabs)
        animation_layout = QVBoxLayout(self.animation_panel)
        animation_layout.setContentsMargins(2, 2, 2, 2)
        animation_layout.setSpacing(3)
        self.animation_view = QTreeWidget(self.animation_panel)
        self.animation_view.setHeaderLabels(
            ["动画 Animation", "范围 / 曲线", "来源 Source"]
        )
        self.animation_view.setAlternatingRowColors(True)
        self.animation_import_button = QPushButton(
            "写入检查器中选定的 AnimationClip"
        )
        self.animation_import_button.clicked.connect(
            self.import_selected_fbx_animation_to_clip
        )
        animation_layout.addWidget(self.animation_view, 1)
        animation_layout.addWidget(self.animation_import_button)
        self.editor_tabs.addTab(self.animation_panel, "动画 Animation")
        self.diff_view = QTreeWidget(self.editor_tabs)
        self.diff_view.setHeaderLabels(["对象 Object", "变更 Change", "确认 Confirmed"])
        self.diff_view.setAlternatingRowColors(True)
        self.editor_tabs.addTab(self.diff_view, "变更对照 Diff")
        self.metadata_view = QTableWidget(0, 3, self.editor_tabs)
        self.metadata_view.setHorizontalHeaderLabels(
            ["字段 Field", "值 Value", "来源 Origin"]
        )
        self.metadata_view.setAlternatingRowColors(True)
        self.editor_tabs.addTab(self.metadata_view, "元数据 Metadata")
        self.central_stack.addWidget(self.welcome_page)
        self.central_stack.addWidget(self.editor_tabs)
        self.setCentralWidget(self.central_stack)

    def _ensure_viewer(self) -> Enhanced3DViewer:
        if self.viewer is None:
            self.viewer = Enhanced3DViewer(self.workflow_shell.model_page.scene_host)
            self.viewer.set_review_presentation(True)
            self.viewer.setAcceptDrops(True)
            self.viewer.installEventFilter(self.texture_drop_filter)
            surface = getattr(self.viewer, "view", None)
            if surface is not None:
                surface.setAcceptDrops(True)
                surface.installEventFilter(self.texture_drop_filter)
            self.workflow_shell.model_page.attach_viewer(self.viewer)
        return self.viewer

    def _show_viewer(self) -> Enhanced3DViewer:
        viewer = self._ensure_viewer()
        self.central_stack.setCurrentWidget(self.editor_tabs)
        self.editor_tabs.setCurrentWidget(self.workflow_shell)
        self.workflow_shell.go_to_step(
            "renderer_mesh"
            if self.project is not None
            and self.project.workflow.mode == "bundle_retarget"
            else "template_renderer"
            if self.project is not None
            and self.project.workflow.mode == "template_retarget"
            else "model"
        )
        self.workflow_shell.model_page.attach_viewer(viewer)
        return viewer

    def _set_scene_display(self, mode: str):
        viewer = self._show_viewer()
        if mode == "textured":
            viewer.set_display_mode("solid")
            viewer.set_texture_preview_enabled(True)
        elif mode == "uv_checker":
            viewer.set_display_mode("solid")
            viewer.set_texture_preview_enabled(False)
            self.build_status.setText(
                "UV Checker 为工作台近似检查；KK Shader 最终效果以匹配 Unity 和游戏为准。"
            )
        else:
            viewer.set_texture_preview_enabled(False)
            viewer.set_display_mode("solid" if mode == "shaded" else mode)

    def _analyze_current_context(self):
        if self.project is None:
            return
        mode = self.project.workflow.mode
        if mode == "safe_edit":
            self.analyze_current_bundle()
            return
        if mode == "bundle_retarget":
            self.refresh_project_views()
            self.workflow_shell.refresh()
            return
        if mode == "template_retarget":
            if self.workflow_shell.current_step == "template_fbx":
                self.analyze_template_fbx()
            else:
                self.inspect_template_with_unity()
        elif mode == "rebuild_imported" and self.current_rebuild_target() is not None:
            self.analyze_rebuild_replacement()
        else:
            self.analyze_models()

    def _refresh_current_preview(self):
        if self.project is None:
            return
        if self.project.workflow.mode == "safe_edit":
            self.preview_current_bundle()
        elif self.project.workflow.mode == "bundle_retarget":
            self.preview_bundle_patch()
        elif self.project.workflow.mode == "template_retarget":
            self.preview_template_retarget()
        elif self.project.workflow.mode == "rebuild_imported":
            self.analyze_rebuild_replacement()
        else:
            self._show_viewer()

    def _build_menu(self):
        bar = self.menuBar()
        bar.setNativeMenuBar(False)
        file_menu = bar.addMenu("文件")
        self._action(file_menu, "新建 Mod 项目...", self.new_project, "Ctrl+N")
        self._action(file_menu, "打开项目...", self.open_project_dialog, "Ctrl+O")
        self._action(file_menu, "导入既有 zipmod...", self.import_zipmod_dialog)
        file_menu.addSeparator()
        self.save_action = self._action(
            file_menu, "保存项目", self.save_project, "Ctrl+S"
        )
        self._action(file_menu, "项目另存为...", self.save_project_as)
        self.recent_menu = file_menu.addMenu("最近项目")
        self._refresh_recent_menu()

        asset_menu = bar.addMenu("资源")
        self.import_template_action = self._action(
            asset_menu, "导入模板来源...", self.import_template_source_dialog
        )
        self.import_fbx_action = self._action(
            asset_menu, "导入 FBX / GLB / glTF...", self.import_fbx
        )
        self._action(
            asset_menu,
            "导出当前场景 FBX...",
            self.export_current_scene_fbx,
        )
        self.import_texture_action = self._action(
            asset_menu, "导入贴图...", self.import_texture
        )
        self.import_thumbnail_action = self._action(
            asset_menu, "设置缩略图...", self.import_thumbnail
        )
        self._action(asset_menu, "载入预览 OBJ / GLB...", self.load_preview_file)
        asset_menu.addSeparator()
        self._action(asset_menu, "安全修改现有 Material...", self.safe_edit_material)
        self._action(asset_menu, "安全替换现有 Texture2D...", self.safe_replace_texture)
        asset_menu.addSeparator()
        self._action(asset_menu, "重新扫描项目资源", self.refresh_project_views)
        self._action(asset_menu, "导出选中资源...", self.export_selected_asset)
        self._action(
            asset_menu,
            "深度索引当前 Bundle（SB3 Object Tree）",
            self.inspect_current_bundle_document,
        )
        self._action(
            asset_menu,
            "导出选中 Bundle 对象...",
            self.export_selected_bundle_object,
        )
        self._action(
            asset_menu,
            "暂存低层字段编辑...",
            self.stage_low_level_edit,
        )
        self._action(
            asset_menu,
            "应用低层编辑副本",
            self.apply_low_level_edits,
        )
        asset_menu.addSeparator()
        self._action(
            asset_menu,
            "重命名选中 Unity 对象...",
            lambda: self.stage_selected_asset_operation("rename"),
        )
        self._action(
            asset_menu,
            "克隆选中 Unity 对象",
            lambda: self.stage_selected_asset_operation("clone"),
        )
        self._action(
            asset_menu,
            "删除选中 Unity 对象...",
            lambda: self.stage_selected_asset_operation("delete"),
        )
        self._action(
            asset_menu,
            "从其他 Bundle 复制对象...",
            lambda: self.stage_cross_bundle_asset("copy"),
        )
        self._action(
            asset_menu,
            "从其他 Bundle 替换选中对象...",
            lambda: self.stage_cross_bundle_asset("replace"),
        )

        mod_menu = bar.addMenu("Mod")
        self._action(mod_menu, "编辑 ChaListData...", self.edit_chalist)
        self.validate_action = self._action(
            mod_menu, "校验项目", self.validate_current_project, "F7"
        )
        self.build_action = self._action(
            mod_menu, "构建 zipmod", self.build_current_project, "F8"
        )
        self.install_action = self._action(
            mod_menu, "安装构建副本...", self.install_current_build
        )
        self._action(mod_menu, "游戏回读验证", self.validate_game_logs)

        edit_menu = bar.addMenu("编辑")
        self.undo_action = self._action(
            edit_menu, "撤销", self.undo_project_change, "Ctrl+Z"
        )
        self.redo_action = self._action(
            edit_menu, "重做", self.redo_project_change, "Ctrl+Y"
        )
        edit_menu.addSeparator()
        self._action(edit_menu, "记录编辑事务...", self.record_editor_transaction)
        self._action(edit_menu, "保存安全宏...", self.save_editor_macro)
        self._action(edit_menu, "重放安全宏...", self.replay_editor_macro)
        self._update_undo_actions()

        view_menu = bar.addMenu("视图")
        self.view_menu = view_menu
        display_menu = view_menu.addMenu("Scene 显示模式")
        display_group = QActionGroup(self)
        display_group.setExclusive(True)
        self.scene_display_actions = {}
        for label, mode, checked in (
            ("着色 Shaded", "shaded", True),
            ("纹理 Textured", "textured", False),
            ("线框 Wireframe", "wireframe", False),
            ("着色线框 Shaded Wire", "solid_wire", False),
            ("UV 检查 UV Checker", "uv_checker", False),
        ):
            action = QAction(label, self, checkable=True, checked=checked)
            action.triggered.connect(
                lambda _checked=False, value=mode: self._set_scene_display(value)
            )
            display_group.addAction(action)
            display_menu.addAction(action)
            self.scene_display_actions[mode] = action
        self.grid_action = QAction("显示网格", self, checkable=True, checked=False)
        self.grid_action.triggered.connect(
            lambda checked: self._ensure_viewer().set_grid_visible(bool(checked))
        )
        view_menu.addAction(self.grid_action)
        self.axes_action = QAction("显示坐标轴", self, checkable=True, checked=False)
        self.axes_action.triggered.connect(
            lambda checked: self._ensure_viewer().set_axes_visible(bool(checked))
        )
        view_menu.addAction(self.axes_action)
        view_menu.addSeparator()
        help_menu = bar.addMenu("帮助")
        self._action(help_menu, "输入模型规范", self.show_input_contract)
        self._action(help_menu, "Unity 环境检查", self.show_unity_environment)
        self._action(help_menu, "导出诊断包...", self.export_diagnostics)

    def _build_toolbar(self):
        toolbar = QToolBar("项目工具 Project Tools", self)
        toolbar.setObjectName("ModStudioUnityToolbar")
        toolbar.setMovable(False)
        toolbar.setFloatable(False)
        toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, toolbar)
        self.primary_toolbar = toolbar
        toolbar.addAction(self.save_action)
        toolbar.addSeparator()
        self.analyze_toolbar_action = QAction("分析 Analyze", self)
        self.analyze_toolbar_action.triggered.connect(self._analyze_current_context)
        toolbar.addAction(self.analyze_toolbar_action)
        self.preview_toolbar_action = QAction("刷新预览 Preview", self)
        self.preview_toolbar_action.triggered.connect(self._refresh_current_preview)
        toolbar.addAction(self.preview_toolbar_action)
        for key in ("shaded", "textured", "wireframe", "solid_wire", "uv_checker"):
            toolbar.addAction(self.scene_display_actions[key])
        toolbar.addSeparator()
        self.scene_original_action = QAction("原始 Original", self, checkable=True)
        self.scene_result_action = QAction("结果 Result", self, checkable=True)
        self.scene_overlay_action = QAction("叠加 Overlay", self, checkable=True)
        comparison_group = QActionGroup(self)
        comparison_group.setExclusive(True)
        for action, mode in (
            (self.scene_original_action, "baseline"),
            (self.scene_result_action, "generated"),
            (self.scene_overlay_action, "overlay"),
        ):
            comparison_group.addAction(action)
            action.triggered.connect(
                lambda _checked=False, value=mode: self.show_rebuild_preview(value)
            )
            toolbar.addAction(action)
        self.scene_original_action.setChecked(True)
        toolbar.addSeparator()
        toolbar.addAction(self.validate_action)
        toolbar.addAction(self.build_action)
        toolbar.addAction(self.install_action)
        self.cancel_action = QAction("取消任务", self)
        self.cancel_action.triggered.connect(self.cancel_task)
        self.cancel_action.setEnabled(False)
        toolbar.addAction(self.cancel_action)
        toolbar.addSeparator()
        self.reset_layout_toolbar_action = QAction("面板归位", self)
        self.reset_layout_toolbar_action.triggered.connect(self.reset_dock_layout)
        toolbar.addAction(self.reset_layout_toolbar_action)
        self.primary_toolbar_actions = [
            self.analyze_toolbar_action,
            self.preview_toolbar_action,
        ]
        self.project_toolbar_actions = [
            self.analyze_toolbar_action,
            self.preview_toolbar_action,
        ]

        status = self.statusBar()
        status.setSizeGripEnabled(True)
        self.status_selection = QLabel("选择 Selection：-")
        self.status_step = QLabel("步骤 Step：-")
        self.status_issues = QLabel("阻断 0 · 警告 0")
        self.status_unity = QLabel("Unity：未检查")
        self.status_task = QLabel("任务 Tasks：空闲")
        status.addWidget(self.status_selection, 1)
        status.addPermanentWidget(self.status_step)
        status.addPermanentWidget(self.status_issues)
        status.addPermanentWidget(self.status_unity)
        status.addPermanentWidget(self.status_task)

    def _build_docks(self):
        self.project_tree = QTreeWidget()
        self.project_tree.setHeaderLabels(["项目资源 Project", "状态 Status"])
        self.project_tree.setAlternatingRowColors(True)
        self.project_tree.itemSelectionChanged.connect(self._project_selection_changed)
        self.resource_tabs = QTabWidget()
        self.resource_tabs.setDocumentMode(True)
        self.resource_tabs.addTab(self.project_tree, "项目 Project")
        self.bundle_object_tree = QTreeWidget()
        self.bundle_object_tree.setHeaderLabels(["对象 Object", "类型", "PathID"])
        self.bundle_mesh_tree = QTreeWidget()
        self.bundle_mesh_tree.setHeaderLabels(["网格 Mesh", "顶点", "子网格"])
        self.bundle_material_tree = QTreeWidget()
        self.bundle_material_tree.setHeaderLabels(["材质 Material", "PathID"])
        self.bundle_texture_tree = QTreeWidget()
        self.bundle_texture_tree.setHeaderLabels(["纹理 Texture", "尺寸", "格式"])
        self.bundle_reference_tree = QTreeWidget()
        self.bundle_reference_tree.setHeaderLabels(
            ["对象 Object", "引用到 Outgoing", "被引用 Incoming"]
        )
        self.low_level_tree = QTableWidget(0, 6)
        self.low_level_tree.setHorizontalHeaderLabels(
            ["状态", "Bundle", "类型", "对象", "PathID", "Typetree 字段"]
        )
        self.low_level_tree.setAlternatingRowColors(True)
        for widget, label in (
            (self.bundle_object_tree, "对象 Objects"),
            (self.bundle_mesh_tree, "网格 Mesh"),
            (self.bundle_material_tree, "材质 Materials"),
            (self.bundle_texture_tree, "纹理 Texture2D"),
            (self.bundle_reference_tree, "交叉引用 References"),
        ):
            self.resource_tabs.addTab(widget, label)
            widget.setAlternatingRowColors(True)
            widget.itemSelectionChanged.connect(self._bundle_resource_selected)
        self.resource_tabs.addTab(self.low_level_tree, "低层编辑 Low-level")
        # Object/mesh/material/texture/reference resources are presented once
        # in the left Object Tree. Keep the legacy widgets alive for selection
        # compatibility, but do not expose duplicate navigation panels.
        for widget in (
            self.bundle_object_tree,
            self.bundle_mesh_tree,
            self.bundle_material_tree,
            self.bundle_texture_tree,
            self.bundle_reference_tree,
        ):
            self.resource_tabs.setTabVisible(self.resource_tabs.indexOf(widget), False)
        self.hierarchy_tree = QTreeWidget()
        self.hierarchy_tree.setHeaderLabels(
            ["对象树 Object Tree", "类型 Type", "PathID / 状态"]
        )
        self.hierarchy_tree.setAlternatingRowColors(True)
        self.hierarchy_tree.itemSelectionChanged.connect(
            self._hierarchy_selection_changed
        )
        self.hierarchy_panel = QWidget()
        hierarchy_layout = QVBoxLayout(self.hierarchy_panel)
        hierarchy_layout.setContentsMargins(2, 2, 2, 2)
        hierarchy_layout.setSpacing(3)
        hierarchy_layout.addWidget(self.hierarchy_tree, 1)
        self.mod_structure_tree = QTreeWidget()
        self.mod_structure_tree.setHeaderLabels(
            ["Mod 结构 Mod Structure", "状态 Status"]
        )
        self.mod_structure_tree.setAlternatingRowColors(True)
        self.mod_structure_tree.itemSelectionChanged.connect(
            self._mod_structure_selection_changed
        )
        self.mod_structure_panel = QWidget()
        structure_layout = QVBoxLayout(self.mod_structure_panel)
        structure_layout.setContentsMargins(2, 2, 2, 2)
        structure_layout.setSpacing(3)
        structure_layout.addWidget(self.mod_structure_tree, 1)
        self.left_tabs = QTabWidget()
        self.left_tabs.setDocumentMode(True)
        self.left_tabs.addTab(self.hierarchy_panel, "对象树 Object Tree")
        self.hierarchy_dock = self._dock(
            "对象树 Object Tree",
            self.left_tabs,
            Qt.DockWidgetArea.LeftDockWidgetArea,
        )
        self.hierarchy_dock.setMinimumWidth(260)
        self.mod_structure_dock = self.hierarchy_dock

        inspector = QWidget()
        form = QFormLayout(inspector)
        self.object_inspector_form = form
        form.setContentsMargins(4, 4, 4, 4)
        form.setSpacing(3)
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
        self.asset_materials_edit.setPlaceholderText(
            "材质名=Textures/diffuse.png; *=Textures/default.png"
        )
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
        self.object_info_field = self.workflow_shell.model_page.detail
        form.addRow("对象信息", self.object_info_field)
        form.addRow("Bundle 名称", self.asset_bundle_edit)
        form.addRow("Prefab 名称", self.asset_prefab_edit)
        form.addRow("Shader", self.asset_shader_edit)
        form.addRow("饰品挂点", self.asset_attachment_edit)
        form.addRow("必需骨骼", self.asset_bones_edit)
        form.addRow("材质贴图映射", self.asset_materials_edit)
        form.addRow("", self.asset_apply_button)
        self.manifest_inspector_fields = (
            self.guid_edit,
            self.name_edit,
            self.author_edit,
            self.version_edit,
            self.description_edit,
            self.game_label,
            self.type_label,
        )
        self.asset_inspector_fields = (
            self.asset_bundle_edit,
            self.asset_prefab_edit,
            self.asset_shader_edit,
            self.asset_attachment_edit,
            self.asset_bones_edit,
            self.asset_materials_edit,
            self.asset_apply_button,
        )
        self.texture_inspector = TextureInspectorWidget()
        self.texture_inspector.extractRequested.connect(self.extract_texture_copy)
        self.texture_inspector.bindRequested.connect(
            self.bind_texture_to_current_material
        )
        self.inspector_tabs = QTabWidget()
        self.inspector_tabs.setDocumentMode(True)
        self.inspector_tabs.addTab(inspector, "对象 Object")
        self.inspector_tabs.addTab(self.texture_inspector, "纹理 Texture")
        self.diagnostics_tree = QTreeWidget()
        self.diagnostics_tree.setHeaderLabels(
            ["诊断范围 Scope", "数量 Count", "状态 Status"]
        )
        self.diagnostics_tree.setAlternatingRowColors(True)
        self.diagnostics_tree.itemDoubleClicked.connect(self._diagnostic_item_activated)
        self.inspector_tabs.addTab(self.diagnostics_tree, "诊断摘要")
        self.inspector_dock = self._dock(
            "检查器 Inspector",
            self.inspector_tabs,
            Qt.DockWidgetArea.RightDockWidgetArea,
        )
        self.inspector_dock.setMinimumWidth(340)
        self.diagnostics_dock = self.inspector_dock

        self.texture_browser = TextureBrowserWidget()
        self.texture_browser.textureSelected.connect(self._texture_browser_selected)
        self.texture_browser.textureActivated.connect(self.open_texture_asset)
        self.texture_browser.scanRequested.connect(self.refresh_texture_index)
        bottom_tabs = QTabWidget()
        bottom_tabs.setDocumentMode(True)
        self.bottom_tabs = bottom_tabs
        self.validation_table = QTableWidget(0, 4)
        self.validation_table.setHorizontalHeaderLabels(
            ["级别", "代码 Code", "说明 Message", "路径 Path"]
        )
        self.validation_table.setAlternatingRowColors(True)
        self.validation_table.setSortingEnabled(True)
        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        self.tasks_table = QTableWidget(0, 4)
        self.tasks_table.setHorizontalHeaderLabels(
            ["任务 Task", "阶段 Stage", "进度 Progress", "状态 Status"]
        )
        self.tasks_table.setAlternatingRowColors(True)
        build_page = QWidget()
        build_layout = QVBoxLayout(build_page)
        build_layout.setContentsMargins(4, 4, 4, 4)
        self.build_status = QLabel("未打开项目。")
        self.build_progress = QProgressBar()
        self.build_progress.setRange(0, 1)
        self.build_progress.setValue(0)
        build_layout.addWidget(self.build_status)
        build_layout.addWidget(self.build_progress)
        bottom_tabs.addTab(self.resource_tabs, "项目 Project")
        bottom_tabs.addTab(self.texture_browser, "纹理 Textures")
        bottom_tabs.addTab(self.validation_table, "问题 Problems")
        bottom_tabs.addTab(self.console, "控制台 Console")
        bottom_tabs.addTab(self.tasks_table, "任务 Tasks")
        bottom_tabs.addTab(build_page, "构建 Build")
        self.bottom_dock = self._dock(
            "输出 Output",
            bottom_tabs,
            Qt.DockWidgetArea.BottomDockWidgetArea,
        )
        self.bottom_dock.setMinimumHeight(180)
        self.project_dock = self.bottom_dock
        self.texture_dock = self.bottom_dock
        self.build_page = build_page
        self.editor_tabs.currentChanged.connect(self._editor_tab_changed)
        self.inspector_tabs.currentChanged.connect(self._inspector_tab_changed)
        self.bottom_tabs.currentChanged.connect(self._bottom_tab_changed)
        for dock in self._studio_docks():
            self.view_menu.addAction(dock.toggleViewAction())
        self.view_menu.addSeparator()
        self.advanced_action = QAction(
            "高级资源标签 Advanced Assets", self, checkable=True
        )
        self.advanced_action.triggered.connect(self.set_advanced_mode)
        self.view_menu.addAction(self.advanced_action)
        self.internal_files_action = QAction("显示内部派生文件", self, checkable=True)
        self.internal_files_action.triggered.connect(self._set_internal_files_visible)
        self.view_menu.addAction(self.internal_files_action)
        self.view_menu.addSeparator()
        self.lock_layout_action = QAction("锁定面板布局", self, checkable=True)
        self.lock_layout_action.setChecked(True)
        self.lock_layout_action.triggered.connect(self.set_layout_locked)
        self.view_menu.addAction(self.lock_layout_action)
        self._action(self.view_menu, "全部面板归位", self.reset_dock_layout)
        self.reset_dock_layout()
        self.update_inspector_context("")

    def _action(self, menu: QMenu, text: str, callback, shortcut: str = "") -> QAction:
        action = QAction(text, self)
        if shortcut:
            action.setShortcut(shortcut)
        action.triggered.connect(callback)
        menu.addAction(action)
        return action

    def _dock(
        self, title: str, widget: QWidget, area: Qt.DockWidgetArea
    ) -> QDockWidget:
        dock = QDockWidget(title, self)
        dock.setObjectName(f"ModStudioDock{title.split()[0]}")
        dock.setWidget(widget)
        dock.setAllowedAreas(Qt.DockWidgetArea.AllDockWidgetAreas)
        dock.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetClosable
            | QDockWidget.DockWidgetFeature.DockWidgetMovable
            | QDockWidget.DockWidgetFeature.DockWidgetFloatable
        )
        self.addDockWidget(area, dock)
        return dock

    def _show_welcome(self):
        self.central_stack.setCurrentWidget(self.welcome_page)
        for dock in self._studio_docks():
            dock.hide()

    def _studio_docks(self) -> tuple[QDockWidget, ...]:
        return (
            self.hierarchy_dock,
            self.inspector_dock,
            self.bottom_dock,
        )

    def set_layout_locked(self, locked: bool):
        locked = bool(locked)
        if hasattr(self, "lock_layout_action"):
            self.lock_layout_action.blockSignals(True)
            self.lock_layout_action.setChecked(locked)
            self.lock_layout_action.blockSignals(False)
        features = (
            QDockWidget.DockWidgetFeature.NoDockWidgetFeatures
            if locked
            else QDockWidget.DockWidgetFeature.DockWidgetClosable
            | QDockWidget.DockWidgetFeature.DockWidgetMovable
            | QDockWidget.DockWidgetFeature.DockWidgetFloatable
        )
        for dock in self._studio_docks():
            dock.setFeatures(features)

    def _show_unity_workspace(self):
        self.central_stack.setCurrentWidget(self.editor_tabs)
        self.editor_tabs.setCurrentWidget(self.workflow_shell)
        self.hierarchy_dock.show()
        self.inspector_dock.show()
        self.bottom_dock.setVisible(self._bottom_context_visible)

    def _set_inspector_field_visible(self, field: QWidget, visible: bool):
        field.setVisible(visible)
        label = self.object_inspector_form.labelForField(field)
        if label is not None:
            label.setVisible(visible)

    def update_inspector_context(self, page: str = ""):
        """Show only properties that belong to the current workflow context."""

        final_package_step = page in {"build", "template_build"}
        for field in self.manifest_inspector_fields:
            self._set_inspector_field_visible(field, final_package_step)
        self._set_inspector_field_visible(
            self.object_info_field, not final_package_step
        )
        show_asset_editor = self._selected_mod_asset_index is not None
        for field in self.asset_inspector_fields:
            self._set_inspector_field_visible(field, show_asset_editor)
        if final_package_step:
            self.inspector_tabs.setTabText(0, "包信息 Package")
        elif show_asset_editor:
            self.inspector_tabs.setTabText(0, "资源 Asset")
        else:
            self.inspector_tabs.setTabText(0, "对象 Object")

    def _set_toolbar_button_visible(self, action: QAction, visible: bool):
        button = self.primary_toolbar.widgetForAction(action)
        if button is not None:
            button.setVisible(bool(visible))

    @staticmethod
    def _set_tab_widget_visible(tabs: QTabWidget, widget: QWidget, visible: bool):
        index = tabs.indexOf(widget)
        if index >= 0:
            tabs.setTabVisible(index, bool(visible))

    def update_step_context(self, step_key: str, page: str):
        """Reduce the editor to controls that belong to the active task."""

        bundle_mode = (
            self.project is not None
            and self.project.workflow.mode == "bundle_retarget"
        )
        scene_context = step_key in {
            "package",
            "model",
            "template_fbx",
            "template_renderer",
            "rebuild_mapping",
            "rebuild_compare",
            "model_import",
            "object_mapping",
            "renderer_mesh",
            "patch_preview",
        }
        texture_context = step_key in {
            "package",
            "thumbnail",
            "safe_resources",
            "material",
            "list",
            "template_material",
            "template_metadata",
            "material_texture",
            "metadata",
            "bundle_output",
        }
        mapping_context = step_key in {
            "template_skeleton",
            "template_renderer",
            "rebuild_mapping",
            "rebuild_transfer",
            "object_mapping",
            "renderer_mesh",
        }
        diff_context = step_key in {
            "compare",
            "rebuild_compare",
            "template_build",
            "patch_preview",
            "bundle_output",
        }
        metadata_context = step_key in {
            "metadata",
            "list",
            "template_metadata",
            "build",
            "template_build",
            "metadata",
            "bundle_output",
        }
        final_context = step_key in {"build", "template_build", "bundle_output"}

        self._set_tab_widget_visible(
            self.editor_tabs, self.texture_preview, texture_context
        )
        self._set_tab_widget_visible(
            self.editor_tabs, self.mapping_view, mapping_context
        )
        self._set_tab_widget_visible(
            self.editor_tabs,
            self.bone_weight_view,
            bundle_mode and step_key in {"object_mapping", "renderer_mesh", "patch_preview"},
        )
        self._set_tab_widget_visible(
            self.editor_tabs,
            self.morph_panel,
            bundle_mode and step_key in {"renderer_mesh", "patch_preview"},
        )
        self._set_tab_widget_visible(
            self.editor_tabs,
            self.animation_panel,
            bundle_mode and (self.advanced_mode or step_key == "model_import"),
        )
        self._set_tab_widget_visible(self.editor_tabs, self.diff_view, diff_context)
        self._set_tab_widget_visible(
            self.editor_tabs, self.metadata_view, metadata_context
        )

        for mode, action in self.scene_display_actions.items():
            self._set_toolbar_button_visible(
                action,
                scene_context and (mode != "uv_checker" or texture_context),
            )
        for action in (
            self.scene_original_action,
            self.scene_result_action,
            self.scene_overlay_action,
        ):
            self._set_toolbar_button_visible(action, diff_context)
        self._set_toolbar_button_visible(
            self.analyze_toolbar_action,
            (scene_context or step_key.endswith("source"))
            and not (
                self.project is not None
                and self.project.workflow.mode == "bundle_retarget"
            ),
        )
        self._set_toolbar_button_visible(
            self.preview_toolbar_action, scene_context or texture_context
        )
        self._set_toolbar_button_visible(self.build_action, final_context)
        self._set_toolbar_button_visible(self.install_action, final_context)

        hierarchy_visible = scene_context or mapping_context or bundle_mode
        self._set_tab_widget_visible(
            self.left_tabs, self.hierarchy_panel, hierarchy_visible
        )
        self._set_tab_widget_visible(
            self.left_tabs,
            self.workflow_shell.page_by_name["model"].scene_objects_panel,
            scene_context
            and not (
                self.project is not None
                and self.project.workflow.mode == "bundle_retarget"
            ),
        )
        self._set_tab_widget_visible(
            self.left_tabs,
            self.mod_structure_panel,
            self.project is not None
            and self.project.workflow.mode != "bundle_retarget"
            and step_key
            in {
                "package",
                "project",
                "source",
                "metadata",
                "list",
                "validation",
                "build",
                "template_source",
                "template_metadata",
                "template_build",
            },
        )
        if not self.left_tabs.isTabVisible(self.left_tabs.currentIndex()):
            for index in range(self.left_tabs.count()):
                if self.left_tabs.isTabVisible(index):
                    self.left_tabs.setCurrentIndex(index)
                    break

        self._set_tab_widget_visible(
            self.inspector_tabs, self.texture_inspector, texture_context
        )
        if not self.inspector_tabs.isTabVisible(self.inspector_tabs.currentIndex()):
            self.inspector_tabs.setCurrentIndex(0)

        self._bottom_context_visible = page in {
            "material",
            "list",
            "safe_edit",
            "validation",
            "build",
            "template_material",
            "template_metadata",
            "template_build",
        } or self.advanced_mode
        if step_key == "package" and not self.advanced_mode:
            self._bottom_context_visible = False
        if self.project is not None:
            self.bottom_dock.setVisible(self._bottom_context_visible)
        if self._bottom_context_visible:
            self.bottom_tabs.blockSignals(True)
            try:
                if texture_context and page in {
                    "material",
                    "list",
                    "safe_edit",
                    "template_material",
                    "template_metadata",
                }:
                    self.bottom_tabs.setCurrentWidget(self.texture_browser)
                elif page == "validation":
                    self.bottom_tabs.setCurrentWidget(self.validation_table)
                elif final_context:
                    self.bottom_tabs.setCurrentWidget(self.build_page)
                else:
                    self.bottom_tabs.setCurrentWidget(self.resource_tabs)
            finally:
                self.bottom_tabs.blockSignals(False)

    def _refresh_inspector_visibility(self):
        page = (
            self.workflow_shell._current_page_name()
            if self.project is not None and self.workflow_shell.steps
            else ""
        )
        self.update_inspector_context(page)

    def set_advanced_mode(self, enabled: bool):
        self.advanced_mode = bool(enabled)
        if hasattr(self, "advanced_action"):
            self.advanced_action.blockSignals(True)
            self.advanced_action.setChecked(self.advanced_mode)
            self.advanced_action.blockSignals(False)
        if self.project is None:
            return
        self._show_unity_workspace()
        self.resource_tabs.tabBar().setVisible(self.advanced_mode)
        if self.advanced_mode:
            self.bottom_dock.show()
            self.resource_tabs.setCurrentWidget(self.low_level_tree)
            self.bottom_tabs.setCurrentWidget(self.resource_tabs)
        else:
            self.resource_tabs.setCurrentWidget(self.project_tree)
            self.workflow_shell.go_to_step(
                self.project.workflow.current_step, save=False
            )
        self.refresh_project_views()
        self.update_step_context(
            self.project.workflow.current_step,
            self.workflow_shell._current_page_name(),
        )

    def _set_internal_files_visible(self, visible: bool):
        self.show_internal_files = bool(visible)
        self.refresh_project_views()
        self.workflow_shell.refresh()

    def _set_project_enabled(self, enabled: bool):
        for action in (
            self.save_action,
            self.import_fbx_action,
            self.import_texture_action,
            self.import_thumbnail_action,
            self.import_template_action,
            self.validate_action,
            self.build_action,
            self.install_action,
        ):
            action.setEnabled(enabled)
        for action in getattr(self, "project_toolbar_actions", []):
            action.setEnabled(enabled)

    def _default_projects_root(self) -> str:
        paths = getattr(self.owner, "koi_paths", {}) or {}
        return str(
            paths.get("mod_projects_root") or (Path.home() / "Onion Mod Projects")
        )

    def _apply_config_to_project(self, project: ModProject):
        tools = getattr(self.owner, "tool_paths", {}) or {}
        paths = getattr(self.owner, "koi_paths", {}) or {}
        game = project.target_game
        if not project.unity_editor:
            project.unity_editor = str(tools.get(f"unity_{game}") or "")
        if not project.unity_template:
            project.unity_template = str(paths.get(f"{game}_mod_template") or "")
        if project.workflow.mode != "bundle_retarget" and not project.blender_path:
            project.blender_path = str(tools.get("blender") or "")
        if not project.game_root:
            project.game_root = str(paths.get(f"{game}_root") or "")
        project.build_options["conflict_roots"] = [
            value
            for value in (
                paths.get(f"{game}_mods"),
                paths.get("mod_repository"),
                paths.get("mod_repository_2"),
            )
            if value
        ]

    def new_project(self):
        dialog = NewModProjectDialog(self, default_root=self._default_projects_root())
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        values = dialog.values()

        def task(status, _cancel):
            return create_builtin_mod_project(
                values["root"],
                name=values["name"],
                mod_type=values["mod_type"],
                status=status,
            )

        def finished(project):
            self._apply_config_to_project(project)
            self.set_project(project)
            self._log("内置 KK 模板已复制、解包并完成对象契约分析。")

        self._start_task("正在创建内置模板 Mod 项目...", task, finished)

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
        if (
            project.workflow.mode == "bundle_retarget"
            and project.builtin_template.bundle_path
        ):
            try:
                self.current_bundle_analysis = analyze_imported_bundle(
                    project, project.builtin_template.bundle_path
                )
            except Exception as exc:
                self._log(f"内置 Bundle 缓存索引读取失败：{exc}")
        self.current_bundle_record = None
        self.current_rebuild_target_id = (
            project.rebuild_targets[0].target_id if project.rebuild_targets else ""
        )
        self.current_template_target_id = (
            project.template_targets[0].target_id if project.template_targets else ""
        )
        self.current_preview_root_name = (
            project.builtin_template.main_data
            if project.workflow.mode == "bundle_retarget"
            else ""
        )
        self.current_preview_bundle_path = None
        self.current_list_entry_index = None
        self.current_review_mesh_key = ""
        self.texture_assets = []
        self.texture_by_id = {}
        self.current_texture = None
        self.current_material_override_id = ""
        self._selected_mod_asset_index = None
        self._texture_index_ready = False
        self._texture_index_running = False
        self._texture_auto_open_requested = False
        self._pending_texture_locator = None
        self._opening_texture = False
        self._showing_texture_workspace = False
        self.texture_browser.set_assets([])
        self._undo_snapshots.clear()
        self._redo_snapshots.clear()
        self._update_undo_actions()
        self._set_project_enabled(True)
        self.import_template_action.setVisible(project.workflow.mode != "bundle_retarget")
        self._sync_advanced_manifest()
        self.game_label.setText("KKS（实验）" if project.target_game == "kks" else "KK")
        self.type_label.setText(
            {"accessory": "饰品", "clothing": "服装 / 鞋袜", "hair": "发型"}.get(
                project.mod_type, project.mod_type
            )
        )
        self.build_status.setText(f"项目：{project.root}")
        self.refresh_project_views()
        self.workflow_shell.set_project(project)
        self._show_unity_workspace()
        self.set_advanced_mode(False)
        self._update_workspace_status()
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

            return dict(
                json.loads(latest.read_text(encoding="utf-8")).get("analysis") or {}
            )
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
            self.project.manifest.migration_guids = [
                item.strip()
                for item in page.migrations.text().split(",")
                if item.strip()
            ]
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
        self.project.schema_version = int(
            data.get("schema_version", self.project.schema_version)
        )
        self.project.project_id = str(data.get("project_id") or self.project.project_id)
        self.project.target_game = str(
            data.get("target_game") or self.project.target_game
        )
        self.project.mod_type = str(data.get("mod_type") or self.project.mod_type)
        self.project.manifest = ModManifest.from_dict(data.get("manifest"))
        from core.koi_mod_studio.project import (
            AnalysisCacheRef,
            SafeEditOperation,
            TemplateSourceRef,
            TemplateBundleContract,
            BuiltinTemplateRef,
            ComponentDonorRef,
            ImportedModelDocument,
            ImportedSceneDocument,
            BundleStructuralOperation,
            RendererEditOperation,
            FrameEditOperation,
            BoneEditOperation,
            MorphEditOperation,
            AssetEditOperation,
            EditorTransaction,
            MacroDocument,
            BundleAssetRef,
            BundleDocumentRef,
            LowLevelEditOperation,
            BundleEditTransaction,
            BundleVerificationReport,
            LowLevelArtifactState,
            RebuildTarget,
            ExpectedBundleDiff,
            BundlePatchArtifact,
            WorkflowState,
        )

        self.project.workflow = WorkflowState.from_dict(
            data.get("workflow"), source_zipmod=str(data.get("source_zipmod") or "")
        )
        self.project.unity_editor = str(data.get("unity_editor") or "")
        self.project.unity_template = str(data.get("unity_template") or "")
        self.project.game_root = str(data.get("game_root") or "")
        self.project.assets = [
            ModAsset.from_dict(item) for item in data.get("assets", [])
        ]
        self.project.list_entries = [
            ModListEntry.from_dict(item) for item in data.get("list_entries", [])
        ]
        self.project.thumbnail_path = str(data.get("thumbnail_path") or "")
        self.project.source_zipmod = str(data.get("source_zipmod") or "")
        self.project.source_sha256 = str(data.get("source_sha256") or "")
        self.project.build_options = dict(data.get("build_options") or {})
        self.project.analysis_cache = {
            str(key): AnalysisCacheRef.from_dict(value)
            for key, value in (data.get("analysis_cache") or {}).items()
        }
        self.project.safe_edit_operations = [
            SafeEditOperation.from_dict(item)
            for item in data.get("safe_edit_operations", [])
        ]
        self.project.template_source = TemplateSourceRef.from_dict(
            data.get("template_source")
        )
        self.project.template_targets = [
            TemplateBundleContract.from_dict(item)
            for item in data.get("template_targets", [])
        ]
        self.project.builtin_template = BuiltinTemplateRef.from_dict(
            data.get("builtin_template")
        )
        self.project.component_donor = ComponentDonorRef.from_dict(
            data.get("component_donor")
        )
        self.project.imported_models = [
            ImportedModelDocument.from_dict(item)
            for item in data.get("imported_models", [])
        ]
        self.project.imported_scenes = [
            ImportedSceneDocument.from_dict(item)
            for item in data.get("imported_scenes", [])
        ]
        self.project.structural_operations = [
            BundleStructuralOperation.from_dict(item)
            for item in data.get("structural_operations", [])
        ]
        self.project.renderer_operations = [
            RendererEditOperation.from_dict(item)
            for item in data.get("renderer_operations", [])
        ]
        self.project.frame_operations = [
            FrameEditOperation.from_dict(item)
            for item in data.get("frame_operations", [])
        ]
        self.project.bone_operations = [
            BoneEditOperation.from_dict(item)
            for item in data.get("bone_operations", [])
        ]
        self.project.morph_operations = [
            MorphEditOperation.from_dict(item)
            for item in data.get("morph_operations", [])
        ]
        self.project.asset_operations = [
            AssetEditOperation.from_dict(item)
            for item in data.get("asset_operations", [])
        ]
        self.project.editor_transactions = [
            EditorTransaction.from_dict(item)
            for item in data.get("editor_transactions", [])
        ]
        self.project.macro_documents = [
            MacroDocument.from_dict(item)
            for item in data.get("macro_documents", [])
        ]
        self.project.bundle_assets = [
            BundleAssetRef.from_dict(item) for item in data.get("bundle_assets", [])
        ]
        self.project.bundle_documents = [
            BundleDocumentRef.from_dict(item)
            for item in data.get("bundle_documents", [])
        ]
        self.project.low_level_operations = [
            LowLevelEditOperation.from_dict(item)
            for item in data.get("low_level_operations", [])
        ]
        self.project.bundle_transactions = [
            BundleEditTransaction.from_dict(item)
            for item in data.get("bundle_transactions", [])
        ]
        self.project.bundle_verification = {
            str(key): BundleVerificationReport.from_dict(value)
            for key, value in (data.get("bundle_verification") or {}).items()
        }
        self.project.low_level_artifacts = {
            str(key): LowLevelArtifactState.from_dict(value)
            for key, value in (data.get("low_level_artifacts") or {}).items()
        }
        self.project.rebuild_targets = [
            RebuildTarget.from_dict(item) for item in data.get("rebuild_targets", [])
        ]
        self.project.expected_bundle_diff = ExpectedBundleDiff.from_dict(
            data.get("expected_bundle_diff")
        )
        self.project.bundle_patch_artifact = BundlePatchArtifact.from_dict(
            data.get("bundle_patch_artifact")
        )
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

    def record_editor_transaction(self):
        if self.project is None:
            return
        name, accepted = QInputDialog.getText(
            self, "记录编辑事务", "事务名称："
        )
        if not accepted:
            return
        transaction = begin_editor_transaction(self.project, name)
        self._log(
            f"已记录编辑事务：{transaction.name}（{len(transaction.operation_ids)} 项操作）。"
        )
        self.refresh_project_views()

    def save_editor_macro(self):
        if self.project is None:
            return
        name, accepted = QInputDialog.getText(self, "保存安全宏", "宏名称：")
        if not accepted:
            return
        macro = create_macro_document(self.project, name)
        self._log(f"已保存安全宏：{macro.name}（{len(macro.commands)} 条命令）。")

    def replay_editor_macro(self):
        if self.project is None or not self.project.macro_documents:
            QMessageBox.information(self, "安全宏", "当前项目还没有已保存的宏。")
            return
        labels = [
            f"{item.name} · {len(item.commands)} 条"
            for item in self.project.macro_documents
        ]
        label, accepted = QInputDialog.getItem(
            self, "重放安全宏", "选择宏：", labels, 0, False
        )
        if not accepted:
            return
        index = labels.index(label)
        try:
            self._push_undo()
            inserted = replay_macro_document(
                self.project, self.project.macro_documents[index]
            )
        except Exception as exc:
            QMessageBox.warning(self, "宏重放已停止", str(exc))
            return
        self.project_changed(f"安全宏已重放：新增 {len(inserted)} 项操作。")

    def _preview_morph_weight(self, value: int):
        self.morph_weight_label.setText(f"预览权重 Preview Weight：{value}%")
        row = self.morph_view.currentRow() if hasattr(self, "morph_view") else -1
        name_item = self.morph_view.item(row, 0) if row >= 0 else None
        if self.viewer is not None and name_item is not None:
            setter = getattr(self.viewer, "set_morph_weight", None)
            if callable(setter):
                setter(name_item.text(), float(value) / 100.0)

    def _selected_morph_payload(self) -> dict:
        row = self.morph_view.currentRow()
        item = self.morph_view.item(row, 0) if row >= 0 else None
        payload = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        return dict(payload) if isinstance(payload, dict) else {}

    def _append_morph_operation(
        self, operation_type: str, payload: dict, *, extra: dict | None = None
    ):
        if self.project is None or not payload:
            QMessageBox.information(self, "Morph", "请先选择一个 Morph Frame。")
            return
        self._push_undo()
        self.project.morph_operations.append(
            MorphEditOperation(
                operation_type=operation_type,
                renderer_path=(
                    self.project.builtin_template.renderer_path
                    or str(payload.get("renderer_id") or "")
                ),
                channel_name=str(payload.get("channel_name") or ""),
                frame_index=int(payload.get("frame_index", -1)),
                source_scene_id=str(payload.get("scene_id") or ""),
                source_morph_id=str(payload.get("channel_id") or ""),
                payload=dict(extra or {}),
            )
        )
        self.project.bundle_patch_artifact.stale = True
        self.project.build_options.pop("bundle_outputs", None)
        self.project_changed(f"Morph 操作已加入事务：{operation_type}")

    def replace_selected_morph(self):
        self._append_morph_operation("replace", self._selected_morph_payload())

    def rename_selected_morph(self):
        payload = self._selected_morph_payload()
        if not payload:
            return
        name, accepted = QInputDialog.getText(
            self,
            "重命名 Morph",
            "新名称：",
            text=str(payload.get("channel_name") or ""),
        )
        if accepted and name.strip():
            self._append_morph_operation("rename", payload, extra={"name": name.strip()})

    def duplicate_selected_morph(self):
        payload = self._selected_morph_payload()
        if not payload:
            return
        default_name = f"{payload.get('channel_name') or 'Morph'}_Copy"
        name, accepted = QInputDialog.getText(
            self, "复制 Morph", "副本名称：", text=default_name
        )
        if accepted and name.strip():
            self._append_morph_operation(
                "duplicate", payload, extra={"name": name.strip()}
            )

    def delete_selected_morph(self):
        payload = self._selected_morph_payload()
        if not payload:
            return
        self._append_morph_operation("delete", payload)

    def apply_selected_morph_weight(self):
        self._append_morph_operation(
            "set_frame_weight",
            self._selected_morph_payload(),
            extra={"full_weight": float(self.morph_weight_slider.value())},
        )

    def import_selected_fbx_animation_to_clip(self):
        if self.project is None:
            return
        item = self.animation_view.currentItem()
        while item is not None and not isinstance(
            item.data(0, Qt.ItemDataRole.UserRole), dict
        ):
            item = item.parent()
        payload = item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None
        if not isinstance(payload, dict):
            QMessageBox.information(
                self, "导入动画", "请先在 Animation 页选择一个 FBX Animation Stack。"
            )
            return
        record = self.current_bundle_record
        if record is None or record.type_name != "AnimationClip":
            QMessageBox.information(
                self,
                "导入动画",
                "请先在左侧 Object Tree 选择一个项目 Bundle 副本中的 AnimationClip。",
            )
            return
        sample_rate, accepted = QInputDialog.getDouble(
            self,
            "导入动画",
            "采样率 Sample Rate：",
            30.0,
            1.0,
            240.0,
            2,
        )
        if not accepted:
            return
        self._push_undo()
        self.project.asset_operations.append(
            AssetEditOperation(
                operation_type="import_fbx_animation",
                asset_type="AnimationClip",
                target_path_id=int(record.path_id),
                payload={
                    **dict(payload),
                    "sample_rate": float(sample_rate),
                    "euler_filter": True,
                    "precision": 6,
                    "path_mapping": {
                        item.source_bone_path: item.target_bone_path
                        for item in self.project.bone_operations
                        if item.enabled
                        and item.confirmed
                        and item.operation_type in {"map", "set_bone"}
                    },
                },
            )
        )
        self.project.bundle_patch_artifact.stale = True
        self.project.build_options.pop("bundle_outputs", None)
        self.project_changed(
            f"FBX 动画将写入 AnimationClip PathID {record.path_id}；旧预览已过期。"
        )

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
                self.project.manifest.guid,
                self.project.manifest.name,
                self.project.manifest.author,
                self.project.manifest.version,
                self.project.manifest.description,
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
            shutil.copytree(
                self.project.root,
                target,
                ignore=shutil.ignore_patterns("Library", "Temp", "Logs"),
                dirs_exist_ok=True,
            )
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
                lambda status, _cancel: (
                    status("正在读取 manifest、ChaListData 和 Bundle 清单...")
                    or inspect_zipmod(path)
                ),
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
        safe_name = (
            "".join("_" if ch in '<>:"/\\|?*' else ch for ch in name).strip()
            or "Imported Mod"
        )
        dialog.root_edit.setText(str(Path(self._default_projects_root()) / safe_name))
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        values = dialog.values()
        target = Path(values.pop("root")).resolve()
        if target.exists():
            QMessageBox.warning(
                self, "目标目录已存在", "安全导入要求使用尚不存在的新项目目录。"
            )
            return
        pending = (
            target.parent
            / f".{target.name}.onion-import-{inspection.sha256[:10]}.pending"
        )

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

    def current_template_target(self):
        if self.project is None:
            return None
        target = next(
            (
                item
                for item in self.project.template_targets
                if item.target_id == self.current_template_target_id
            ),
            None,
        )
        if target is None and self.project.template_targets:
            target = self.project.template_targets[0]
            self.current_template_target_id = target.target_id
        return target

    def import_template_source_dialog(self, folder: bool = False):
        if self.project is None:
            return
        if self.project.workflow.mode != "template_retarget":
            QMessageBox.information(
                self, "当前路线不适用", "模板来源只用于“模板换芯”项目。"
            )
            return
        if folder:
            path = QFileDialog.getExistingDirectory(
                self,
                "选择已解包模板文件夹",
                "",
                options=MOD_STUDIO_FILE_DIALOG_OPTIONS,
            )
        else:
            path, _ = QFileDialog.getOpenFileName(
                self,
                "选择模板来源",
                "",
                "模板来源 (*.rar *.zip *.zipmod *.unity3d *.assetbundle *.bundle *.assets);;所有文件 (*.*)",
                options=MOD_STUDIO_FILE_DIALOG_OPTIONS,
            )
        if not path:
            return
        self._push_undo()

        def task(status, cancel):
            inspection = import_template_source(
                self.project,
                path,
                status=status,
                cancel_event=cancel,
            )
            target = None
            if inspection.selected_bundle:
                status("正在建立 MainData、对象树和组件引用契约...")
                try:
                    target = infer_template_contract(self.project)
                except Exception as exc:
                    inspection.warnings.append(f"模板契约需人工处理：{exc}")
            return inspection, target

        def finished(result):
            inspection, target = result
            self.project = load_mod_project(self.project.root)
            self._apply_config_to_project(self.project)
            self.current_template_target_id = target.target_id if target else ""
            self.set_project(self.project)
            if inspection.warnings:
                self._log("模板导入提示：" + "；".join(inspection.warnings))
            self.workflow_shell.go_to_step(
                "template_contract" if target else "template_source"
            )

        self._start_task("正在安全导入模板来源...", task, finished)

    def select_template_bundle(self, bundle_path: str, main_data: str = ""):
        if self.project is None:
            return
        try:
            self._push_undo()
            self.project.template_source.bundle_path = bundle_path
            target = infer_template_contract(
                self.project, bundle_path=bundle_path, main_data=main_data
            )
            self.current_template_target_id = target.target_id
            self.project_changed("模板 MainData 契约已重新生成。")
        except Exception as exc:
            QMessageBox.warning(self, "模板契约分析失败", str(exc))

    def import_template_companions_dialog(self):
        if self.project is None or self.project.workflow.mode != "template_retarget":
            return
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "选择配套 CSV / manifest / 缩略图",
            "",
            "模板配套文件 (*.csv *.xml *.png *.jpg *.jpeg *.webp *.bmp);;所有文件 (*.*)",
            options=MOD_STUDIO_FILE_DIALOG_OPTIONS,
        )
        if not paths:
            return
        try:
            self._push_undo()
            imported = import_template_companions(self.project, paths)
            target = self.current_template_target()
            if target is not None and self.project.list_entries:
                matching = self.project.list_entries[0]
                matching.main_data = target.main_data
                matching.main_ab = safe_template_bundle_name(target)
                save_mod_project(self.project)
            self.project_changed(f"已导入 {len(imported)} 个模板配套文件。")
        except Exception as exc:
            QMessageBox.warning(self, "导入配套文件失败", str(exc))

    def inspect_template_with_unity(self):
        target = self.current_template_target()
        if self.project is None or target is None:
            return
        bridge = self._bridge_path()
        environment = validate_unity_environment(self.project)
        if bridge is None or not environment.ok:
            self.show_unity_environment()
            return

        def task(status, cancel):
            return run_unity_template_command(
                self.project,
                bridge,
                "inspect_template",
                target.target_id,
                status_callback=status,
                cancel_event=cancel,
            )

        def finished(result):
            if not result.ok:
                QMessageBox.warning(self, "模板检查失败", "；".join(result.errors))
                return
            replace_branches = [
                item.hierarchy_path
                for item in target.node_decisions
                if item.action in {"replace", "delete"}
            ]
            authoritative = []
            for reference in result.template.get("componentReferences", []) or []:
                old_target = str(reference.get("targetPath") or "")
                folded = old_target.casefold().strip("/")
                if not any(
                    folded == branch.casefold().strip("/")
                    or folded.startswith(branch.casefold().strip("/") + "/")
                    for branch in replace_branches
                ):
                    continue
                existing = next(
                    (
                        item
                        for item in target.component_bindings
                        if item.component_path
                        == str(reference.get("componentPath") or "")
                        and item.property_path
                        == str(reference.get("propertyPath") or "")
                    ),
                    None,
                )
                authoritative.append(
                    existing
                    or ComponentReferenceBinding(
                        component_path=str(reference.get("componentPath") or ""),
                        component_type=str(reference.get("componentType") or ""),
                        property_path=str(reference.get("propertyPath") or ""),
                        old_target_path=old_target,
                    )
                )
            target.component_bindings = authoritative
            target.required_components = sorted(
                {
                    *target.required_components,
                    *(
                        str(item.get("componentType") or "")
                        for item in result.template.get("componentReferences", [])
                        if str(item.get("componentType") or "")
                    ),
                },
                key=str.casefold,
            )
            self.project.build_options.setdefault("template_inspections", {})[
                target.target_id
            ] = result.template
            save_mod_project(self.project)
            self.current_analysis = {"template": result.template}
            self.project_changed("Unity 模板契约检查完成。")

        self._start_task("正在使用匹配 Unity 检查模板...", task, finished)

    def analyze_template_fbx(self):
        target = self.current_template_target()
        if self.project is None or target is None:
            return
        bridge = self._bridge_path()
        if bridge is None or not validate_unity_environment(self.project).ok:
            self.show_unity_environment()
            return

        def task(status, cancel):
            return run_unity_template_command(
                self.project,
                bridge,
                "analyze_template_fbx",
                target.target_id,
                status_callback=status,
                cancel_event=cancel,
            )

        def finished(result):
            if not result.ok:
                QMessageBox.warning(self, "FBX 分析失败", "；".join(result.errors))
                return
            self.project.build_options.setdefault("template_fbx_analysis", {})[
                target.target_id
            ] = result.template
            imported_bones = [
                str(value)
                for value in (result.template.get("importedBones") or [])
                if str(value).strip()
            ]
            target_paths: dict[str, list[str]] = {}
            for decision in target.node_decisions:
                name = Path(decision.hierarchy_path).name.casefold()
                target_paths.setdefault(name, []).append(decision.hierarchy_path)
            target.bone_mappings = []
            for bone in imported_bones:
                matches = target_paths.get(bone.casefold(), [])
                target.bone_mappings.append(
                    BoneMapping(
                        source_name=bone,
                        target_path=matches[0] if len(matches) == 1 else "",
                        target_name=Path(matches[0]).name if len(matches) == 1 else "",
                        method="exact_name" if len(matches) == 1 else "pending",
                        status="mapped" if len(matches) == 1 else "blocked",
                    )
                )
            save_mod_project(self.project)
            self.project_changed("FBX 骨骼与 Renderer 分析完成。")

        self._start_task("正在使用匹配 Unity 分析 FBX...", task, finished)

    def set_template_node_action(self, hierarchy_path: str, action: str):
        target = self.current_template_target()
        if target is None:
            return
        decision = next(
            (
                item
                for item in target.node_decisions
                if item.hierarchy_path == hierarchy_path
            ),
            None,
        )
        if decision is None:
            return
        if decision.protected and action != "protect":
            QMessageBox.warning(
                self, "保护节点", "MainData 根节点和 N_move 不可删除或替换。"
            )
            return
        self._push_undo()
        decision.action = action
        self.project_changed(f"已更新模板节点：{hierarchy_path}")

    def set_template_component_binding(self, binding_id: str, new_target_path: str):
        target = self.current_template_target()
        if target is None:
            return
        binding = next(
            (
                item
                for item in target.component_bindings
                if item.binding_id == binding_id
            ),
            None,
        )
        if binding is None:
            return
        self._push_undo()
        binding.new_target_path = new_target_path.strip()
        binding.status = "mapped" if binding.new_target_path else "pending"
        self.project_changed("组件骨骼引用映射已更新。")

    def set_bundle_bone_mapping(self, source_path: str, target_path: str):
        if self.project is None or self.project.workflow.mode != "bundle_retarget":
            return
        source_path = source_path.strip()
        target_path = target_path.strip()
        if not source_path or not target_path:
            return
        self._push_undo()
        existing = next(
            (
                item
                for item in self.project.bone_operations
                if item.operation_type in {"map", "set_bone"}
                and item.source_bone_path.casefold() == source_path.casefold()
            ),
            None,
        )
        if existing is None:
            self.project.bone_operations.append(
                BoneEditOperation(
                    operation_type="map",
                    source_bone_path=source_path,
                    target_bone_path=target_path,
                    enabled=True,
                    confirmed=True,
                )
            )
        else:
            existing.target_bone_path = target_path
            existing.enabled = True
            existing.confirmed = True
        self.project.bundle_patch_artifact.stale = True
        self.project.build_options.pop("bundle_outputs", None)
        self.project_changed(f"人工骨骼映射：{source_path} → {target_path}")

    def clear_bundle_bone_mapping(self, source_path: str):
        if self.project is None:
            return
        matches = [
            item
            for item in self.project.bone_operations
            if item.operation_type in {"map", "set_bone"}
            and item.source_bone_path.casefold() == source_path.strip().casefold()
        ]
        if not matches:
            return
        self._push_undo()
        self.project.bone_operations = [
            item
            for item in self.project.bone_operations
            if not (
                item.operation_type in {"map", "set_bone"}
                and item.source_bone_path.casefold() == source_path.strip().casefold()
            )
        ]
        self.project.bundle_patch_artifact.stale = True
        self.project.build_options.pop("bundle_outputs", None)
        self.project_changed(f"已移除人工骨骼映射：{source_path}")

    def add_template_operation(
        self,
        operation_type: str,
        target_path: str,
        source_asset_id: str,
        source_renderer_path: str = "",
        *,
        confirmed: bool = True,
        target_slot: int = -1,
        source_slot: int = -1,
    ):
        target = self.current_template_target()
        if target is None:
            return
        self._push_undo()
        if self.project is not None and self.project.workflow.mode == "bundle_retarget":
            document = next(
                (
                    item
                    for item in self.project.imported_scenes
                    if item.resource_id == source_asset_id
                ),
                None,
            )
            renderer_id = ""
            if document is not None:
                candidates = list(document.renderers)
                if source_renderer_path:
                    candidates = [
                        renderer
                        for renderer in candidates
                        if source_renderer_path
                        in {
                            str(renderer.get("id") or ""),
                            str(renderer.get("path") or ""),
                            str(renderer.get("name") or ""),
                        }
                    ]
                if len(candidates) == 1:
                    renderer_id = str(
                        candidates[0].get("id")
                        or document.renderers.index(candidates[0])
                    )
            if operation_type not in {"remove_renderer", "merge_skeleton"} and not renderer_id:
                QMessageBox.warning(
                    self,
                    "来源 Renderer 不明确",
                    "请输入唯一的来源 Renderer 名称或层级路径。",
                )
                return
            mapped_type = {
                "replace_renderer_mesh": "replace_full",
                "replace_submesh": "replace_submesh",
                "merge_renderer": "merge_renderer",
                "merge_submeshes": "merge_submeshes",
                "add_renderer": "add_renderer",
                "remove_renderer": "remove_renderer",
            }.get(operation_type, operation_type)
            if operation_type == "merge_skeleton":
                self.project.bone_operations.append(
                    BoneEditOperation(
                        operation_type="merge",
                        renderer_path=target_path.strip(),
                        payload={"source_scene_id": source_asset_id},
                        enabled=True,
                        confirmed=confirmed,
                    )
                )
            else:
                self.project.renderer_operations.append(
                    RendererEditOperation(
                        operation_type=mapped_type,
                        source_scene_id=source_asset_id,
                        source_renderer_id=renderer_id,
                        target_renderer_path=target_path.strip(),
                        target_parent_path=(
                            target_path.strip()
                            if mapped_type in {"add_renderer", "merge_renderer"}
                            else ""
                        ),
                        target_submesh=target_slot,
                        source_submesh=source_slot,
                        confirmed=confirmed,
                    )
                )
            self.project.bundle_patch_artifact.stale = True
            self.project.build_options.pop("bundle_outputs", None)
            self.project_changed("Bundle 结构操作已加入变更集。")
            return
        operation = TemplateRetargetOperation(
            operation_type=operation_type,
            target_path=target_path.strip(),
            source_asset_id=source_asset_id,
            source_renderer_path=source_renderer_path.strip(),
            target_slot=target_slot,
            source_slot=source_slot,
            confirmed=confirmed,
        )
        target.operations.append(operation)
        if operation_type in {"replace_renderer_mesh", "add_renderer"}:
            target.renderer_replacements.append(
                RendererReplacement(
                    operation_type="replace_full"
                    if operation_type == "replace_renderer_mesh"
                    else "merge_renderer",
                    target_renderer_path=target_path.strip(),
                    source_asset_id=source_asset_id,
                    source_renderer_path=source_renderer_path.strip(),
                    confirmed=confirmed,
                )
            )
        elif operation_type in {"replace_submesh", "merge_submeshes"}:
            target.submesh_operations.append(
                SubmeshOperation(
                    operation_type=operation_type,
                    target_renderer_path=target_path.strip(),
                    target_submesh=target_slot,
                    source_asset_id=source_asset_id,
                    source_renderer_path=source_renderer_path.strip(),
                    source_submesh=source_slot,
                )
            )
        target.artifact.verified = False
        self.project_changed("模板换芯操作已加入变更集。")

    def remove_template_operation(self, operation_id: str):
        target = self.current_template_target()
        if target is None:
            return
        self._push_undo()
        if self.project is not None and self.project.workflow.mode == "bundle_retarget":
            self.project.renderer_operations = [
                item
                for item in self.project.renderer_operations
                if item.operation_id != operation_id
            ]
            self.project.bone_operations = [
                item
                for item in self.project.bone_operations
                if item.operation_id != operation_id
            ]
            self.project.bundle_patch_artifact.stale = True
            self.project.build_options.pop("bundle_outputs", None)
            self.project_changed("已移除 Bundle 结构操作。")
            return
        target.operations = [
            item for item in target.operations if item.operation_id != operation_id
        ]
        self.project_changed("已移除模板换芯操作。")

    def _find_template_operation(self, operation_id: str):
        if self.project is None:
            return None
        if self.project.workflow.mode == "bundle_retarget":
            return next(
                (
                    item
                    for values in (
                        self.project.renderer_operations,
                        self.project.bone_operations,
                    )
                    for item in values
                    if item.operation_id == operation_id
                ),
                None,
            )
        target = self.current_template_target()
        return next(
            (
                item
                for item in (target.operations if target is not None else [])
                if item.operation_id == operation_id
            ),
            None,
        )

    def toggle_template_operation_confirmed(self, operation_id: str):
        operation = self._find_template_operation(operation_id)
        if operation is None:
            return
        self._push_undo()
        operation.confirmed = not bool(operation.confirmed)
        if self.project is not None:
            self.project.bundle_patch_artifact.stale = True
            self.project.build_options.pop("bundle_outputs", None)
        self.project_changed(
            "操作已确认。" if operation.confirmed else "操作已取消确认。"
        )

    def toggle_template_operation_enabled(self, operation_id: str):
        operation = self._find_template_operation(operation_id)
        if operation is None:
            return
        self._push_undo()
        operation.enabled = not bool(operation.enabled)
        if self.project is not None:
            self.project.bundle_patch_artifact.stale = True
            self.project.build_options.pop("bundle_outputs", None)
        self.project_changed("操作已启用。" if operation.enabled else "操作已禁用。")

    def add_template_material_override(
        self,
        renderer_path: str,
        slot_index: int,
        template_material: str,
        shader: str,
    ):
        target = self.current_template_target()
        if target is None:
            return
        self._push_undo()
        target.material_overrides.append(
            TemplateMaterialOverride(
                renderer_path=renderer_path.strip(),
                slot_index=slot_index,
                template_material=template_material.strip(),
                shader=shader.strip(),
            )
        )
        self.project_changed("模板材质克隆规则已添加。")

    def ensure_template_list_entry(self):
        project = self.project
        target = self.current_template_target()
        if project is None or target is None:
            return
        if project.list_entries:
            QMessageBox.information(self, "已有列表", "项目已经包含 ChaListData 条目。")
            return
        self._push_undo()
        category = {
            "accessory": "accessory_head",
            "hair": "hair_front",
            "clothing": "top",
        }[project.mod_type]
        item_id = 100_000 + (int(project.project_id[:8], 16) % 800_000)
        entry = ModListEntry(
            category=category,
            item_id=item_id,
            name=project.manifest.name,
            main_ab=safe_template_bundle_name(target),
            main_data=target.main_data,
            extra={"Parent": "a_n_headtop"} if project.mod_type == "accessory" else {},
        )
        if project.thumbnail_path:
            entry.thumb_ab = str(project.build_options.get("thumbnail_bundle") or "")
            entry.thumb_tex = Path(project.thumbnail_path).stem
        project.list_entries = [entry]
        self.project_changed("已创建模板换芯默认 ChaListData 条目。")

    def set_template_material_texture(
        self, override_id: str, property_name: str, texture_path: str
    ):
        target = self.current_template_target()
        if target is None:
            return
        override = next(
            (
                item
                for item in target.material_overrides
                if item.override_id == override_id
            ),
            None,
        )
        if override is None or not property_name.strip() or not texture_path:
            return
        self._push_undo()
        override.texture_slots[property_name.strip()] = texture_path
        override_id = override.override_id
        target.artifact.verified = False
        target.artifact.preview_report = ""
        self.project_changed(f"已绑定贴图属性 {property_name.strip()}。")
        self.current_material_override_id = override_id
        self.ensure_texture_index_async(force=True)

    def ensure_texture_index_async(self, *, force: bool = False):
        if self.project is None:
            return
        if self._texture_index_running:
            return
        if self._texture_index_ready and not force:
            return
        self.refresh_texture_index()

    def refresh_texture_index(self):
        project = self.project
        if project is None or self._texture_index_running:
            return
        if self.task_thread is not None and self.task_thread.isRunning():
            self._log("当前任务结束后可刷新纹理索引。")
            return
        self._texture_index_running = True

        def task(status, cancel):
            return index_all_project_textures(
                project,
                cancel_event=cancel,
                status=status,
            )

        self._start_task("正在索引纹理 Textures...", task, self._texture_index_finished)

    def _texture_index_finished(self, assets: list[TextureAssetRef]):
        self._texture_index_running = False
        self.texture_assets = list(assets)
        self.texture_by_id = {item.resource_id: item for item in assets}
        self.texture_browser.set_assets(assets)
        self._texture_index_ready = True
        self._log(f"纹理索引完成：{len(assets)} 项。")
        self._start_texture_thumbnail_task(assets[:64])
        pending = self._pending_texture_locator
        self._pending_texture_locator = None
        if pending is not None:
            source_path, path_id = pending
            texture = self._find_bundle_texture(source_path, path_id)
            if texture is not None:
                self._texture_auto_open_requested = False
                self.open_texture_asset(texture)
                return
            self._log(f"未能在索引中找到所选 Texture2D：PathID {path_id}")
        if self._texture_auto_open_requested:
            self._texture_auto_open_requested = False
            texture = self._preferred_texture_asset()
            if texture is not None:
                self.open_texture_asset(texture)

    def _find_bundle_texture(
        self, source_path: str, path_id: int
    ) -> TextureAssetRef | None:
        wanted = source_path.replace("\\", "/").casefold().lstrip("/")
        return next(
            (
                item
                for item in self.texture_assets
                if item.path_id == path_id
                and item.bundle_path.replace("\\", "/").casefold().endswith(wanted)
            ),
            None,
        )

    def _open_or_queue_bundle_texture(self, source_path: str, path_id: int):
        """Open the exact Texture2D selected in a read-only Bundle tree."""

        if not self._texture_index_ready:
            self._pending_texture_locator = (source_path, path_id)
        self.bottom_dock.show()
        self.bottom_tabs.blockSignals(True)
        try:
            self.bottom_tabs.setCurrentWidget(self.texture_browser)
        finally:
            self.bottom_tabs.blockSignals(False)
        if self._texture_index_ready:
            texture = self._find_bundle_texture(source_path, path_id)
            if texture is not None:
                self.open_texture_asset(texture)
            else:
                self._log(f"Texture2D 索引中不存在 PathID {path_id}。")
            return
        self.ensure_texture_index_async()

    def _preferred_texture_asset(self) -> TextureAssetRef | None:
        if not self.texture_assets:
            return None
        target = self._current_bundle_target()
        target_relative = ""
        if target is not None and self.project is not None:
            try:
                target_relative = (
                    target[0]
                    .resolve()
                    .relative_to(self.project.root.resolve())
                    .as_posix()
                    .casefold()
                )
            except ValueError:
                target_relative = ""
        candidates = [
            item
            for item in self.texture_assets
            if not target_relative or item.source_path.casefold() == target_relative
        ] or list(self.texture_assets)
        return min(
            candidates,
            key=lambda item: (
                not any(
                    link.property_name.casefold() == "_maintex" for link in item.links
                ),
                item.name.casefold(),
                item.path_id,
            ),
        )

    def show_texture_workspace(self):
        if (
            self.project is None
            or self._opening_texture
            or self._showing_texture_workspace
        ):
            return
        self._showing_texture_workspace = True
        try:
            self._texture_auto_open_requested = True
            self.bottom_dock.show()
            self.bottom_tabs.setCurrentWidget(self.texture_browser)
            if not self._texture_index_ready:
                self.ensure_texture_index_async()
                return
            self._texture_auto_open_requested = False
            texture = self.current_texture or self._preferred_texture_asset()
            if texture is None:
                return
            current_result = self.texture_preview.result
            if (
                current_result is None
                or current_result.resource_id != texture.resource_id
            ):
                self.open_texture_asset(texture)
            else:
                self.editor_tabs.setCurrentWidget(self.texture_preview)
        finally:
            self._showing_texture_workspace = False

    def _editor_tab_changed(self, _index: int):
        if self.editor_tabs.currentWidget() is self.texture_preview:
            self.show_texture_workspace()

    def _inspector_tab_changed(self, _index: int):
        if self.inspector_tabs.currentWidget() is self.texture_inspector:
            self.show_texture_workspace()

    def _bottom_tab_changed(self, _index: int):
        if self.bottom_tabs.currentWidget() is self.texture_browser:
            self.show_texture_workspace()

    def _texture_browser_selected(self, texture: TextureAssetRef):
        self._opening_texture = True
        try:
            self.select_texture_asset(texture)
        finally:
            self._opening_texture = False
        current_result = self.texture_preview.result
        if current_result is None or current_result.resource_id != texture.resource_id:
            self.open_texture_asset(texture)

    def _start_texture_thumbnail_task(self, assets: list[TextureAssetRef]):
        if self.project is None or not assets:
            return
        running = getattr(self, "texture_thumbnail_thread", None)
        if running is not None and running.isRunning():
            running.cancel()
        project = self.project

        def task(_status, cancel):
            previews = []
            for texture in assets:
                if cancel.is_set():
                    break
                result = decode_texture_preview(project, texture, cancel_event=cancel)
                if result.ok:
                    previews.append((texture.resource_id, result.thumbnail_path))
            prune_texture_cache(project)
            return previews

        thread = _CallableThread(task, self)
        self.texture_thumbnail_thread = thread
        thread.succeeded.connect(self._texture_thumbnails_finished)
        thread.failed.connect(lambda message: self._log(f"纹理缩略图任务：{message}"))
        thread.finished.connect(
            lambda value=thread: self._texture_thumbnail_cleanup(value)
        )
        thread.finished.connect(thread.deleteLater)
        thread.start()

    def _texture_thumbnails_finished(self, previews):
        for resource_id, thumbnail_path in previews:
            self.texture_browser.set_thumbnail(resource_id, thumbnail_path)
        self.texture_thumbnail_thread = None

    def _texture_thumbnail_cleanup(self, thread):
        if self.texture_thumbnail_thread is thread:
            self.texture_thumbnail_thread = None

    def select_texture_asset(self, texture: TextureAssetRef):
        self.current_texture = texture
        self.texture_inspector.set_texture(texture)
        self.inspector_tabs.setCurrentWidget(self.texture_inspector)
        self.selection_controller.select(
            StudioSelection(
                kind="texture",
                resource_id=texture.resource_id,
                texture_id=texture.resource_id,
                renderer_path=texture.links[0].renderer_path if texture.links else "",
                material_slot=texture.links[0].material_slot if texture.links else -1,
                display_name=texture.name,
            )
        )
        self.status_selection.setText(f"选择 Selection：Texture / {texture.name}")

    def open_texture_asset(self, texture: TextureAssetRef):
        if self.project is None:
            return
        if self._opening_texture:
            return
        self._opening_texture = True
        try:
            self.select_texture_asset(texture)
        finally:
            self._opening_texture = False
        project = self.project

        def task(_status, cancel):
            return decode_texture_preview(project, texture, cancel_event=cancel)

        self._start_task(
            f"正在解码纹理：{texture.name}",
            task,
            lambda result: self._texture_preview_finished(texture, result),
        )

    def _texture_preview_finished(
        self, texture: TextureAssetRef, result: TexturePreviewResult
    ):
        self.texture_preview.set_preview(texture, result)
        if result.ok:
            self.texture_browser.set_thumbnail(
                texture.resource_id, result.thumbnail_path
            )
            self.editor_tabs.setCurrentWidget(self.texture_preview)
            self._log(f"纹理预览已打开：{texture.name}")
        else:
            self.editor_tabs.setCurrentWidget(self.texture_preview)
            self._log(f"纹理解码失败：{'；'.join(result.errors)}")

    def extract_texture_copy(self, texture: TextureAssetRef):
        if self.project is None:
            return
        if not texture.read_only:
            QMessageBox.information(
                self, "无需提取", "该纹理已经位于项目 Textures 中。"
            )
            return
        project = self.project

        def task(_status, cancel):
            return extract_bundle_texture_copy(project, texture, cancel_event=cancel)

        def finished(relative_path):
            self._texture_index_ready = False
            self._log(f"只读纹理已提取为项目副本：{relative_path}")
            self.ensure_texture_index_async(force=True)

        self._start_task(f"正在提取纹理副本：{texture.name}", task, finished)

    def select_material_override(self, override_id: str):
        target = self.current_template_target()
        if target is None:
            return
        override = next(
            (
                item
                for item in target.material_overrides
                if item.override_id == override_id
            ),
            None,
        )
        if override is None:
            return
        self.current_material_override_id = override.override_id
        self.texture_browser.filter_links(
            renderer=override.renderer_path,
            material=override.template_material,
        )
        self.selected_asset_label.setText(
            f"Renderer：{override.renderer_path}\n槽位：{override.slot_index}\n"
            f"Material：{override.template_material}\nShader：{override.shader or '待 Unity 确认'}"
        )
        self.inspector_tabs.setCurrentIndex(0)
        self.status_selection.setText(
            f"选择 Selection：{override.renderer_path}[{override.slot_index}] / "
            f"{override.template_material or '-'}"
        )

    def bind_texture_to_current_material(
        self, texture: TextureAssetRef, property_name: str = "_MainTex"
    ):
        target = self.current_template_target()
        if target is None or not self.current_material_override_id:
            QMessageBox.information(
                self, "未选择材质", "请先在材质步骤或 Mod Structure 中选择材质槽。"
            )
            return
        if texture.read_only or texture.bundle_path:
            QMessageBox.information(
                self,
                "来源只读",
                "Bundle Texture2D 不能直接绑定。请先执行“提取副本到 Textures”。",
            )
            return
        override = next(
            (
                item
                for item in target.material_overrides
                if item.override_id == self.current_material_override_id
            ),
            None,
        )
        if override is None:
            return
        if not override.shader:
            QMessageBox.warning(
                self,
                "Shader 未确认",
                "当前材质槽尚未由模板或匹配 Unity 确认 Shader，不能猜测贴图属性。",
            )
            return
        self.set_template_material_texture(
            override.override_id, property_name, texture.source_path
        )

    def bind_texture_to_scene(self, resource_id: str):
        texture = self.texture_by_id.get(resource_id)
        target = self.current_template_target()
        if texture is None or target is None:
            return
        if self.current_material_override_id:
            self.bind_texture_to_current_material(texture)
            return
        renderer = self.selection_controller.current.renderer_path
        candidates = [
            item
            for item in target.material_overrides
            if not renderer or item.renderer_path == renderer
        ]
        if not candidates:
            QMessageBox.information(
                self,
                "没有目标材质槽",
                "请先建立并选择 Renderer / Material 覆盖规则。",
            )
            return
        if len(candidates) > 1:
            labels = [
                f"{item.renderer_path}[{item.slot_index}] · {item.template_material}"
                for item in candidates
            ]
            selected, ok = QInputDialog.getItem(
                self, "选择材质槽", "绑定到：", labels, 0, False
            )
            if not ok:
                return
            chosen = candidates[labels.index(selected)]
        else:
            chosen = candidates[0]
        self.current_material_override_id = chosen.override_id
        self.bind_texture_to_current_material(texture)

    def preview_template_retarget(self):
        target = self.current_template_target()
        if self.project is None or target is None:
            return
        preliminary = [
            item
            for item in validate_template_step(self.project)
            if item.severity == "error"
            and item.code not in {"template_preview_missing", "template_preview_stale"}
        ]
        if preliminary:
            self.last_diagnostics = self.readiness_diagnostics(include_conflicts=False)
            self.workflow_shell.validation_page.show_diagnostics(self.last_diagnostics)
            QMessageBox.warning(
                self, "无法生成预览", "请先修复模板、FBX 和映射阻断项。"
            )
            return
        bridge = self._bridge_path()
        if bridge is None or not validate_unity_environment(self.project).ok:
            self.show_unity_environment()
            return

        def task(status, cancel):
            return run_unity_template_command(
                self.project,
                bridge,
                "preview_template_retarget",
                target.target_id,
                status_callback=status,
                cancel_event=cancel,
            )

        def finished(result):
            if not result.ok:
                QMessageBox.warning(self, "换芯预览失败", "；".join(result.errors))
                return
            self.current_analysis = {"template": result.template}
            self.project_changed("模板换芯差异预览已刷新。")
            if result.preview_paths:
                viewer = self._show_viewer()
                viewer.set_review_presentation(True)
                viewer.load_glb(Path(result.preview_paths[0]))

        self._start_task("正在生成模板换芯差异预览...", task, finished)

    def preview_bundle_patch(self):
        if self.project is None or self.project.workflow.mode != "bundle_retarget":
            return

        def task(status, _cancel):
            status("正在从不可变 Baseline 生成 Bundle 预览副本...")
            result = build_bundle_patch(self.project, preview=True)
            if not result.ok:
                raise RuntimeError("；".join(result.errors))
            return result

        def finished(result):
            self.project = load_mod_project(self.project.root)
            self.set_project(self.project)
            self._log(f"Bundle 换芯预览已回读：{result.output_path}")
            self.workflow_shell.go_to_step("patch_preview")

        self._start_task("正在生成无 Unity Bundle 预览...", task, finished)

    def import_component_donor_dialog(self):
        if self.project is None or self.project.workflow.mode != "bundle_retarget":
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择同类组件供体 Bundle / zipmod",
            "",
            "组件供体 (*.unity3d *.bundle *.assetbundle *.zip *.zipmod *.rar);;所有文件 (*.*)",
            options=MOD_STUDIO_FILE_DIALOG_OPTIONS,
        )
        if not path:
            return

        def task(status, cancel):
            return import_component_donor(
                self.project, path, status=status, cancel_event=cancel
            )

        def finished(donor):
            self.project = load_mod_project(self.project.root)
            self.set_project(self.project)
            self._log(
                f"组件供体导入完成：{donor.main_data or '待确认'} / {', '.join(donor.component_types)}"
            )
            self.workflow_shell.go_to_step("model_import")

        self._start_task("正在导入组件供体...", task, finished)

    def import_fbx(self):
        if self.project is None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            "导入 FBX / GLB / glTF",
            "",
            "模型文件 (*.fbx *.glb *.gltf)",
            options=MOD_STUDIO_FILE_DIALOG_OPTIONS,
        )
        if not path:
            return
        self._push_undo()
        if self.project.workflow.mode == "bundle_retarget":

            def task(status, cancel):
                return import_model_document(
                    self.project, path, status=status, cancel_event=cancel
                )

            def finished(result):
                document, _model, _conversion = result
                self.project = load_mod_project(self.project.root)
                self.set_project(self.project)
                self._log(
                    f"模型导入完成：Renderer {len(document.renderers)}，骨骼 {len(document.bones)}。"
                )
                self.workflow_shell.go_to_step("object_mapping")
                preview = self.project.owned_path(document.intermediate_path)
                if preview.suffix.casefold() == ".glb":
                    self._show_viewer().load_glb(preview)

            self._start_task("正在导入并分析模型...", task, finished)
            return
        try:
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
            QMessageBox.warning(self, "导入模型失败", str(exc))

    def export_current_scene_fbx(self):
        if self.project is None or not self.project.imported_scenes:
            QMessageBox.information(self, "没有场景", "请先导入 FBX、GLB 或 glTF。")
            return
        default_name = Path(self.project.imported_scenes[0].source_path).stem + "_onion.fbx"
        path, _ = QFileDialog.getSaveFileName(
            self,
            "导出当前场景 FBX",
            str(self.project.root / "Source" / default_name),
            "FBX 7.4 Binary (*.fbx)",
            options=MOD_STUDIO_FILE_DIALOG_OPTIONS,
        )
        if not path:
            return

        def task(status, cancel):
            result = export_project_fbx(
                self.project,
                path,
                status_callback=status,
                cancel_event=cancel,
            )
            if not result.ok:
                raise RuntimeError("；".join(result.errors))
            return result

        self._start_task(
            "正在使用内置引擎导出 FBX...",
            task,
            lambda result: self._task_refresh_done(
                f"FBX 已生成并回读验证：{result.output_path}"
            ),
        )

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
                self.project.assets.append(
                    ModAsset(kind="texture", source_path=relative, name=Path(path).stem)
                )
            if paths:
                save_mod_project(self.project)
                self.refresh_project_views()
                self._texture_index_ready = False
                self.ensure_texture_index_async(force=True)
        except Exception as exc:
            QMessageBox.warning(self, "导入贴图失败", str(exc))

    def import_thumbnail(self):
        if self.project is None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            "设置缩略图",
            "",
            "图片 (*.png *.jpg *.jpeg)",
            options=MOD_STUDIO_FILE_DIALOG_OPTIONS,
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
            target = (
                self.project.root / "Thumbnail" / f"{Path(path).stem}_thumbnail.png"
            )
            pending = target.with_suffix(".pending.png")
            if not editor.processed_image().save(str(pending), "PNG"):
                raise ValueError("缩略图 PNG 写入失败。")
            os.replace(pending, target)
            self.project.thumbnail_path = target.relative_to(
                self.project.root
            ).as_posix()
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
            self._texture_index_ready = False
            self.ensure_texture_index_async(force=True)
            self.workflow_shell.refresh()
        except Exception as exc:
            if pending is not None:
                pending.unlink(missing_ok=True)
            QMessageBox.warning(self, "设置缩略图失败", str(exc))

    def load_preview_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "加载预览模型",
            "",
            "预览模型 (*.obj *.glb)",
            options=MOD_STUDIO_FILE_DIALOG_OPTIONS,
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
            self,
            "选择 Imported 中的 Bundle",
            str(imported),
            "Unity Bundle (*.unity3d *.assetbundle *.bundle *.assets);;所有文件 (*.*)",
            options=MOD_STUDIO_FILE_DIALOG_OPTIONS,
        )
        if not path:
            return ""
        try:
            return Path(path).resolve().relative_to(imported.resolve()).as_posix()
        except ValueError:
            QMessageBox.warning(
                self, "路径无效", "只能编辑当前项目 Imported 目录中的安全副本。"
            )
            return ""

    def safe_edit_material(self):
        self.stage_material_edit()

    def stage_material_edit(self):
        if self.project is None:
            return
        selected = self.workflow_shell.page_by_name["safe_edit"].selected_object(
            "Material"
        )
        if selected:
            bundle, object_name, path_id = selected
        else:
            bundle = self._choose_imported_bundle()
            if not bundle:
                return
            object_name, ok = QInputDialog.getText(
                self, "Material 对象", "现有 Material 的精确 m_Name："
            )
            if not ok or not object_name.strip():
                return
            path_id, ok = QInputDialog.getInt(
                self,
                "Material PathID",
                "PathID（0 表示按唯一名称查找）：",
                0,
                0,
                2_147_483_647,
            )
            if not ok:
                return
        property_name, ok = QInputDialog.getText(
            self, "材质属性", "现有属性名（例如 _Color）："
        )
        if not ok or not property_name.strip():
            return
        raw_value, ok = QInputDialog.getText(
            self, "属性值", "浮点数，或 RGBA（逗号分隔）：", text="1,1,1,1"
        )
        if not ok:
            return
        try:
            values = tuple(float(part.strip()) for part in raw_value.split(","))
            value = values[0] if len(values) == 1 else values
            if isinstance(value, tuple) and len(value) not in {3, 4}:
                raise ValueError
        except ValueError:
            QMessageBox.warning(
                self, "属性值无效", "请输入一个浮点数或 3/4 个逗号分隔的颜色分量。"
            )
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
        self._log(
            f"已暂存 Material 操作：{object_name.strip()}/{property_name.strip()}"
        )

    def safe_replace_texture(self):
        self.stage_texture_edit()

    def stage_texture_edit(self):
        if self.project is None:
            return
        selected = self.workflow_shell.page_by_name["safe_edit"].selected_object(
            "Texture2D"
        )
        if selected:
            bundle, object_name, path_id = selected
        else:
            bundle = self._choose_imported_bundle()
            if not bundle:
                return
            object_name, ok = QInputDialog.getText(
                self, "Texture2D 对象", "现有 Texture2D 的精确 m_Name："
            )
            if not ok or not object_name.strip():
                return
            path_id, ok = QInputDialog.getInt(
                self,
                "Texture2D PathID",
                "PathID（0 表示按唯一名称查找）：",
                0,
                0,
                2_147_483_647,
            )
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
        pending = [
            item for item in self.project.safe_edit_operations if not item.applied
        ]
        if not pending:
            QMessageBox.information(
                self, "没有待处理操作", "安全编辑清单中没有尚未应用的操作。"
            )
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
                        tuple(item.value)
                        if isinstance(item.value, list)
                        else item.value,
                        item.path_id,
                    )
                    for item in operations
                    if item.object_type == "Material"
                ]
                replacements = [
                    TextureReplacement(
                        item.object_name, item.replacement_path, item.path_id
                    )
                    for item in operations
                    if item.object_type == "Texture2D"
                ]
                result = apply_safe_unity_edits(
                    self.project,
                    bundle,
                    material_edits=material_edits,
                    texture_replacements=replacements,
                )
                if not result.ok:
                    raise RuntimeError(
                        "；".join(result.errors or [f"安全写回失败：{bundle}"])
                    )
                for item in operations:
                    item.applied = True
                results.append(result)
            save_mod_project(self.project)
            return results

        self._start_task("正在应用安全编辑操作...", task, self._staged_edits_finished)

    def _staged_edits_finished(self, results):
        self.refresh_project_views()
        self.workflow_shell.page_by_name["safe_edit"].refresh()
        self.workflow_shell.show_task(
            f"安全编辑完成：{len(results)} 个 Bundle 已回读验证。", running=False
        )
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
        source = (
            Path(str(item.data(0, Qt.ItemDataRole.UserRole)))
            if item and item.data(0, Qt.ItemDataRole.UserRole)
            else None
        )
        if source is None or not source.is_file():
            QMessageBox.information(
                self, "未选择资源", "请先在 Project 树中选择一个文件。"
            )
            return
        target, _ = QFileDialog.getSaveFileName(
            self, "导出资源", source.name, options=MOD_STUDIO_FILE_DIALOG_OPTIONS
        )
        if target:
            shutil.copy2(source, target)

    def _selected_bundle_target(self):
        record = self.current_bundle_record
        if record is None:
            QMessageBox.information(
                self,
                "未选择 Bundle 对象",
                "请先在高级资源模式的 Object Tree、Material 或 Texture 列表中选择对象。",
            )
            return None
        bundle = str(getattr(record, "bundle_path", "") or "")
        if not bundle and self.current_bundle_analysis is not None:
            bundle = str(self.current_bundle_analysis.source_path or "")
        if not bundle:
            QMessageBox.warning(
                self, "Bundle 路径缺失", "当前对象没有可用的 Bundle 来源。"
            )
            return None
        return bundle, record

    def inspect_current_bundle_document(self):
        if self.project is None:
            return
        bundle = ""
        if self.current_bundle_analysis is not None:
            bundle = str(self.current_bundle_analysis.source_path or "")
        if not bundle:
            target = self._current_bundle_target()
            if target is not None:
                bundle = str(target[0])
        if not bundle:
            bundle = self._choose_imported_bundle()
        if not bundle:
            return
        project = self.project
        main_data = self.current_preview_root_name

        def task(status, cancel):
            status("正在建立 Bundle Object Tree、引用和 PathID 索引...")
            if cancel.is_set():
                raise RuntimeError("Bundle 索引已取消。")
            return inspect_bundle_document(project, bundle, main_data=main_data)

        def finished(document):
            project.bundle_documents = [
                item
                for item in project.bundle_documents
                if item.bundle_path != document.bundle_path
            ] + document.objects
            save_mod_project(project)
            self._log(
                f"Bundle Object Tree 完成：{document.bundle_path}，"
                f"对象 {len(document.objects)}，未解析引用 {len(document.unresolved_references)}。"
            )
            # Reuse the existing rich analysis adapter so the Object Tree,
            # Mesh/Material/Texture tabs and Inspector all receive the same
            # record shape after the low-level index completes.
            self.analyze_bundle(bundle)

        self._start_task("正在深度索引 Bundle...", task, finished)

    def export_selected_bundle_object(self):
        selected = self._selected_bundle_target()
        if self.project is None or selected is None:
            return
        bundle, record = selected
        mesh_export = record.type_name in {
            "Mesh",
            "MeshRenderer",
            "SkinnedMeshRenderer",
        }
        export_filter = "PNG 图片 (*.png);;JSON 对象 (*.json);;所有文件 (*.*)"
        if mesh_export:
            export_filter = (
                "FBX 模型 (*.fbx);;glTF 二进制 (*.glb);;JSON 对象 (*.json);;所有文件 (*.*)"
            )
        elif record.type_name == "AudioClip":
            export_filter = "音频 (*.wav *.ogg *.mp3);;所有文件 (*.*)"
        elif record.type_name == "Shader":
            export_filter = "Shader 原始数据 (*.bin);;所有文件 (*.*)"
        elif record.type_name == "MonoBehaviour":
            export_filter = "JSON Typetree (*.json);;原始数据 (*.bin);;所有文件 (*.*)"
        elif record.type_name == "TextAsset":
            export_filter = "文本/二进制 (*.*)"
        target, _ = QFileDialog.getSaveFileName(
            self,
            "导出 Bundle 对象",
            record.name or f"object_{record.path_id}",
            export_filter,
            options=MOD_STUDIO_FILE_DIALOG_OPTIONS,
        )
        if not target:
            return
        project = self.project

        def task(status, cancel):
            status(f"正在导出 {record.type_name}：{record.name or record.path_id}")
            if cancel.is_set():
                raise RuntimeError("Bundle 对象导出已取消。")
            if Path(target).suffix.casefold() == ".fbx" and mesh_export:
                return export_bundle_renderer_fbx(
                    project, bundle, record.path_id, target
                )
            if Path(target).suffix.casefold() == ".glb" and mesh_export:
                return export_bundle_renderer_glb(
                    project, bundle, record.path_id, target
                )
            return export_bundle_asset(project, bundle, record.path_id, target)

        self._start_task(
            "正在导出 Bundle 对象...",
            task,
            lambda path: self._log(f"Bundle 对象已导出：{path}"),
        )

    def stage_low_level_edit(self):
        selected = self._selected_bundle_target()
        if self.project is None or selected is None:
            return
        bundle, record = selected
        operation_type, ok = QInputDialog.getItem(
            self,
            "低层编辑类型",
            "操作：",
            ["set_property", "set_reference", "rename", "set_texture"],
            0,
            False,
        )
        if not ok:
            return
        path = "m_Name" if operation_type == "rename" else ""
        if operation_type != "rename":
            path, ok = QInputDialog.getText(
                self,
                "Typetree 属性路径",
                "例如 m_SavedProperties.m_Floats[0].second：",
            )
            if not ok or not path.strip():
                return
        value, ok = QInputDialog.getText(
            self,
            "低层字段值",
            "新值（JSON 字符串、数字、布尔或 PathID）：",
        )
        if not ok:
            return
        import json

        try:
            parsed = json.loads(value)
        except Exception:
            parsed = value
        self._push_undo()
        self.project.low_level_operations.append(
            LowLevelEditOperation(
                bundle_path=bundle,
                operation_type=operation_type,
                object_type=record.type_name,
                object_name=record.name,
                path_id=record.path_id,
                typetree_path=path,
                new_value=parsed,
            )
        )
        self.project_changed(f"已暂存低层编辑：{record.name or record.path_id}/{path}")

    def apply_low_level_edits(self):
        if self.project is None:
            return
        pending = [
            item
            for item in self.project.low_level_operations
            if item.enabled and not item.applied
        ]
        if not pending:
            QMessageBox.information(
                self, "没有待处理低层编辑", "请先暂存对象字段或引用编辑。"
            )
            return
        project = self.project

        def task(status, cancel):
            grouped: dict[str, list[LowLevelEditOperation]] = {}
            for operation in pending:
                grouped.setdefault(operation.bundle_path, []).append(operation)
            results = []
            for index, (bundle, operations) in enumerate(grouped.items(), start=1):
                if cancel.is_set():
                    raise RuntimeError("低层编辑已取消。")
                status(f"正在处理低层 Bundle {index}/{len(grouped)}：{bundle}")
                transaction = create_bundle_transaction(
                    project, bundle, operations, target_id=f"lowlevel_{index}"
                )
                results.append(apply_bundle_transaction(project, transaction))
                if not results[-1].ok:
                    raise RuntimeError(
                        "；".join(results[-1].errors or ["低层 Bundle 编辑失败。"])
                    )
            return results

        def finished(results):
            self.refresh_project_views()
            self._log(f"低层 Bundle 编辑完成：{len(results)} 个副本已回读验证。")

        self._start_task("正在应用低层 Bundle 编辑...", task, finished)

    def stage_selected_asset_operation(self, operation_type: str):
        if self.project is None or self.current_bundle_record is None:
            QMessageBox.information(
                self, "Unity 资产事务", "请先在左侧 Object Tree 选择一个 Unity 对象。"
            )
            return
        record = self.current_bundle_record
        payload = {}
        if operation_type == "rename":
            name, accepted = QInputDialog.getText(
                self,
                "重命名 Unity 对象",
                "新名称：",
                text=record.name,
            )
            if not accepted or not name.strip():
                return
            payload["name"] = name.strip()
        elif operation_type == "clone":
            if record.type_name == "Shader":
                QMessageBox.warning(
                    self, "Shader 只读", "Shader 只允许原始导出或同类型替换。"
                )
                return
            container, accepted = QInputDialog.getText(
                self,
                "克隆 Unity 对象",
                "AssetBundle Container 名称（可留空）：",
                text=f"{record.name}_Copy" if record.name else "",
            )
            if not accepted:
                return
            payload["container_name"] = container.strip()
        elif operation_type == "delete":
            if (
                QMessageBox.question(
                    self,
                    "删除 Unity 对象",
                    "只会从项目 Bundle 副本的事务中删除；若仍被引用，构建会阻止。继续吗？",
                )
                != QMessageBox.StandardButton.Yes
            ):
                return
        else:
            return
        self._push_undo()
        self.project.asset_operations.append(
            AssetEditOperation(
                operation_type=operation_type,
                asset_type=record.type_name,
                target_path_id=int(record.path_id),
                payload=payload,
            )
        )
        self.project.bundle_patch_artifact.stale = True
        self.project.build_options.pop("bundle_outputs", None)
        self.project_changed(
            f"Unity 资产操作已加入事务：{operation_type} {record.type_name}/{record.path_id}"
        )

    def stage_cross_bundle_asset(self, operation_type: str):
        if self.project is None:
            return
        target_record = self.current_bundle_record if operation_type == "replace" else None
        if operation_type == "replace" and target_record is None:
            QMessageBox.information(
                self, "跨 Bundle 替换", "请先在 Object Tree 选择目标对象。"
            )
            return
        source_path, _ = QFileDialog.getOpenFileName(
            self,
            "选择只读来源 Bundle",
            str(self.project.root / "Imported"),
            "Unity Bundle (*.unity3d *.bundle *.assetbundle *.assets);;所有文件 (*.*)",
            options=MOD_STUDIO_FILE_DIALOG_OPTIONS,
        )
        if not source_path:
            return
        source = Path(source_path).resolve()
        if not source.is_file() or source.is_symlink():
            QMessageBox.warning(self, "来源无效", "来源必须是普通 Bundle 文件。")
            return
        project = self.project

        def task(status, cancel):
            status("正在复制只读 Bundle 供体并建立对象/引用索引...")
            before = sha256_file(source)
            destination = (
                project.root
                / "Imported"
                / "AssetDonor"
                / before[:16]
                / source.name
            )
            destination.parent.mkdir(parents=True, exist_ok=True)
            if not destination.is_file():
                pending = destination.with_name(destination.name + ".pending")
                shutil.copy2(source, pending)
                if cancel.is_set():
                    pending.unlink(missing_ok=True)
                    raise RuntimeError("跨 Bundle 资产索引已取消。")
                os.replace(pending, destination)
            if sha256_file(source) != before or sha256_file(destination) != before:
                raise RuntimeError("Bundle 供体在复制期间发生变化。")
            relative = destination.relative_to(project.root).as_posix()
            document = inspect_bundle_document(project, relative)
            return relative, document

        def finished(result):
            relative, document = result
            candidates = list(document.objects)
            if target_record is not None:
                candidates = [
                    item
                    for item in candidates
                    if item.type_name == target_record.type_name
                ]
            if not candidates:
                QMessageBox.warning(
                    self, "没有兼容对象", "来源 Bundle 中没有可用的同类型对象。"
                )
                return
            labels = [
                f"{item.type_name} · {item.name} · PathID {item.path_id}"
                for item in candidates
            ]
            selected, accepted = QInputDialog.getItem(
                self, "选择来源 Unity 对象", "对象：", labels, 0, False
            )
            if not accepted:
                return
            record = candidates[labels.index(selected)]
            self._push_undo()
            self.project.asset_operations.append(
                AssetEditOperation(
                    operation_type=operation_type,
                    asset_type=record.type_name,
                    target_path_id=(
                        int(target_record.path_id) if target_record is not None else 0
                    ),
                    source_bundle=relative,
                    source_path_id=int(record.path_id),
                    payload={
                        "container_name": record.name
                        if operation_type == "copy"
                        else ""
                    },
                )
            )
            self.project.bundle_patch_artifact.stale = True
            self.project.build_options.pop("bundle_outputs", None)
            self.project_changed(
                f"跨 Bundle {operation_type} 已加入事务：{record.type_name}/{record.path_id}"
            )

        self._start_task("正在索引 Bundle 供体...", task, finished)

    def edit_chalist(self):
        if self.project is None:
            return
        dialog = ModListEditorDialog(
            self.project.list_entries, self, mod_type=self.project.mod_type
        )
        if dialog.exec() == dialog.DialogCode.Accepted:
            self._push_undo()
            self.project.list_entries = dialog.entries
            for entry in self.project.list_entries:
                matches = [
                    asset
                    for asset in self.project.assets
                    if asset.kind == "model"
                    and asset.bundle_name.casefold() == entry.main_ab.casefold()
                    and (asset.prefab_name or asset.name).casefold()
                    == entry.main_data.casefold()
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
        self._last_validation_error_count = sum(
            item.severity == "error" for item in diagnostics
        )
        self.build_status.setText(
            f"校验完成：阻断 {self._last_validation_error_count}，警告 {sum(item.severity == 'warning' for item in diagnostics)}"
        )
        self.workflow_shell.refresh_header()

    def build_current_project(self):
        if self.project is None:
            return
        self.save_project()
        if self.project.workflow.mode == "bundle_retarget" and not all(
            (
                self.project.manifest.guid.strip(),
                self.project.manifest.name.strip(),
                self.project.manifest.author.strip(),
                self.project.manifest.version.strip(),
            )
        ):
            self.workflow_shell.go_to_step("metadata")
            QMessageBox.warning(
                self,
                "最终元数据未填写",
                "请在 CSV/manifest 步骤填写 GUID、名称、作者和版本后再保存 Bundle。",
            )
            return
        readiness = self.readiness_diagnostics()
        if any(item.severity == "error" for item in readiness):
            self.last_diagnostics = readiness
            self.workflow_shell.validation_page.show_diagnostics(readiness)
            self.workflow_shell.go_to_step("validation")
            QMessageBox.warning(
                self, "构建已锁定", "项目仍有阻断项，请在校验页逐项修复。"
            )
            return
        needs_unity = self.project.workflow.mode not in {"safe_edit", "bundle_retarget"} and any(
            asset.kind == "model" for asset in self.project.assets
        )
        environment = validate_unity_environment(self.project) if needs_unity else None
        if environment is not None and not environment.ok:
            self.show_unity_environment()
            return
        bridge = self._bridge_path()
        needs_bridge = self.project.workflow.mode not in {"safe_edit", "bundle_retarget"}
        if needs_bridge and bridge is None:
            QMessageBox.warning(
                self,
                "构建桥缺失",
                "未找到 tools/unity_mod_bridge/Assets/Editor/OnionModBuilder.cs。",
            )
            return
        self._push_undo()

        def task(status, cancel):
            if self.project.workflow.mode == "bundle_retarget":
                status("正在从内置模板 Baseline 保存新的 Bundle...")
                patch_result = build_bundle_patch(self.project, preview=False)
                if not patch_result.ok:
                    raise RuntimeError(
                        "Bundle 换芯或独立回读失败：" + "；".join(patch_result.errors)
                    )
                status("Bundle 已独立回读，正在生成 zipmod...")
            elif self.project.workflow.mode == "template_retarget":
                self.project.build_options["bundle_outputs"] = {}
                for index, target in enumerate(self.project.template_targets, start=1):
                    status(
                        f"正在构建模板目标 {index}/{len(self.project.template_targets)}：{target.main_data}"
                    )
                    unity_result = run_unity_template_command(
                        self.project,
                        bridge,
                        "build_template_bundle",
                        target.target_id,
                        status_callback=status,
                        cancel_event=cancel,
                    )
                    if not unity_result.ok or not target.artifact.verified:
                        raise RuntimeError(
                            "模板换芯构建或独立回读失败："
                            + "；".join(
                                unity_result.errors
                                or [f"退出码 {unity_result.exit_code}"]
                            )
                        )
                save_mod_project(self.project)
                status("全部模板 Bundle 已独立回读，正在生成 zipmod...")
            elif self.project.workflow.mode == "rebuild_imported":
                # Each target registers its verified output after Unity returns.
                # Start with a clean mapping so stale or removed targets cannot
                # leak into the final zipmod, while preserving every target
                # accumulated during this build loop.
                self.project.build_options["bundle_outputs"] = {}
                for index, target in enumerate(self.project.rebuild_targets, start=1):
                    status(
                        f"正在重建 MainData {index}/{len(self.project.rebuild_targets)}：{target.main_data}"
                    )
                    unity_result = run_unity_rebuild_command(
                        self.project,
                        bridge,
                        "rebuild_bundle",
                        target.target_id,
                        status_callback=status,
                        cancel_event=cancel,
                    )
                    if not unity_result.ok or not unity_result.bundle_outputs:
                        raise RuntimeError(
                            "Unity 重建失败："
                            + "；".join(
                                unity_result.errors
                                or [f"退出码 {unity_result.exit_code}"]
                            )
                        )
                    local_path = next(iter(unity_result.bundle_outputs.values()))
                    register_rebuild_output(
                        self.project, target, local_path, verified=True
                    )
                    status(f"正在独立回读验证：{target.main_data}")
                    verification = run_unity_rebuild_command(
                        self.project,
                        bridge,
                        "verify_rebuild",
                        target.target_id,
                        status_callback=status,
                        cancel_event=cancel,
                    )
                    if not verification.ok:
                        target.artifact.verified = False
                        raise RuntimeError(
                            "重建 Bundle 独立回读失败："
                            + "；".join(
                                verification.errors
                                or [f"退出码 {verification.exit_code}"]
                            )
                        )
                    inspection = self.project.build_options.get(
                        "rebuild_inspections", {}
                    ).get(target.target_id, {})
                    eligibility = compare_rebuild_inventories(
                        list((unity_result.rebuild or {}).get("assets", []) or []),
                        list((verification.rebuild or {}).get("assets", []) or []),
                        unresolved_external=bool(
                            inspection.get("unresolvedExternalReferences")
                        ),
                    )
                    self.project.build_options.setdefault(
                        "full_rebuild_eligibility", {}
                    )[target.target_id] = eligibility
                    report_dir = (
                        self.project.root
                        / "Build"
                        / "Rebuild"
                        / target.target_id
                        / "Reports"
                    )
                    report_dir.mkdir(parents=True, exist_ok=True)
                    report_path = report_dir / "rebuild_verification.json"
                    import json

                    report_path.write_text(
                        json.dumps(
                            {
                                "build": unity_result.rebuild,
                                "verification": verification.rebuild,
                                "eligibility": eligibility,
                            },
                            ensure_ascii=False,
                            indent=2,
                        ),
                        encoding="utf-8",
                    )
                    target.artifact.build_report = report_path.relative_to(
                        self.project.root
                    ).as_posix()
                    target.artifact.verified = True
                save_mod_project(self.project)
                status("全部重建 Bundle 已回读，正在生成 zipmod...")
            elif needs_unity:
                unity_result = run_unity_build(
                    self.project, bridge, status_callback=status, cancel_event=cancel
                )
                if not unity_result.ok:
                    raise RuntimeError(
                        "Unity 构建失败："
                        + "；".join(
                            unity_result.errors or [f"退出码 {unity_result.exit_code}"]
                        )
                    )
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
        preview_paths = (
            [
                self.project.owned_path(path)
                for path in (self.project.build_options.get("preview_paths") or [])
                if self.project.owned_path(path).is_file()
            ]
            if self.project
            else []
        )
        if preview_paths:
            try:
                self._ensure_viewer().load_obj_paths(
                    preview_paths, title=self.project.manifest.name
                )
            except Exception as exc:
                self._log(f"构建成功，但预览 OBJ 加载失败：{exc}")
        QMessageBox.information(
            self, "构建完成", f"zipmod 已生成并回读验证：\n{report.output_path}"
        )

    def install_current_build(self):
        if self.project is None:
            return
        last_build = self.project.build_options.get("last_successful_build") or {}
        package = Path(str(last_build.get("output_path") or ""))
        if not package.is_file():
            QMessageBox.information(
                self, "没有有效构建产物", "请先完成一次通过回读校验的构建。"
            )
            return
        paths = getattr(self.owner, "koi_paths", {}) or {}
        mods_dir = str(paths.get(f"{self.project.target_game}_mods") or "")
        if not mods_dir:
            mods_dir = QFileDialog.getExistingDirectory(
                self, "选择游戏 Mods 目录", "", options=MOD_STUDIO_FILE_DIALOG_OPTIONS
            )
        if not mods_dir:
            return
        if (
            QMessageBox.question(
                self,
                "安装构建副本",
                f"确认复制到：\n{mods_dir}\n\n不会覆盖或删除同 GUID Mod；发现冲突时，新副本会以 .disabled 安装。",
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        self._start_task(
            "安装构建副本",
            lambda status, _cancel: (
                status("正在校验并复制构建副本...")
                or install_zipmod_copy(
                    self.project, package, mods_dir, allow_disabled_conflict=True
                )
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
        QMessageBox.information(
            self,
            "安装完成",
            f"已安装：\n{target}\n\n请启动游戏并检查 Sideloader 日志与实际外观。",
        )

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
        self.mod_structure_tree.clear()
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
                    files = (
                        item
                        for item in files
                        if "PreviewCache" not in item.relative_to(root_path).parts
                    )
                    if not self.show_internal_files:
                        files = (
                            item
                            for item in files
                            if item.name
                            not in {"unity_request.json", "unity_result.json"}
                        )
                for path in sorted(files, key=lambda item: item.as_posix().casefold())[
                    :500
                ]:
                    child = QTreeWidgetItem(
                        [
                            path.relative_to(root_path).as_posix(),
                            self._file_status(path),
                        ]
                    )
                    child.setData(0, Qt.ItemDataRole.UserRole, str(path))
                    root_item.addChild(child)
        if self.show_internal_files:
            cache_root = self.project.root / "Build" / "PreviewCache"
            derived_item = QTreeWidgetItem(["派生文件 / PreviewCache", "高级"])
            self.project_tree.addTopLevelItem(derived_item)
            if cache_root.is_dir():
                for path in sorted(
                    (item for item in cache_root.rglob("*") if item.is_file()),
                    key=lambda item: item.as_posix().casefold(),
                )[:500]:
                    child = QTreeWidgetItem(
                        [
                            path.relative_to(cache_root).as_posix(),
                            self._file_status(path),
                        ]
                    )
                    child.setData(0, Qt.ItemDataRole.UserRole, str(path))
                    derived_item.addChild(child)
        self._refresh_hierarchy_tree()
        self._refresh_mod_structure_tree()
        self._refresh_low_level_tree()
        self._refresh_central_context_views()

    def _refresh_low_level_tree(self):
        self.low_level_tree.setRowCount(0)
        if self.project is None:
            return
        for operation in self.project.low_level_operations:
            row = self.low_level_tree.rowCount()
            self.low_level_tree.insertRow(row)
            values = (
                operation.status,
                operation.bundle_path,
                operation.object_type,
                operation.object_name,
                str(operation.path_id),
                operation.typetree_path,
            )
            for column, value in enumerate(values):
                self.low_level_tree.setItem(row, column, QTableWidgetItem(str(value)))
        self.low_level_tree.resizeColumnsToContents()

    def _refresh_hierarchy_tree(self):
        analysis = self.current_bundle_analysis
        category_labels = (
            ("frames", "节点 Frames"),
            ("renderers", "渲染器 Renderers"),
            ("meshes", "网格 Meshes"),
            ("bones", "骨骼 Bones"),
            ("morphs", "形变 Morphs"),
            ("materials", "材质 Materials"),
            ("textures", "纹理 Textures"),
            ("animations", "动画 Animations"),
            ("components", "组件 Components"),
            ("references", "交叉引用 Cross References"),
        )
        categories = {
            key: QTreeWidgetItem([label, "Category", "0"])
            for key, label in category_labels
        }
        for item in categories.values():
            self.hierarchy_tree.addTopLevelItem(item)

        def finish_categories():
            for item in categories.values():
                item.setText(2, str(item.childCount()))
                item.setExpanded(item.childCount() > 0)
            self.hierarchy_tree.expandToDepth(1)

        if analysis is not None and analysis.objects:
            by_id = {record.path_id: record for record in analysis.objects}
            renderer_types = {"MeshRenderer", "SkinnedMeshRenderer"}
            bone_ids = {
                reference
                for record in analysis.objects
                if record.type_name == "SkinnedMeshRenderer"
                for reference in record.references
                if reference in by_id and by_id[reference].type_name == "Transform"
            }
            game_objects = {
                record.hierarchy_path: record
                for record in analysis.objects
                if record.type_name == "GameObject" and record.hierarchy_path
            }
            wanted_root = str(self.current_preview_root_name or "").strip("/")
            if wanted_root:
                filtered = {
                    path: record
                    for path, record in game_objects.items()
                    if path.casefold() == wanted_root.casefold()
                    or path.casefold().startswith(wanted_root.casefold() + "/")
                }
                if filtered:
                    game_objects = filtered
            nodes: dict[str, QTreeWidgetItem] = {}
            for path, record in sorted(
                game_objects.items(),
                key=lambda item: (item[0].count("/"), item[0].casefold()),
            ):
                node = QTreeWidgetItem(
                    [path.rsplit("/", 1)[-1], "GameObject", str(record.path_id)]
                )
                node.setData(
                    0,
                    Qt.ItemDataRole.UserRole,
                    {"kind": "bundle_object", "path_id": record.path_id},
                )
                parent_path = path.rpartition("/")[0]
                parent = nodes.get(parent_path, categories["frames"])
                parent.addChild(node)
                nodes[path] = node
            for record in sorted(
                analysis.objects,
                key=lambda item: (item.hierarchy_path.casefold(), item.type_name),
            ):
                payload = {"kind": "bundle_object", "path_id": record.path_id}
                label = record.name or record.hierarchy_path or str(record.path_id)
                item = QTreeWidgetItem([label, record.type_name, str(record.path_id)])
                item.setData(
                    0,
                    Qt.ItemDataRole.UserRole,
                    payload,
                )
                if record.type_name in renderer_types:
                    categories["renderers"].addChild(item)
                elif record.type_name == "Mesh":
                    categories["meshes"].addChild(item)
                    shape_count = int(
                        record.details.get("blend_shape_count", 0)
                        or record.details.get("morph_count", 0)
                        or 0
                    )
                    if shape_count:
                        morph = QTreeWidgetItem(
                            [f"{label} · {shape_count}", "BlendShape", str(record.path_id)]
                        )
                        morph.setData(0, Qt.ItemDataRole.UserRole, payload)
                        categories["morphs"].addChild(morph)
                elif record.type_name == "Material":
                    categories["materials"].addChild(item)
                elif record.type_name in {"Texture2D", "Cubemap"}:
                    categories["textures"].addChild(item)
                elif record.type_name in {
                    "AnimationClip",
                    "Animator",
                    "Avatar",
                    "AnimatorController",
                }:
                    categories["animations"].addChild(item)
                elif record.type_name == "Transform" and record.path_id in bone_ids:
                    categories["bones"].addChild(item)
                elif record.type_name not in {"GameObject", "Transform", "Shader", "AssetBundle"}:
                    categories["components"].addChild(item)
                if record.references or record.referenced_by:
                    reference = QTreeWidgetItem(
                        [
                            label,
                            f"Out {len(record.references)} / In {len(record.referenced_by)}",
                            str(record.path_id),
                        ]
                    )
                    reference.setData(0, Qt.ItemDataRole.UserRole, payload)
                    categories["references"].addChild(reference)
            finish_categories()
            return
        if self.project is not None and self.project.imported_scenes:
            for scene in self.project.imported_scenes:
                node_by_id = {
                    int(item.get("id", -1)): item for item in scene.nodes
                }
                frame_items: dict[str, QTreeWidgetItem] = {}
                for node in sorted(
                    scene.nodes,
                    key=lambda item: (
                        str(item.get("path") or "").count("/"),
                        str(item.get("path") or "").casefold(),
                    ),
                ):
                    path = str(node.get("path") or node.get("name") or "Node")
                    item = QTreeWidgetItem(
                        [
                            path.rsplit("/", 1)[-1],
                            str(node.get("attrib_type") or "Frame"),
                            str(node.get("id") or ""),
                        ]
                    )
                    item.setData(
                        0,
                        Qt.ItemDataRole.UserRole,
                        {
                            "kind": "scene_object",
                            "scene_id": scene.resource_id,
                            "object_type": "Frame",
                            "object": node,
                        },
                    )
                    parent = frame_items.get(path.rpartition("/")[0], categories["frames"])
                    parent.addChild(item)
                    frame_items[path] = item
                bone_node_ids = {
                    int(value)
                    for skin in scene.skins
                    for value in skin.get("joints", [])
                }
                for node_id in sorted(bone_node_ids):
                    node = node_by_id.get(node_id, {})
                    item = QTreeWidgetItem(
                        [
                            str(node.get("path") or node.get("name") or node_id),
                            "Bone",
                            str(node_id),
                        ]
                    )
                    item.setData(
                        0,
                        Qt.ItemDataRole.UserRole,
                        {
                            "kind": "scene_object",
                            "scene_id": scene.resource_id,
                            "object_type": "Bone",
                            "object": node,
                        },
                    )
                    categories["bones"].addChild(item)
                for renderer in scene.renderers:
                    renderer_item = QTreeWidgetItem(
                        [
                            str(renderer.get("path") or renderer.get("name") or "Renderer"),
                            "Renderer",
                            str(renderer.get("id") or ""),
                        ]
                    )
                    renderer_item.setData(
                        0,
                        Qt.ItemDataRole.UserRole,
                        {
                            "kind": "scene_object",
                            "scene_id": scene.resource_id,
                            "object_type": "Renderer",
                            "object": renderer,
                        },
                    )
                    categories["renderers"].addChild(renderer_item)
                    mesh_item = QTreeWidgetItem(
                        [
                            str(renderer.get("mesh_name") or renderer.get("name") or "Mesh"),
                            "Mesh",
                            str(renderer.get("mesh_id") or ""),
                        ]
                    )
                    mesh_item.setData(0, Qt.ItemDataRole.UserRole, renderer_item.data(0, Qt.ItemDataRole.UserRole))
                    categories["meshes"].addChild(mesh_item)
                for morph_group in scene.morphs:
                    for channel in morph_group.get("channels", []):
                        item = QTreeWidgetItem(
                            [
                                str(channel.get("name") or "Morph"),
                                f"{len(channel.get('frames', []))} Frame",
                                str(channel.get("id") or ""),
                            ]
                        )
                        item.setData(
                            0,
                            Qt.ItemDataRole.UserRole,
                            {
                                "kind": "scene_object",
                                "scene_id": scene.resource_id,
                                "object_type": "Morph",
                                "object": channel,
                            },
                        )
                        categories["morphs"].addChild(item)
                for key, values, type_name in (
                    ("materials", scene.materials, "Material"),
                    ("textures", scene.textures, "Texture"),
                    ("animations", scene.animations, "Animation"),
                ):
                    for value in values:
                        item = QTreeWidgetItem(
                            [
                                str(value.get("name") or type_name),
                                type_name,
                                str(value.get("id") or ""),
                            ]
                        )
                        item.setData(
                            0,
                            Qt.ItemDataRole.UserRole,
                            {
                                "kind": "scene_object",
                                "scene_id": scene.resource_id,
                                "object_type": type_name,
                                "object": value,
                            },
                        )
                        categories[key].addChild(item)
            finish_categories()
            return
        if self.project is not None and self.project.template_targets:
            target = self.current_template_target() or self.project.template_targets[0]
            for decision in target.node_decisions:
                item = QTreeWidgetItem(
                    [
                        decision.hierarchy_path,
                        "Protected" if decision.protected else decision.action,
                        decision.reason,
                    ]
                )
                categories["frames"].addChild(item)
            renderer_path = (
                self.project.builtin_template.renderer_path
                or next(
                    (
                        item.hierarchy_path
                        for item in target.node_decisions
                        if item.action in {"replace", "merge_target"}
                    ),
                    "",
                )
            )
            if renderer_path:
                categories["renderers"].addChild(
                    QTreeWidgetItem([renderer_path, "SkinnedMeshRenderer", "模板"])
                )
            for binding in target.component_bindings:
                categories["components"].addChild(
                    QTreeWidgetItem(
                        [
                            binding.property_path,
                            binding.component_type or "Component PPtr",
                            binding.status,
                        ]
                    )
                )
                categories["references"].addChild(
                    QTreeWidgetItem(
                        [
                            binding.old_target_path,
                            f"→ {binding.new_target_path or '?'}",
                            binding.status,
                        ]
                    )
                )
            finish_categories()
            return
        models = (self.current_analysis or {}).get("models") or []
        if models:
            for model in models:
                model_item = QTreeWidgetItem(
                    [str(model.get("assetName") or "模型"), "Model", ""]
                )
                categories["frames"].addChild(model_item)
                for renderer in model.get("renderers") or []:
                    categories["renderers"].addChild(
                        QTreeWidgetItem(
                            [
                                str(
                                    renderer.get("path")
                                    or renderer.get("meshName")
                                    or "Renderer"
                                ),
                                str(renderer.get("rendererType") or "Renderer"), "",
                            ]
                        )
                    )
                for bone in model.get("bones") or []:
                    categories["bones"].addChild(QTreeWidgetItem([str(bone), "Bone", ""]))
                model_item.setExpanded(True)
            finish_categories()
            return
        empty = QTreeWidgetItem(["尚未导入模型或建立 Bundle 索引", "等待资源", ""])
        empty.setDisabled(True)
        categories["frames"].addChild(empty)
        finish_categories()

    def _refresh_central_context_views(self):
        if self.project is None:
            return
        self.mapping_view.clear()
        self.diff_view.clear()
        self.bone_weight_view.clear()
        self.animation_view.clear()
        morph_sorting = self.morph_view.isSortingEnabled()
        self.morph_view.setSortingEnabled(False)
        self.morph_view.setRowCount(0)
        for scene in self.project.imported_scenes:
            node_by_id = {
                int(item.get("id", -1)): item for item in scene.nodes
            }
            renderer_names = {
                str(item.get("id") or ""): str(
                    item.get("path") or item.get("name") or "Renderer"
                )
                for item in scene.renderers
            }
            for skin in scene.skins:
                renderer_id = str(skin.get("renderer_id") or "")
                renderer_name = renderer_names.get(renderer_id, renderer_id)
                for joint in skin.get("joints", []):
                    node = node_by_id.get(int(joint), {})
                    self.bone_weight_view.addTopLevelItem(
                        QTreeWidgetItem(
                            [
                                str(node.get("path") or node.get("name") or joint),
                                renderer_name,
                                f"最多 {skin.get('max_weights_per_vertex', 4)} 骨影响",
                            ]
                        )
                    )
            for morph_group in scene.morphs:
                renderer_id = str(morph_group.get("renderer_id") or "")
                renderer_name = renderer_names.get(renderer_id, renderer_id)
                for channel in morph_group.get("channels", []):
                    frames = list(channel.get("frames", [])) or [{}]
                    for frame_index, frame in enumerate(frames):
                        row = self.morph_view.rowCount()
                        self.morph_view.insertRow(row)
                        values = (
                            channel.get("name") or "Morph",
                            renderer_name,
                            frame.get("name") or frame_index,
                            frame.get("full_weight", 100.0),
                            Path(scene.source_path).name,
                        )
                        for column, value in enumerate(values):
                            table_item = QTableWidgetItem(str(value))
                            table_item.setData(
                                Qt.ItemDataRole.UserRole,
                                {
                                    "scene_id": scene.resource_id,
                                    "renderer_id": renderer_id,
                                    "channel_id": str(channel.get("id") or ""),
                                    "channel_name": str(channel.get("name") or "Morph"),
                                    "frame_index": frame_index,
                                },
                            )
                            self.morph_view.setItem(row, column, table_item)
            for animation in scene.animations:
                root = QTreeWidgetItem(
                    [
                        str(animation.get("name") or "Animation"),
                        f"{float(animation.get('time_begin', 0.0)):.3f}–"
                        f"{float(animation.get('time_end', 0.0)):.3f}s",
                        Path(scene.source_path).name,
                    ]
                )
                root.setData(
                    0,
                    Qt.ItemDataRole.UserRole,
                    {
                        "scene_id": scene.resource_id,
                        "animation_id": str(animation.get("id") or ""),
                        "animation_name": str(animation.get("name") or "Animation"),
                    },
                )
                self.animation_view.addTopLevelItem(root)
                for layer in animation.get("layers", []):
                    properties = list(layer.get("properties", []))
                    layer_item = QTreeWidgetItem(
                        [
                            str(layer.get("name") or "Layer"),
                            f"{len(properties)} 绑定",
                            "Additive" if layer.get("additive") else "Override",
                        ]
                    )
                    root.addChild(layer_item)
                    for prop in properties:
                        curve_count = sum(bool(item) for item in prop.get("curves", []))
                        layer_item.addChild(
                            QTreeWidgetItem(
                                [
                                    str(prop.get("element_name") or prop.get("element_id") or "Target"),
                                    f"{prop.get('property') or 'Curve'} · {curve_count} 曲线",
                                    "FBX",
                                ]
                            )
                        )
                root.setExpanded(True)
        self.morph_view.setSortingEnabled(morph_sorting)
        target = self.current_template_target()
        if target is not None:
            for binding in target.component_bindings:
                self.mapping_view.addTopLevelItem(
                    QTreeWidgetItem(
                        [
                            binding.property_path,
                            f"{binding.old_target_path} → {binding.new_target_path or '?'}",
                            binding.status,
                        ]
                    )
                )
            for operation in target.operations:
                self.mapping_view.addTopLevelItem(
                    QTreeWidgetItem(
                        [
                            operation.target_path,
                            operation.source_renderer_path or operation.source_asset_id,
                            operation.operation_type,
                        ]
                    )
                )
            for decision in target.node_decisions:
                if decision.action != "protect" or decision.protected:
                    self.diff_view.addTopLevelItem(
                        QTreeWidgetItem(
                            [
                                decision.hierarchy_path,
                                decision.action,
                                "锁定" if decision.protected else "待构建确认",
                            ]
                        )
                    )
        rows = [
            ("GUID", self.project.manifest.guid, "manifest.xml"),
            ("名称 Name", self.project.manifest.name, "manifest.xml"),
            ("作者 Author", self.project.manifest.author, "manifest.xml"),
            ("版本 Version", self.project.manifest.version, "manifest.xml"),
            ("目标游戏 Game", self.project.target_game.upper(), "project.json"),
            ("模式 Workflow", self.project.workflow.mode, "project.json"),
        ]
        for index, entry in enumerate(self.project.list_entries, start=1):
            rows.extend(
                (
                    (f"列表 {index} / ID", str(entry.item_id), "ChaListData CSV"),
                    (f"列表 {index} / MainAB", entry.main_ab, "ChaListData CSV"),
                    (f"列表 {index} / MainData", entry.main_data, "ChaListData CSV"),
                )
            )
        self.metadata_view.setRowCount(len(rows))
        for row, values in enumerate(rows):
            for column, value in enumerate(values):
                self.metadata_view.setItem(row, column, QTableWidgetItem(str(value)))

    def _refresh_mod_structure_tree(self):
        if self.project is None:
            return
        project = self.project
        main_root = QTreeWidgetItem(
            [project.manifest.name or "未命名 Mod", project.workflow.mode]
        )
        self.mod_structure_tree.addTopLevelItem(main_root)
        manifest = QTreeWidgetItem(
            [
                "manifest.xml",
                "已有来源" if project.source_zipmod else "构建时生成",
            ]
        )
        manifest.setData(0, Qt.ItemDataRole.UserRole, {"kind": "manifest"})
        main_root.addChild(manifest)
        if project.source_zipmod:
            source = QTreeWidgetItem(
                [Path(project.source_zipmod).name, "只读来源 Source"]
            )
            main_root.addChild(source)
        lists = QTreeWidgetItem(["ChaListData", f"{len(project.list_entries)} 条目"])
        main_root.addChild(lists)
        bundles: dict[str, list[tuple[int, ModListEntry]]] = {}
        for index, entry in enumerate(project.list_entries):
            item = QTreeWidgetItem(
                [
                    entry.name or str(entry.item_id),
                    f"{entry.category} · ID {entry.item_id}",
                ]
            )
            item.setData(
                0,
                Qt.ItemDataRole.UserRole,
                {"kind": "list_entry", "index": index},
            )
            lists.addChild(item)
            bundles.setdefault(entry.main_ab or "(未设置 MainAB)", []).append(
                (index, entry)
            )
        bundle_root = QTreeWidgetItem(["AssetBundles", f"{len(bundles)} 引用"])
        main_root.addChild(bundle_root)
        for bundle_path, entries in sorted(
            bundles.items(), key=lambda item: item[0].casefold()
        ):
            bundle_item = QTreeWidgetItem([bundle_path, "MainAB"])
            bundle_item.setData(
                0,
                Qt.ItemDataRole.UserRole,
                {
                    "kind": "bundle",
                    "entry_index": entries[0][0],
                    "path": bundle_path,
                },
            )
            bundle_root.addChild(bundle_item)
            for _index, entry in entries:
                bundle_item.addChild(
                    QTreeWidgetItem(
                        [
                            entry.main_data or "(未设置 MainData)",
                            f"MainData · {entry.name}",
                        ]
                    )
                )
        thumbnail = QTreeWidgetItem(
            [
                "缩略图 Thumbnail",
                project.thumbnail_path or "未设置",
            ]
        )
        main_root.addChild(thumbnail)
        outputs = sorted((project.root / "dist").glob("*.zipmod"))
        output_root = QTreeWidgetItem(["最终包 Output", f"{len(outputs)} 个 zipmod"])
        main_root.addChild(output_root)
        for output in outputs:
            output_root.addChild(QTreeWidgetItem([output.name, "dist"]))
        lists.setExpanded(True)
        bundle_root.setExpanded(True)
        main_root.setExpanded(True)

    def _mod_structure_selection_changed(self):
        item = self.mod_structure_tree.currentItem()
        payload = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        self._selected_mod_asset_index = None
        self._refresh_inspector_visibility()
        if not isinstance(payload, dict):
            return
        kind = str(payload.get("kind") or "")
        path = str(payload.get("path") or "")
        if kind == "list_entry":
            try:
                index = int(payload.get("index"))
                entry = self.project.list_entries[index]
            except (IndexError, TypeError, ValueError):
                return
            self.select_workflow_target(index)
            path = entry.main_ab
        elif kind == "bundle":
            try:
                self.select_workflow_target(int(payload.get("entry_index")))
            except (TypeError, ValueError):
                self.current_list_entry_index = None
        self.selection_controller.select(
            StudioSelection(
                kind=kind,
                resource_id=str(payload.get("id") or ""),
                hierarchy_path=path,
                renderer_path=str(payload.get("renderer") or path),
                display_name=item.text(0) if item else "",
            )
        )
        self.status_selection.setText(
            f"选择 Selection：{path or (item.text(0) if item else '-')}"
        )

    @staticmethod
    def _file_status(path: Path) -> str:
        return f"{path.stat().st_size / 1024:.1f} KB"

    def _project_selection_changed(self):
        item = self.project_tree.currentItem()
        value = item.data(0, Qt.ItemDataRole.UserRole) if item else ""
        self._selected_mod_asset_index = None
        self._refresh_inspector_visibility()
        self.selected_asset_label.setText(str(value or "未选择资源"))
        self.status_selection.setText(
            f"选择 Selection：{Path(str(value)).name if value else '-'}"
        )
        if not value or self.project is None:
            return
        source = Path(str(value))
        if not source.is_file():
            return
        try:
            relative_source = (
                source.resolve().relative_to(self.project.root.resolve()).as_posix()
            )
        except ValueError:
            relative_source = ""
        asset_match = next(
            (
                (index, asset)
                for index, asset in enumerate(self.project.assets)
                if asset.source_path == relative_source
            ),
            None,
        )
        if asset_match is not None:
            asset_index, asset = asset_match
            self._selected_mod_asset_index = asset_index
            self._refresh_inspector_visibility()
            self.asset_bundle_edit.setText(asset.bundle_name)
            self.asset_prefab_edit.setText(asset.prefab_name)
            self.asset_shader_edit.setText(asset.shader)
            self.asset_attachment_edit.setText(asset.attachment_point)
            self.asset_bones_edit.setText(", ".join(asset.required_bones))
            self.asset_materials_edit.setText(
                "; ".join(
                    f"{key}={mapped}" for key, mapped in asset.material_slots.items()
                )
            )
        suffix = source.suffix.casefold()
        if suffix in {".png", ".jpg", ".jpeg", ".tga", ".bmp", ".webp", ".psd"}:
            if not self._texture_index_ready:
                self.ensure_texture_index_async()
                return
            try:
                relative = (
                    source.resolve().relative_to(self.project.root.resolve()).as_posix()
                )
            except ValueError:
                return
            texture = next(
                (item for item in self.texture_assets if item.source_path == relative),
                None,
            )
            if texture is not None:
                self.select_texture_asset(texture)
            return
        if suffix in {".obj", ".glb"}:
            try:
                viewer = self._show_viewer()
                if suffix == ".glb":
                    viewer.load_glb(source)
                else:
                    selected_mesh = self._scene_mesh_for_path(source)
                    if (
                        selected_mesh is None
                        and source.parent.parent.name == "PreviewCache"
                    ):
                        siblings = sorted(
                            source.parent.glob("*.obj"),
                            key=lambda path: path.name.casefold(),
                        )
                        if siblings:
                            viewer.load_obj_paths(siblings, title=source.parent.name)
                            selected_mesh = self._scene_mesh_for_path(source)
                    if selected_mesh is None:
                        viewer.load_obj_paths([source], title=source.stem)
                        selected_mesh = self._scene_mesh_for_path(source)
                    if selected_mesh is not None:
                        viewer.set_selected_mesh(selected_mesh)
                        viewer.focus_mesh(selected_mesh)
                self.build_status.setText(
                    f"已聚焦场景资源：{source.name}；点击“聚焦全部”返回整体视图。"
                )
            except Exception as exc:
                self._log(f"场景预览加载失败：{exc}")
            return
        if suffix in {".unity3d", ".bundle", ".assetbundle", ".assets"}:
            matches = self._list_entries_for_bundle(source)
            root_name = matches[0].main_data if matches else ""
            if matches:
                try:
                    self.current_list_entry_index = self.project.list_entries.index(
                        matches[0]
                    )
                except ValueError:
                    self.current_list_entry_index = None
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
        self.current_preview_root_name = str(root_name or "")
        self.current_preview_bundle_path = source.resolve()
        if self.current_bundle_analysis is not None:
            try:
                relative = (
                    source.resolve()
                    .relative_to((self.project.root / "Imported").resolve())
                    .as_posix()
                )
            except ValueError:
                relative = ""
            if (
                not relative
                or self.current_bundle_analysis.source_path.casefold()
                != relative.casefold()
            ):
                self.current_bundle_analysis = None
                self.refresh_project_views()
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
            message = "；".join(
                result.errors or result.warnings or ["Bundle 中没有可预览 Mesh。"]
            )
            self._show_viewer().set_status_scene(message)
            self.build_status.setText(message)
            return
        source_name = Path(result.source_path).name
        try:
            viewer = self._show_viewer()
            scene = viewer.load_obj_paths(result.obj_paths, title=source_name)
            self.current_preview_root_name = str(
                result.root_name or self.current_preview_root_name
            )
            primary = max(
                scene.meshes,
                key=lambda mesh: (mesh.vertex_count, mesh.triangle_count),
                default=None,
            )
            if primary is not None:
                self.current_review_mesh_key = self._scene_mesh_key(primary)
                viewer.isolate_mesh(primary)
            self.workflow_shell.model_page.refresh()
            self.left_tabs.setCurrentWidget(self.hierarchy_panel)
            cache_label = "（缓存）" if result.cached else ""
            target_label = f"MainData {result.root_name}，" if result.root_name else ""
            review_label = f" 默认审阅：{primary.name}。" if primary is not None else ""
            message = (
                f"Bundle 预览已加载{cache_label}：{target_label}{result.exported_count} 个 Mesh，"
                f"顶点 {scene.vertex_count}，三角面 {scene.triangle_count}。{review_label}"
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
        self._selected_mod_asset_index = None
        self._refresh_inspector_visibility()
        payload = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        if not isinstance(payload, dict):
            return
        if payload.get("kind") == "scene_object":
            import json

            object_type = str(payload.get("object_type") or "Object")
            value = dict(payload.get("object") or {})
            display_name = str(
                value.get("path") or value.get("name") or value.get("id") or object_type
            )
            self.selected_asset_label.setText(
                f"{object_type} · {display_name}\n来源场景 {payload.get('scene_id') or '-'}"
            )
            self.status_selection.setText(
                f"选择 Selection：{object_type} / {display_name}"
            )
            self.workflow_shell.model_page.detail.setPlainText(
                json.dumps(value, ensure_ascii=False, indent=2)
            )
            target_tab = {
                "Bone": self.bone_weight_view,
                "Morph": self.morph_panel,
                "Animation": self.animation_panel,
            }.get(object_type)
            if target_tab is not None and self.editor_tabs.isTabVisible(
                self.editor_tabs.indexOf(target_tab)
            ):
                self.editor_tabs.setCurrentWidget(target_tab)
            if object_type == "Renderer" and self.viewer is not None:
                self.viewer_focus_name(str(value.get("name") or display_name))
            return
        if payload.get("kind") != "bundle_object":
            return
        analysis = self.current_bundle_analysis
        if analysis is None:
            return
        record = next(
            (
                value
                for value in analysis.objects
                if value.path_id == int(payload.get("path_id") or 0)
            ),
            None,
        )
        if record is None:
            return
        self.current_bundle_record = record
        self.selected_asset_label.setText(
            f"{record.type_name} · {record.name or '(未命名)'}\n"
            f"PathID {record.path_id}\n{record.hierarchy_path or analysis.source_path}"
        )
        self.status_selection.setText(
            f"选择 Selection：{record.hierarchy_path or record.name or record.path_id}"
        )
        self.workflow_shell.model_page.show_object_record(record, analysis.source_path)
        if record.type_name == "Texture2D":
            self._open_or_queue_bundle_texture(analysis.source_path, record.path_id)
            self.editor_tabs.setCurrentWidget(self.texture_preview)
        elif record.type_name == "Material":
            self.texture_browser.filter_links(material=record.name)
        elif record.type_name in {
            "AnimationClip",
            "Animator",
            "Avatar",
            "AnimatorController",
        } and self.editor_tabs.isTabVisible(
            self.editor_tabs.indexOf(self.animation_panel)
        ):
            self.editor_tabs.setCurrentWidget(self.animation_panel)
        if self.viewer is not None:
            self.viewer_focus_name(record.name or record.hierarchy_path)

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
                and path.relative_to(imported).as_posix().casefold()
                in {folded, f"abdata/{folded}"}
            ),
            None,
        )

    def _current_bundle_target(self) -> tuple[Path, str] | None:
        if self.project is None:
            return None
        if self.current_list_entry_index is not None:
            try:
                entry = self.project.list_entries[self.current_list_entry_index]
            except (IndexError, TypeError):
                entry = None
            if entry is not None:
                bundle = self._bundle_path_for_list_entry(entry)
                if bundle is not None:
                    return bundle, entry.main_data
        if (
            self.current_preview_bundle_path is not None
            and self.current_preview_bundle_path.is_file()
        ):
            return self.current_preview_bundle_path, self.current_preview_root_name
        existing = []
        for index, entry in enumerate(self.project.list_entries):
            bundle = self._bundle_path_for_list_entry(entry)
            if bundle is not None:
                existing.append((index, bundle, entry.main_data))
        if len(existing) == 1:
            index, bundle, main_data = existing[0]
            self.current_list_entry_index = index
            return bundle, main_data
        return None

    def select_workflow_target(self, index: int, *, update_combo: bool = True):
        if self.project is None:
            return
        try:
            entry = self.project.list_entries[int(index)]
        except (IndexError, TypeError, ValueError):
            return
        self.current_list_entry_index = int(index)
        bundle = self._bundle_path_for_list_entry(entry)
        if self.current_texture is not None and bundle is not None:
            try:
                relative_bundle = (
                    bundle.resolve().relative_to(self.project.root.resolve()).as_posix()
                )
            except ValueError:
                relative_bundle = ""
            if self.current_texture.source_path != relative_bundle:
                self.current_texture = None
        self.selected_asset_label.setText(
            f"ChaListData：{entry.name}\n类别：{entry.category}\n"
            f"MainAB：{entry.main_ab}\nMainData：{entry.main_data}"
        )
        self.status_selection.setText(
            f"选择 Selection：{entry.name} / {entry.main_data or '-'}"
        )
        page = self.workflow_shell.model_page
        if hasattr(page, "target_status"):
            page.target_status.setText(
                f"{Path(entry.main_ab).name or 'MainAB 未设置'} · "
                f"{'已找到' if bundle is not None else 'Imported 中缺失'}"
            )
            if update_combo:
                combo_index = page.target_combo.findData(int(index))
                if combo_index >= 0 and combo_index != page.target_combo.currentIndex():
                    page.target_combo.blockSignals(True)
                    page.target_combo.setCurrentIndex(combo_index)
                    page.target_combo.blockSignals(False)

    def _require_current_bundle_target(self, action: str) -> tuple[Path, str] | None:
        target = self._current_bundle_target()
        if target is not None:
            return target
        if self.project is not None and self.current_list_entry_index is not None:
            try:
                entry = self.project.list_entries[self.current_list_entry_index]
            except (IndexError, TypeError):
                entry = None
            if entry is not None:
                QMessageBox.warning(
                    self,
                    f"无法{action}",
                    f"当前条目的 MainAB 在 Imported 中不存在：\n{entry.main_ab}\n\n"
                    "请检查 zipmod 是否完整解包，或在上方“当前制作目标”中选择其他条目。",
                )
                return None
        QMessageBox.information(
            self,
            f"无法{action}",
            "请先在 Scene 上方的“当前制作目标”中选择一个 MainData。\n"
            "如果包中有多个 MainData，工具不会静默猜测目标。",
        )
        self.editor_tabs.setCurrentWidget(self.workflow_shell)
        return None

    def preview_current_bundle(self):
        target = self._require_current_bundle_target("加载预览")
        if target is None:
            return
        bundle, main_data = target
        self._start_bundle_preview(bundle, root_name=main_data)

    def analyze_current_bundle(self):
        target = self._require_current_bundle_target("解析 Unity 层级")
        if target is None:
            return
        bundle, main_data = target
        self.current_preview_bundle_path = bundle
        self.current_preview_root_name = main_data
        self.analyze_bundle(bundle)

    def _list_entries_for_bundle(self, source: Path) -> list[ModListEntry]:
        if self.project is None:
            return []
        imported = self.project.root / "Imported"
        try:
            relative = (
                source.resolve().relative_to(imported.resolve()).as_posix().casefold()
            )
        except ValueError:
            return []
        without_abdata = relative.removeprefix("abdata/")
        matches = [
            entry
            for entry in self.project.list_entries
            if entry.main_ab.replace("\\", "/").lstrip("/").casefold()
            in {relative, without_abdata}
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
        return sorted(
            matches,
            key=lambda entry: (priority.get(entry.category, 20), entry.name.casefold()),
        )

    def _apply_asset_inspector(self):
        if self.project is None:
            return
        try:
            asset = self.project.assets[int(self._selected_mod_asset_index)]
        except (IndexError, TypeError, ValueError):
            QMessageBox.information(
                self, "未选择资源", "请在底部 Project 中选择模型或贴图资源。"
            )
            return
        material_slots: dict[str, str] = {}
        for chunk in self.asset_materials_edit.text().split(";"):
            if not chunk.strip():
                continue
            if "=" not in chunk:
                QMessageBox.warning(self, "材质映射无效", f"缺少等号：{chunk.strip()}")
                return
            material_name, texture_path = chunk.split("=", 1)
            material_slots[material_name.strip()] = texture_path.strip().replace(
                "\\", "/"
            )
        self._push_undo()
        asset.bundle_name = self.asset_bundle_edit.text().strip().replace("\\", "/")
        asset.prefab_name = self.asset_prefab_edit.text().strip()
        asset.shader = self.asset_shader_edit.text().strip()
        asset.attachment_point = self.asset_attachment_edit.text().strip()
        asset.required_bones = [
            item.strip()
            for item in self.asset_bones_edit.text().split(",")
            if item.strip()
        ]
        asset.material_slots = material_slots
        if self.project.mod_type == "accessory" and asset.attachment_point:
            for entry in self.project.list_entries:
                if (
                    entry.main_data.casefold()
                    == (asset.prefab_name or asset.name).casefold()
                ):
                    entry.extra["Parent"] = asset.attachment_point
        save_mod_project(self.project)
        self.refresh_project_views()
        self._log(f"资源设置已更新：{asset.name}")

    def _show_diagnostics(self, diagnostics):
        sorting = self.validation_table.isSortingEnabled()
        self.validation_table.setSortingEnabled(False)
        self.validation_table.setRowCount(len(diagnostics))
        self.diagnostics_tree.clear()
        for row, item in enumerate(diagnostics):
            for column, value in enumerate(
                (item.severity, item.code, item.message, item.path)
            ):
                self.validation_table.setItem(row, column, QTableWidgetItem(str(value)))
        severity_labels = {
            "error": "阻断 Errors",
            "warning": "警告 Warnings",
            "info": "信息 Info",
        }
        for severity in ("error", "warning", "info"):
            values = [item for item in diagnostics if item.severity == severity]
            if not values:
                continue
            root = QTreeWidgetItem(
                [severity_labels[severity], str(len(values)), "双击查看完整问题"]
            )
            self.diagnostics_tree.addTopLevelItem(root)
            steps: dict[str, list] = {}
            for diagnostic in values:
                steps.setdefault(diagnostic.step or "其他", []).append(diagnostic)
            for step, step_values in sorted(steps.items(), key=lambda item: item[0]):
                first = step_values[0]
                child = QTreeWidgetItem([step, str(len(step_values)), first.code])
                child.setData(
                    0,
                    Qt.ItemDataRole.UserRole,
                    {
                        "step": first.step,
                        "fix_target": first.fix_target,
                        "path": first.path,
                    },
                )
                root.addChild(child)
            root.setExpanded(True)
        self.validation_table.setSortingEnabled(sorting)
        self.validation_table.resizeColumnsToContents()

    def _diagnostic_item_activated(self, item, _column):
        payload = item.data(0, Qt.ItemDataRole.UserRole)
        if not isinstance(payload, dict):
            self.bottom_dock.show()
            self.bottom_tabs.setCurrentWidget(self.validation_table)
            return
        self.bottom_dock.show()
        self.bottom_tabs.setCurrentWidget(self.validation_table)
        target = str(payload.get("fix_target") or payload.get("step") or "")
        if target:
            self.workflow_shell.go_to_step(target)

    def _update_workspace_status(self, diagnostics=None, environment=None):
        if self.project is None:
            self.status_step.setText("步骤 Step：-")
            self.status_issues.setText("阻断 0 · 警告 0")
            self.status_unity.setText("Unity：未检查")
            return
        if diagnostics is None:
            diagnostics = self.readiness_diagnostics(include_conflicts=False)
        errors = sum(item.severity == "error" for item in diagnostics)
        warnings = sum(item.severity == "warning" for item in diagnostics)
        self.status_step.setText(
            f"步骤 Step：{self.workflow_shell.current_step or '-'}"
        )
        self.status_issues.setText(f"阻断 {errors} · 警告 {warnings}")
        if environment is None:
            needs_unity = self.project.workflow.mode not in {"safe_edit", "bundle_retarget"} and (
                self.project.workflow.mode == "template_retarget"
                or any(asset.kind == "model" for asset in self.project.assets)
            )
            environment = (
                validate_unity_environment(self.project, probe_editor=False)
                if needs_unity
                else None
            )
        self.status_unity.setText(
            "Unity：不需要"
            if self.project.workflow.mode == "bundle_retarget"
            else ("Unity：就绪" if environment is None or environment.ok else "Unity：未就绪")
        )
        self._show_diagnostics(diagnostics)

    def show_input_contract(self):
        QMessageBox.information(
            self,
            "FBX 输入规范",
            "服装和发型必须是已完成骨骼与蒙皮权重的 FBX/GLB。\n"
            "FBX、GLB 和 glTF 均由 Onion 内置引擎直接导入。工具不会自动绑骨。\n"
            "输出复用内置模板或组件供体中的 KK Shader，不需要 Unity。",
        )

    def show_unity_environment(self):
        if self.project is None:
            QMessageBox.information(self, "Unity 环境", "请先打开项目。")
            return
        if self.project.workflow.mode == "bundle_retarget":
            QMessageBox.information(
                self,
                "无 Unity Bundle 换芯",
                "当前项目直接修改内置 Bundle 的项目副本。FBX、GLB、glTF 均由 Onion 内置引擎处理，不需要 Unity 或 Blender。",
            )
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
        QMessageBox.information(
            self,
            "Unity 环境检查" if status.ok else "Unity 环境未就绪",
            "\n".join(details),
        )

    def _bridge_path(self) -> Path | None:
        relative = (
            Path("tools")
            / "unity_mod_bridge"
            / "Assets"
            / "Editor"
            / "OnionModBuilder.cs"
        )
        candidates = [
            Path(getattr(sys, "_MEIPASS", "")) / relative
            if getattr(sys, "_MEIPASS", "")
            else None,
            Path(getattr(self.owner, "app_dir", "")) / relative
            if getattr(self.owner, "app_dir", "")
            else None,
            Path(__file__).resolve().parents[2] / relative,
        ]
        return next(
            (path for path in candidates if path is not None and path.is_file()), None
        )

    def readiness_diagnostics(
        self, *, include_conflicts: bool = True
    ) -> list[BuildDiagnostic]:
        if self.project is None:
            return []
        diagnostics = validate_project(
            self.project,
            conflict_roots=(self.project.build_options.get("conflict_roots") or ())
            if include_conflicts
            else (),
            phase="readiness",
        )
        needs_unity = self.project.workflow.mode != "safe_edit" and any(
            asset.kind == "model" for asset in self.project.assets
        )
        if needs_unity:
            environment = validate_unity_environment(self.project, probe_editor=False)
            diagnostics.extend(
                BuildDiagnostic(
                    "error",
                    "unity_environment",
                    message,
                    step="template_source"
                    if self.project.workflow.mode == "template_retarget"
                    else "validation",
                    fix_target="template_source"
                    if self.project.workflow.mode == "template_retarget"
                    else "source",
                )
                for message in environment.messages
            )
        return diagnostics

    def project_changed(self, message: str = "项目已更新。"):
        if self.project is None:
            return
        if self.project.workflow.mode == "bundle_retarget":
            self.project.bundle_patch_artifact.stale = True
            self.project.build_options.pop("bundle_outputs", None)
            self.project.build_options.pop("last_successful_build", None)
        save_mod_project(self.project)
        self.refresh_project_views()
        self.workflow_shell.refresh()
        self._log(message)

    def current_rebuild_target(self):
        if self.project is None:
            return None
        target = next(
            (
                item
                for item in self.project.rebuild_targets
                if item.target_id == self.current_rebuild_target_id
            ),
            None,
        )
        if target is None and self.project.rebuild_targets:
            target = self.project.rebuild_targets[0]
            self.current_rebuild_target_id = target.target_id
        return target

    def create_rebuild_target(self, entry_index: int):
        if self.project is None:
            return
        try:
            entry = self.project.list_entries[entry_index]
        except (IndexError, TypeError):
            return
        bundle_path = (
            entry.main_ab.replace("\\", "/").lstrip("/").removeprefix("abdata/")
        )
        existing = next(
            (
                item
                for item in self.project.rebuild_targets
                if item.bundle_path.casefold() == bundle_path.casefold()
                and item.main_data == entry.main_data
            ),
            None,
        )
        if existing is None:
            self._push_undo()
            existing = RebuildTarget(bundle_path=bundle_path, main_data=entry.main_data)
            self.project.rebuild_targets.append(existing)
        self.current_rebuild_target_id = existing.target_id
        self.project.workflow.mode = "rebuild_imported"
        self.project.workflow.current_step = "rebuild_target"
        self.project_changed(f"已选择重建目标：{entry.main_data}")

    def add_rebuild_dependency(self):
        target = self.current_rebuild_target()
        if self.project is None or target is None:
            return
        source, _ = QFileDialog.getOpenFileName(
            self,
            "选择 Imported 依赖 Bundle",
            str(self.project.root / "Imported"),
            "Unity Bundle (*.unity3d *.bundle *.assetbundle *.assets);;所有文件 (*)",
            options=MOD_STUDIO_FILE_DIALOG_OPTIONS,
        )
        if not source:
            return
        try:
            relative = (
                Path(source)
                .resolve()
                .relative_to((self.project.root / "Imported").resolve())
                .as_posix()
            )
        except ValueError:
            QMessageBox.warning(
                self, "依赖路径无效", "依赖必须来自当前项目 Imported 只读副本。"
            )
            return
        if (
            relative not in target.dependency_paths
            and relative.casefold() != target.bundle_path.casefold()
        ):
            self._push_undo()
            target.dependency_paths.append(relative)
            self.project_changed("已添加重建依赖。")

    def snapshot_rebuild_target(self):
        target = self.current_rebuild_target()
        if self.project is None or target is None:
            return
        try:
            snapshot_rebuild_inputs(self.project, target)
            self.project_changed("重建输入快照已刷新，Imported 保持只读。")
        except Exception as exc:
            QMessageBox.warning(self, "快照失败", str(exc))

    def update_component_decision(
        self, component_path: str, type_name: str, action: str, reason: str
    ):
        target = self.current_rebuild_target()
        if target is None:
            return
        decision = next(
            (
                item
                for item in target.component_decisions
                if item.component_path == component_path and item.type_name == type_name
            ),
            None,
        )
        if decision is None:
            return
        if action == "drop" and not reason.strip():
            QMessageBox.warning(self, "缺少删除原因", "明确删除组件必须记录原因。")
            return
        self._push_undo()
        decision.action = action
        decision.reason = reason.strip()
        target.artifact.verified = False
        self.project_changed(
            f"已更新组件决定：{component_path} / {type_name} → {action}"
        )

    def add_mesh_operation(
        self,
        operation_type: str,
        target_renderer: str,
        source_asset_id: str,
        source_renderer: str,
        target_submesh: int,
        source_submesh: int,
    ):
        target = self.current_rebuild_target()
        if target is None:
            return
        self._push_undo()
        target.operations.append(
            MeshOperation(
                operation_type=operation_type,
                target_renderer_path=target_renderer.strip(),
                source_asset_id=source_asset_id,
                source_renderer_path=source_renderer.strip(),
                target_submesh=target_submesh,
                source_submesh=source_submesh,
            )
        )
        target.artifact.verified = False
        self.project_changed("已添加 Replace/Merge 操作。")

    def stage_dropped_fbx(self, target_renderer: str, source_path: str):
        """Copy a dropped FBX into Source and stage a full replacement."""

        if self.project is None:
            return
        path = Path(source_path)
        if not path.is_file() or path.suffix.casefold() != ".fbx":
            QMessageBox.warning(self, "FBX 无效", "只能拖入本地 .fbx 文件。")
            return
        try:
            self._push_undo()
            relative = copy_asset_into_project(self.project, path, "Source")
            existing = next(
                (
                    item
                    for item in self.project.assets
                    if item.kind == "model" and item.source_path == relative
                ),
                None,
            )
            if existing is None:
                existing = ModAsset(
                    kind="model",
                    source_path=relative,
                    name=path.stem,
                    required_bones=[]
                    if self.project.mod_type == "accessory"
                    else ["cf_J_Root", "cf_N_height"],
                )
                self.project.assets.append(existing)
            target = self.current_rebuild_target()
            if target is None:
                raise ValueError("请先创建并选择 MainData 重建目标。")
            target.operations.append(
                MeshOperation(
                    operation_type="replace_full",
                    target_renderer_path=target_renderer.strip(),
                    source_asset_id=existing.resource_id,
                )
            )
            target.artifact.verified = False
            self.project_changed(
                f"已将 {path.name} 暂存为 {target_renderer} 的完整 Mesh Replace。"
            )
        except Exception as exc:
            QMessageBox.warning(self, "拖放 FBX 失败", str(exc))

    def remove_mesh_operation(self, operation_id: str):
        target = self.current_rebuild_target()
        if target is None:
            return
        self._push_undo()
        target.operations = [
            item for item in target.operations if item.operation_id != operation_id
        ]
        target.artifact.verified = False
        self.project_changed("已删除 Replace/Merge 操作。")

    def update_transfer_policy(
        self, operation_id: str, normal: str, bone: str, blend: str, distance: float
    ):
        target = self.current_rebuild_target()
        operation = (
            next(
                (
                    item
                    for item in target.operations
                    if item.operation_id == operation_id
                ),
                None,
            )
            if target
            else None
        )
        if operation is None:
            return
        self._push_undo()
        operation.transfer.normal_strategy = normal
        operation.transfer.bone_strategy = bone
        operation.transfer.blend_shape_policy = blend
        operation.transfer.nearest_max_distance = max(0.0, float(distance))
        target.artifact.verified = False
        self.project_changed("已更新骨骼、权重和法线迁移策略。")

    def _start_rebuild_command(self, command: str, label: str, finished):
        target = self.current_rebuild_target()
        bridge = self._bridge_path()
        if self.project is None or target is None or bridge is None:
            QMessageBox.warning(
                self, "重建环境不完整", "请先选择重建目标并确认 Unity Bridge 存在。"
            )
            return
        environment = validate_unity_environment(self.project)
        if not environment.ok:
            self.show_unity_environment()
            return

        def task(status, cancel):
            result = run_unity_rebuild_command(
                self.project,
                bridge,
                command,
                target.target_id,
                status_callback=status,
                cancel_event=cancel,
            )
            if not result.ok:
                raise RuntimeError(
                    "Unity 重建命令失败："
                    + "；".join(result.errors or [f"退出码 {result.exit_code}"])
                )
            return result

        self._start_task(label, task, finished)

    def inspect_rebuild_target(self):
        self._start_rebuild_command(
            "inspect_bundle",
            "正在使用匹配 Unity 检查 Bundle...",
            self._rebuild_inspection_finished,
        )

    def _rebuild_inspection_finished(self, result):
        target = self.current_rebuild_target()
        report = dict(result.rebuild or {})
        if target is not None:
            analysis = self.current_bundle_analysis
            unresolved_external = bool(
                analysis is not None
                and analysis.source_path.casefold()
                == target.bundle_path.removeprefix("Imported/").casefold()
                and analysis.unresolved_references
            )
            report["unresolvedExternalReferences"] = unresolved_external
            existing = {
                (item.component_path, item.type_name)
                for item in target.component_decisions
            }
            from core.koi_mod_studio import ComponentDecision

            for value in report.get("unsupportedComponents", []) or []:
                path, _, type_name = str(value).partition(" | ")
                if (path, type_name) not in existing:
                    target.component_decisions.append(
                        ComponentDecision(path, type_name, "block", "")
                    )
            self.project.build_options.setdefault("rebuild_inspections", {})[
                target.target_id
            ] = report
            game_objects = [
                item
                for item in report.get("assets", []) or []
                if str(item.get("typeName") or "") == "GameObject"
            ]
            # The current bridge can prove a same-path rebuild safe without a
            # previous verification only for a single top-level GameObject.
            # Multi-MainData bundles intentionally stay on safe-split output.
            single_complete_target = (
                len(game_objects) == 1
                and str(game_objects[0].get("objectName") or "").casefold()
                == target.main_data.casefold()
            )
            self.project.build_options.setdefault("full_rebuild_eligibility", {})[
                target.target_id
            ] = {
                "all_top_level_assets": single_complete_target,
                "inventory_equivalent": False,
                "unresolved_external_references": unresolved_external,
                "baseline_count": len(report.get("assets", []) or []),
                "rebuilt_count": 0,
                "missing": [],
                "extra": [],
            }
            self.project_changed("Unity Bundle 检查完成。")
        self.workflow_shell.show_task("Bundle 检查完成。", running=False)

    def export_rebuild_gltf(self):
        self._start_rebuild_command(
            "export_gltf", "正在导出骨骼 glTF...", self._rebuild_export_finished
        )

    def _rebuild_export_finished(self, result):
        self.project.build_options["last_rebuild_exports"] = result.export_paths
        save_mod_project(self.project)
        self.workflow_shell.show_task("glTF 导出完成。", running=False)
        self.workflow_shell.refresh()

    def convert_rebuild_gltf_to_fbx(self):
        target = self.current_rebuild_target()
        if self.project is None or target is None:
            return
        gltf_dir = (
            self.project.root / "Build" / "Rebuild" / target.target_id / "Preview"
        )
        gltf = (
            next(iter(sorted(gltf_dir.glob("*.gltf"))), None)
            if gltf_dir.is_dir()
            else None
        )
        if gltf is None:
            QMessageBox.information(self, "没有 glTF", "请先从当前目标导出 glTF。")
            return
        output = self.project.root / "Source" / f"{gltf.stem}.fbx"
        script = (
            Path(__file__).resolve().parents[2]
            / "tools"
            / "blender_bridge"
            / "onion_convert.py"
        )

        def task(status, cancel):
            result = run_blender_conversion(
                self.project,
                gltf.relative_to(self.project.root),
                output.relative_to(self.project.root),
                script,
                status_callback=status,
                cancel_event=cancel,
            )
            if not result.ok:
                raise RuntimeError("；".join(result.errors))
            return result

        self._start_task(
            "正在使用 Blender 转换 FBX...",
            task,
            lambda result: self._task_refresh_done(f"FBX 已生成：{result.output_path}"),
        )

    def analyze_rebuild_replacement(self):
        self._start_rebuild_command(
            "analyze_replacement",
            "正在生成 Replace/Merge 差异...",
            self._rebuild_analysis_finished,
        )

    def _rebuild_analysis_finished(self, result):
        target = self.current_rebuild_target()
        if self.project is None or target is None:
            return
        report_dir = (
            self.project.root / "Build" / "Rebuild" / target.target_id / "Reports"
        )
        report_dir.mkdir(parents=True, exist_ok=True)
        report = report_dir / "replacement_preview.json"
        import json

        report.write_text(
            json.dumps(result.rebuild or {}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        target.artifact.preview_report = report.relative_to(
            self.project.root
        ).as_posix()
        target.artifact.input_fingerprint = rebuild_target_fingerprint(
            self.project, target
        )
        target.artifact.verified = False
        self.project.build_options["last_rebuild_exports"] = result.export_paths
        save_mod_project(self.project)
        self.show_rebuild_preview("result")
        self.workflow_shell.show_task("Replace/Merge 差异预览完成。", running=False)
        self.workflow_shell.refresh()

    def show_rebuild_preview(self, mode: str):
        target = self.current_rebuild_target()
        if self.project is None or target is None:
            return
        root = self.project.root / "Build" / "Rebuild" / target.target_id / "Preview"
        candidates = sorted(root.glob("*.gltf")) if root.is_dir() else []
        if not candidates:
            return
        originals = [path for path in candidates if not path.stem.endswith("_result")]
        results = [path for path in candidates if path.stem.endswith("_result")]
        original = originals[0] if originals else candidates[0]
        result = results[-1] if results else candidates[-1]
        viewer = self._show_viewer()
        if mode == "overlay" and original != result:
            baseline = load_glb_preview_scene(original)
            generated = load_glb_preview_scene(result)
            for mesh in baseline.meshes:
                mesh.name = f"原始 · {mesh.name}"
                mesh.color = (0.25, 0.62, 1.0, 0.36)
                mesh.shader_info = {**mesh.shader_info, "opacity": 0.36}
            for mesh in generated.meshes:
                mesh.name = f"结果 · {mesh.name}"
                mesh.color = (1.0, 0.38, 0.24, 0.48)
                mesh.shader_info = {**mesh.shader_info, "opacity": 0.48}
            scene = PreviewScene(
                title=f"{target.main_data} · 原始/结果叠加",
                meshes=[*baseline.meshes, *generated.meshes],
                warnings=[*baseline.warnings, *generated.warnings],
            )
            viewer.set_review_presentation(False)
            viewer.load_scene(scene)
            label = f"{original.name} ↔ {result.name}"
        else:
            path = original if mode == "original" else result
            viewer.set_review_presentation(True)
            viewer.load_glb(path)
            label = path.name
        self.build_status.setText(f"重建预览：{mode} · {label}")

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
            result = run_unity_analysis(
                self.project, bridge, status_callback=status, cancel_event=cancel
            )
            if not result.ok:
                raise RuntimeError(
                    "Unity 分析失败："
                    + "；".join(result.errors or [f"退出码 {result.exit_code}"])
                )
            return result

        self._start_task(
            "正在使用匹配 Unity 分析 FBX...", task, self._analysis_finished
        )

    def _analysis_finished(self, result):
        self.current_analysis = dict(result.analysis or {})
        self.workflow_shell.model_page.refresh()
        preview_paths = [
            Path(path) for path in result.preview_paths if Path(path).is_file()
        ]
        if preview_paths:
            self._show_viewer().load_obj_paths(
                preview_paths,
                title=self.project.manifest.name if self.project else "模型分析",
            )
        self.workflow_shell.show_task("Unity 模型分析完成。", running=False)
        self.workflow_shell.refresh()

    def analyze_bundle(self, source: Path):
        if self.project is None:
            return
        try:
            relative = (
                source.resolve()
                .relative_to((self.project.root / "Imported").resolve())
                .as_posix()
            )
        except ValueError:
            QMessageBox.warning(
                self, "路径无效", "只能分析当前项目 Imported 中的只读 Bundle。"
            )
            return
        self._start_task(
            "正在深度分析 Imported Bundle...",
            lambda status, _cancel: (
                status("正在读取对象、Renderer、Mesh、Material 和 Texture2D...")
                or analyze_imported_bundle(self.project, relative)
            ),
            self._bundle_analysis_finished,
        )

    def _bundle_analysis_finished(self, result):
        self.current_bundle_analysis = result
        if self.project is not None:
            retained = [
                item
                for item in self.project.bundle_assets
                if item.bundle_path != result.source_path
            ]
            retained.extend(
                BundleAssetRef(
                    bundle_path=result.source_path,
                    type_name=record.type_name,
                    name=record.name,
                    path_id=record.path_id,
                    hierarchy_path=record.hierarchy_path,
                )
                for record in result.objects
            )
            self.project.bundle_assets = retained
            save_mod_project(self.project)
        self._refresh_bundle_resource_tabs(result)
        lines = [
            f"Bundle：{result.source_path}",
            f"Unity：{', '.join(result.unity_versions) or '未知'}",
            f"对象：{sum(result.object_counts.values())}",
            "",
            *(f"{key}: {value}" for key, value in result.object_counts.items()),
        ]
        self.workflow_shell.page_by_name["source"].detail.setText("\n".join(lines))
        self.refresh_project_views()
        self.workflow_shell.model_page.refresh()
        self.left_tabs.setCurrentWidget(self.hierarchy_panel)
        self.workflow_shell.page_by_name["safe_edit"].refresh()
        self._log(
            f"Bundle 深度分析完成：{result.source_path}，对象 {sum(result.object_counts.values())}。"
        )
        self.workflow_shell.show_task("Bundle 深度分析完成。", running=False)

    def _refresh_bundle_resource_tabs(self, result):
        for tree in (
            self.bundle_object_tree,
            self.bundle_mesh_tree,
            self.bundle_material_tree,
            self.bundle_texture_tree,
            self.bundle_reference_tree,
        ):
            tree.clear()
        by_id = {record.path_id: record for record in result.objects}
        hierarchy_items: dict[str, QTreeWidgetItem] = {}
        for record in sorted(
            result.objects,
            key=lambda item: (
                item.hierarchy_path.casefold(),
                item.type_name,
                item.path_id,
            ),
        ):
            if record.type_name in {
                "GameObject",
                "Transform",
                "SkinnedMeshRenderer",
                "MeshRenderer",
                "MeshFilter",
            }:
                item = QTreeWidgetItem(
                    [
                        record.name or record.hierarchy_path,
                        record.type_name,
                        str(record.path_id),
                    ]
                )
                self._tag_bundle_item(item, record)
                path = record.hierarchy_path or record.name
                parent_path = path.rpartition("/")[0]
                parent = hierarchy_items.get(parent_path)
                (
                    parent.addChild(item)
                    if parent is not None
                    else self.bundle_object_tree.addTopLevelItem(item)
                )
                if record.type_name in {"GameObject", "Transform"} and path:
                    hierarchy_items[path] = item
            if record.type_name == "Mesh":
                mesh_item = QTreeWidgetItem(
                    [
                        record.name,
                        str(record.details.get("vertex_count", 0)),
                        str(record.details.get("submesh_count", 0)),
                    ]
                )
                self._tag_bundle_item(mesh_item, record)
                self.bundle_mesh_tree.addTopLevelItem(mesh_item)
            elif record.type_name == "Material":
                material_item = QTreeWidgetItem([record.name, str(record.path_id)])
                self._tag_bundle_item(material_item, record)
                self.bundle_material_tree.addTopLevelItem(material_item)
            elif record.type_name == "Texture2D":
                size = f"{record.details.get('width', 0)}×{record.details.get('height', 0)}"
                texture_item = QTreeWidgetItem(
                    [record.name, size, str(record.details.get("format", ""))]
                )
                self._tag_bundle_item(texture_item, record)
                self.bundle_texture_tree.addTopLevelItem(texture_item)
            if record.references or record.referenced_by:
                references = ", ".join(
                    (by_id[item].name or str(item))
                    for item in record.references
                    if item in by_id
                )
                inbound = ", ".join(
                    (by_id[item].name or str(item))
                    for item in record.referenced_by
                    if item in by_id
                )
                reference_item = QTreeWidgetItem(
                    [record.name or str(record.path_id), references, inbound]
                )
                self._tag_bundle_item(reference_item, record)
                self.bundle_reference_tree.addTopLevelItem(reference_item)
        self.bundle_object_tree.expandToDepth(1)

    def _refresh_bundle_resource_views(self):
        if self.current_bundle_analysis is not None:
            self._refresh_bundle_resource_tabs(self.current_bundle_analysis)

    @staticmethod
    def _tag_bundle_item(item: QTreeWidgetItem, record):
        item.setData(0, Qt.ItemDataRole.UserRole, record.path_id)
        item.setData(0, Qt.ItemDataRole.UserRole + 1, record.type_name)
        item.setData(0, Qt.ItemDataRole.UserRole + 2, record.name)

    def _bundle_resource_selected(self):
        tree = self.sender()
        item = tree.currentItem() if isinstance(tree, QTreeWidget) else None
        analysis = self.current_bundle_analysis
        if item is None or analysis is None:
            return
        path_id = int(item.data(0, Qt.ItemDataRole.UserRole) or 0)
        record = next(
            (value for value in analysis.objects if value.path_id == path_id), None
        )
        if record is None:
            return
        self.current_bundle_record = record
        self._selected_mod_asset_index = None
        self._refresh_inspector_visibility()
        self.selected_asset_label.setText(
            f"{record.type_name} · {record.name or '(未命名)'}\n"
            f"PathID {record.path_id}\n{record.hierarchy_path or analysis.source_path}"
        )
        self.status_selection.setText(
            f"选择 Selection：{record.type_name} / {record.name or record.path_id}"
        )
        details = [
            f"类型：{record.type_name}",
            f"名称：{record.name or '(未命名)'}",
            f"PathID：{record.path_id}",
            f"层级：{record.hierarchy_path or '-'}",
        ]
        for key, value in sorted((record.details or {}).items()):
            if isinstance(value, (str, int, float, bool)):
                details.append(f"{key}：{value}")
        self.workflow_shell.model_page.detail.setPlainText("\n".join(details))
        if record.type_name == "Texture2D":
            self._open_or_queue_bundle_texture(analysis.source_path, record.path_id)
        elif record.type_name == "Material":
            self.texture_browser.filter_links(material=record.name)
            self.bottom_dock.show()
            self.bottom_dock.raise_()
            self.bottom_tabs.setCurrentWidget(self.texture_browser)
        elif record.type_name in {"MeshRenderer", "SkinnedMeshRenderer"}:
            self.texture_browser.filter_links(renderer=record.hierarchy_path)
        focus_name = record.name
        if record.type_name in {"Material", "Texture2D"}:
            by_id = {value.path_id: value for value in analysis.objects}
            owner = next(
                (
                    by_id[value]
                    for value in record.referenced_by
                    if value in by_id
                    and by_id[value].type_name
                    in {"MeshRenderer", "SkinnedMeshRenderer", "Mesh"}
                ),
                None,
            )
            if owner is not None:
                focus_name = owner.name or owner.hierarchy_path
        if self.viewer is not None:
            self.review_scene_mesh(focus_name)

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
            for path in [
                self.project.metadata_path,
                *(self.project.root / "reports").glob("*"),
            ]:
                if path.is_file():
                    archive.write(path, path.relative_to(self.project.root).as_posix())
        self._log(f"诊断包已导出：{target}")

    def viewer_reset(self):
        self._show_viewer().reset_view()

    @staticmethod
    def _scene_mesh_key(mesh) -> str:
        return (
            str(getattr(mesh, "source_path", "") or getattr(mesh, "name", ""))
            .strip()
            .casefold()
        )

    def review_scene_mesh(self, mesh_key: str = "") -> bool:
        if self.viewer is None:
            return False
        scene = getattr(self.viewer, "_scene", None)
        if scene is None or not scene.meshes:
            return False
        wanted = str(mesh_key or self.current_review_mesh_key).strip().casefold()
        mesh = next(
            (item for item in scene.meshes if self._scene_mesh_key(item) == wanted),
            None,
        )
        if mesh is None and wanted:
            mesh = next(
                (item for item in scene.meshes if wanted in item.name.casefold()), None
            )
        if mesh is None:
            mesh = max(
                scene.meshes,
                key=lambda item: (item.vertex_count, item.triangle_count),
                default=None,
            )
        if mesh is None:
            return False
        self.current_review_mesh_key = self._scene_mesh_key(mesh)
        self.viewer.isolate_mesh(mesh)
        self.build_status.setText(
            f"单件审阅：{mesh.name}，顶点 {mesh.vertex_count}，三角面 {mesh.triangle_count}。"
        )
        return True

    def viewer_review_current(self):
        self.review_scene_mesh()

    def viewer_show_all(self):
        if self.viewer is None or getattr(self.viewer, "_scene", None) is None:
            return
        self.viewer.show_all_meshes()
        scene = self.viewer._scene
        self.build_status.setText(
            f"组合视图：显示当前 MainData 的全部 {scene.mesh_count} 个 Mesh。"
        )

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
            QMessageBox.information(
                self, "未选择 Mesh", "请先在 Project 中选择当前场景内的 OBJ Mesh。"
            )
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
        mesh = next(
            (item for item in scene.meshes if item.name.casefold() == wanted), None
        )
        if mesh is None:
            mesh = next(
                (
                    item
                    for item in scene.meshes
                    if wanted and wanted in item.name.casefold()
                ),
                None,
            )
        if mesh is not None:
            self.viewer.set_selected_mesh(mesh)
            self.viewer.focus_mesh(mesh)

    def reset_dock_layout(self):
        for dock in self._studio_docks():
            if dock.isFloating():
                dock.setFloating(False)
            dock.show()
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.hierarchy_dock)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.inspector_dock)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.bottom_dock)
        self.resizeDocks([self.hierarchy_dock], [270], Qt.Orientation.Horizontal)
        self.resizeDocks([self.inspector_dock], [360], Qt.Orientation.Horizontal)
        self.resizeDocks([self.bottom_dock], [220], Qt.Orientation.Vertical)
        self.left_tabs.setCurrentWidget(self.hierarchy_panel)
        self.bottom_tabs.setCurrentWidget(self.resource_tabs)
        self.inspector_tabs.setCurrentIndex(0)
        self.set_layout_locked(True)
        if self.project is None:
            for dock in self._studio_docks():
                dock.hide()

    def _restore_layout_state(self):
        paths = getattr(self.owner, "koi_paths", {}) or {}
        encoded = str(paths.get("mod_studio_unity_layout_v3") or "")
        if encoded:
            try:
                self.restoreState(QByteArray.fromBase64(encoded.encode("ascii")), 3)
            except Exception:
                self.reset_dock_layout()
        else:
            # v2 had seven independently floating docks and could restore an
            # unusable layout.  v3 intentionally starts from the compact
            # three-region layout instead of importing those floating states.
            self.reset_dock_layout()
        self.set_layout_locked(True)

    def closeEvent(self, event):
        if self.task_thread is not None and self.task_thread.isRunning():
            self.task_thread.cancel()
            self.task_thread.wait(3000)
        thumbnail_thread = getattr(self, "texture_thumbnail_thread", None)
        if thumbnail_thread is not None and thumbnail_thread.isRunning():
            thumbnail_thread.cancel()
            thumbnail_thread.wait(3000)
        paths = getattr(self.owner, "koi_paths", {}) or {}
        paths["mod_studio_unity_layout_v3"] = bytes(
            self.saveState(3).toBase64()
        ).decode("ascii")
        self.owner.koi_paths = paths
        save = getattr(self.owner, "save_config", None)
        if callable(save):
            save()
        if self.viewer is not None:
            self.viewer.dispose()
        super().closeEvent(event)

    def save_scene_screenshot(self):
        start = str(
            (self.project.root / "reports" / "scene.png")
            if self.project
            else (Path.home() / "onion_mod_scene.png")
        )
        path, _ = QFileDialog.getSaveFileName(
            self,
            "保存 Scene 截图",
            start,
            "PNG (*.png)",
            options=MOD_STUDIO_FILE_DIALOG_OPTIONS,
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
        self.status_task.setText(f"任务 Tasks：{label}")
        self._current_task_row = self.tasks_table.rowCount()
        self.tasks_table.insertRow(self._current_task_row)
        for column, value in enumerate((label, "启动", "-", "运行中")):
            self.tasks_table.setItem(
                self._current_task_row, column, QTableWidgetItem(value)
            )
        self.workflow_shell.show_task(label, running=True)
        self.cancel_action.setEnabled(True)
        for action in (
            self.build_action,
            self.install_action,
            self.import_fbx_action,
            self.import_texture_action,
            self.import_thumbnail_action,
        ):
            action.setEnabled(False)
        thread = _CallableThread(callback, self)
        self.task_thread = thread
        thread.status.connect(self._on_task_status)
        thread.succeeded.connect(
            lambda result, callback=finished: self._task_succeeded(result, callback)
        )
        thread.failed.connect(self._task_failed)
        thread.finished.connect(thread.deleteLater)
        thread.start()

    def _on_task_status(self, value):
        event = value if isinstance(value, TaskEvent) else TaskEvent("task", str(value))
        text = event.message
        self.build_status.setText(text)
        self.workflow_shell.show_task(text, running=True)
        row = getattr(self, "_current_task_row", -1)
        if 0 <= row < self.tasks_table.rowCount():
            self.tasks_table.item(row, 1).setText(event.stage)
            progress = f"{event.current}/{event.total}" if event.total > 0 else "进行中"
            self.tasks_table.item(row, 2).setText(progress)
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
        self._texture_index_running = False
        self.workflow_shell.show_task("任务完成。", running=False)
        self.status_task.setText("任务 Tasks：空闲")
        row = getattr(self, "_current_task_row", -1)
        if 0 <= row < self.tasks_table.rowCount():
            self.tasks_table.item(row, 2).setText("完成")
            self.tasks_table.item(row, 3).setText("已完成")
        if self.project is not None:
            self.workflow_shell.refresh_header()

    def _task_failed(self, message: str):
        self._task_cleanup()
        self.build_status.setText(message)
        self.workflow_shell.show_task(f"任务失败：{message}", running=False)
        self._log(f"任务失败：{message}")
        row = getattr(self, "_current_task_row", -1)
        if 0 <= row < self.tasks_table.rowCount():
            self.tasks_table.item(row, 3).setText("失败")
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
        current = [
            str(path),
            *[item for item in self._recent_projects() if Path(item) != path],
        ][:10]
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
            action.triggered.connect(
                lambda _checked=False, value=path: self.open_project(value)
            )
