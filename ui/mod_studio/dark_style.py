from __future__ import annotations

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QFileDialog


MOD_STUDIO_DARK_STYLESHEET = """
QMainWindow#ModStudioWorkspace,
QDialog,
QWidget {
    background-color: #161a22;
    color: #d8dee9;
    selection-background-color: #3b82f6;
    selection-color: #ffffff;
}
QMenuBar {
    background-color: #11151c;
    color: #d8dee9;
    border-bottom: 1px solid #303846;
    padding: 3px;
}
QMenuBar::item { background: transparent; padding: 5px 10px; }
QMenuBar::item:selected { background-color: #293241; color: #ffffff; }
QMenu {
    background-color: #1b202a;
    color: #d8dee9;
    border: 1px solid #3a4352;
    padding: 5px;
}
QMenu::item { padding: 6px 28px 6px 10px; }
QMenu::item:selected { background-color: #315b91; color: #ffffff; }
QMenu::separator { height: 1px; background: #3a4352; margin: 4px 7px; }
QToolBar {
    background-color: #171c25;
    color: #d8dee9;
    border: none;
    border-bottom: 1px solid #303846;
    spacing: 4px;
    padding: 4px;
}
QToolBar::separator { background: #3a4352; width: 1px; margin: 4px; }
QToolButton, QPushButton {
    background-color: #252c38;
    color: #e5e9f0;
    border: 1px solid #414b5b;
    border-radius: 4px;
    padding: 6px 12px;
}
QToolButton:hover, QPushButton:hover { background-color: #303a49; border-color: #5b9cf6; }
QToolButton:pressed, QPushButton:pressed { background-color: #1e5b9e; }
QToolButton:disabled, QPushButton:disabled { background-color: #1c212a; color: #687282; border-color: #303744; }
QDockWidget {
    color: #d8dee9;
    titlebar-close-icon: none;
    titlebar-normal-icon: none;
}
QDockWidget::title {
    background-color: #202630;
    color: #e5e9f0;
    border: 1px solid #343d4b;
    padding: 6px 8px;
    text-align: left;
}
QTreeWidget, QTableWidget, QPlainTextEdit, QTextEdit, QListWidget {
    background-color: #11151c;
    alternate-background-color: #171d26;
    color: #d8dee9;
    border: 1px solid #343d4b;
    gridline-color: #303846;
    outline: none;
    font-size: 13px;
}
QTreeWidget::item, QListWidget::item { padding: 5px; color: #e5e9f0; }
QTableWidget::item {
    color: #edf2f7;
    padding: 5px 7px;
}
QTreeWidget:disabled, QTableWidget:disabled,
QTreeWidget::item:disabled, QTableWidget::item:disabled {
    color: #aeb8c7;
}
QTreeWidget::item:selected, QTableWidget::item:selected, QListWidget::item:selected {
    background-color: #315b91;
    color: #ffffff;
}
QHeaderView::section {
    background-color: #202630;
    color: #d8dee9;
    border: none;
    border-right: 1px solid #343d4b;
    border-bottom: 1px solid #343d4b;
    padding: 6px;
    font-size: 13px;
    font-weight: 600;
}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background-color: #10141b;
    color: #e5e9f0;
    border: 1px solid #414b5b;
    border-radius: 4px;
    padding: 6px 8px;
    min-height: 20px;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus { border-color: #5b9cf6; }
QLineEdit:disabled, QComboBox:disabled { background-color: #1b2028; color: #687282; }
QComboBox::drop-down { border: none; width: 24px; }
QComboBox QAbstractItemView {
    background-color: #1b202a;
    color: #d8dee9;
    border: 1px solid #414b5b;
    selection-background-color: #315b91;
}
QTabWidget::pane { border: 1px solid #343d4b; background-color: #11151c; }
QTabBar::tab {
    background-color: #202630;
    color: #9da8b8;
    border: 1px solid #343d4b;
    padding: 7px 14px;
}
QTabBar::tab:selected { background-color: #315b91; color: #ffffff; }
QTabBar::tab:hover:!selected { background-color: #2a323f; color: #e5e9f0; }
QProgressBar {
    background-color: #10141b;
    color: #e5e9f0;
    border: 1px solid #414b5b;
    border-radius: 3px;
    text-align: center;
    min-height: 18px;
}
QProgressBar::chunk { background-color: #3b82f6; }
QCheckBox, QRadioButton, QLabel { background-color: transparent; color: #d8dee9; }
QLabel:disabled { color: #687282; }
QDialogButtonBox { background-color: transparent; }
QScrollBar:vertical { background: #11151c; width: 12px; margin: 0; }
QScrollBar::handle:vertical { background: #3a4352; min-height: 28px; border-radius: 5px; }
QScrollBar::handle:vertical:hover { background: #526075; }
QScrollBar:horizontal { background: #11151c; height: 12px; margin: 0; }
QScrollBar::handle:horizontal { background: #3a4352; min-width: 28px; border-radius: 5px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QStatusBar { background-color: #11151c; color: #9da8b8; }
QToolTip { background-color: #252c38; color: #ffffff; border: 1px solid #5b9cf6; padding: 4px; }
QFrame#WorkflowHeader,
QFrame#WorkflowStepBar,
QFrame#WorkflowFooter,
QFrame#WorkflowTaskDrawer {
    background-color: #11151c;
    border: 1px solid #303846;
    border-radius: 6px;
}
QFrame#WorkflowPanel {
    background-color: #171c25;
    border: 1px solid #303846;
    border-radius: 6px;
}
QLabel#WorkflowProjectTitle { font-size: 16px; font-weight: 600; color: #ffffff; }
QLabel#WorkflowPanelTitle { font-size: 14px; font-weight: 600; color: #e5e9f0; }
QFrame#WorkflowStepBar QPushButton {
    padding: 8px 6px;
    border-color: #303846;
    color: #9da8b8;
}
QFrame#WorkflowStepBar QPushButton:checked {
    background-color: #1e5b9e;
    border-color: #5b9cf6;
    color: #ffffff;
}
"""


def apply_mod_studio_dark_style(widget) -> None:
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#161a22"))
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#d8dee9"))
    palette.setColor(QPalette.ColorRole.Base, QColor("#10141b"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#171d26"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#d8dee9"))
    palette.setColor(QPalette.ColorRole.Button, QColor("#252c38"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor("#e5e9f0"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#3b82f6"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    palette.setColor(
        QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor("#687282")
    )
    palette.setColor(
        QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor("#687282")
    )
    widget.setPalette(palette)
    widget.setStyleSheet(MOD_STUDIO_DARK_STYLESHEET)


MOD_STUDIO_FILE_DIALOG_OPTIONS = QFileDialog.Option.DontUseNativeDialog
