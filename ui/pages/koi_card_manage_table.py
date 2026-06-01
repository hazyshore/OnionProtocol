from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtWidgets import QTableWidget, QTableWidgetItem

from ui.pages.koi_card_manage_preview import clear_manage_preview


_COLUMNS = [
    "文件名",
    "类型",
    "名称",
    "昵称",
    "性格",
    "依赖",
    "缺失",
    "可补",
    "未找到",
    "状态",
]

_FILE_COLUMN = 0
_PERSONALITY_COLUMN = 4
_DEPENDENCY_COLUMNS = {5, 6, 7, 8}
_STATUS_COLUMN = 9
_COMPACT_DEPENDENCY_COLUMN_WIDTH = 40
_FILE_COLUMN_WIDTH = 210
_TYPE_COLUMN_WIDTH = 60
_NAME_COLUMN_WIDTH = 90
_NICKNAME_COLUMN_WIDTH = 90
_PERSONALITY_COLUMN_WIDTH = 72
_STATUS_COLUMN_WIDTH = 80
_DEFAULT_ROW_HEIGHT = 30
_TYPE_LABELS = {
    "character": "角色卡",
    "coordinate": "服装卡",
    "scene": "场景卡",
    "png": "PNG",
    "unknown": "未知",
    "error": "错误",
}


def _type_label_for_item(item) -> str:
    file_type = str(getattr(item, "file_type", "") or "")
    base = _TYPE_LABELS.get(file_type, file_type or "未知")
    game = str(getattr(item, "game", "") or "").strip().lower()
    if game not in {"kk", "kks"}:
        return base
    prefix = game.upper()
    if file_type == "character":
        return f"{prefix}角色卡"
    if file_type == "coordinate":
        return f"{prefix}服装卡"
    if file_type == "scene":
        return f"{prefix}场景卡"
    return base

def _item_visible(self, item) -> bool:
    combo = getattr(self, "koi_manage_filter_combo", None)
    mode = str(combo.currentData() if combo else "all")

    # 先应用类型 / 依赖状态筛选，再叠加搜索框。
    # 旧逻辑在 “全部 / 角色卡 / 服装卡 / 缺失 Mod”等模式下提前 return，
    # 导致搜索文件名输入框基本没有机会生效。
    if mode == "all":
        visible = True
    elif mode in {"character", "coordinate", "scene"}:
        visible = item.file_type == mode
    elif mode == "missing":
        visible = item.missing_count > 0
    elif mode == "available":
        visible = item.available_count > 0
    elif mode == "not_found":
        visible = item.not_found_count > 0
    else:
        visible = True

    if not visible:
        return False

    line = getattr(self, "koi_manage_search_line", None)
    search = line.text().strip().lower() if line is not None else ""
    if not search:
        return True

    haystack = " ".join([
        item.file_name or "",
        item.name or "",
        item.nickname or "",
        getattr(item, "personality", "") or getattr(item, "personality_name", "") or "",
        item.label or "",
        item.path or "",
        item.status or "",
        _type_label_for_item(item) or "",
    ]).lower()
    return search in haystack



def _item_dependency_checked(item) -> bool:
    if not getattr(item, "is_card", False):
        return False
    return str(getattr(item, "status", "") or "") in {"缺失", "依赖完整", "无依赖线索"}


def _dependency_table_values(item) -> tuple[str, str, str, str, str]:
    if _item_dependency_checked(item):
        return (
            str(item.required_count),
            str(item.missing_count),
            str(item.available_count),
            str(item.not_found_count),
            item.status,
        )
    if getattr(item, "is_card", False):
        return "N/A", "N/A", "N/A", "N/A", "未检查"
    return "-", "-", "-", "-", item.status


def _update_manage_selection_summary(self) -> None:
    count = len(_selected_table_card_paths(self))
    label = getattr(self, "koi_manage_selection_count_label", None)
    if label is not None:
        label.setText(f"已选择 {count} 张")
    for button in list(getattr(self, "koi_manage_selection_required_buttons", []) or []):
        try:
            button.setEnabled(count > 0)
        except RuntimeError:
            pass


def _path_match_key(path: str | Path) -> str:
    return str(path or "").replace("\\", "/").rstrip("/").lower()


