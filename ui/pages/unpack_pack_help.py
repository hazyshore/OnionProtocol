"""Beginner-friendly guides for the unpack and pack pages."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QTextEdit

from app.i18n import tr
from ui.dialogs import ThemedDialog
from ui.themes import theme_color


class UnpackPackHelpDialog(ThemedDialog):
    """Show a short, actionable guide for either the unpack or pack workflow."""

    def __init__(self, mode="unpack", parent=None) -> None:
        mode = "pack" if str(mode).lower() == "pack" else "unpack"
        super().__init__(parent, title=tr(f"{mode}.help.title"))
        self.mode = mode
        self.resize(760, 640)
        self.setMinimumSize(620, 500)

        intro = QLabel(tr(f"{mode}.help.intro"), self)
        intro.setObjectName("ToolDetailLabel")
        intro.setWordWrap(True)
        intro.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.content_layout.addWidget(intro)

        theme_owner = parent.window() if parent is not None else None
        body_text_color = theme_color(
            getattr(theme_owner, "current_theme", None), "text_value"
        )
        for line in tr(f"{mode}.help.flow").splitlines():
            flow = QLabel(line, self)
            flow.setObjectName("KoiUnpackPackHelpFlowText")
            flow.setProperty("unpackPackHelpFlow", True)
            flow.setWordWrap(True)
            flow.setAlignment(Qt.AlignmentFlag.AlignCenter)
            flow.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            flow.setStyleSheet(f"color: {body_text_color};")
            self.content_layout.addWidget(flow)

        body = QTextEdit(self)
        body.setObjectName("KoiUnpackPackHelpText")
        body.setReadOnly(True)
        body.setPlainText(tr(f"{mode}.help.body"))
        body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.content_layout.addWidget(body, 1)

        button_row = QHBoxLayout()
        button_row.addStretch(1)
        close_button = QPushButton(tr("unpack_pack.help.close"), self)
        close_button.setProperty("koiOutlinedButton", True)
        close_button.clicked.connect(self.accept)
        button_row.addWidget(close_button)
        self.content_layout.addLayout(button_row)


def create_unpack_pack_help_button(parent, mode="unpack") -> QPushButton:
    mode = "pack" if str(mode).lower() == "pack" else "unpack"
    button = QPushButton("?", parent)
    button.setObjectName("KoiUnpackPackHelpButton")
    button.setProperty("koiOutlinedButton", True)
    button.setFixedSize(30, 30)
    button.setToolTip(tr(f"{mode}.help.tooltip"))
    button.setAccessibleName(tr(f"{mode}.help.tooltip"))
    button.clicked.connect(lambda: UnpackPackHelpDialog(mode, parent).exec())
    return button
