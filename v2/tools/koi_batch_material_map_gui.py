from __future__ import annotations

import sys
import traceback
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

try:
    from PySide6.QtCore import Qt, QThread, QUrl, Signal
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
        QTableWidget,
        QTableWidgetItem,
        QVBoxLayout,
        QWidget,
    )
except Exception as exc:  # pragma: no cover - GUI dependency guard
    print(f"PySide6 is required to run this GUI: {exc}", file=sys.stderr)
    raise

from core.koi_loader.clothes_component_analyzer import analyze_clothes_component_directory, save_clothes_component_report
from core.koi_loader.preview_material_map import build_preview_material_map, save_preview_material_map


@dataclass
class BatchMaterialJob:
    source_dir: Path
    dump_dir: Path | None
    report_output: Path
    map_output: Path
    selected: bool = True
    status: str = "待生成"


class BatchMaterialWorker(QThread):
    log = Signal(str)
    progress = Signal(int, str)
    done = Signal(bool, str)

    def __init__(
        self,
        jobs: list[BatchMaterialJob],
        xml_index: Path | None,
        *,
        skip_existing: bool = True,
    ) -> None:
        super().__init__()
        self.jobs = jobs
        self.xml_index = xml_index
        self.skip_existing = skip_existing
        self.cancel_requested = False

    def cancel(self) -> None:
        self.cancel_requested = True

    def run(self) -> None:
        ok_count = 0
        skip_count = 0
        fail_count = 0
        try:
            for index, job in enumerate(self.jobs):
                if self.cancel_requested:
                    self.progress.emit(index, "已取消")
                    break
                if self.skip_existing and job.report_output.exists() and job.map_output.exists():
                    skip_count += 1
                    self.log.emit(f"[跳过] 输出已存在：{job.map_output.name}")
                    self.progress.emit(index, "已跳过")
                    continue
                try:
                    self.progress.emit(index, "分析中")
                    self.log.emit(f"[{index + 1}/{len(self.jobs)}] 分析：{job.source_dir}")
                    if job.dump_dir:
                        self.log.emit(f"  dump：{job.dump_dir}")
                    report = analyze_clothes_component_directory(
                        job.source_dir,
                        xml_index=self.xml_index,
                        dump_dir=job.dump_dir,
                    )
                    report_path = save_clothes_component_report(report, job.report_output)
                    self.log.emit(
                        f"  报告：{report_path.name} | clothes={report.cha_clothes_count}, "
                        f"renderers={len(report.dump_skinned_renderers)}, materials={len(report.dump_materials)}"
                    )

                    self.progress.emit(index, "生成材质映射")
                    material_map = build_preview_material_map(report_path)
                    map_path = save_preview_material_map(material_map, job.map_output)
                    self.log.emit(
                        f"  材质：{map_path.name} | entries={material_map.entry_count}, "
                        f"high={material_map.high_confidence_count}, "
                        f"medium={material_map.medium_confidence_count}, low={material_map.low_confidence_count}"
                    )
                    self.progress.emit(index, "完成")
                    ok_count += 1
                except Exception as exc:
                    fail_count += 1
                    self.progress.emit(index, "失败")
                    self.log.emit(f"[失败] {job.source_dir} | {exc}")
                    self.log.emit(traceback.format_exc())
            self.done.emit(fail_count == 0, f"批量完成：成功 {ok_count}，跳过 {skip_count}，失败 {fail_count}")
        except Exception as exc:
            self.log.emit(traceback.format_exc())
            self.done.emit(False, str(exc))


class BatchMaterialMapWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.jobs: list[BatchMaterialJob] = []
        self.worker: BatchMaterialWorker | None = None
        self.setWindowTitle("OnionProtocol 批量材质映射生成")
        self.resize(1120, 680)

        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)

        hint = QLabel("扫描一个根目录，自动配对“解包目录”和“dump 目录”，批量生成 preview_material_map.json。")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        form = QGridLayout()
        layout.addLayout(form)
        self.root_edit = QLineEdit(str(PROJECT_ROOT))
        self.xml_edit = QLineEdit(str(PROJECT_ROOT / "chara.xml") if (PROJECT_ROOT / "chara.xml").exists() else "")
        self.output_edit = QLineEdit(str(PROJECT_ROOT))
        self.skip_existing_check = QCheckBox("跳过已存在的输出")
        self.skip_existing_check.setChecked(True)

        self._add_path_row(form, 0, "扫描根目录", self.root_edit, self.pick_root_dir)
        self._add_path_row(form, 1, "chara.xml", self.xml_edit, self.pick_xml_file)
        self._add_path_row(form, 2, "输出目录", self.output_edit, self.pick_output_dir)
        form.addWidget(self.skip_existing_check, 3, 1, 1, 2)

        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        self.scan_button = QPushButton("扫描配对")
        self.scan_button.clicked.connect(self.scan_jobs)
        self.select_all_button = QPushButton("全选")
        self.select_all_button.clicked.connect(lambda: self.set_all_selected(True))
        self.select_none_button = QPushButton("全不选")
        self.select_none_button.clicked.connect(lambda: self.set_all_selected(False))
        self.run_button = QPushButton("批量生成")
        self.run_button.clicked.connect(self.run_jobs)
        self.cancel_button = QPushButton("取消")
        self.cancel_button.clicked.connect(self.cancel_jobs)
        self.cancel_button.setEnabled(False)
        self.open_button = QPushButton("打开输出目录")
        self.open_button.clicked.connect(self.open_output_dir)
        for button in (
            self.scan_button,
            self.select_all_button,
            self.select_none_button,
            self.run_button,
            self.cancel_button,
            self.open_button,
        ):
            buttons.addWidget(button)
        buttons.addStretch(1)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["选择", "解包目录", "dump 目录", "分析报告", "材质映射", "状态"])
        self.table.setColumnWidth(0, 56)
        self.table.setColumnWidth(1, 230)
        self.table.setColumnWidth(2, 230)
        self.table.setColumnWidth(3, 210)
        self.table.setColumnWidth(4, 210)
        self.table.setColumnWidth(5, 90)
        layout.addWidget(self.table, 2)

        self.log_edit = QPlainTextEdit()
        self.log_edit.setReadOnly(True)
        layout.addWidget(self.log_edit, 1)

        self.scan_jobs()

    def _add_path_row(self, form: QGridLayout, row: int, label: str, edit: QLineEdit, picker) -> None:
        form.addWidget(QLabel(label), row, 0)
        form.addWidget(edit, row, 1)
        button = QPushButton("浏览")
        button.clicked.connect(picker)
        form.addWidget(button, row, 2)

    def pick_root_dir(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, "选择扫描根目录", self.root_edit.text() or str(PROJECT_ROOT))
        if directory:
            self.root_edit.setText(directory)

    def pick_xml_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择 chara.xml", self.xml_edit.text() or str(PROJECT_ROOT), "XML (*.xml);;所有文件 (*.*)")
        if path:
            self.xml_edit.setText(path)

    def pick_output_dir(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, "选择输出目录", self.output_edit.text() or str(PROJECT_ROOT))
        if directory:
            self.output_edit.setText(directory)

    def scan_jobs(self) -> None:
        root = Path(self.root_edit.text().strip() or PROJECT_ROOT)
        output_dir = Path(self.output_edit.text().strip() or PROJECT_ROOT)
        if not root.is_dir():
            QMessageBox.warning(self, "扫描失败", "扫描根目录不存在。")
            return
        output_dir.mkdir(parents=True, exist_ok=True)
        self.jobs = discover_material_jobs(root, output_dir)
        self.render_table()
        self.log_edit.appendPlainText(f"扫描完成：{len(self.jobs)} 个配对。")

    def render_table(self) -> None:
        self.table.setRowCount(len(self.jobs))
        for row, job in enumerate(self.jobs):
            check = QTableWidgetItem("")
            check.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            check.setCheckState(Qt.CheckState.Checked if job.selected else Qt.CheckState.Unchecked)
            self.table.setItem(row, 0, check)
            for col, value in enumerate(
                [
                    str(job.source_dir),
                    str(job.dump_dir or ""),
                    str(job.report_output),
                    str(job.map_output),
                    job.status,
                ],
                start=1,
            ):
                item = QTableWidgetItem(value)
                item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                self.table.setItem(row, col, item)

    def sync_selection_from_table(self) -> None:
        for row, job in enumerate(self.jobs):
            item = self.table.item(row, 0)
            job.selected = bool(item and item.checkState() == Qt.CheckState.Checked)

    def set_all_selected(self, selected: bool) -> None:
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item:
                item.setCheckState(Qt.CheckState.Checked if selected else Qt.CheckState.Unchecked)

    def run_jobs(self) -> None:
        if self.worker and self.worker.isRunning():
            return
        self.sync_selection_from_table()
        selected = [job for job in self.jobs if job.selected]
        if not selected:
            QMessageBox.information(self, "提示", "没有选中的任务。")
            return
        xml_text = self.xml_edit.text().strip()
        xml_index = Path(xml_text) if xml_text else None
        if xml_index and not xml_index.is_file():
            QMessageBox.warning(self, "参数错误", "chara.xml 不存在；可清空该项后再运行。")
            return
        self.set_running(True)
        self.log_edit.appendPlainText(f"开始批量生成：{len(selected)} 个任务。")
        self.worker = BatchMaterialWorker(
            selected,
            xml_index,
            skip_existing=self.skip_existing_check.isChecked(),
        )
        self.worker.log.connect(self.log_edit.appendPlainText)
        self.worker.progress.connect(self.on_job_progress)
        self.worker.done.connect(self.on_worker_done)
        self.worker.start()

    def cancel_jobs(self) -> None:
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.log_edit.appendPlainText("正在请求取消，当前任务结束后停止。")

    def on_job_progress(self, selected_index: int, status: str) -> None:
        selected_rows = [row for row, job in enumerate(self.jobs) if job.selected]
        if 0 <= selected_index < len(selected_rows):
            row = selected_rows[selected_index]
            self.jobs[row].status = status
            item = self.table.item(row, 5)
            if item:
                item.setText(status)

    def on_worker_done(self, ok: bool, message: str) -> None:
        self.set_running(False)
        self.log_edit.appendPlainText(message)
        if ok:
            QMessageBox.information(self, "完成", message)
        else:
            QMessageBox.warning(self, "完成但有问题", message)

    def set_running(self, running: bool) -> None:
        self.scan_button.setEnabled(not running)
        self.run_button.setEnabled(not running)
        self.cancel_button.setEnabled(running)

    def open_output_dir(self) -> None:
        directory = Path(self.output_edit.text().strip() or PROJECT_ROOT)
        if not directory.exists():
            directory = PROJECT_ROOT
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory)))


