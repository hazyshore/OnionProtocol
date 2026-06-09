from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ui.resource_browser_file_operation_worker import (
    CONFLICT_AUTO_RENAME,
    CONFLICT_OVERWRITE,
    CONFLICT_SKIP,
)
from ui.themes import theme_color


_OPERATION_MONITOR_STYLE = """
    QDialog#ResourceBrowserOperationMonitorDialog {
        background-color: #1e1f29;
        color: #f4f4f5;
        font-family: 'Microsoft YaHei';
    }
    QTabWidget#ResourceBrowserOperationTabs::pane {
        background-color: #1b1c24;
        border: 1px solid #343746;
        border-radius: 8px;
        top: -1px;
    }
    QTabWidget#ResourceBrowserOperationTabs QTabBar {
        background-color: transparent;
    }
    QTabWidget#ResourceBrowserOperationTabs QTabBar::tab {
        background-color: #242633;
        color: #aeb6c8;
        border: 1px solid #343746;
        border-bottom: none;
        border-top-left-radius: 7px;
        border-top-right-radius: 7px;
        min-height: 24px;
        padding: 6px 18px;
        margin-right: 4px;
        font-weight: 700;
    }
    QTabWidget#ResourceBrowserOperationTabs QTabBar::tab:selected {
        background-color: #343b4d;
        color: #f8fbff;
        border-color: #5d9cec;
    }
    QTabWidget#ResourceBrowserOperationTabs QTabBar::tab:hover:!selected {
        background-color: #2d3140;
        color: #f4f4f5;
    }
    QPlainTextEdit#ResourceBrowserOperationTextPanel,
    QTableWidget#ResourceBrowserOperationTable {
        background-color: #191a22;
        color: #edf1f7;
        border: 1px solid #323642;
        border-radius: 8px;
        selection-background-color: #3a4052;
        selection-color: #ffffff;
    }
    QPlainTextEdit#ResourceBrowserOperationTextPanel {
        padding: 10px;
        font-size: 13px;
    }
    QTableWidget#ResourceBrowserOperationTable {
        gridline-color: #323642;
        alternate-background-color: #20222c;
        font-size: 12px;
    }
    QTableWidget#ResourceBrowserOperationTable::item {
        padding: 6px 8px;
        border: none;
    }
    QTableWidget#ResourceBrowserOperationTable::item:selected {
        background-color: #343b4d;
        color: #ffffff;
    }
    QTableWidget#ResourceBrowserOperationTable QHeaderView::section {
        background-color: #242633;
        color: #dbe4f0;
        border: none;
        border-right: 1px solid #343746;
        border-bottom: 1px solid #343746;
        padding: 7px 8px;
        font-weight: 800;
    }
    QDialog#ResourceBrowserOperationMonitorDialog QTableCornerButton::section {
        background-color: #242633;
        border: none;
        border-right: 1px solid #343746;
        border-bottom: 1px solid #343746;
    }
"""


def _operation_monitor_theme_override(parent) -> str:
    theme = getattr(parent, "current_theme", None)
    if theme is None:
        theme = getattr(getattr(parent, "owner_window", None), "current_theme", None)
    if theme is None:
        return ""
    return f"""
    QPlainTextEdit#ResourceBrowserOperationTextPanel {{
        color: {theme_color(theme, "report_text")};
        selection-background-color: {theme_color(theme, "selection_bg")};
        selection-color: {theme_color(theme, "selection_text")};
    }}
    """


class BatchRenameOptionsDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("批量重命名")
        self.resize(520, 260)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.mode_combo = QComboBox(self)
        self.mode_combo.addItem("模板命名", "template")
        self.mode_combo.addItem("查找替换", "replace")
        self.mode_combo.addItem("添加前缀/后缀", "affix")
        self.mode_combo.addItem("大小写转换", "case")
        form.addRow("模式：", self.mode_combo)

        self.template_edit = QLineEdit("{stem}_{n}", self)
        form.addRow("模板：", self.template_edit)

        self.find_edit = QLineEdit(self)
        self.replace_edit = QLineEdit(self)
        form.addRow("查找：", self.find_edit)
        form.addRow("替换为：", self.replace_edit)

        self.prefix_edit = QLineEdit(self)
        self.suffix_edit = QLineEdit(self)
        form.addRow("前缀：", self.prefix_edit)
        form.addRow("后缀：", self.suffix_edit)

        self.case_combo = QComboBox(self)
        self.case_combo.addItem("转小写", "lower")
        self.case_combo.addItem("转大写", "upper")
        self.case_combo.addItem("首字母大写", "title")
        form.addRow("转换：", self.case_combo)

        counter_row = QWidget(self)
        counter_layout = QHBoxLayout(counter_row)
        counter_layout.setContentsMargins(0, 0, 0, 0)
        self.start_spin = QSpinBox(self)
        self.start_spin.setRange(0, 999999)
        self.start_spin.setValue(1)
        self.step_spin = QSpinBox(self)
        self.step_spin.setRange(1, 999999)
        self.step_spin.setValue(1)
        self.pad_spin = QSpinBox(self)
        self.pad_spin.setRange(0, 12)
        self.pad_spin.setValue(0)
        counter_layout.addWidget(QLabel("起始"))
        counter_layout.addWidget(self.start_spin)
        counter_layout.addWidget(QLabel("步长"))
        counter_layout.addWidget(self.step_spin)
        counter_layout.addWidget(QLabel("补零"))
        counter_layout.addWidget(self.pad_spin)
        form.addRow("序号：", counter_row)

        layout.addLayout(form)
        hint = QLabel("模板可用 {n}、{n:03}、{stem}、{name}。不输入扩展名时会保留原扩展名。")
        hint.setObjectName("ToolHintLabel")
        layout.addWidget(hint)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("预览")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def options(self) -> dict:
        return {
            "mode": self.mode_combo.currentData(),
            "template": self.template_edit.text(),
            "find": self.find_edit.text(),
            "replace": self.replace_edit.text(),
            "prefix": self.prefix_edit.text(),
            "suffix": self.suffix_edit.text(),
            "case": self.case_combo.currentData(),
            "start": self.start_spin.value(),
            "step": self.step_spin.value(),
            "pad": self.pad_spin.value(),
        }


