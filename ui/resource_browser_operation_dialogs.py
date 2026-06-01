from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
)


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


class OperationMonitorDialog(QDialog):
    def __init__(
        self,
        *,
        current: list[str],
        queued: list[str],
        history: list[str],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("操作队列")
        self.resize(680, 520)
        self.clear_queue_requested = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        tabs = QTabWidget(self)
        tabs.addTab(self._text_panel(current, "当前没有正在执行的文件操作。"), "正在执行")
        tabs.addTab(self._text_panel(queued, "等待队列为空。"), f"等待队列（{len(queued)}）")
        tabs.addTab(self._text_panel(history, "暂无文件操作记录。"), "最近操作")
        layout.addWidget(tabs, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("关闭")
        if queued:
            clear_button = QPushButton("清空等待队列", self)
            buttons.addButton(clear_button, QDialogButtonBox.ButtonRole.DestructiveRole)
            clear_button.clicked.connect(self._request_clear_queue)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _text_panel(self, lines: list[str], empty_text: str) -> QPlainTextEdit:
        panel = QPlainTextEdit(self)
        panel.setReadOnly(True)
        panel.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        panel.setPlainText("\n\n".join(lines) if lines else empty_text)
        return panel

    def _request_clear_queue(self) -> None:
        self.clear_queue_requested = True
        self.accept()
