import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QLineEdit, QPushButton

from app import resources_rc  # noqa: F401
from app.i18n import configure_i18n
from ui.pages.settings_page import (
    refresh_cloud_mirror_token_visibility,
    toggle_cloud_mirror_token_visibility,
)


_app = QApplication.instance() or QApplication([])


def _owner():
    line = QLineEdit()
    line.setEchoMode(QLineEdit.EchoMode.Password)
    button = QPushButton()
    button.setCheckable(True)
    return SimpleNamespace(
        cloud_mirror_token_line=line,
        btn_cloud_key_visibility=button,
        current_theme={"path_text": "#6b7280"},
        tinted_svg_icon=lambda name, _color, _size: QIcon(f":/icons/{name}"),
    )


def test_cloud_key_visibility_button_toggles_plain_text_and_tooltip():
    configure_i18n("zh-CN")
    owner = _owner()

    refresh_cloud_mirror_token_visibility(owner)
    assert owner.cloud_mirror_token_line.echoMode() == QLineEdit.EchoMode.Password
    assert owner.btn_cloud_key_visibility.toolTip() == "显示会员 Key"

    toggle_cloud_mirror_token_visibility(owner, True)
    assert owner.btn_cloud_key_visibility.isChecked()
    assert owner.cloud_mirror_token_line.echoMode() == QLineEdit.EchoMode.Normal
    assert owner.btn_cloud_key_visibility.toolTip() == "隐藏会员 Key"

    toggle_cloud_mirror_token_visibility(owner, False)
    assert not owner.btn_cloud_key_visibility.isChecked()
    assert owner.cloud_mirror_token_line.echoMode() == QLineEdit.EchoMode.Password


def test_cloud_key_visibility_icons_are_bundled():
    assert not QIcon(":/icons/eye.svg").isNull()
    assert not QIcon(":/icons/eye-off.svg").isNull()