def populate_card_table(self, report):
    table = getattr(self, "koi_manage_table", None)
    if table is None:
        return
    selected_paths = {_path_match_key(path) for path in _selected_table_card_paths(self)}
    current_path = _path_match_key(_selected_card_path(self))
    table.setSortingEnabled(False)
    table.setRowCount(0)
    # 新一轮表格刷新后，旧路径缩略图可能已经失效。
    if hasattr(self, "koi_manage_preview_cache"):
        self.koi_manage_preview_cache.clear()
    if report is None:
        clear_manage_preview(self)
        button = getattr(self, "koi_manage_send_scene_button", None)
        if button is not None:
            button.setEnabled(False)
        _update_manage_selection_summary(self)
        return
    for item in report.items:
        if not _item_visible(self, item):
            continue
        row = table.rowCount()
        table.insertRow(row)
        required_text, missing_text, available_text, not_found_text, status_text = _dependency_table_values(item)

        values = [
            item.file_name,
            _type_label_for_item(item),
            item.name or "-",
            item.nickname or "-",
            getattr(item, "personality", "") or getattr(item, "personality_name", "") or "-",
            required_text,
            missing_text,
            available_text,
            not_found_text,
            status_text,
        ]
        for offset, value in enumerate(values, start=_FILE_COLUMN):
            cell = QTableWidgetItem(str(value))
            cell.setToolTip(item.path if offset == _FILE_COLUMN else str(value))
            if offset == _FILE_COLUMN:
                cell.setData(Qt.ItemDataRole.UserRole, item.path)
            if offset in _DEPENDENCY_COLUMNS:
                cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            table.setItem(row, offset, cell)
    for r in range(table.rowCount()):
        table.setRowHeight(r, _DEFAULT_ROW_HEIGHT)
    table.setSortingEnabled(True)
    if table.rowCount():
        selection = table.selectionModel()
        rows_to_select: list[int] = []
        for row in range(table.rowCount()):
            row_key = _path_match_key(_row_card_path(table, row))
            if row_key and (row_key in selected_paths or (not selected_paths and row_key == current_path)):
                rows_to_select.append(row)
        if selection is not None and rows_to_select:
            for row in rows_to_select:
                index = table.model().index(row, _FILE_COLUMN)
                selection.select(index, QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
            table.setCurrentCell(rows_to_select[-1], _FILE_COLUMN)
        else:
            table.selectRow(0)
    else:
        clear_manage_preview(self)
        button = getattr(self, "koi_manage_send_scene_button", None)
        if button is not None:
            button.setEnabled(False)
        _update_manage_selection_summary(self)

def _selected_card_path(self) -> str:
    external = getattr(self, "_koi_manage_external_selected_paths", None)
    if isinstance(external, (list, tuple)) and external:
        return str(external[-1] or "").strip()
    table = getattr(self, "koi_manage_table", None)
    if table is None or table.currentRow() < 0:
        return ""
    item = table.item(table.currentRow(), _FILE_COLUMN)
    return str(item.data(Qt.ItemDataRole.UserRole) or "") if item else ""


def _row_card_path(table: QTableWidget, row: int) -> str:
    if table is None or row < 0 or row >= table.rowCount():
        return ""
    item = table.item(row, _FILE_COLUMN)
    return str(item.data(Qt.ItemDataRole.UserRole) or "") if item else ""


def _selected_table_card_paths(self) -> list[str]:
    table = getattr(self, "koi_manage_table", None)
    if table is None:
        return []
    rows: list[int] = []
    selection = table.selectionModel()
    if selection is not None:
        rows = sorted({index.row() for index in selection.selectedRows()})
    paths: list[str] = []
    seen: set[str] = set()
    for row in rows:
        path = _row_card_path(table, row)
        key = _path_match_key(path)
        if path and key not in seen:
            seen.add(key)
            paths.append(path)
    return paths


def _mod_check_target_paths(self) -> list[str]:
    external = getattr(self, "_koi_manage_external_selected_paths", None)
    if isinstance(external, (list, tuple)):
        paths: list[str] = []
        seen: set[str] = set()
        for raw in external:
            path = str(raw or "").strip()
            key = _path_match_key(path)
            if path and key not in seen:
                seen.add(key)
                paths.append(path)
        return paths
    return _selected_table_card_paths(self)


def update_row_dependency_counts_by_path(self, path: str | Path, report):
    table = getattr(self, "koi_manage_table", None)
    if table is None:
        return
    target = _path_match_key(path)
    for row in range(table.rowCount()):
        row_path = _row_card_path(table, row)
        if _path_match_key(row_path) == target:
            update_row_dependency_counts(self, row, report)
            return


def update_selected_row_dependency_counts(self, report):
    table = getattr(self, "koi_manage_table", None)
    if table is None or table.currentRow() < 0:
        return
    update_row_dependency_counts(self, table.currentRow(), report)


def update_row_dependency_counts(self, row: int, report):
    table = getattr(self, "koi_manage_table", None)
    if table is None or row < 0 or row >= table.rowCount():
        return
    values = {
        5: len(report.required),
        6: len(report.missing),
        7: len(report.available),
        8: len(report.not_found),
        _STATUS_COLUMN: "缺失" if report.missing else ("依赖完整" if report.required else "无依赖线索"),
    }
    for col, value in values.items():
        item = table.item(row, col)
        if item is None:
            item = QTableWidgetItem()
            table.setItem(row, col, item)
        item.setText(str(value))
        if col in _DEPENDENCY_COLUMNS:
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

