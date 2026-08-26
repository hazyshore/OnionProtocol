"""User-facing explanation of the external Mod repository boundary."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QTextEdit

from app.i18n import tr
from ui.dialogs import ThemedDialog
from ui.themes import theme_color


class ModRepositoryHelpDialog(ThemedDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent, title=tr("modrepo.help.title"))
        self.resize(680, 520)
        self.setMinimumSize(580, 420)
        body_text_color = theme_color(
            getattr(parent, "current_theme", None), "text_value"
        )

        intro = QLabel(tr("modrepo.help.intro"), self)
        intro.setObjectName("ToolDetailLabel")
        intro.setWordWrap(True)
        intro.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.content_layout.addWidget(intro)

        for line in tr("modrepo.help.flow").splitlines():
            flow = QLabel(line, self)
            flow.setObjectName("KoiModRepositoryFlowText")
            flow.setProperty("modRepositoryFlow", True)
            flow.setWordWrap(True)
            flow.setAlignment(Qt.AlignmentFlag.AlignCenter)
            flow.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            flow.setStyleSheet(f"color: {body_text_color};")
            self.content_layout.addWidget(flow)

        body = QTextEdit(self)
        body.setObjectName("KoiModRepositoryHelpText")
        body.setReadOnly(True)
        body.setPlainText(
            "\n\n".join(
                (
                    tr("modrepo.help.tutorial"),
                    tr("modrepo.help.actions"),
                    tr("modrepo.help.preview_guide"),
                    tr("modrepo.help.body"),
                )
            )
        )
        body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.content_layout.addWidget(body, 1)

        button_row = QHBoxLayout()
        button_row.addStretch(1)
        close_button = QPushButton(tr("modrepo.help.close"), self)
        close_button.setProperty("koiOutlinedButton", True)
        close_button.clicked.connect(self.accept)
        button_row.addWidget(close_button)
        self.content_layout.addLayout(button_row)


def show_mod_repository_help(parent) -> None:
    ModRepositoryHelpDialog(parent).exec()
