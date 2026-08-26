"""User-facing guide for the Mod upgrade workflow."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QTextEdit

from app.i18n import tr
from ui.dialogs import ThemedDialog


class ModUpgradeHelpDialog(ThemedDialog):
    """Explain the safe, preview-first Modpack update flow."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent, title=tr("modupgrade.help.title"))
        self.resize(720, 600)
        self.setMinimumSize(600, 480)

        intro = QLabel(tr("modupgrade.help.intro"), self)
        intro.setObjectName("ToolDetailLabel")
        intro.setWordWrap(True)
        intro.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.content_layout.addWidget(intro)

        body = QTextEdit(self)
        body.setObjectName("ModUpgradeHelpText")
        body.setReadOnly(True)
        body.setPlainText(tr("modupgrade.help.body"))
        body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.content_layout.addWidget(body, 1)

        button_row = QHBoxLayout()
        button_row.addStretch(1)
        close_button = QPushButton(tr("modupgrade.help.close"), self)
        close_button.setProperty("koiOutlinedButton", True)
        close_button.clicked.connect(self.accept)
        button_row.addWidget(close_button)
        self.content_layout.addLayout(button_row)


def show_mod_upgrade_help(parent) -> None:
    ModUpgradeHelpDialog(parent).exec()
