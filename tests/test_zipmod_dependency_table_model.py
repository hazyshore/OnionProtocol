from types import SimpleNamespace

from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtWidgets import QApplication, QTableView

from ui.mod_completion.dependency_table import (
    MOD_USAGE_ROW_ID_ROLE,
    ModUsageTableModel,
    _mod_usage_rows_for_current_scope,
)


_app = QApplication.instance() or QApplication([])


def test_mod_usage_model_handles_large_result_without_widget_items():
    rows = [
        {
            "_usage_row_id": str(index),
            "card": f"card-{index}",
            "game": "KK",
            "guid": f"com.example.{index}",
            "mod_name": "",
            "local_status": "not_found",
            "cloud_status": "unchecked",
        }
        for index in range(100_000)
    ]
    model = ModUsageTableModel(["卡片", "游戏", "GUID", "Mod", "本地", "云端"])

    model.set_rows(rows)

    assert model.rowCount() == 100_000
    assert model.index(99_999, 0).data() == "card-99999"
    assert model.index(99_999, 0).data(MOD_USAGE_ROW_ID_ROLE) == "99999"


def test_mod_usage_selection_scope_uses_selected_model_rows():
    rows = [
        {"_usage_row_id": "a", "card": "A"},
        {"_usage_row_id": "b", "card": "B"},
    ]
    table = QTableView()
    model = ModUsageTableModel(["卡片"], table)
    model.set_rows(rows)
    table.setModel(model)
    table.selectionModel().select(
        model.index(1, 0),
        QItemSelectionModel.SelectionFlag.Select
        | QItemSelectionModel.SelectionFlag.Rows,
    )
    harness = SimpleNamespace(
        koi_zipmod_mod_usage_table=table,
        koi_zipmod_mod_usage_rows=rows,
    )

    scoped, has_selection = _mod_usage_rows_for_current_scope(harness)

    assert has_selection is True
    assert scoped == [rows[1]]
    assert model.data(model.index(1, 0), Qt.ItemDataRole.DisplayRole) == "B"


def test_mod_usage_explicit_all_scope_ignores_table_selection():
    rows = [
        {"_usage_row_id": "a", "card": "A"},
        {"_usage_row_id": "b", "card": "B"},
    ]
    table = QTableView()
    model = ModUsageTableModel(["卡片"], table)
    model.set_rows(rows)
    table.setModel(model)
    table.selectRow(1)
    harness = SimpleNamespace(
        koi_zipmod_mod_usage_table=table,
        koi_zipmod_mod_usage_rows=rows,
        koi_zipmod_mod_usage_scope_mode="all",
    )

    scoped, has_selection = _mod_usage_rows_for_current_scope(harness)

    assert scoped == rows
    assert has_selection is False


def test_mod_usage_explicit_selected_scope_requires_selection():
    rows = [{"_usage_row_id": "a", "card": "A"}]
    table = QTableView()
    model = ModUsageTableModel(["卡片"], table)
    model.set_rows(rows)
    table.setModel(model)
    harness = SimpleNamespace(
        koi_zipmod_mod_usage_table=table,
        koi_zipmod_mod_usage_rows=rows,
        koi_zipmod_mod_usage_scope_mode="selected",
    )

    scoped, has_selection = _mod_usage_rows_for_current_scope(harness)

    assert scoped == []
    assert has_selection is True
