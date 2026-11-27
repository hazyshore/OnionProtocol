from PySide6.QtCore import Qt
from PySide6.QtWidgets import QTabWidget


TOOL_TAB_TRANSPARENT_STYLESHEET = """
QTabWidget {
    background: transparent;
    background-color: transparent;
    border: none;
}
QTabWidget::pane {
    background: transparent;
    background-color: transparent;
    border: none;
    border-radius: 0px;
}
QTabWidget::tab-bar {
    background: transparent;
    background-color: transparent;
    border: none;
}
QTabWidget > QWidget,
QTabWidget QWidget#qt_tabwidget_stackedwidget,
QTabWidget QStackedWidget {
    background: transparent;
    background-color: transparent;
    border: none;
}
QTabWidget QTabBar {
    background: transparent;
    background-color: transparent;
    border: none;
}
QTabWidget QTabBar::base {
    background: transparent;
    background-color: transparent;
    border: none;
}
"""


def make_tool_tabs_transparent(tabs: QTabWidget) -> QTabWidget:
    tabs.setDocumentMode(True)
    tabs.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
    tab_bar = tabs.tabBar()
    if tab_bar is not None:
        tab_bar.setDrawBase(False)
        tab_bar.setExpanding(False)
    tabs.setStyleSheet(TOOL_TAB_TRANSPARENT_STYLESHEET)
    return tabs
