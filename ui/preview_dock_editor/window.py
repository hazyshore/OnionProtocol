from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import (
    QFileDialog,
    QDockWidget,
    QMainWindow,
    QStyle,
    QSizePolicy,
    QTabWidget,
    QToolBar,
    QWidget,
)

from core.koi_preview_engine.commands import (
    PreviewCommandStack,
    SetMaterialColorCommand,
    SetMaterialTexturePathCommand,
    SetNodeTransformCommand,
    SetRendererEnabledCommand,
    SetTexturePathCommand,
    command_stack_from_dict,
)
from core.koi_preview_engine.document import PreviewDocumentSelection, document_from_scene
from core.koi_preview_engine.document_enrichment import enrich_document_with_unity_refs
from core.koi_preview_engine.patch_plan import build_preview_patch_plan, save_preview_patch_plan
from core.koi_preview_engine.patch_validation import save_preview_patch_validation, validate_preview_patch_plan
from core.koi_preview_engine.project_io import (
    default_preview_project_dir,
    load_preview_project,
    load_preview_project_edits,
    save_preview_project,
)
from core.koi_preview_engine.scene import PreviewScene, PreviewSceneMesh
from ui.preview_scene_view.viewer import Enhanced3DViewer

from .console_panel import ConsolePanel
from .hierarchy_panel import HierarchyPanel
from .inspector_panel import InspectorPanel
from .project_panel import ProjectPanel
from .scene_frame import SceneViewportFrame
from .styles import DOCK_EDITOR_STYLE


