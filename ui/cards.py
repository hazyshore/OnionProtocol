from PySide6.QtWidgets import QGroupBox, QVBoxLayout, QLabel, QSizePolicy


def create_card(title="", object_name=""):
    """创建内部标题卡片。

    不使用 QGroupBox 原生悬浮标题，标题作为 QLabel 放入卡片内部，
    视觉层次更稳定，布局利用率也更高。
    """
    card = QGroupBox("")
    card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    if object_name:
        card.setObjectName(object_name)
    card_layout = QVBoxLayout(card)
    card_layout.setContentsMargins(12, 8, 12, 10)
    card_layout.setSpacing(5)
    if title:
        title_label = QLabel(title)
        title_label.setObjectName("CardTitle")
        card_layout.addWidget(title_label)
    return card, card_layout


def add_form_label(layout, text):
    label = QLabel(text)
    label.setObjectName("FormLabel")
    layout.addWidget(label)
    return label
