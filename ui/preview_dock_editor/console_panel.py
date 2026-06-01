from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QPushButton, QPlainTextEdit, QVBoxLayout, QWidget

from core.koi_preview_engine.document import PreviewDocument, document_from_scene
from core.koi_preview_engine.scene import PreviewScene


class ConsolePanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("PreviewDockConsolePanel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(4)
        self.text = QPlainTextEdit(self)
        self.text.setReadOnly(True)
        self.clear_button = QPushButton("Clear", self)
        self.clear_button.setObjectName("PreviewDockActionButton")
        self.clear_button.clicked.connect(self.text.clear)
        bar.addWidget(self.clear_button, 0)
        bar.addStretch(1)
        layout.addLayout(bar)
        layout.addWidget(self.text, 1)

    def set_scene(self, scene: PreviewScene | None):
        self.set_document(document_from_scene(scene) if scene else None)

    def set_document(self, document: PreviewDocument | None):
        if not document:
            self.text.clear()
            return
        lines = [
            f"Document: {document.title}",
            f"Nodes: {document.node_count}",
            f"Renderers: {document.renderer_count}",
            f"Meshes: {document.mesh_count}",
            f"Materials: {document.material_count}",
            f"Textures: {document.texture_count}",
            f"Vertices: {document.vertex_count}",
            f"Triangles: {document.triangle_count}",
        ]
        if document.warnings:
            lines.append("")
            lines.append("Warnings:")
            lines.extend(f"- {warning}" for warning in document.warnings[:80])
        self.text.setPlainText("\n".join(lines))

    def append_line(self, text: str):
        current = self.text.toPlainText()
        self.text.setPlainText((current + "\n" + text).strip())
