

from app.i18n import tr
from PySide6.QtWidgets import QVBoxLayout, QLabel
from PySide6.QtCore import Qt


def setup_koi_page(window):
    self = window
    layout = QVBoxLayout(self.tab_koi)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(10)

    group_koi, koi_layout = self.create_card(tr("ui.setup_koi_page.text_fd65c52f4c"))

    intro_label = QLabel(tr("ui.setup_koi_page.text_d6c9701714"))
    intro_label.setObjectName("SettingsText")
    intro_label.setWordWrap(True)
    intro_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    koi_layout.addWidget(intro_label)

    hint_label = QLabel(tr("ui.setup_koi_page.text_9f2e34e201"))
    hint_label.setObjectName("ToolHintLabel")
    hint_label.setWordWrap(True)
    hint_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    koi_layout.addWidget(hint_label)

    layout.addWidget(group_koi)
    layout.addStretch()
