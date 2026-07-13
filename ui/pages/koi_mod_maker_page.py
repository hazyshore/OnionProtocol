from __future__ import annotations

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QPushButton, QVBoxLayout, QWidget

from ui.mod_studio import ModStudioWorkspace


def _open_mod_studio_window(window, action: str) -> ModStudioWorkspace:
    studio = ModStudioWorkspace(window, window)
    try:
        studio.setWindowIcon(window.windowIcon())
    except Exception:
        pass

    studios = getattr(window, "mod_studio_windows", None)
    if not isinstance(studios, list):
        studios = []
        window.mod_studio_windows = studios
    studios.append(studio)

    def forget_window(*_):
        try:
            studios.remove(studio)
        except ValueError:
            pass

    studio.destroyed.connect(forget_window)
    studio.show()
    studio.raise_()
    studio.activateWindow()

    callback = {
        "new": studio.new_project,
        "open": studio.open_project_dialog,
        "import": studio.import_zipmod_dialog,
    }[action]
    QTimer.singleShot(0, callback)
    return studio


def setup_koi_mod_maker_page(window):
    layout = QVBoxLayout(window.tab_koi_mod_maker)
    layout.setContentsMargins(32, 32, 32, 32)
    layout.setSpacing(12)
    layout.addStretch(1)

    launcher = QWidget(window.tab_koi_mod_maker)
    launcher.setObjectName("ModMakerLauncher")
    launcher_layout = QVBoxLayout(launcher)
    launcher_layout.setContentsMargins(0, 0, 0, 0)
    launcher_layout.setSpacing(12)

    buttons = []
    for text, action in (
        ("新建 Mod 项目", "new"),
        ("打开 Mod 项目", "open"),
        ("导入既有 zipmod", "import"),
    ):
        button = QPushButton(text, launcher)
        button.setMinimumSize(360, 56)
        button.setMaximumWidth(480)
        button.clicked.connect(lambda _checked=False, value=action: _open_mod_studio_window(window, value))
        launcher_layout.addWidget(button, 0, Qt.AlignmentFlag.AlignHCenter)
        buttons.append(button)

    window.mod_studio_launcher = launcher
    window.mod_studio_launcher_buttons = buttons
    window.mod_studio_windows = []
    layout.addWidget(launcher, 0, Qt.AlignmentFlag.AlignCenter)
    layout.addStretch(2)
