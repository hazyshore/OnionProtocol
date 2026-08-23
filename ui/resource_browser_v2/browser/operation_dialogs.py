# 卡片浏览器操作对话框：提供移动、复制、删除和重命名确认 UI。
from __future__ import annotations


from app.i18n import tr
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
    QTextEdit,
    QVBoxLayout,
    QWidget,
)
from ui.resource_browser_v2.browser.file_operation_worker import (
    CONFLICT_AUTO_RENAME,
    CONFLICT_OVERWRITE,
    CONFLICT_SKIP,
)
from ui.rounded_tables import wrap_table


class DependencyReportDialog(QDialog):
    """Show the complete dependency report for one card."""

    def __init__(self, title: str, report_text: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(820, 620)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        report = QTextEdit(self)
        report.setReadOnly(True)
        report.setAcceptRichText(False)
        report.setLineWrapMode(QTextEdit.LineWrapMode.NoWrap)
        report.setPlainText(str(report_text or ""))
        report.setMinimumWidth(720)
        layout.addWidget(report, 1)
        self.report_view = report

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText(tr("card_browser.dependency_dialog.close"))
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


# 这个类块封装Batch重命名选项对话框，集中维护浏览器 UI 核心的状态和回调。
class BatchRenameOptionsDialog(QDialog):
    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("card_browser.show_card_context_menu.text_ee0e3d62a1"))
        self.resize(520, 260)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.mode_combo = QComboBox(self)
        self.mode_combo.addItem(tr("card_browser.init.text_0e82727f11"), "template")
        self.mode_combo.addItem(tr("card_browser.init.text_65ff74a61c"), "replace")
        self.mode_combo.addItem(tr("card_browser.init.text_e27ea5418a"), "affix")
        self.mode_combo.addItem(tr("card_browser.init.text_4e8c138cac"), "case")
        form.addRow(tr("card_browser.init.text_04dc94e115"), self.mode_combo)

        self.template_edit = QLineEdit("{stem}_{n}", self)
        form.addRow(tr("card_browser.init.text_0e82715c23"), self.template_edit)

        self.find_edit = QLineEdit(self)
        self.replace_edit = QLineEdit(self)
        form.addRow(tr("card_browser.init.text_a59e1c3ee2"), self.find_edit)
        form.addRow(tr("card_browser.init.text_5611c4660e"), self.replace_edit)

        self.prefix_edit = QLineEdit(self)
        self.suffix_edit = QLineEdit(self)
        form.addRow(tr("card_browser.init.text_6cf25760b7"), self.prefix_edit)
        form.addRow(tr("card_browser.init.text_c1df1fd14e"), self.suffix_edit)

        self.case_combo = QComboBox(self)
        self.case_combo.addItem(tr("card_browser.init.text_72e0f875d3"), "lower")
        self.case_combo.addItem(tr("card_browser.init.text_70f90ca00b"), "upper")
        self.case_combo.addItem(tr("card_browser.init.text_1045a427de"), "title")
        form.addRow(tr("card_browser.init.text_3cd83297eb"), self.case_combo)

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
        counter_layout.addWidget(QLabel(tr("card_browser.init.text_8a03f08a77")))
        counter_layout.addWidget(self.start_spin)
        counter_layout.addWidget(QLabel(tr("card_browser.init.text_ac69f5962f")))
        counter_layout.addWidget(self.step_spin)
        counter_layout.addWidget(QLabel(tr("card_browser.init.text_e8768e1e52")))
        counter_layout.addWidget(self.pad_spin)
        form.addRow(tr("card_browser.init.text_10040f132e"), counter_row)

        layout.addLayout(form)
        hint = QLabel(tr("card_browser.init.text_f538da8844"))
        hint.setObjectName("ToolHintLabel")
        layout.addWidget(hint)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("card_browser.init.text_de61aa8e1c"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("card_browser.folder_ops.start_file_operation_to_folder.text_4d0b4688c7"))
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
        self.setWindowTitle(tr("card_browser.init.text_5820e37512"))
        self.resize(760, 480)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        summary = QLabel(tr("card_browser.init.text_49986d54ac", value1=len(rename_pairs)))
        summary.setObjectName("ToolHintLabel")
        layout.addWidget(summary)

        table = QTableWidget(len(rename_pairs), 3, self)
        table.setHorizontalHeaderLabels([tr("card_browser.init.text_21d6754df0"), tr("card_browser.init.text_4584cd2cf1"), tr("card_browser.show_folder_detail.text_46ecac2910")])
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
        self.table_frame = wrap_table(table, self)
        layout.addWidget(self.table_frame, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("card_browser.init.text_5355e77349"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("card_browser.folder_ops.start_file_operation_to_folder.text_4d0b4688c7"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


# 这个类块封装ConflictPolicy对话框，集中维护浏览器 UI 核心的状态和回调。
class ConflictPolicyDialog(QDialog):
    _POLICIES = [
        (tr("card_browser.conflictpolicydialog.text_6046a5e14a"), CONFLICT_AUTO_RENAME),
        (tr("card_browser.conflictpolicydialog.text_31a98593f1"), CONFLICT_SKIP),
        (tr("card_browser.conflictpolicydialog.text_a26056298a"), CONFLICT_OVERWRITE),
    ]

    # 这个函数块负责初始化对象状态、依赖引用和后续回调需要的默认值。
    def __init__(self, conflict_pairs: list[tuple[Path, Path, Path]], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("card_browser.init.text_4aeeacc808"))
        self.resize(820, 460)
        self._conflict_pairs = list(conflict_pairs)
        self._accepted = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        label = QLabel(tr("card_browser.init.text_4f546ae775", value1=len(conflict_pairs)))
        label.setObjectName("ToolHintLabel")
        layout.addWidget(label)

        self.table = QTableWidget(len(conflict_pairs), 4, self)
        self.table.setHorizontalHeaderLabels([tr("card_browser.init.text_11694ce5fe"), tr("card_browser.init.text_4be99beaf0"), tr("card_browser.init.text_23e390af5b"), tr("card_browser.init.text_9263e46a01")])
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
        self.table_frame = wrap_table(self.table, self)
        layout.addWidget(self.table_frame, 1)

        quick_row = QHBoxLayout()
        for text, policy in self._POLICIES:
            button = QPushButton(tr("card_browser.init.text_b11cf3f26c", value1=text), self)
            button.clicked.connect(lambda _checked=False, value=policy: self._set_all(value))
            quick_row.addWidget(button)
        quick_row.addStretch(1)
        layout.addLayout(quick_row)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("card_browser.init.text_1fc1afc5c5"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("card_browser.folder_ops.start_file_operation_to_folder.text_4d0b4688c7"))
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