class BulkRenamePreviewDialog(QDialog):
    def __init__(self, rename_pairs: list[tuple[Path, Path]], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("批量重命名预览")
        self.resize(760, 480)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        summary = QLabel(f"将重命名 {len(rename_pairs)} 个文件。")
        summary.setObjectName("ToolHintLabel")
        layout.addWidget(summary)

        table = QTableWidget(len(rename_pairs), 3, self)
        table.setHorizontalHeaderLabels(["原文件名", "新文件名", "文件夹"])
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setAlternatingRowColors(True)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)

        for row, (source, target) in enumerate(rename_pairs):
            values = [source.name, target.name, str(source.parent)]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                if column == 1:
                    item.setData(Qt.ItemDataRole.UserRole, str(target))
                table.setItem(row, column, item)
        layout.addWidget(table, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("开始重命名")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class ConflictPolicyDialog(QDialog):
    _POLICIES = [
        ("自动重命名", CONFLICT_AUTO_RENAME),
        ("跳过", CONFLICT_SKIP),
        ("覆盖", CONFLICT_OVERWRITE),
    ]

    def __init__(self, conflict_pairs: list[tuple[Path, Path, Path]], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("冲突处理")
        self.resize(820, 460)
        self._conflict_pairs = list(conflict_pairs)
        self._accepted = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        label = QLabel(f"发现 {len(conflict_pairs)} 个同名项目，可以逐项选择处理方式。")
        label.setObjectName("ToolHintLabel")
        layout.addWidget(label)

        self.table = QTableWidget(len(conflict_pairs), 4, self)
        self.table.setHorizontalHeaderLabels(["源项目", "目标已存在", "自动重命名预览", "处理"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        for row, (source, target, auto_target) in enumerate(conflict_pairs):
            for column, value in enumerate([source.name, str(target), auto_target.name]):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                self.table.setItem(row, column, item)
            combo = QComboBox(self.table)
            for label_text, policy in self._POLICIES:
                combo.addItem(label_text, policy)
            self.table.setCellWidget(row, 3, combo)
        layout.addWidget(self.table, 1)

        quick_row = QHBoxLayout()
        for text, policy in self._POLICIES:
            button = QPushButton(f"全部{text}", self)
            button.clicked.connect(lambda _checked=False, value=policy: self._set_all(value))
            quick_row.addWidget(button)
        quick_row.addStretch(1)
        layout.addLayout(quick_row)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("继续")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _set_all(self, policy: str) -> None:
        for row in range(self.table.rowCount()):
            combo = self.table.cellWidget(row, 3)
            if isinstance(combo, QComboBox):
                index = combo.findData(policy)
                if index >= 0:
                    combo.setCurrentIndex(index)

    def selected_policies(self) -> dict[str, str]:
        policies: dict[str, str] = {}
        for row, (source, _target, _auto_target) in enumerate(self._conflict_pairs):
            combo = self.table.cellWidget(row, 3)
            if isinstance(combo, QComboBox):
                policies[str(source)] = str(combo.currentData() or CONFLICT_AUTO_RENAME)
        return policies


class OperationMonitorDialog(QDialog):
    def __init__(
        self,
        *,
        current: list[str],
        queued: list[str],
        history: list[dict],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ResourceBrowserOperationMonitorDialog")
        self.setStyleSheet(f"{_OPERATION_MONITOR_STYLE}\n{_operation_monitor_theme_override(parent)}")
        self.setWindowTitle("操作队列")
        self.resize(760, 560)
        self.action: str = ""
        self.queue_index: int = -1
        self.history_index: int = -1

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        tabs = QTabWidget(self)
        tabs.setObjectName("ResourceBrowserOperationTabs")
        tabs.addTab(self._text_panel(current, "当前没有正在执行的文件操作。"), "正在执行")
        tabs.addTab(self._queue_panel(queued), f"等待队列（{len(queued)}）")
        tabs.addTab(self._history_panel(history), "最近操作")
        layout.addWidget(tabs, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("关闭")

        if current:
            cancel_button = QPushButton("取消当前操作", self)
            buttons.addButton(cancel_button, QDialogButtonBox.ButtonRole.DestructiveRole)
            cancel_button.clicked.connect(lambda: self._set_action("cancel_current"))
        if queued:
            remove_button = QPushButton("移除选中等待项", self)
            clear_button = QPushButton("清空等待队列", self)
            buttons.addButton(remove_button, QDialogButtonBox.ButtonRole.ActionRole)
            buttons.addButton(clear_button, QDialogButtonBox.ButtonRole.DestructiveRole)
            remove_button.clicked.connect(lambda: self._set_action("remove_queued"))
            clear_button.clicked.connect(lambda: self._set_action("clear_queue"))
        if history:
            undo_button = QPushButton("撤销选中记录", self)
            retry_button = QPushButton("重试失败项", self)
            copy_button = QPushButton("复制失败详情", self)
            export_button = QPushButton("导出失败详情", self)
            buttons.addButton(undo_button, QDialogButtonBox.ButtonRole.ActionRole)
            buttons.addButton(retry_button, QDialogButtonBox.ButtonRole.ActionRole)
            buttons.addButton(copy_button, QDialogButtonBox.ButtonRole.ActionRole)
            buttons.addButton(export_button, QDialogButtonBox.ButtonRole.ActionRole)
            undo_button.clicked.connect(lambda: self._set_action("undo_history"))
            retry_button.clicked.connect(lambda: self._set_action("retry_history"))
            copy_button.clicked.connect(lambda: self._set_action("copy_errors"))
            export_button.clicked.connect(lambda: self._set_action("export_errors"))

        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _text_panel(self, lines: list[str], empty_text: str) -> QPlainTextEdit:
        panel = QPlainTextEdit(self)
        panel.setObjectName("ResourceBrowserOperationTextPanel")
        panel.setReadOnly(True)
        panel.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        panel.setPlainText("\n\n".join(lines) if lines else empty_text)
        return panel

    def _queue_panel(self, queued: list[str]) -> QTableWidget:
        table = QTableWidget(len(queued), 1, self)
        table.setObjectName("ResourceBrowserOperationTable")
        self.queue_table = table
        table.setHorizontalHeaderLabels(["等待操作"])
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        table.verticalHeader().setVisible(False)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        for row, text in enumerate(queued):
            item = QTableWidgetItem(text)
            item.setToolTip(text)
            table.setItem(row, 0, item)
        if queued:
            table.selectRow(0)
        return table

    def _history_panel(self, history: list[dict]) -> QTableWidget:
        table = QTableWidget(len(history), 3, self)
        table.setObjectName("ResourceBrowserOperationTable")
        self.history_table = table
        table.setHorizontalHeaderLabels(["结果", "撤销", "详情"])
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        table.verticalHeader().setVisible(False)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        for row, item_data in enumerate(history):
            status = str(item_data.get("summary") or "")
            undo_label = str(item_data.get("undo_label") or "")
            details = str(item_data.get("details") or status)
            for column, value in enumerate([status, undo_label, details]):
                cell = QTableWidgetItem(value)
                cell.setToolTip(value)
                table.setItem(row, column, cell)
        if history:
            table.selectRow(len(history) - 1)
        return table

    def _selected_row(self, table_name: str) -> int:
        table = getattr(self, table_name, None)
        if not isinstance(table, QTableWidget):
            return -1
        rows = table.selectionModel().selectedRows() if table.selectionModel() else []
        return int(rows[0].row()) if rows else -1

    def _set_action(self, action: str) -> None:
        self.action = action
        self.queue_index = self._selected_row("queue_table")
        self.history_index = self._selected_row("history_table")
        self.accept()
