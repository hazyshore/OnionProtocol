from __future__ import annotations

from PySide6.QtCore import Qt

from .controls import FOCUS_KEY
from .runtime import _QtInteractor


if _QtInteractor is not None:
    class _UnitySceneQtInteractor(_QtInteractor):  # type: ignore[misc]
        def __init__(self, owner, *args, **kwargs):
            self._scene_owner = owner
            super().__init__(*args, **kwargs)

        def mousePressEvent(self, event):
            owner = getattr(self, "_scene_owner", None)
            if owner is not None and owner._begin_scene_interaction(event):
                return
            return super().mousePressEvent(event)

        def mouseMoveEvent(self, event):
            owner = getattr(self, "_scene_owner", None)
            if owner is not None and owner._continue_scene_interaction(event):
                return
            return super().mouseMoveEvent(event)

        def mouseReleaseEvent(self, event):
            owner = getattr(self, "_scene_owner", None)
            if owner is not None and owner._end_scene_interaction(event):
                return
            return super().mouseReleaseEvent(event)

        def keyPressEvent(self, event):
            owner = getattr(self, "_scene_owner", None)
            if event.key() == FOCUS_KEY and owner is not None:
                owner.reset_view()
                event.accept()
                return
            return super().keyPressEvent(event)
else:
    _UnitySceneQtInteractor = None  # type: ignore[assignment]
