import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QFrame, QTableWidget

from ui.rounded_tables import RoundedTableFrame, RoundedTableView, wrap_table
from ui.styles import get_dark_stylesheet


_app = QApplication.instance() or QApplication([])


def test_rounded_table_shell_insets_a_frameless_clipped_table():
    frame = RoundedTableFrame()
    table = RoundedTableView(frame)
    frame.addWidget(table)
    frame.resize(480, 240)
    frame.show()
    _app.processEvents()

    margins = frame.content_layout.contentsMargins()
    assert (margins.left(), margins.top(), margins.right(), margins.bottom()) == (
        1,
        1,
        1,
        1,
    )
    assert table.frameShape() == QFrame.Shape.NoFrame
    assert not table.mask().isEmpty()
    # The outer frame remains unmasked so its stylesheet border keeps smooth,
    # anti-aliased edges; only the inset contents use the integer mask.
    assert frame.mask().isEmpty()


def test_rounded_table_shell_has_shared_theme_rules():
    stylesheet = get_dark_stylesheet()

    assert "QFrame#RoundedTableFrame" in stylesheet
    assert "QFrame#RoundedTableFrame QTableView::viewport" in stylesheet
    assert "QFrame#RoundedTableFrame QHeaderView::section:first" in stylesheet


def test_wrap_table_upgrades_existing_table_widgets():
    table = QTableWidget(3, 2)
    frame = wrap_table(table)
    frame.resize(420, 180)
    frame.show()
    _app.processEvents()

    assert table.parentWidget() is frame
    assert table.frameShape() == QFrame.Shape.NoFrame
    assert not table.mask().isEmpty()
