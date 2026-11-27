import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QTextEdit

from app.i18n import configure_i18n
from ui.mod_completion.help_dialog import ModCompletionHelpDialog
from ui.mod_completion.page import _create_mod_completion_help_button
from ui.styles import get_dark_stylesheet


_app = QApplication.instance() or QApplication([])
configure_i18n("zh-CN")


def test_mod_completion_help_dialog_explains_the_complete_flow():
    dialog = ModCompletionHelpDialog()
    body = dialog.findChild(QTextEdit, "KoiModCompletionHelpText")
    flow_labels = [
        label
        for label in dialog.findChildren(QLabel)
        if label.property("modCompletionFlow")
    ]

    assert body is not None
    assert "建立全局索引" in body.toPlainText()
    assert "导出仍缺失清单" in body.toPlainText()
    assert len(flow_labels) == 5
    assert dialog.findChild(QPushButton) is not None


def test_mod_completion_help_button_is_square_and_accessible():
    button = _create_mod_completion_help_button(None)

    assert button.objectName() == "KoiModCompletionHelpButton"
    assert button.width() == button.height() == 30
    assert button.toolTip() == "查看 Mod 缺失补全的使用流程"
    assert button.accessibleName() == button.toolTip()
    assert bool(button.property("koiOutlinedButton"))


def test_mod_completion_help_button_has_main_page_outline_rule():
    stylesheet = get_dark_stylesheet()
    selector = (
        'QWidget#ModCompletionPage '
        'QPushButton[koiOutlinedButton="true"],'
    )
    start = stylesheet.rfind(selector)

    assert start >= 0
    rule_start = stylesheet.find("{", start)
    rule = stylesheet[rule_start : stylesheet.find("}", rule_start)]
    assert "border: 1px solid #f7b6c5;" in rule
    assert "border-radius: 10px;" in rule
