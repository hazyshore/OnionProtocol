from __future__ import annotations


from app.i18n import tr

from pathlib import Path

from PySide6.QtWidgets import QVBoxLayout, QWidget

from core.koi_preview_engine.scene import PreviewScene, PreviewSceneMesh, load_glb_preview_scene, preview_scene_from_obj_paths

from .surfaces import _NativePreviewSurface, _PYVISTA_AVAILABLE, _PYVISTA_ERROR, _PyVistaPreviewSurface

class Enhanced3DViewer(QWidget):
    """Enhanced preview widget with PyVistaQt primary backend.

    Public API remains compatible with the older enhanced viewer.  It now tries
    PyVistaQt/VTK first.  If PyVistaQt is missing or fails to initialise, it
    falls back to the native Qt software projection surface instead of leaving a
    black or transparent preview panel.
    """

    def __init__(self, parent=None, *, prefer_pyvista: bool = True):
        super().__init__(parent)
        self.setObjectName("Enhanced3DViewer")
        self._scene: PreviewScene | None = None
        self._using_pyvista = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.view = _PyVistaPreviewSurface(self) if prefer_pyvista else None
        if self.view is not None and getattr(self.view, "available", False):
            self._using_pyvista = True
        else:
            # Keep a deterministic fallback inside the same widget.  This keeps
            # the app usable on systems where VTK cannot create a render window.
            if self.view is not None:
                self.view.deleteLater()
            self.view = _NativePreviewSurface(self)
        self.view.setMinimumHeight(320)
        layout.addWidget(self.view, 1)
        self.set_status_scene(tr("ui.init.text_4f97d5a67c"))

    @property
    def webengine_available(self) -> bool:
        # Kept for compatibility.  The enhanced viewer no longer needs QtWebEngine.
        return False

    @property
    def opengl_widget_available(self) -> bool:
        # Kept for compatibility with older status checks.
        return bool(self._using_pyvista)

    @property
    def pyvista_available(self) -> bool:
        return bool(self._using_pyvista)

    def status_text(self) -> str:
        if self._using_pyvista and hasattr(self.view, "status_text"):
            return self.view.status_text()
        if _PYVISTA_AVAILABLE:
            return tr("ui.status_text.text_f4ffdb4c32")
        return tr("ui.status_text.text_9712bf3249", value1=_PYVISTA_ERROR)

    def set_status_scene(self, message: str):
        scene = PreviewScene(title=tr("ui.set_status_scene.text_7a9595d884"))
        scene.warnings.append(message)
        self.load_scene(scene)

    def load_obj_paths(self, paths: list[str | Path], *, title: str = tr("ui.load_obj_paths.text_ea91429e49")) -> PreviewScene:
        scene = preview_scene_from_obj_paths(paths, title=title)
        self.load_scene(scene)
        return scene

    def load_glb(self, path: str | Path) -> PreviewScene:
        scene = load_glb_preview_scene(path)
        self.load_scene(scene)
        return scene

    def load_scene(self, scene: PreviewScene):
        self._scene = scene
        self.view.load_scene(scene)

    def refresh_scene(self, *, reset_camera: bool = False):
        if self._scene is None:
            return
        try:
            self.view.load_scene(self._scene, reset_camera=reset_camera)
        except TypeError:
            self.view.load_scene(self._scene)

    def sync_scene_edits(self) -> None:
        if hasattr(self.view, "sync_scene_edits"):
            self.view.sync_scene_edits()
        elif hasattr(self.view, "update"):
            self.view.update()

    def reset_view(self):
        self.view.reset_view()

    def focus_mesh(self, mesh: PreviewSceneMesh | None):
        if hasattr(self.view, "focus_mesh"):
            self.view.focus_mesh(mesh)

    def set_display_mode(self, mode: str) -> None:
        if hasattr(self.view, "set_display_mode"):
            self.view.set_display_mode(mode)

    def set_grid_visible(self, visible: bool) -> None:
        if hasattr(self.view, "set_grid_visible"):
            self.view.set_grid_visible(visible)

    def set_axes_visible(self, visible: bool) -> None:
        if hasattr(self.view, "set_axes_visible"):
            self.view.set_axes_visible(visible)

    def set_texture_preview_enabled(self, enabled: bool) -> None:
        if hasattr(self.view, "set_texture_preview_enabled"):
            self.view.set_texture_preview_enabled(enabled)

    def set_scene_tool(self, tool: str) -> None:
        if hasattr(self.view, "set_scene_tool"):
            self.view.set_scene_tool(tool)

    def set_selected_mesh(self, mesh: PreviewSceneMesh | None) -> None:
        if hasattr(self.view, "set_selected_mesh"):
            self.view.set_selected_mesh(mesh)

    def set_review_presentation(self, enabled: bool = True) -> None:
        if hasattr(self.view, "set_review_presentation"):
            self.view.set_review_presentation(bool(enabled))

    def isolate_mesh(self, mesh: PreviewSceneMesh | None) -> None:
        if self._scene is None or mesh is None:
            return
        for item in self._scene.meshes:
            item.visible = item is mesh
        self.set_selected_mesh(None)
        self.refresh_scene(reset_camera=True)
        self.focus_mesh(mesh)

    def show_all_meshes(self) -> None:
        if self._scene is None:
            return
        for mesh in self._scene.meshes:
            mesh.visible = True
        self.set_selected_mesh(None)
        self.refresh_scene(reset_camera=True)

    def save_screenshot(self, path: str | Path) -> bool:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        if hasattr(self.view, "save_screenshot"):
            try:
                return bool(self.view.save_screenshot(target))
            except Exception:
                pass
        pixmap = self.view.grab()
        return bool(pixmap.save(str(target)))

    def dispose(self) -> None:
        self._scene = None
        if hasattr(self.view, "dispose"):
            try:
                self.view.dispose()
            except Exception:
                pass
