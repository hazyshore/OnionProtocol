from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout, QWidget

from core.koi_preview_engine.document import PreviewDocument, document_from_scene
from core.koi_preview_engine.scene import PreviewScene


class ProjectPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("PreviewDockProjectPanel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(4)
        self.search = QLineEdit(self)
        self.search.setObjectName("PreviewDockSearch")
        self.search.setPlaceholderText("Search Project")
        self.search.textChanged.connect(self._apply_filter)
        self.clear_button = QPushButton("×", self)
        self.clear_button.setObjectName("PreviewDockClearButton")
        self.clear_button.setFixedWidth(22)
        self.clear_button.setText("x")
        self.clear_button.setToolTip("Clear search")
        self.clear_button.clicked.connect(self.search.clear)
        bar.addWidget(self.search, 1)
        bar.addWidget(self.clear_button, 0)
        layout.addLayout(bar)

        self.list_widget = QListWidget(self)
        layout.addWidget(self.list_widget, 1)
        self._entries: list[tuple[str, str]] = []

    def set_scene(self, scene: PreviewScene | None):
        self.set_document(document_from_scene(scene) if scene else None)

    def set_document(self, document: PreviewDocument | None):
        self.list_widget.clear()
        self._entries.clear()
        if not document:
            return
        seen: set[str] = set()
        for mesh in document.meshes.values():
            source = mesh.source_path or mesh.name
            if not source or source in seen:
                continue
            seen.add(source)
            path = Path(source)
            item = QListWidgetItem(f"[Mesh] {path.name or source}")
            item.setToolTip(str(path))
            self.list_widget.addItem(item)
            self._entries.append((f"[Mesh] {path.name or source}", str(path)))
        for material in document.materials.values():
            label = f"[Material] {material.name or material.id}"
            tooltip = material.mtllib or material.source_ref.source_path or material.id
            self._append_unique(label, tooltip, seen)
        for texture in document.textures.values():
            label = f"[Texture] {texture.name or texture.id}"
            tooltip = texture.path or texture.source_ref.source_path or texture.id
            self._append_unique(label, tooltip, seen)

    def _append_unique(self, label: str, tooltip: str, seen: set[str]):
        key = f"{label}|{tooltip}"
        if key in seen:
            return
        seen.add(key)
        item = QListWidgetItem(label)
        item.setToolTip(tooltip)
        self.list_widget.addItem(item)
        self._entries.append((label, tooltip))

    def _apply_filter(self, text: str):
        query = (text or "").strip().lower()
        self.list_widget.clear()
        for label, tooltip in self._entries:
            if query and query not in label.lower() and query not in tooltip.lower():
                continue
            item = QListWidgetItem(label)
            item.setToolTip(tooltip)
            self.list_widget.addItem(item)
