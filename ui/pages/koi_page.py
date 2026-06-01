from PySide6.QtWidgets import QVBoxLayout, QLabel
from PySide6.QtCore import Qt


def setup_koi_page(window):
    self = window
    layout = QVBoxLayout(self.tab_koi)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(10)

    group_koi, koi_layout = self.create_card("恋活助手")

    intro_label = QLabel("这里将作为恋活相关工具的集成入口，后续可接入角色卡识别、素材整理与一条龙处理流程。")
    intro_label.setObjectName("SettingsText")
    intro_label.setWordWrap(True)
    intro_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    koi_layout.addWidget(intro_label)

    hint_label = QLabel("当前页面已预留，具体功能建议确认流程后再分步接入。")
    hint_label.setObjectName("ToolHintLabel")
    hint_label.setWordWrap(True)
    hint_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    koi_layout.addWidget(hint_label)

    layout.addWidget(group_koi)
    layout.addStretch()
