from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt

from app.i18n import tr
from core.koi_loader.plugin_manager import PluginFileRecord


def plugin_kind_text(record: PluginFileRecord) -> str:
    """Return a clearer label for managed DLLs without a plugin declaration."""
    if record.kind == "managed_unknown":
        key = "plugin.kind.plugin_library" if record.reverse_dependencies else "plugin.kind.other_managed"
        return tr(key)
    return tr(f"plugin.kind.{record.kind}")


def plugin_dependency_text(record: PluginFileRecord) -> str:
    """Describe dependency state and name known consumers where possible."""
    dependency = tr("plugin.dependency.ok")
    if record.process_mismatch:
        dependency = tr("plugin.detail.process_mismatch")
    elif record.missing_hard_dependencies:
        dependency = tr("plugin.dependency.missing", value1=len(record.missing_hard_dependencies))
    elif record.duplicate_guids:
        dependency = tr("plugin.dependency.duplicate", value1=len(record.duplicate_guids))
    elif record.reverse_dependencies:
        names = ", ".join(record.reverse_dependencies[:3])
        if len(record.reverse_dependencies) > 3:
            names += tr("plugin.dependency.more", value1=len(record.reverse_dependencies) - 3)
        dependency = tr("plugin.dependency.used_by_names", value1=names)
    return dependency


class PluginFileTableModel(QAbstractTableModel):
    columns = (
        "plugin.enabled", "plugin.type", "plugin.name", "plugin.guid", "plugin.version",
        "plugin.compatibility", "plugin.load_status", "plugin.file", "plugin.dependency", "plugin.path",
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        self.records: list[PluginFileRecord] = []

    def set_records(self, records: list[PluginFileRecord]) -> None:
        self.beginResetModel()
        self.records = list(records or [])
        self.endResetModel()

    def record_at(self, row: int) -> PluginFileRecord | None:
        return self.records[row] if 0 <= row < len(self.records) else None

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.records)

    def columnCount(self, parent=QModelIndex()):
        return len(self.columns)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return tr(self.columns[section])
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        record = self.record_at(index.row())
        if record is None:
            return None
        if role == Qt.ItemDataRole.UserRole:
            return record
        if role == Qt.ItemDataRole.ToolTipRole:
            return record.error or record.path
        if role == Qt.ItemDataRole.TextAlignmentRole and index.column() == 0:
            return Qt.AlignmentFlag.AlignCenter
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        values = (
            "",
            plugin_kind_text(record), record.primary_name, record.primary_guid or "-",
            record.primary_version or "-", tr(f"plugin.compatibility.{record.compatibility_status}"),
            tr(f"plugin.load_status.{record.load_status}"), record.file_name,
            plugin_dependency_text(record), record.relative_path,
        )
        return values[index.column()]


class PluginRequirementTableModel(QAbstractTableModel):
    columns = ("plugin.requirement.guid", "plugin.requirement.kind", "plugin.requirement.status", "plugin.requirement.cards")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows: list[dict[str, object]] = []

    def set_rows(self, rows: list[dict[str, object]]) -> None:
        self.beginResetModel()
        self.rows = list(rows or [])
        self.endResetModel()

    def row_at(self, row: int) -> dict[str, object] | None:
        return self.rows[row] if 0 <= row < len(self.rows) else None

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return len(self.columns)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return tr(self.columns[section])
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        row = self.row_at(index.row())
        if row is None:
            return None
        if role == Qt.ItemDataRole.UserRole:
            return row
        if role == Qt.ItemDataRole.ToolTipRole:
            return "\n".join(str(value) for value in row.get("cards", []) or [])
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        values = (row.get("guid", ""), tr(f"plugin.requirement.kind.{row.get('kind', 'explicit')}"), tr(f"plugin.requirement.status.{row.get('status', 'unscanned')}"), len(row.get("cards", []) or []))
        return values[index.column()]
