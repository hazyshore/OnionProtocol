# 卡片浏览器操作对话框：提供移动、复制、删除和重命名确认 UI。
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui.resource_browser_v2.browser.file_operation_worker import (
    CONFLICT_AUTO_RENAME,
    CONFLICT_OVERWRITE,
    CONFLICT_SKIP,
)
# 这个类块封装Batch重命名选项对话框，集中维护浏览器 UI 核心的状态和回调。
class BatchRenameOptionsDialog(QDialog):
    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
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

    # 这个函数块负责处理选项，服务浏览器网格、侧栏或详情的当前运行路径。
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


# 这个类块封装Bulk重命名Preview对话框，集中维护浏览器 UI 核心的状态和回调。
class BulkRenamePreviewDialog(QDialog):
    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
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


# 这个类块封装ConflictPolicy对话框，集中维护浏览器 UI 核心的状态和回调。
class ConflictPolicyDialog(QDialog):
    _POLICIES = [
        ("自动重命名", CONFLICT_AUTO_RENAME),
        ("跳过", CONFLICT_SKIP),
        ("覆盖", CONFLICT_OVERWRITE),
    ]

    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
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

    # 这个函数块负责设置all状态，确保相关控件和缓存同步变化。
    def _set_all(self, policy: str) -> None:
        for row in range(self.table.rowCount()):
            combo = self.table.cellWidget(row, 3)
            if isinstance(combo, QComboBox):
                index = combo.findData(policy)
                if index >= 0:
                    combo.setCurrentIndex(index)

    # 这个函数块负责处理已选policies，服务浏览器网格、侧栏或详情的当前运行路径。
    def selected_policies(self) -> dict[str, str]:
        policies: dict[str, str] = {}
        for row, (source, _target, _auto_target) in enumerate(self._conflict_pairs):
            combo = self.table.cellWidget(row, 3)
            if isinstance(combo, QComboBox):
                policies[str(source)] = str(combo.currentData() or CONFLICT_AUTO_RENAME)
        return policies
