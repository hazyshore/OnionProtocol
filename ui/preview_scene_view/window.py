from __future__ import annotations


from app.i18n import tr

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QMainWindow, QPushButton, QVBoxLayout, QWidget

from core.koi_preview_engine.scene import PreviewScene

from .controls import FOCUS_KEY
from .styles import PREVIEW_WINDOW_STYLE
from .viewer import Enhanced3DViewer

class Enhanced3DPreviewWindow(QMainWindow):
    """Standalone, opaque 3D preview window.

    The main OnionProtocol window is frameless/translucent and uses global
    scaling/styles.  VTK/OpenGL based widgets may appear transparent or black
    when embedded inside that complex hierarchy.  This window intentionally has
    no translucent background and no rounded shadow container, so PyVistaQt/VTK
    can create a normal native render surface.
    """

    def __init__(self, parent=None):
        # Do not parent this to the translucent main window.  The caller keeps a
        # Python reference to avoid garbage collection.
        super().__init__(None)
        self._closed = False
        self._owner_ref = None
        self.setObjectName("StandaloneEnhanced3DPreviewWindow")
        self.setWindowTitle(tr("ui.init.text_1cf508b467"))
        self.resize(1120, 760)
        self.setMinimumSize(760, 520)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self.setAutoFillBackground(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        root = QWidget()
        root.setObjectName("StandaloneEnhanced3DRoot")
        root.setAutoFillBackground(True)
        root.setStyleSheet(PREVIEW_WINDOW_STYLE)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        self.viewer = Enhanced3DViewer(root)
        self.viewer.setMinimumHeight(430)
        layout.addWidget(self.viewer, 1)

        self.status_label = QLabel(self.viewer.status_text())
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        button_row = QHBoxLayout()
        self.reset_button = QPushButton(tr("ui.init.text_e5506038f3"))
        self.reset_button.clicked.connect(self.reset_view)
        self.screenshot_button = QPushButton(tr("ui.init.text_91450a6858"))
        self.screenshot_button.clicked.connect(self._save_screenshot_dialog)
        self.close_button = QPushButton(tr("ui.init.text_51daeffe47"))
        self.close_button.clicked.connect(self.close)
        button_row.addWidget(self.reset_button)
        button_row.addWidget(self.screenshot_button)
        button_row.addStretch(1)
        button_row.addWidget(self.close_button)
        layout.addLayout(button_row)

        self.setCentralWidget(root)

    def closeEvent(self, event):
        self._closed = True
        owner = getattr(self, "_owner_ref", None)
        if owner is not None and getattr(owner, "koi_enhanced_preview_window", None) is self:
            try:
                owner.koi_enhanced_preview_window = None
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

    def _update_status(self, scene: PreviewScene | None = None):
        base = self.viewer.status_text()
        if scene is not None:
            base += tr("ui.update_status.text_8c3051db2a", value1=scene.title, value2=scene.mesh_count, value3=scene.vertex_count, value4=scene.triangle_count)
            if scene.warnings:
                base += tr("ui.update_status.text_24475f1085") + "；".join(str(x) for x in scene.warnings[:3])
        self.status_label.setText(base)

    def load_scene(self, scene: PreviewScene):
        self.viewer.load_scene(scene)
        self._update_status(scene)
        self._activate()
        return scene

    def load_obj_paths(self, paths: list[str | Path], *, title: str = tr("ui.load_obj_paths.text_815f02e12e")) -> PreviewScene:
        scene = self.viewer.load_obj_paths(paths, title=title)
        self._update_status(scene)
        self._activate()
        return scene

    def load_glb(self, path: str | Path) -> PreviewScene:
        scene = self.viewer.load_glb(path)
        self._update_status(scene)
        self._activate()
        return scene

    def reset_view(self):
        self.viewer.reset_view()
        self._update_status(getattr(self.viewer, "_scene", None))

    def keyPressEvent(self, event):
        if event.key() == FOCUS_KEY:
            self.reset_view()
            event.accept()
            return
        return super().keyPressEvent(event)

    def save_screenshot(self, path: str | Path) -> bool:
        return self.viewer.save_screenshot(path)

    def _save_screenshot_dialog(self):
        path, _ = QFileDialog.getSaveFileName(
            self,
            tr("ui.save_screenshot_dialog.text_7e2dcb4942"),
            str(Path.home() / "onion_koi_3d_preview.png"),
            tr("ui.save_screenshot_dialog.text_51a255ab8a"),
        )
        if not path:
            return
        if not str(path).lower().endswith(".png"):
            path += ".png"
        ok = self.save_screenshot(path)
        self.status_label.setText((self.status_label.text() + tr("ui.save_screenshot_dialog.text_082ede1f74", value1=tr("ui.save_screenshot_dialog.text_cdfab96f75") if ok else tr("ui.save_screenshot_dialog.text_40525a7328"), value2=path)).strip())


def get_or_create_enhanced_preview_window(owner) -> Enhanced3DPreviewWindow:
    """Return a persistent standalone preview window for the main window."""
    win = getattr(owner, "koi_enhanced_preview_window", None)
    if win is None or getattr(win, "_closed", False):
        win = Enhanced3DPreviewWindow()
        win._owner_ref = owner
        owner.koi_enhanced_preview_window = win
    return win
