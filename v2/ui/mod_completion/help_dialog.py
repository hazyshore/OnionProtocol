"""Beginner-friendly guide for the Mod missing-completion workflow."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QTextEdit

from app.i18n import tr
from ui.dialogs import ThemedDialog
from ui.themes import theme_color


class ModCompletionHelpDialog(ThemedDialog):
    """Explain the completion page as a short, actionable five-step flow."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent, title=tr("mod_completion.help.title"))
        self.resize(720, 600)
        self.setMinimumSize(600, 480)

        intro = QLabel(tr("mod_completion.help.intro"), self)
        intro.setObjectName("ToolDetailLabel")
        intro.setWordWrap(True)
        intro.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.content_layout.addWidget(intro)

        body_text_color = theme_color(
            getattr(parent, "current_theme", None), "text_value"
        )
        for line in tr("mod_completion.help.flow").splitlines():
            flow = QLabel(line, self)
            flow.setObjectName("KoiModCompletionFlowText")
            flow.setProperty("modCompletionFlow", True)
            flow.setWordWrap(True)
            flow.setAlignment(Qt.AlignmentFlag.AlignCenter)
            flow.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            flow.setStyleSheet(f"color: {body_text_color};")
            self.content_layout.addWidget(flow)

        body = QTextEdit(self)
        body.setObjectName("KoiModCompletionHelpText")
        body.setReadOnly(True)
        body.setPlainText(tr("mod_completion.help.body"))
        body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.content_layout.addWidget(body, 1)

        button_row = QHBoxLayout()
        button_row.addStretch(1)
        close_button = QPushButton(tr("mod_completion.help.close"), self)
        close_button.setProperty("koiOutlinedButton", True)
        close_button.clicked.connect(self.accept)
        button_row.addWidget(close_button)
        self.content_layout.addLayout(button_row)


def show_mod_completion_help(parent) -> None:
    ModCompletionHelpDialog(parent).exec()
