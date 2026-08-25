"""User-facing explanation of the external Mod repository boundary."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QScrollArea, QWidget

from app.i18n import tr
from ui.dialogs import ThemedDialog


class ModRepositoryHelpDialog(ThemedDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent, title=tr("modrepo.help.title"))
        self.resize(680, 520)
        self.setMinimumSize(580, 420)

        intro = QLabel(tr("modrepo.help.intro"), self)
        intro.setObjectName("ToolDetailLabel")
        intro.setWordWrap(True)
        intro.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.content_layout.addWidget(intro)

        for line in tr("modrepo.help.flow").splitlines():
            flow = QLabel(line, self)
            flow.setObjectName("ToolDetailLabel")
            flow.setProperty("modRepositoryFlow", True)
            flow.setWordWrap(True)
            flow.setAlignment(Qt.AlignmentFlag.AlignCenter)
            flow.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.content_layout.addWidget(flow)

        body_scroll = QScrollArea(self)
        body_scroll.setObjectName("KoiModRepositoryHelpScrollArea")
        body_scroll.setWidgetResizable(True)
        body_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        body_container = QWidget(body_scroll)
        body_container.setObjectName("KoiModRepositoryHelpBody")
        body = QLabel(tr("modrepo.help.body"), body_container)
        body.setObjectName("ToolDetailLabel")
        body.setWordWrap(True)
        body.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        body_layout = QHBoxLayout(body_container)
        body_layout.setContentsMargins(12, 10, 12, 10)
        body_layout.addWidget(body)
        body_scroll.setWidget(body_container)
        self.content_layout.addWidget(body_scroll, 1)

        button_row = QHBoxLayout()
        button_row.addStretch(1)
        close_button = QPushButton(tr("modrepo.help.close"), self)
        close_button.setProperty("koiOutlinedButton", True)
        close_button.clicked.connect(self.accept)
        button_row.addWidget(close_button)
        self.content_layout.addLayout(button_row)


def show_mod_repository_help(parent) -> None:
    ModRepositoryHelpDialog(parent).exec()
