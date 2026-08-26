import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QTextEdit

from app.i18n import configure_i18n
from ui.pages.unpack_pack_help import UnpackPackHelpDialog, create_unpack_pack_help_button


_app = QApplication.instance() or QApplication([])
configure_i18n("zh-CN")


def test_unpack_help_button_matches_mod_help_button_style():
    button = create_unpack_pack_help_button(None, "unpack")

    assert button.objectName() == "KoiUnpackPackHelpButton"
    assert button.width() == button.height() == 30
    assert button.text() == "?"
    assert button.toolTip() == "查看解包使用教程"
    assert button.accessibleName() == button.toolTip()
    assert bool(button.property("koiOutlinedButton"))


def test_unpack_help_dialog_contains_beginner_flow_and_body():
    dialog = UnpackPackHelpDialog("unpack")
    body = dialog.findChild(QTextEdit, "KoiUnpackPackHelpText")
    flow_labels = [
        label
        for label in dialog.findChildren(QLabel)
        if label.property("unpackPackHelpFlow")
    ]

    assert body is not None
    assert "密码本" in body.toPlainText()
    assert "取消解包" in body.toPlainText()
    assert len(flow_labels) == 5


def test_pack_help_dialog_uses_pack_copy():
    dialog = UnpackPackHelpDialog("pack")
    body = dialog.findChild(QTextEdit, "KoiUnpackPackHelpText")

    assert dialog.windowTitle() == "打包使用教程"
    assert body is not None
    assert "Onion 专属加密" in body.toPlainText()
