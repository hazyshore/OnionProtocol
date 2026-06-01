from __future__ import annotations

from PySide6.QtWidgets import QWidget

try:  # Optional, heavy dependency: VTK-backed Qt 3D renderer.
    import numpy as _np  # type: ignore
    import pyvista as _pv  # type: ignore
    from pyvistaqt import QtInteractor as _QtInteractor  # type: ignore
    _PYVISTA_AVAILABLE = True
    _PYVISTA_ERROR = ""
except Exception as _pv_exc:  # pragma: no cover - runtime optional dependency.
    _np = None  # type: ignore
    _pv = None  # type: ignore
    _QtInteractor = None  # type: ignore
    _PYVISTA_AVAILABLE = False
    _PYVISTA_ERROR = str(_pv_exc)

try:  # Keep detection for diagnostics only; do not use it by default in translucent UI.
    from PySide6.QtOpenGLWidgets import QOpenGLWidget  # type: ignore
    _OPENGL_WIDGET_AVAILABLE = True
except Exception as _ogl_exc:  # pragma: no cover - depends on runtime install.
    QOpenGLWidget = QWidget  # type: ignore
    _OPENGL_WIDGET_AVAILABLE = False
    _OPENGL_WIDGET_ERROR = str(_ogl_exc)
else:
    _OPENGL_WIDGET_ERROR = ""

_NATIVE_SURFACE_BACKEND = "opaque QWidget software renderer"
