from __future__ import annotations

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QApplication, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTableView, QWidget


_INSTALL_PROPERTY = "_onion_no_cell_focus_delegate_installed"


class NoCellFocusDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        clean_option = QStyleOptionViewItem(option)
        clean_option.state &= ~QStyle.StateFlag.State_HasFocus
        super().paint(painter, clean_option, index)


class TableCellFocusController(QObject):
    def __init__(self, app: QApplication):
        super().__init__(app)
        self._enabled = True
        app.aboutToQuit.connect(self.dispose)

    def scan_existing_widgets(self) -> None:
        app = QApplication.instance()
        if app is None or QApplication.closingDown():
            return
        for widget in app.allWidgets():
            self.register_widget(widget)

    def register_widget(self, widget) -> None:
        if not self._enabled or widget is None or QApplication.closingDown():
            return
        if isinstance(widget, QTableView):
            self._register_table(widget)
        elif isinstance(widget, QWidget):
            for table in widget.findChildren(QTableView):
                self._register_table(table)

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        if not self._enabled or QApplication.closingDown():
            return False
        try:
            event_type = event.type()
            if isinstance(watched, QTableView) and event_type in {
                QEvent.Type.Polish,
                QEvent.Type.Show,
                QEvent.Type.ParentChange,
            }:
                self._register_table(watched)
            elif event_type == QEvent.Type.ChildAdded:
                child_getter = getattr(event, "child", None)
                child = child_getter() if callable(child_getter) else None
                self.register_widget(child)
        except Exception:
            return False
        return False

    def _register_table(self, table: QTableView) -> None:
        if bool(table.property(_INSTALL_PROPERTY)):
            return
        table.setItemDelegate(NoCellFocusDelegate(table))
        table.setProperty(_INSTALL_PROPERTY, True)

    def dispose(self) -> None:
        self._enabled = False


def install_global_table_cell_focus_suppression(
    app: QApplication | None = None,
) -> TableCellFocusController | None:
    app = app or QApplication.instance()
    if app is None:
        return None
    existing = getattr(app, "_onion_table_cell_focus_controller", None)
    if existing is not None:
        return existing
    controller = TableCellFocusController(app)
    app._onion_table_cell_focus_controller = controller
    app.installEventFilter(controller)
    controller.scan_existing_widgets()
    return controller