def discover_material_jobs(root: Path, output_dir: Path) -> list[BatchMaterialJob]:
    directories = [path for path in root.iterdir() if path.is_dir()]
    directory_map = {path.name.lower(): path for path in directories}
    jobs: list[BatchMaterialJob] = []
    seen: set[str] = set()
    for source in sorted(directories, key=lambda item: item.name.lower()):
        if _is_named_dump_dir(source):
            continue
        if not _looks_like_chara_part_name(source.name):
            continue
        dump = _matching_dump_dir(source, directory_map)
        if not dump and not _looks_like_source_dir(source):
            continue
        key = str(source.resolve()).lower()
        if key in seen:
            continue
        seen.add(key)
        stem = source.name
        jobs.append(
            BatchMaterialJob(
                source_dir=source,
                dump_dir=dump,
                report_output=output_dir / f"{stem}_clothes_component_report_with_dump.json",
                map_output=output_dir / f"{stem}_preview_material_map.json",
            )
        )
    return jobs


def _looks_like_source_dir(path: Path) -> bool:
    if not _looks_like_chara_part_name(path.name):
        return False
    mono = path / "MonoBehaviour"
    if mono.is_dir():
        return True
    try:
        return any(child.is_file() and child.suffix.lower() in {".json", ".txt"} and "monobehaviour" in str(child.parent).lower() for child in path.rglob("*"))
    except Exception:
        return False


def _is_named_dump_dir(path: Path) -> bool:
    return path.name.lower().endswith(" dump")


def _looks_like_chara_part_name(name: str) -> bool:
    lower = name.lower()
    if lower.endswith(" jiebao"):
        lower = lower[:-7]
    return lower.startswith(("co_", "bo_", "ao_", "cf_", "cm_"))


def _looks_like_dump_dir(path: Path) -> bool:
    names = {child.name.lower() for child in path.iterdir() if child.is_dir()}
    if {"skinnedmeshrenderer", "gameobject"} & names and "material" in names:
        return True
    return path.name.lower().endswith(" dump")


def _matching_dump_dir(source: Path, directory_map: dict[str, Path]) -> Path | None:
    name = source.name
    lower = name.lower()
    candidates: list[str] = []
    if lower.endswith(" jiebao"):
        candidates.append(name[:-7])
        candidates.append(f"{name[:-7]} dump")
    candidates.append(f"{name} dump")
    candidates.append(name.replace(" jiebao", ""))
    for candidate in candidates:
        path = directory_map.get(candidate.lower())
        if path and path != source and path.is_dir():
            return path
    return None


def main() -> int:
    app = QApplication(sys.argv)
    window = BatchMaterialMapWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