class PreviewDockEditorWindow(QMainWindow):
    """Unity-style dock editor shell around the reusable preview scene view."""

    def __init__(self, parent=None):
        super().__init__(None)
        self._closed = False
        self._owner_ref = None
        self.setObjectName("PreviewDockEditorWindow")
        self._document = None
        self._selected_item = None
        self._scene_frame: SceneViewportFrame | None = None
        self._command_stack = PreviewCommandStack()
        self._project_dir: Path | None = None
        self.setWindowTitle("OnionProtocol Preview Editor")
        self.resize(1280, 820)
        self.setMinimumSize(880, 560)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setDockOptions(
            QMainWindow.DockOption.AllowNestedDocks
            | QMainWindow.DockOption.AllowTabbedDocks
            | QMainWindow.DockOption.AnimatedDocks
        )
        self.setDockNestingEnabled(True)
        self.setCorner(Qt.Corner.BottomLeftCorner, Qt.DockWidgetArea.BottomDockWidgetArea)
        self.setCorner(Qt.Corner.BottomRightCorner, Qt.DockWidgetArea.BottomDockWidgetArea)
        self.setTabPosition(Qt.DockWidgetArea.AllDockWidgetAreas, QTabWidget.TabPosition.North)
        self.setStyleSheet(DOCK_EDITOR_STYLE)
        self._setup_menu_bar()
        self._setup_playbar()
        self._setup_scene_toolbar()

        self.viewer = Enhanced3DViewer(self)
        self.setCentralWidget(self._build_scene_central_widget())

        self.hierarchy_panel = HierarchyPanel(self)
        self.inspector_panel = InspectorPanel(self)
        self.project_panel = ProjectPanel(self)
        self.console_panel = ConsolePanel(self)

        self.hierarchy_dock = self._add_dock("Hierarchy", self.hierarchy_panel, Qt.DockWidgetArea.LeftDockWidgetArea)
        self.inspector_dock = self._add_dock("Inspector", self.inspector_panel, Qt.DockWidgetArea.RightDockWidgetArea)
        self.project_dock = self._add_dock("Project", self.project_panel, Qt.DockWidgetArea.BottomDockWidgetArea)
        self.console_dock = self._add_dock("Console", self.console_panel, Qt.DockWidgetArea.BottomDockWidgetArea)
        self.splitDockWidget(self.project_dock, self.console_dock, Qt.Orientation.Horizontal)
        self.project_dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable | QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        self.console_dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable | QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        self.hierarchy_panel.mesh_selected.connect(self._set_selected_preview_item)
        self.inspector_panel.edit_requested.connect(self._apply_inspector_edit)
        self._apply_default_dock_sizes()
        self._update_edit_actions()

    def _setup_menu_bar(self) -> None:
        bar = self.menuBar()
        bar.setObjectName("PreviewEditorMenuBar")
        bar.setNativeMenuBar(False)
        file_menu = bar.addMenu("File")
        open_project_action = QAction("Open Project...", self)
        open_project_action.setToolTip("Open a saved Onion preview project folder.")
        open_project_action.triggered.connect(self._open_project_dialog)
        file_menu.addAction(open_project_action)

        self.save_project_action = QAction("Save Project", self)
        self.save_project_action.setToolTip("Save the current preview document into .onion_preview_project.")
        self.save_project_action.triggered.connect(self._save_project)
        file_menu.addAction(self.save_project_action)

        save_project_as_action = QAction("Save Project As...", self)
        save_project_as_action.setToolTip("Choose a folder for the current Onion preview project.")
        save_project_as_action.triggered.connect(self._save_project_as_dialog)
        file_menu.addAction(save_project_as_action)

        self.export_patch_plan_action = QAction("Export Patch Plan", self)
        self.export_patch_plan_action.setToolTip("Export a review-only patch plan for the current preview edits.")
        self.export_patch_plan_action.triggered.connect(self._export_patch_plan_dialog)
        file_menu.addAction(self.export_patch_plan_action)

        self.validate_patch_plan_action = QAction("Validate Patch Plan", self)
        self.validate_patch_plan_action.setToolTip("Validate the current patch plan against local Unity text dumps.")
        self.validate_patch_plan_action.triggered.connect(self._validate_patch_plan_dialog)
        file_menu.addAction(self.validate_patch_plan_action)

        for name in ("Edit", "Assets", "GameObject", "Component", "Window", "Help"):
            menu = bar.addMenu(name)
            action = QAction(name, self)
            action.setEnabled(False)
            menu.addAction(action)

    def _setup_playbar(self) -> None:
        toolbar = QToolBar("Playback", self)
        toolbar.setObjectName("PreviewPlayToolbar")
        toolbar.setMovable(False)
        toolbar.setFloatable(False)
        toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        toolbar.setIconSize(QSize(18, 18))
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, toolbar)
        self.play_toolbar = toolbar

        left_spacer = QWidget(self)
        left_spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        right_spacer = QWidget(self)
        right_spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        toolbar.addWidget(left_spacer)

        style = self.style()
        self.play_action = QAction(style.standardIcon(QStyle.StandardPixmap.SP_MediaPlay), "Play", self)
        self.play_action.setToolTip("Play")
        self.play_action.triggered.connect(lambda: self.console_panel.append_line("Play not implemented yet."))
        toolbar.addAction(self.play_action)

        self.pause_action = QAction(style.standardIcon(QStyle.StandardPixmap.SP_MediaPause), "Pause", self)
        self.pause_action.setToolTip("Pause")
        self.pause_action.triggered.connect(lambda: self.console_panel.append_line("Pause not implemented yet."))
        toolbar.addAction(self.pause_action)

        self.step_action = QAction(style.standardIcon(QStyle.StandardPixmap.SP_MediaSkipForward), "Step", self)
        self.step_action.setToolTip("Step")
        self.step_action.triggered.connect(lambda: self.console_panel.append_line("Step not implemented yet."))
        toolbar.addAction(self.step_action)
        toolbar.addWidget(right_spacer)

    def _setup_scene_toolbar(self) -> None:
        toolbar = QToolBar("Scene", self)
        toolbar.setObjectName("PreviewSceneToolbar")
        toolbar.setMovable(False)
        toolbar.setFloatable(False)
        toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, toolbar)
        self.scene_toolbar = toolbar

        scene_action = QAction("Scene", self)
        scene_action.setEnabled(False)
        toolbar.addAction(scene_action)
        toolbar.addSeparator()

        focus_action = QAction("Focus", self)
        focus_action.setToolTip("Reset and focus the camera on the current preview scene.")
        focus_action.triggered.connect(self.reset_view)
        toolbar.addAction(focus_action)

        screenshot_action = QAction("Shot", self)
        screenshot_action.setToolTip("Save a screenshot of the Scene View.")
        screenshot_action.triggered.connect(self._save_screenshot_dialog)
        toolbar.addAction(screenshot_action)
        toolbar.addSeparator()

        self.undo_action = QAction("Undo", self)
        self.undo_action.setToolTip("Undo last preview edit.")
        self.undo_action.triggered.connect(self._undo_preview_edit)
        toolbar.addAction(self.undo_action)

        self.redo_action = QAction("Redo", self)
        self.redo_action.setToolTip("Redo last preview edit.")
        self.redo_action.triggered.connect(self._redo_preview_edit)
        toolbar.addAction(self.redo_action)
        toolbar.addSeparator()

        mode_group = QActionGroup(self)
        mode_group.setExclusive(True)
        self._display_mode_actions: dict[QAction, str] = {}
        for label, mode, checked in (
            ("Solid", "solid", False),
            ("Wire", "wireframe", False),
            ("Edges", "solid_wire", True),
        ):
            action = QAction(label, self)
            action.setCheckable(True)
            action.setChecked(checked)
            action.setToolTip(f"Display mode: {label}")
            mode_group.addAction(action)
            toolbar.addAction(action)
            self._display_mode_actions[action] = mode
        mode_group.triggered.connect(self._set_display_mode_from_action)
        toolbar.addSeparator()

        self.grid_action = QAction("Grid", self)
        self.grid_action.setCheckable(True)
        self.grid_action.setChecked(True)
        self.grid_action.triggered.connect(lambda checked: self.viewer.set_grid_visible(bool(checked)))
        toolbar.addAction(self.grid_action)

        self.axes_action = QAction("Axes", self)
        self.axes_action.setCheckable(True)
        self.axes_action.setChecked(True)
        self.axes_action.triggered.connect(lambda checked: self.viewer.set_axes_visible(bool(checked)))
        toolbar.addAction(self.axes_action)

        self.texture_action = QAction("Tex", self)
        self.texture_action.setCheckable(True)
        self.texture_action.setChecked(True)
        self.texture_action.setToolTip("Show resolved Unity texture previews when available.")
        self.texture_action.triggered.connect(lambda checked: self.viewer.set_texture_preview_enabled(bool(checked)))
        toolbar.addAction(self.texture_action)

    def _build_scene_central_widget(self) -> QWidget:
        frame = SceneViewportFrame(self.viewer, self)
        self._scene_frame = frame
        frame.tool_changed.connect(self._set_scene_tool)
        frame.focus_requested.connect(self.reset_view)
        return frame

    def _add_dock(self, title: str, widget, area: Qt.DockWidgetArea) -> QDockWidget:
        dock = QDockWidget(title, self)
        dock.setObjectName(f"PreviewDock{title}")
        dock.setWidget(widget)
        dock.setAllowedAreas(Qt.DockWidgetArea.AllDockWidgetAreas)
        self.addDockWidget(area, dock)
        return dock

    def _apply_default_dock_sizes(self) -> None:
        self.hierarchy_dock.setMinimumWidth(240)
        self.inspector_dock.setMinimumWidth(330)
        self.inspector_dock.setMaximumWidth(520)
        self.project_dock.setMinimumHeight(180)
        self.console_dock.setMinimumHeight(180)
        self.resizeDocks([self.hierarchy_dock, self.inspector_dock], [260, 360], Qt.Orientation.Horizontal)
        self.resizeDocks([self.project_dock, self.console_dock], [620, 520], Qt.Orientation.Horizontal)
        self.resizeDocks([self.project_dock], [220], Qt.Orientation.Vertical)

    def _set_display_mode_from_action(self, action: QAction) -> None:
        self.viewer.set_display_mode(self._display_mode_actions.get(action, "solid_wire"))

    def _set_scene_tool(self, tool: str) -> None:
        labels = {
            "view": "View",
            "move": "Move",
            "rotate": "Rotate",
            "scale": "Scale",
            "rect": "Rect",
        }
        if self._scene_frame is not None:
            self._scene_frame.set_scene_tool(tool)
        self.viewer.set_scene_tool(tool)
        self.console_panel.append_line(f"Scene tool: {labels.get(tool, tool)}")

    def closeEvent(self, event):
        self._closed = True
        owner = getattr(self, "_owner_ref", None)
        if owner is not None and getattr(owner, "koi_preview_dock_editor_window", None) is self:
            try:
                owner.koi_preview_dock_editor_window = None
            except Exception:
                pass
        try:
            self.viewer.dispose()
        except Exception:
            pass
        return super().closeEvent(event)

    def _activate(self):
        self.show()
        self.raise_()
        self.activateWindow()

    def _set_scene_panels(self, scene: PreviewScene | None):
        self._document = document_from_scene(scene) if scene else None
        self._project_dir = None
        enrichment_report = enrich_document_with_unity_refs(self._document, project_root=Path.cwd()) if self._document else None
        self._selected_item = None
        self._command_stack.clear()
        self._set_document_panels(self._document)
        if enrichment_report and enrichment_report.matched_anything:
            self.console_panel.append_line(enrichment_report.summary())
        elif enrichment_report and (enrichment_report.material_graph_paths or enrichment_report.material_map_paths):
            self.console_panel.append_line("Unity refs: indexes loaded, no matching preview mesh yet.")
        self._update_edit_actions()

    def _set_document_panels(self, document):
        self.hierarchy_panel.set_document(document)
        self.inspector_panel.set_document(document)
        self.project_panel.set_document(document)
        self.console_panel.set_document(document)

    def _set_selected_preview_item(self, item):
        self._selected_item = item
        if isinstance(item, PreviewDocumentSelection):
            self.inspector_panel.set_selection(item)
            self.viewer.set_selected_mesh(item.scene_mesh)
        elif isinstance(item, PreviewSceneMesh):
            self.inspector_panel.set_mesh(item)
            self.viewer.set_selected_mesh(item)

    def _apply_inspector_edit(self, payload):
        if not isinstance(payload, dict):
            return
        selection = payload.get("selection")
        if not isinstance(selection, PreviewDocumentSelection):
            return
        document = selection.document
        kind = payload.get("kind")
        command = None
        if kind == "renderer_enabled" and selection.renderer is not None:
            command = SetRendererEnabledCommand(
                document=document,
                renderer_id=selection.renderer.id,
                old_enabled=selection.renderer.enabled,
                new_enabled=bool(payload.get("enabled")),
            )
        elif kind == "material_color" and selection.material is not None:
            command = SetMaterialColorCommand(
                document=document,
                material_id=selection.material.id,
                old_color=tuple(selection.material.color),
                new_color=tuple(payload.get("color") or selection.material.color),
            )
        elif kind == "texture_path":
            texture = selection.texture
            if texture is None and selection.material is not None and selection.material.texture_ids:
                texture = document.textures.get(selection.material.texture_ids[0])
            if selection.material is not None:
                command = SetTexturePathCommand(
                    document=document,
                    texture_id=texture.id,
                    old_path=texture.path,
                    new_path=str(payload.get("path") or ""),
                ) if texture is not None else SetMaterialTexturePathCommand(
                    document=document,
                    material_id=selection.material.id,
                    old_path="",
                    new_path=str(payload.get("path") or ""),
                )
        elif kind == "transform" and selection.node is not None:
            transform = selection.node.transform
            command = SetNodeTransformCommand(
                document=document,
                node_id=selection.node.id,
                old_position=tuple(transform.local_position),
                old_rotation=tuple(transform.local_rotation),
                old_scale=tuple(transform.local_scale),
                new_position=tuple(payload.get("position") or transform.local_position),
                new_rotation=tuple(payload.get("rotation") or transform.local_rotation),
                new_scale=tuple(payload.get("scale") or transform.local_scale),
            )
        if command is None:
            return
        if self._command_stack.execute(command):
            self._refresh_after_document_edit(selection, command.label)

    def _undo_preview_edit(self):
        if self._command_stack.undo():
            self._refresh_after_document_edit(self._selected_item, "Undo")

    def _redo_preview_edit(self):
        if self._command_stack.redo():
            self._refresh_after_document_edit(self._selected_item, "Redo")

    def _refresh_after_document_edit(self, selection, label: str):
        document = selection.document if isinstance(selection, PreviewDocumentSelection) else self._document
        if document is not None:
            self.hierarchy_panel.set_document(document)
            self.project_panel.set_document(document)
            self.console_panel.set_document(document)
            if isinstance(selection, PreviewDocumentSelection):
                refreshed = PreviewDocumentSelection(
                    document=document,
                    node_id=selection.node_id,
                    renderer_id=selection.renderer_id,
                    mesh_id=selection.mesh_id,
                    material_id=selection.material_id,
                    texture_id=selection.texture_id,
                    scene_mesh=document.scene_mesh_for_asset(selection.mesh_id),
                )
                item_kind = getattr(selection, "hierarchy_item_kind", "")
                if item_kind:
                    setattr(refreshed, "hierarchy_item_kind", item_kind)
                self._selected_item = refreshed
                self.hierarchy_panel.select_selection(refreshed)
                self.inspector_panel.set_selection(refreshed)
                self.viewer.set_selected_mesh(refreshed.scene_mesh)
        if hasattr(self.viewer, "sync_scene_edits"):
            self.viewer.sync_scene_edits()
        elif hasattr(self.viewer, "refresh_scene"):
            self.viewer.refresh_scene(reset_camera=False)
        elif document is not None and document.scene is not None:
            self.viewer.load_scene(document.scene)
        self.console_panel.append_line(f"{label}: preview document revision {document.revision if document else '-'}")
        self._update_edit_actions()

    def _update_edit_actions(self):
        undo = getattr(self, "undo_action", None)
        redo = getattr(self, "redo_action", None)
        if undo is not None:
            undo.setEnabled(self._command_stack.can_undo)
            undo.setText(f"Undo {self._command_stack.undo_label}" if self._command_stack.undo_label else "Undo")
        if redo is not None:
            redo.setEnabled(self._command_stack.can_redo)
            redo.setText(f"Redo {self._command_stack.redo_label}" if self._command_stack.redo_label else "Redo")
        save = getattr(self, "save_project_action", None)
        if save is not None:
            save.setEnabled(self._document is not None)
        patch = getattr(self, "export_patch_plan_action", None)
        if patch is not None:
            patch.setEnabled(self._document is not None)
        validate = getattr(self, "validate_patch_plan_action", None)
        if validate is not None:
            validate.setEnabled(self._document is not None)

    def _save_project(self):
        if self._document is None:
            return
        target = self._project_dir or default_preview_project_dir(self._document, fallback_root=Path.cwd())
        self._write_project(target)

    def _save_project_as_dialog(self):
        if self._document is None:
            return
        start = self._project_dir or default_preview_project_dir(self._document, fallback_root=Path.cwd())
        path = QFileDialog.getExistingDirectory(self, "Save Preview Project Folder", str(start.parent))
        if not path:
            return
        target = Path(path)
        if target.name != ".onion_preview_project":
            target = target / ".onion_preview_project"
        self._write_project(target)

    def _write_project(self, target: Path):
        if self._document is None:
            return
        try:
            self._project_dir = save_preview_project(self._document, target, command_stack=self._command_stack)
            self.console_panel.append_line(f"Project saved: {self._project_dir}")
        except Exception as exc:
            self.console_panel.append_line(f"Project save failed: {exc}")

    def _export_patch_plan_dialog(self):
        if self._document is None:
            return
        start_dir = self._project_dir or default_preview_project_dir(self._document, fallback_root=Path.cwd())
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Preview Patch Plan",
            str(start_dir / "patch_plan.json"),
            "JSON Patch Plan (*.json);;All Files (*.*)",
        )
        if not path:
            return
        if not str(path).lower().endswith(".json"):
            path += ".json"
        try:
            plan = build_preview_patch_plan(self._document, self._command_stack)
            save_preview_patch_plan(plan, path)
            self.console_panel.append_line(f"Patch plan exported: {path} | operations={len(plan.operations)}")
        except Exception as exc:
            self.console_panel.append_line(f"Patch plan export failed: {exc}")

    def _validate_patch_plan_dialog(self):
        if self._document is None:
            return
        start_dir = self._project_dir or default_preview_project_dir(self._document, fallback_root=Path.cwd())
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Validate Preview Patch Plan",
            str(start_dir / "patch_plan_validation.json"),
            "JSON Validation Report (*.json);;All Files (*.*)",
        )
        if not path:
            return
        if not str(path).lower().endswith(".json"):
            path += ".json"
        try:
            plan = build_preview_patch_plan(self._document, self._command_stack)
            report = validate_preview_patch_plan(plan, project_root=Path.cwd())
            save_preview_patch_validation(report, path)
            self.console_panel.append_line(
                f"Patch plan validated: {path} | ok={report.ok_count} warning={report.warning_count} blocked={report.blocked_count}"
            )
        except Exception as exc:
            self.console_panel.append_line(f"Patch plan validation failed: {exc}")

    def _open_project_dialog(self):
        path = QFileDialog.getExistingDirectory(self, "Open Preview Project Folder", str(Path.cwd()))
        if not path:
            return
        target = Path(path)
        if target.name != ".onion_preview_project" and (target / ".onion_preview_project").exists():
            target = target / ".onion_preview_project"
        self.open_project(target)

    def open_project(self, project_dir: str | Path):
        try:
            document, manifest = load_preview_project(project_dir)
        except Exception as exc:
            if hasattr(self, "console_panel"):
                self.console_panel.append_line(f"Project open failed: {exc}")
            return None
        self._document = document
        self._project_dir = Path(project_dir)
        self._selected_item = None
        self._command_stack = command_stack_from_dict(document, load_preview_project_edits(project_dir))
        if document.scene is not None:
            self.viewer.load_scene(document.scene)
            self._sync_texture_preview_for_scene(document.scene)
        self._set_document_panels(document)
        self.console_panel.append_line(f"Project opened: {self._project_dir} | {manifest.get('title') or document.title}")
        self._update_edit_actions()
        self._activate()
        return document

    def load_scene(self, scene: PreviewScene):
        self.viewer.load_scene(scene)
        self._sync_texture_preview_for_scene(scene)
        self._set_scene_panels(scene)
        self._activate()
        return scene

    def load_obj_paths(self, paths: list[str | Path], *, title: str = "OBJ Dock Editor Preview") -> PreviewScene:
        scene = self.viewer.load_obj_paths(paths, title=title)
        self._sync_texture_preview_for_scene(scene)
        self._set_scene_panels(scene)
        self._activate()
        return scene

    def load_glb(self, path: str | Path) -> PreviewScene:
        scene = self.viewer.load_glb(path)
        self._sync_texture_preview_for_scene(scene)
        self._set_scene_panels(scene)
        self._activate()
        return scene

    def reset_view(self):
        self.viewer.reset_view()

    def save_screenshot(self, path: str | Path) -> bool:
        return self.viewer.save_screenshot(path)

    def _sync_texture_preview_for_scene(self, scene: PreviewScene | None) -> None:
        if scene is None:
            return
        has_textures = any(
            str(getattr(mesh, "texture_path", "") or getattr(mesh, "material_texture_path", "") or "").strip()
            for mesh in getattr(scene, "meshes", []) or []
        )
        if not has_textures:
            return
        if hasattr(self, "texture_action"):
            self.texture_action.setChecked(True)
        self.viewer.set_texture_preview_enabled(True)

    def _save_screenshot_dialog(self):
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Save Scene View Screenshot",
            str(Path.home() / "onion_preview_scene.png"),
            "PNG Image (*.png);;All Files (*.*)",
        )
        if not path:
            return
        if not str(path).lower().endswith(".png"):
            path += ".png"
        ok = self.save_screenshot(path)
        if hasattr(self, "console_panel"):
            self.console_panel.append_line(f"Screenshot {'saved' if ok else 'failed'}: {path}")


def get_or_create_preview_dock_editor_window(owner) -> PreviewDockEditorWindow:
    win = getattr(owner, "koi_preview_dock_editor_window", None)
    if win is None or getattr(win, "_closed", False):
        win = PreviewDockEditorWindow()
        win._owner_ref = owner
        owner.koi_preview_dock_editor_window = win
    return win
