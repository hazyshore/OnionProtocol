from __future__ import annotations

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QFileDialog


MOD_STUDIO_DARK_STYLESHEET = """
QMainWindow#ModStudioWorkspace,
QDialog,
QWidget {
    background-color: #2b2b2b;
    color: #d6d6d6;
    selection-background-color: #2d5f8b;
    selection-color: #ffffff;
    font-size: 12px;
}
QMenuBar {
    background-color: #333333;
    color: #d6d6d6;
    border-bottom: 1px solid #1f1f1f;
    padding: 1px;
}
QMenuBar::item { background: transparent; padding: 3px 8px; }
QMenuBar::item:selected { background-color: #2d5f8b; color: #ffffff; }
QMenu {
    background-color: #333333;
    color: #d6d6d6;
    border: 1px solid #555555;
    padding: 2px;
}
QMenu::item { padding: 4px 26px 4px 8px; }
QMenu::item:selected { background-color: #2d5f8b; color: #ffffff; }
QMenu::separator { height: 1px; background: #555555; margin: 3px 6px; }
QToolBar {
    background-color: #333333;
    color: #d6d6d6;
    border: none;
    border-bottom: 1px solid #1f1f1f;
    spacing: 2px;
    padding: 2px;
}
QToolBar::separator { background: #555555; width: 1px; margin: 3px; }
QToolButton, QPushButton {
    background-color: #3c3c3c;
    color: #e2e2e2;
    border: 1px solid #555555;
    border-radius: 2px;
    padding: 3px 8px;
    min-height: 18px;
}
QToolButton:hover, QPushButton:hover { background-color: #4a4a4a; border-color: #6f8ea8; }
QToolButton:pressed, QPushButton:pressed { background-color: #2d5f8b; }
QToolButton:disabled, QPushButton:disabled { background-color: #303030; color: #777777; border-color: #424242; }
QDockWidget {
    color: #d8dee9;
    titlebar-close-icon: none;
    titlebar-normal-icon: none;
}
QDockWidget::title {
    background-color: #3c3c3c;
    color: #e2e2e2;
    border: 1px solid #1f1f1f;
    padding: 3px 5px;
    text-align: left;
}
QTreeWidget, QTableWidget, QPlainTextEdit, QTextEdit, QListWidget {
    background-color: #1f1f1f;
    alternate-background-color: #252525;
    color: #d6d6d6;
    border: 1px solid #444444;
    gridline-color: #3d3d3d;
    outline: none;
    font-size: 12px;
}
QTreeWidget::item, QListWidget::item { padding: 2px 3px; color: #e2e2e2; min-height: 18px; }
QTableWidget::item {
    color: #ededed;
    padding: 2px 4px;
    min-height: 18px;
}
QTreeWidget:disabled, QTableWidget:disabled,
QTreeWidget::item:disabled, QTableWidget::item:disabled {
    color: #aeb8c7;
}
QTreeWidget::item:selected, QTableWidget::item:selected, QListWidget::item:selected {
    background-color: #2d5f8b;
    color: #ffffff;
}
QHeaderView::section {
    background-color: #3c3c3c;
    color: #d6d6d6;
    border: none;
    border-right: 1px solid #555555;
    border-bottom: 1px solid #1f1f1f;
    padding: 3px;
    font-size: 12px;
    font-weight: 600;
}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background-color: #1f1f1f;
    color: #e2e2e2;
    border: 1px solid #555555;
    border-radius: 2px;
    padding: 2px 5px;
    min-height: 18px;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus { border-color: #2d7db8; }
QLineEdit:disabled, QComboBox:disabled { background-color: #1b2028; color: #687282; }
QComboBox::drop-down { border: none; width: 24px; }
QComboBox QAbstractItemView {
    background-color: #1b202a;
    color: #d8dee9;
    border: 1px solid #414b5b;
    selection-background-color: #315b91;
}
QTabWidget::pane { border: 1px solid #444444; background-color: #2b2b2b; }
QTabBar::tab {
    background-color: #333333;
    color: #b9b9b9;
    border: 1px solid #444444;
    padding: 4px 9px;
}
QTabBar::tab:selected { background-color: #2d5f8b; color: #ffffff; }
QTabBar::tab:hover:!selected { background-color: #454545; color: #ffffff; }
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
    background-color: #333333;
    border: 1px solid #444444;
    border-radius: 2px;
}
QFrame#WorkflowPanel {
    background-color: #333333;
    border: 1px solid #444444;
    border-radius: 2px;
}
QLabel#WorkflowProjectTitle { font-size: 16px; font-weight: 600; color: #ffffff; }
QLabel#WorkflowPanelTitle { font-size: 14px; font-weight: 600; color: #e5e9f0; }
QFrame#WorkflowStepBar QPushButton {
    padding: 3px 4px;
    border-color: #444444;
    color: #b9b9b9;
}
QFrame#WorkflowStepBar QPushButton:checked {
    background-color: #2d5f8b;
    border-color: #6f9cc2;
    color: #ffffff;
}
"""


def apply_mod_studio_dark_style(widget) -> None:
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#2b2b2b"))
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#d6d6d6"))
    palette.setColor(QPalette.ColorRole.Base, QColor("#1f1f1f"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#252525"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#d6d6d6"))
    palette.setColor(QPalette.ColorRole.Button, QColor("#3c3c3c"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor("#e2e2e2"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#2d5f8b"))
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
