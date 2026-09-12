from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt

from app.i18n import tr
from core.koi_loader.mod_updater import ModUpdateItem, ModUpdateTask


def _is_checked_state(value) -> bool:
    """Accept both PySide's CheckState enum and legacy integer role values."""
    if value == Qt.CheckState.Checked:
        return True
    raw_value = getattr(value, "value", value)
    checked_value = getattr(Qt.CheckState.Checked, "value", Qt.CheckState.Checked)
    try:
        return int(raw_value) == int(checked_value)
    except (TypeError, ValueError):
        return False


def _size(value: int) -> str:
    value = max(0, int(value or 0))
    units = ("B", "KB", "MB", "GB")
    number = float(value)
    unit = 0
    while number >= 1024 and unit < len(units) - 1:
        number /= 1024
        unit += 1
    return f"{number:.1f} {units[unit]}" if unit else f"{value} B"


class ModUpdateTaskModel(QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.tasks: list[ModUpdateTask] = []
        self.only_changed = False

    def set_tasks(self, tasks: list[ModUpdateTask]):
        self.beginResetModel()
        self.tasks = list(tasks or [])
        self.endResetModel()

    def visible_tasks(self) -> list[ModUpdateTask]:
        if not self.only_changed:
            return self.tasks
        return [task for task in self.tasks if task.changed_items]

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.visible_tasks())

    def columnCount(self, parent=QModelIndex()):
        return 9

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role != Qt.ItemDataRole.DisplayRole or orientation != Qt.Orientation.Horizontal:
            return None
        return [tr("modupgrade.column.select"), tr("modupgrade.column.name"), tr("modupgrade.simple.column.path"), tr("modupgrade.simple.column.source"), tr("modupgrade.simple.column.new"), tr("modupgrade.simple.column.update"), tr("modupgrade.simple.column.extra"), tr("modupgrade.simple.column.download"), tr("modupgrade.column.status")][section]

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or index.row() >= len(self.visible_tasks()):
            return None
        task = self.visible_tasks()[index.row()]
        if index.column() == 0 and role == Qt.ItemDataRole.CheckStateRole:
            return Qt.CheckState.Checked if task.selected else Qt.CheckState.Unchecked
        if role == Qt.ItemDataRole.ToolTipRole:
            return task.error or task.manifest.client_path
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        status_text_key = {
            "ready": "modupgrade.simple.status.has_changes",
            "error": "modupgrade.status.error_task",
        }.get(str(task.status or "").casefold())
        status = tr(status_text_key) if status_text_key else (str(task.status or "-") or "-")
        source = tr("modupgrade.source_mirror") if task.manifest.source_label == "mirror" else tr("modupgrade.source_official")
        values = ["", task.manifest.name, task.manifest.client_path, source, task.new_count, task.update_count, task.extra_count, _size(task.download_size), status]
        return values[index.column()]

    def flags(self, index):
        flags = super().flags(index)
        if index.isValid() and index.column() == 0:
            task = self.visible_tasks()[index.row()]
            if task.status != "error" and (not task.items or any(item.is_download and item.safe for item in task.items)):
                flags |= Qt.ItemFlag.ItemIsUserCheckable
        return flags

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if not index.isValid() or index.column() != 0 or role != Qt.ItemDataRole.CheckStateRole:
            return False
        task = self.visible_tasks()[index.row()]
        checked = _is_checked_state(value)
        task.selected = checked and (not task.items or any(item.is_download and item.safe for item in task.items))
        for item in task.items:
            if item.is_download:
                item.selected = bool(checked and item.safe)
        self.dataChanged.emit(index, index, [Qt.ItemDataRole.CheckStateRole, Qt.ItemDataRole.DisplayRole])
        return True


class ModUpdateFileModel(QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.items: list[ModUpdateItem] = []

    def set_task(self, task: ModUpdateTask | None):
        self.beginResetModel()
        self.items = list(task.items if task else [])
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.items)

    def columnCount(self, parent=QModelIndex()):
        return 8

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role != Qt.ItemDataRole.DisplayRole or orientation != Qt.Orientation.Horizontal:
            return None
        return [tr("modupgrade.column.select"), tr("modupgrade.simple.column.relative"), tr("modupgrade.column.local_size"), tr("modupgrade.column.remote_size"), "Local time", "Remote time", tr("modupgrade.simple.column.action"), tr("modupgrade.simple.column.verify")][section]

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or index.row() >= len(self.items):
            return None
        item = self.items[index.row()]
        if index.column() == 0 and role == Qt.ItemDataRole.CheckStateRole:
            return Qt.CheckState.Checked if item.selected else Qt.CheckState.Unchecked
        if role == Qt.ItemDataRole.ToolTipRole:
            return item.reason or item.target_path
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        action = {"new": tr("modupgrade.simple.status.new"), "update": tr("modupgrade.simple.status.update"), "extra": tr("modupgrade.simple.status.extra"), "same": tr("modupgrade.status.same")}.get(item.action, item.action)
        from datetime import datetime
        local_time = datetime.fromtimestamp(item.local_mtime).strftime("%Y-%m-%d %H:%M") if item.local_mtime else "-"
        remote_time = datetime.fromtimestamp(item.remote_mtime).strftime("%Y-%m-%d %H:%M") if item.remote_mtime else "-"
        values = ["", item.relative_path, _size(item.local_size), _size(item.remote_size), local_time, remote_time, action, item.verify_method or "-"]
        return values[index.column()]

    def flags(self, index):
        flags = super().flags(index)
        if index.isValid() and index.column() == 0:
            item = self.items[index.row()]
            # All safe update files can be selected individually.  Extra files
            # retain their existing opt-in behaviour, while unsafe entries stay
            # read-only and therefore cannot bypass the safety checks.
            if item.action == "extra" or (item.is_download and item.safe):
                flags |= Qt.ItemFlag.ItemIsUserCheckable
        return flags

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if not index.isValid() or index.column() != 0 or role != Qt.ItemDataRole.CheckStateRole:
            return False
        item = self.items[index.row()]
        if item.action != "extra" and not (item.is_download and item.safe):
            return False
        item.selected = _is_checked_state(value)
        self.dataChanged.emit(index, index, [Qt.ItemDataRole.CheckStateRole])
        return True
