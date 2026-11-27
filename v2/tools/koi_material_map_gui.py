from __future__ import annotations

import sys
import traceback
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

try:
    from PySide6.QtCore import QThread, QUrl, Signal
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import (
        QApplication,
        QCheckBox,
        QFileDialog,
        QGridLayout,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QMainWindow,
        QMessageBox,
        QPushButton,
        QPlainTextEdit,
        QVBoxLayout,
        QWidget,
    )
except Exception as exc:  # pragma: no cover - GUI dependency guard
    print(f"PySide6 is required to run this GUI: {exc}", file=sys.stderr)
    raise

from core.koi_loader.clothes_component_analyzer import analyze_clothes_component_directory, save_clothes_component_report
from core.koi_loader.preview_material_map import build_preview_material_map, save_preview_material_map


class MaterialMapWorker(QThread):
    log = Signal(str)
    done = Signal(bool, str)

    def __init__(
        self,
        source_dir: Path,
        xml_index: Path | None,
        dump_dir: Path | None,
        report_output: Path,
        map_output: Path,
    ) -> None:
        super().__init__()
        self.source_dir = source_dir
        self.xml_index = xml_index
        self.dump_dir = dump_dir
        self.report_output = report_output
        self.map_output = map_output

    def run(self) -> None:
        try:
            self.log.emit(f"分析目录：{self.source_dir}")
            if self.xml_index:
                self.log.emit(f"使用 XML 索引：{self.xml_index}")
            if self.dump_dir:
                self.log.emit(f"使用 dump 目录：{self.dump_dir}")

            report = analyze_clothes_component_directory(
                self.source_dir,
                xml_index=self.xml_index,
                dump_dir=self.dump_dir,
            )
            report_path = save_clothes_component_report(report, self.report_output)
            self.log.emit(
                "组件报告完成："
                f"{report_path} | clothes={report.cha_clothes_count}, "
                f"renderers={len(report.dump_skinned_renderers)}, materials={len(report.dump_materials)}"
            )

            material_map = build_preview_material_map(report_path)
            map_path = save_preview_material_map(material_map, self.map_output)
            self.log.emit(
                "材质映射完成："
                f"{map_path} | entries={material_map.entry_count}, "
                f"high={material_map.high_confidence_count}, "
                f"medium={material_map.medium_confidence_count}, low={material_map.low_confidence_count}"
            )
            self.done.emit(True, f"完成：{map_path}")
        except Exception as exc:
            self.log.emit(traceback.format_exc())
            self.done.emit(False, str(exc))


class MaterialMapWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.worker: MaterialMapWorker | None = None
        self.setWindowTitle("OnionProtocol 材质映射一键生成")
        self.resize(820, 560)

        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)

        hint = QLabel("选择一个已解包的 chara 部件目录，工具会连续生成组件分析报告和 preview_material_map.json。")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        form = QGridLayout()
        layout.addLayout(form)

        self.source_edit = QLineEdit()
        self.source_edit.setPlaceholderText("例如：C:\\...\\ExampleProject\\co_top_00")
        self.xml_edit = QLineEdit(str(PROJECT_ROOT / "chara.xml") if (PROJECT_ROOT / "chara.xml").exists() else "")
        self.xml_edit.setPlaceholderText("可选，例如：chara.xml")
        self.dump_edit = QLineEdit()
        self.dump_edit.setPlaceholderText("可选，例如：co_top_00 dump")
        self.report_edit = QLineEdit()
        self.map_edit = QLineEdit()

        self.auto_output_check = QCheckBox("按目录名自动填写输出文件")
        self.auto_output_check.setChecked(True)
        self.auto_output_check.stateChanged.connect(self.refresh_outputs)
        self.source_edit.textChanged.connect(self.refresh_outputs)

        self._add_path_row(form, 0, "解包目录", self.source_edit, self.pick_source_dir)
        self._add_path_row(form, 1, "chara.xml", self.xml_edit, self.pick_xml_file)
        self._add_path_row(form, 2, "dump 目录", self.dump_edit, self.pick_dump_dir)
        self._add_path_row(form, 3, "分析报告", self.report_edit, self.pick_report_output)
        self._add_path_row(form, 4, "材质映射", self.map_edit, self.pick_map_output)
        form.addWidget(self.auto_output_check, 5, 1, 1, 2)

        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        self.run_button = QPushButton("一键生成")
        self.run_button.clicked.connect(self.run_pipeline)
        self.open_button = QPushButton("打开输出目录")
        self.open_button.clicked.connect(self.open_output_dir)
        self.clear_button = QPushButton("清空日志")
        self.clear_button.clicked.connect(lambda: self.log_edit.setPlainText(""))
        buttons.addWidget(self.run_button)
        buttons.addWidget(self.open_button)
        buttons.addWidget(self.clear_button)
        buttons.addStretch(1)

        self.log_edit = QPlainTextEdit()
        self.log_edit.setReadOnly(True)
        layout.addWidget(self.log_edit, 1)

        self.refresh_outputs()

    def _add_path_row(self, form: QGridLayout, row: int, label: str, edit: QLineEdit, picker) -> None:
        form.addWidget(QLabel(label), row, 0)
        form.addWidget(edit, row, 1)
        button = QPushButton("浏览")
        button.clicked.connect(picker)
        form.addWidget(button, row, 2)

    def pick_source_dir(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, "选择解包目录", self.source_edit.text() or str(PROJECT_ROOT))
        if directory:
            self.source_edit.setText(directory)

    def pick_xml_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择 chara.xml", self.xml_edit.text() or str(PROJECT_ROOT), "XML (*.xml);;所有文件 (*.*)")
        if path:
            self.xml_edit.setText(path)

    def pick_dump_dir(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, "选择 dump 目录", self.dump_edit.text() or str(PROJECT_ROOT))
        if directory:
            self.dump_edit.setText(directory)

    def pick_report_output(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "保存组件分析报告", self.report_edit.text() or str(PROJECT_ROOT), "JSON (*.json);;Markdown (*.md);;所有文件 (*.*)")
        if path:
            self.report_edit.setText(path)

    def pick_map_output(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "保存材质映射", self.map_edit.text() or str(PROJECT_ROOT), "JSON (*.json);;Markdown (*.md);;所有文件 (*.*)")
        if path:
            self.map_edit.setText(path)

    def refresh_outputs(self) -> None:
        if not self.auto_output_check.isChecked():
            return
        source = Path(self.source_edit.text().strip()) if self.source_edit.text().strip() else None
        stem = source.name if source else "co_top_00"
        out_dir = PROJECT_ROOT
        self.report_edit.setText(str(out_dir / f"{stem}_clothes_component_report_with_dump.json"))
        self.map_edit.setText(str(out_dir / f"{stem}_preview_material_map.json"))
        if source:
            dump = source.with_name(f"{source.name} dump")
            if dump.exists() and not self.dump_edit.text().strip():
                self.dump_edit.setText(str(dump))

    def run_pipeline(self) -> None:
        if self.worker and self.worker.isRunning():
            return
        source = Path(self.source_edit.text().strip())
        xml_text = self.xml_edit.text().strip()
        dump_text = self.dump_edit.text().strip()
        report_output = Path(self.report_edit.text().strip())
        map_output = Path(self.map_edit.text().strip())

        if not source.exists() or not source.is_dir():
            QMessageBox.warning(self, "参数错误", "请选择有效的解包目录。")
            return
        xml_index = Path(xml_text) if xml_text else None
        if xml_index and not xml_index.is_file():
            QMessageBox.warning(self, "参数错误", "chara.xml 不存在；可清空该项后再运行。")
            return
        dump_dir = Path(dump_text) if dump_text else None
        if dump_dir and not dump_dir.is_dir():
            QMessageBox.warning(self, "参数错误", "dump 目录不存在；可清空该项后再运行。")
            return
        if not report_output.name or not map_output.name:
            QMessageBox.warning(self, "参数错误", "请填写输出文件。")
            return

        self.run_button.setEnabled(False)
        self.log_edit.appendPlainText("开始生成...")
        self.worker = MaterialMapWorker(source, xml_index, dump_dir, report_output, map_output)
        self.worker.log.connect(self.log_edit.appendPlainText)
        self.worker.done.connect(self.on_worker_done)
        self.worker.start()

    def on_worker_done(self, ok: bool, message: str) -> None:
        self.run_button.setEnabled(True)
        self.log_edit.appendPlainText(message)
        if ok:
            QMessageBox.information(self, "完成", message)
        else:
            QMessageBox.warning(self, "失败", message)

    def open_output_dir(self) -> None:
        target = Path(self.map_edit.text().strip() or self.report_edit.text().strip() or PROJECT_ROOT)
        directory = target.parent if target.suffix else target
        if not directory.exists():
            directory = PROJECT_ROOT
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory)))


def main() -> int:
    app = QApplication(sys.argv)
    window = MaterialMapWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
