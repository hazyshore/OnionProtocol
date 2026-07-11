"""Mod index scanning, author organization, and index maintenance."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QThread, Signal, Qt, Slot

from PySide6.QtWidgets import (
    QFileDialog,
    QMessageBox,
    QProgressDialog,
)

from ui.dialogs import configure_total_progress_dialog, fix_progress_dialog_width

from core.koi_tools import (
    build_global_zipmod_index,
    clear_zipmod_cache_detail,
    organize_zipmods_by_author_from_global_index,
    save_zipmod_index,
    scan_zipmods_result_cached,
)


from ui.mod_repository.check_queue import update_mod_check_queue_status

from ui.mod_repository.common import (
    _allow_progress_close_without_reopen,
    _log_zipmod_report,
    _set_zipmod_preview_info,
    _show_zipmod_mod_usage_table,
    _zipmod_author_progress_text,
    _zipmod_progress_text,
)

from ui.mod_repository.preview import (
    _preview_rows_from_scan,
    _refresh_zipmod_preview_from_global_cache,
    _set_zipmod_preview_rows,
    _stamp,
    _stop_zipmod_preview_timer,
)

from ui.mod_repository.state import (
    _global_zipmod_index_available,
    _global_zipmod_sources,
    _global_zipmod_status_rows,
    _set_zipmod_repository_busy,
    _set_zipmod_status_cache,
    _source_path,
    _status_rows_from_global_index_result,
    _update_zipmod_author_organize_button_state,
    _zipmod_repository_busy,
)


def _zipmod_bad_reason(item: object) -> str:
    text = str(item or "")
    lower = text.lower()
    if "路径含不可见字符" in text or "可疑路径字符" in text:
        return "路径含不可见字符"
    if "stat" in lower:
        return "文件状态读取失败"
    if "目录不存在" in text:
        return "目录不存在"
    if "guid" in lower and ("空" in text or "empty" in lower):
        return "GUID 为空"
    if "manifest" in lower:
        return "manifest 不可用"
    return "manifest 不可用或 GUID 为空"


def _zipmod_bad_path_text(item: object) -> str:
    text = str(item or "").strip()
    if "：" in text:
        head, tail = text.split("：", 1)
        if any(
            key in head
            for key in ("GUID", "manifest", "目录", "路径含不可见字符", "可疑路径字符")
        ):
            text = tail.strip()
    if "|" in text:
        text = text.split("|", 1)[0].strip()
    return text


def _zipmod_bad_file_name(item: object) -> str:
    text = _zipmod_bad_path_text(item)
    return Path(text).name if text else ""


def _zipmod_bad_display_path(item: object, root: str | Path | None = None) -> str:
    text = _zipmod_bad_path_text(item)
    if not text:
        return ""
    candidate = Path(text)
    if candidate.is_absolute() or not root:
        return text
    try:
        return str((Path(root) / candidate).resolve(strict=False))
    except Exception:
        return str(Path(root) / text)


class _ZipmodScanWorker(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, path: str):
        super().__init__()
        self.path = path

    @Slot()
    def run(self):
        def callback(current: int, total: int, path: str) -> bool:
            self.progress.emit(int(current), int(total), str(path))
            return True

        try:
            self.finished.emit(
                scan_zipmods_result_cached(self.path, progress_callback=callback)
            )
        except Exception as exc:
            self.failed.emit(str(exc))


class _ZipmodGlobalIndexWorker(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, sources: list[dict[str, object]]):
        super().__init__()
        self.sources = sources

    @Slot()
    def run(self):
        def callback(current: int, total: int, path: str) -> bool:
            self.progress.emit(int(current), int(total), str(path))
            return True

        try:
            self.finished.emit(
                build_global_zipmod_index(self.sources, progress_callback=callback)
            )
        except Exception as exc:
            self.failed.emit(str(exc))


class _ZipmodAuthorOrganizeWorker(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self):
        super().__init__()
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True

    @Slot()
    def run(self):
        def callback(current: int, total: int, message: str) -> bool:
            self.progress.emit(int(current), int(total), str(message))
            return not bool(self.cancelled)

        try:
            self.finished.emit(
                organize_zipmods_by_author_from_global_index(progress_callback=callback)
            )
        except Exception as exc:
            self.failed.emit(str(exc))


class _ZipmodScanUiBridge(QObject):
    """Ensure scan completion handlers run on the GUI thread."""

    def __init__(
        self, page, progress: QProgressDialog, thread: QThread, path: str, label: str
    ):
        super().__init__(page)
        self.page = page
        self.progress = progress
        self.thread = thread
        self.path = path
        self.label = label

    @Slot(object)
    def on_finished(self, result):
        try:
            self.progress.close()
            _set_zipmod_repository_busy(self.page, False)
            render_zipmod_scan_result(self.page, result, self.path, self.label)
        finally:
            self.thread.quit()

    @Slot(int, int, str)
    def on_progress(self, current: int, total: int, path: str):
        if int(total or 0) > 0:
            total = max(int(total), 1)
            current = min(max(int(current), 0), total)
            self.progress.setRange(0, total)
            self.progress.setValue(current)
        else:
            self.progress.setRange(0, 1)
            self.progress.setValue(0)
        self.progress.setLabelText(
            _zipmod_progress_text("正在扫描", current, total, path, self.label)
        )

    @Slot(str)
    def on_failed(self, error: str):
        try:
            self.progress.close()
            _set_zipmod_repository_busy(self.page, False)
            QMessageBox.warning(self.page, "扫描失败", error)
        finally:
            self.thread.quit()


class _ZipmodGlobalIndexUiBridge(QObject):
    """Ensure global index completion handlers run on the GUI thread."""

    def __init__(self, page, progress: QProgressDialog, thread: QThread):
        super().__init__(page)
        self.page = page
        self.progress = progress
        self.thread = thread

    @Slot(object)
    def on_finished(self, result):
        try:
            self.progress.close()
            _set_zipmod_repository_busy(self.page, False)
            render_global_zipmod_index_result(self.page, result)
        finally:
            self.thread.quit()

    @Slot(int, int, str)
    def on_progress(self, current: int, total: int, path: str):
        if int(total or 0) > 0:
            total = max(int(total), 1)
            current = min(max(int(current), 0), total)
            self.progress.setRange(0, total)
            self.progress.setValue(current)
        else:
            self.progress.setRange(0, 1)
            self.progress.setValue(0)
        self.progress.setLabelText(
            _zipmod_progress_text("正在建立全局 Mod 索引", current, total, path)
        )

    @Slot(str)
    def on_failed(self, error: str):
        try:
            self.progress.close()
            _set_zipmod_repository_busy(self.page, False)
            QMessageBox.warning(self.page, "建立索引失败", error)
        finally:
            self.thread.quit()


class _ZipmodAuthorOrganizeUiBridge(QObject):
    """Ensure author-organize completion handlers run on the GUI thread."""

    def __init__(self, page, progress: QProgressDialog, thread: QThread):
        super().__init__(page)
        self.page = page
        self.progress = progress
        self.thread = thread

    @Slot(object)
    def on_finished(self, result):
        try:
            self.progress.close()
            _set_zipmod_repository_busy(self.page, False)
            render_zipmod_author_organize_result(self.page, result)
        finally:
            self.thread.quit()

    @Slot(int, int, str)
    def on_progress(self, current: int, total: int, message: str):
        if bool(self.progress.property("_dismissed_by_user")):
            return
        if int(total or 0) > 0:
            total = max(int(total), 1)
            current = min(max(int(current), 0), total)
            self.progress.setRange(0, total)
            self.progress.setValue(current)
        else:
            self.progress.setRange(0, 1)
            self.progress.setValue(0)
        self.progress.setLabelText(
            _zipmod_author_progress_text(current, total, message)
        )

    @Slot(str)
    def on_failed(self, error: str):
        try:
            self.progress.close()
            _set_zipmod_repository_busy(self.page, False)
            QMessageBox.warning(self.page, "整理失败", error)
        finally:
            self.thread.quit()


def scan_zipmod_source(self, source: str):
    if _zipmod_repository_busy(self):
        QMessageBox.information(self, "提示", "Mod 仓库正在执行其他操作，请等待完成。")
        return
    path, label = _source_path(self, source)
    if not path:
        QMessageBox.information(
            self, "提示", f"{label} 目录未设置，请先到软件设置里配置。"
        )
        return
    progress = QProgressDialog(f"正在扫描 {label}...", "取消", 0, 0, self)
    progress.setWindowTitle("Mod 仓库扫描")
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    progress.setCancelButton(None)
    fix_progress_dialog_width(progress)
    configure_total_progress_dialog(progress)
    progress.show()
    _stop_zipmod_preview_timer(self)
    _set_zipmod_repository_busy(self, True, f"正在扫描 {label}，请稍候……")
    thread = QThread(self)
    worker = _ZipmodScanWorker(path)
    worker.moveToThread(thread)
    bridge = _ZipmodScanUiBridge(self, progress, thread, path, label)

    thread.started.connect(worker.run)
    worker.progress.connect(bridge.on_progress)
    worker.finished.connect(bridge.on_finished)
    worker.failed.connect(bridge.on_failed)
    thread.finished.connect(worker.deleteLater)
    thread.finished.connect(thread.deleteLater)

    thread.start()
    self.koi_zipmod_scan_thread = thread
    self.koi_zipmod_scan_worker = worker
    self.koi_zipmod_scan_bridge = bridge


def build_global_zipmod_index_ui(self):
    if _zipmod_repository_busy(self):
        QMessageBox.information(self, "提示", "Mod 仓库正在执行其他操作，请等待完成。")
        return
    sources = _global_zipmod_sources(self)
    configured = [item for item in sources if str(item.get("root") or "").strip()]
    if not configured:
        QMessageBox.information(
            self, "提示", "请先在软件设置里配置 KK Mods、KKS Mods 或 Mod 仓库目录。"
        )
        return
    progress = QProgressDialog("正在建立全局 Mod 索引...", "取消", 0, 0, self)
    progress.setWindowTitle("全局 Mod 索引")
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    progress.setCancelButton(None)
    fix_progress_dialog_width(progress)
    configure_total_progress_dialog(progress)
    progress.show()
    _stop_zipmod_preview_timer(self)
    _set_zipmod_repository_busy(
        self, True, "正在建立全局 Mod 索引，大型 Mods 目录可能需要一些时间……"
    )
    thread = QThread(self)
    worker = _ZipmodGlobalIndexWorker(sources)
    worker.moveToThread(thread)
    bridge = _ZipmodGlobalIndexUiBridge(self, progress, thread)

    thread.started.connect(worker.run)
    worker.progress.connect(bridge.on_progress)
    worker.finished.connect(bridge.on_finished)
    worker.failed.connect(bridge.on_failed)
    thread.finished.connect(worker.deleteLater)
    thread.finished.connect(thread.deleteLater)

    thread.start()
    self.koi_zipmod_global_thread = thread
    self.koi_zipmod_global_worker = worker
    self.koi_zipmod_global_bridge = bridge


def organize_zipmods_by_author_ui(self):
    if _zipmod_repository_busy(self):
        QMessageBox.information(self, "提示", "Mod 仓库正在执行其他操作，请等待完成。")
        return
    if not _global_zipmod_index_available(self):
        QMessageBox.information(self, "提示", "请先建立全局索引，再按作者名整理 Mod。")
        _update_zipmod_author_organize_button_state(self)
        return
    reply = QMessageBox.question(
        self,
        "按作者名整理Mod",
        "将根据全局索引里的 manifest 作者名移动 KK Mods、KKS Mods 与 Mod 仓库中的 zipmod：\n\n"
        "目标：各自 Mods 目录下的 ForCharactersLoading/作者名 文件夹。\n"
        "Mod 仓库会保留 KK / KKS 分区，分别整理到 KK/ForCharactersLoading 或 KKS/ForCharactersLoading。\n"
        "无作者名会移动到 ForCharactersLoading/Unknown。\n"
        "如果目标作者目录中已有相同哈希的文件，源文件会移入回收站。\n"
        "AdditionalPoses、BasisAndShaders、KK_-ExclusivesAndUncensors、KK_-ExtraMaps 与 Sideloader Modpack 系列顶层目录会跳过。\n\n"
        "继续吗？",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if reply != QMessageBox.StandardButton.Yes:
        return
    progress = QProgressDialog("正在按作者名整理 Mod...", "取消", 0, 0, self)
    progress.setWindowTitle("按作者名整理Mod")
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    progress.setCancelButton(None)
    fix_progress_dialog_width(progress)
    configure_total_progress_dialog(progress)
    _stop_zipmod_preview_timer(self)
    _set_zipmod_repository_busy(
        self, True, "正在按作者名整理 Mod，点击进度窗口 X 可请求取消……"
    )
    thread = QThread(self)
    worker = _ZipmodAuthorOrganizeWorker()
    worker.moveToThread(thread)
    bridge = _ZipmodAuthorOrganizeUiBridge(self, progress, thread)
    _allow_progress_close_without_reopen(progress, worker.cancel)
    progress.show()

    thread.started.connect(worker.run)
    worker.progress.connect(bridge.on_progress)
    worker.finished.connect(bridge.on_finished)
    worker.failed.connect(bridge.on_failed)
    thread.finished.connect(worker.deleteLater)
    thread.finished.connect(thread.deleteLater)

    thread.start()
    self.koi_zipmod_author_thread = thread
    self.koi_zipmod_author_worker = worker
    self.koi_zipmod_author_bridge = bridge


def render_global_zipmod_index_result(self, result):
    _set_zipmod_status_cache(self, _status_rows_from_global_index_result(result))
    update_mod_check_queue_status(self)
    unique_count = int(
        getattr(result, "unique_guid_count", 0)
        or getattr(result, "unique_guids", 0)
        or 0
    )
    bad_rows = []
    duplicate_rows = []
    for source in result.sources:
        source_label = source.source_label or source.source_key or "-"
        source_root = source.root or ""
        if not source.scan:
            continue
        for item in source.scan.bad_files:
            bad_rows.append(
                [
                    _zipmod_bad_reason(item),
                    _zipmod_bad_file_name(item),
                    _zipmod_bad_path_text(item),
                    source_label,
                    _zipmod_bad_display_path(item, source_root),
                ]
            )
        for item in source.scan.duplicates:
            duplicate_rows.append(
                [
                    getattr(item, "guid", "") or "-",
                    getattr(item, "name", "") or "-",
                    getattr(item, "version", "") or "-",
                    getattr(item, "author", "") or "-",
                    getattr(item, "relative_path", "")
                    or getattr(item, "file_name", "")
                    or "-",
                    source_label,
                ]
            )
    lines = [
        "全局 Mod 索引已建立",
        "=" * 48,
        f"缓存文件：{getattr(result, 'cache_path', '') or '-'}",
        f"更新时间：{_stamp(getattr(result, 'updated_at', 0.0))}",
        "",
        f"来源：{result.scanned_sources}/{result.total_sources}",
        f"索引条目：{result.total_valid_entries}",
        f"合并后 GUID：{unique_count}",
        f"重复 GUID：{result.duplicate_count}",
        f"异常文件：{result.bad_file_count}",
        "",
    ]
    if bad_rows:
        lines.append("异常文件明细：")
        for reason, _name, _rel, source_label, full_path in bad_rows[:200]:
            lines.append(f"- [{source_label}] {reason} | {full_path}")
        if len(bad_rows) > 200:
            lines.append(f"... 剩余 {len(bad_rows) - 200} 项已省略")
        lines.append("")
    for source in result.sources:
        source_label = source.source_label or source.source_key or "-"
        lines.append(f"[{source.source_label}]")
        lines.append(f"source_key：{source.source_key or '-'}")
        lines.append(f"目录：{source.root or '-'}")
        if source.skipped_reason:
            lines.append(f"状态：跳过，{source.skipped_reason}")
        elif source.scan:
            lines.append("状态：已扫描")
            lines.append(
                f"有效：{len(source.scan.index)} | 重复：{len(source.scan.duplicates)} | 异常：{len(source.scan.bad_files)}"
            )
            for warning in source.scan.warnings[:3]:
                lines.append(f"提示：{warning}")
        else:
            lines.append("状态：未扫描")
        lines.append("")
    if result.warnings:
        lines.append("全局提示：")
        for warning in result.warnings:
            lines.append(f"- {warning}")
        lines.append("")

    if duplicate_rows:
        lines.append("重复 GUID 明细：")
        for guid, name, version, author, rel, source_label in duplicate_rows[:200]:
            version_text = f" v{version}" if version and version != "-" else ""
            author_text = f" | {author}" if author and author != "-" else ""
            lines.append(
                f"- [{source_label}] {guid} | {name}{version_text}{author_text} | {rel}"
            )
        if len(duplicate_rows) > 200:
            lines.append(f"... 剩余 {len(duplicate_rows) - 200} 项已省略")
        lines.append("")

    lines.append(
        "Mod 预览表格：仍保持轻量模式，只从缓存读取前几百条；输入 GUID 或名称会直接查询数据库。"
    )
    _log_zipmod_report(self, lines)
    self.koi_zipmod_last_index = None
    self.koi_zipmod_last_label = "全局_Mod_索引"
    self.koi_zipmod_preview_mode = "global_cache"
    _refresh_zipmod_preview_from_global_cache(self)
    if hasattr(self, "log"):
        self.log(
            f"[Mod 仓库] 全局索引建立完成：来源 {result.scanned_sources}/{result.total_sources}，"
            f"合并 GUID {unique_count}，异常 {result.bad_file_count}。"
        )
    _update_zipmod_author_organize_button_state(self)


def render_zipmod_author_organize_result(self, result):
    _global_zipmod_status_rows(self, force=True)
    summary_lines = [
        f"索引文件：{getattr(result, 'scanned', 0)}",
        f"已移动：{getattr(result, 'moved', 0)}",
        f"重复文件已移入回收站：{getattr(result, 'recycled_duplicates', 0)}",
        f"已在目标位置：{getattr(result, 'skipped_existing', 0)}",
        f"跳过指定文件夹：{getattr(result, 'skipped_excluded', 0)}",
        f"路径失效或文件不存在：{getattr(result, 'skipped_missing', 0)}",
        f"不在来源目录内：{getattr(result, 'skipped_outside_root', 0)}",
    ]
    lines = [
        "按作者名整理Mod已完成",
        "=" * 48,
        *summary_lines,
        "",
    ]
    roots = list(getattr(result, "destination_roots", []) or [])
    if roots:
        lines.append("整理目标：")
        for path in roots[:12]:
            lines.append(f"- {path}")
        if len(roots) > 12:
            lines.append(f"... 剩余 {len(roots) - 12} 个目录已省略")
        lines.append("")
    warnings = list(getattr(result, "warnings", []) or [])
    if warnings:
        lines.append("提示：")
        for item in warnings[:20]:
            lines.append(f"- {item}")
        if len(warnings) > 20:
            lines.append(f"... 剩余 {len(warnings) - 20} 条提示已省略")
        lines.append("")
    errors = list(getattr(result, "errors", []) or [])
    if errors:
        lines.append("异常：")
        for item in errors[:20]:
            lines.append(f"- {item}")
        if len(errors) > 20:
            lines.append(f"... 剩余 {len(errors) - 20} 条异常已省略")
        lines.append("")
    lines.append(
        "全局索引中的路径已同步更新；如外部手动改动了 Mods 目录，可重新建立全局索引。"
    )
    _log_zipmod_report(self, lines)
    self.koi_zipmod_preview_mode = "global_cache"
    _refresh_zipmod_preview_from_global_cache(self)
    _update_zipmod_author_organize_button_state(self)
    if hasattr(self, "log"):
        self.log(
            f"[Mod 仓库] 按作者整理完成：移动 {getattr(result, 'moved', 0)}，"
            f"回收重复 {getattr(result, 'recycled_duplicates', 0)}，"
            f"跳过 {getattr(result, 'skipped_total', 0)}，异常 {len(errors)}。"
        )
    QMessageBox.information(self, "按作者名整理Mod已完成", "\n".join(summary_lines))


def show_global_zipmod_index_status(self):
    if _zipmod_repository_busy(self):
        QMessageBox.information(self, "提示", "Mod 仓库正在执行其他操作，请等待完成。")
        return
    _stop_zipmod_preview_timer(self)
    rows = _global_zipmod_status_rows(self, force=True)
    lines = ["全局 Mod 索引状态", "=" * 48]
    if not rows:
        lines.append("尚未建立全局索引。请点击“建立全局索引”。")
        _set_zipmod_preview_rows(self, [])
    else:
        total_valid = 0
        for row in rows:
            total_valid += int(row.get("total_valid", 0) or 0)
            lines.append(f"[{row.get('source_label') or row.get('source_key')}]")
            lines.append(f"source_key：{row.get('source_key') or '-'}")
            lines.append(f"游戏：{str(row.get('game') or '-').upper()}")
            lines.append(f"目录：{row.get('source_root') or '-'}")
            lines.append(
                f"有效：{row.get('total_valid', 0)} | 重复：{row.get('duplicate_count', 0)} | 异常：{row.get('bad_file_count', 0)}"
            )
            lines.append(f"更新时间：{_stamp(float(row.get('updated_at') or 0))}")
            lines.append("")
        lines.append(f"缓存索引记录：{total_valid} 条。")
        lines.append(
            "状态按钮只做轻量查询，不会自动重载表格；右上输入 GUID 或名称会直接查缓存。"
        )
        self.koi_zipmod_preview_mode = "global_cache"
        label = getattr(self, "koi_zipmod_preview_info", None)
        if label is not None:
            _set_zipmod_preview_info(
                self,
                f"索引状态已读取：共 {total_valid} 条记录。输入 GUID 或名称可从缓存查找 Mod。",
                f"索引：{total_valid} 条",
            )
    _log_zipmod_report(self, lines)
    _update_zipmod_author_organize_button_state(self)


def render_zipmod_scan_result(self, result, path: str, label: str):
    index, duplicates, bad_files = result.index, result.duplicates, result.bad_files
    bad_rows = [
        [
            _zipmod_bad_reason(item),
            _zipmod_bad_file_name(item),
            _zipmod_bad_path_text(item),
            label,
            _zipmod_bad_display_path(item, path),
        ]
        for item in bad_files
    ]
    duplicate_rows = [
        [
            getattr(item, "guid", "") or "-",
            getattr(item, "name", "") or "-",
            getattr(item, "version", "") or "-",
            getattr(item, "author", "") or "-",
            getattr(item, "relative_path", "") or getattr(item, "file_name", "") or "-",
            label,
        ]
        for item in duplicates
    ]
    lines = [
        f"扫描对象：{label}",
        f"目录：{path}",
        "",
        f"有效 Mod：{len(index)}",
        f"重复 GUID：{len(duplicates)}",
        f"异常/无法索引：{len(bad_files)}",
        "",
    ]
    if bad_rows:
        lines.append("异常文件明细：")
        for reason, _name, _rel, source_label, full_path in bad_rows[:100]:
            lines.append(f"- [{source_label}] {reason} | {full_path}")
        if len(bad_rows) > 100:
            lines.append(f"... 剩余 {len(bad_rows) - 100} 项已省略")
        lines.append("")
    if result.warnings:
        lines.extend(result.warnings or [])
        lines.append("")
    if index:
        lines.append("前 200 项：")
        for i, (guid, info) in enumerate(sorted(index.items()), 1):
            if i > 200:
                lines.append(f"... 列表过长，剩余 {len(index) - 200} 项已省略")
                break
            version = f" v{info.version}" if info.version else ""
            author = f" | {info.author}" if info.author else ""
            enabled = "启用" if info.enabled else "禁用"
            assets = (
                f" | AB:{getattr(info, 'assetbundle_count', 0)}"
                f" 候选:{getattr(info, 'bundle_candidate_count', 0)}"
                f" 贴图:{getattr(info, 'texture_file_count', 0)}"
                f" 缩略:{getattr(info, 'thumbnail_count', 0)}"
                f" List:{getattr(info, 'list_file_count', 0)}"
            )
            migrations = (
                f" | 迁移:{len(getattr(info, 'migration_guids', []) or [])}"
                if getattr(info, "migration_guids", None)
                else ""
            )
            total = (
                f" | 条目:{getattr(info, 'total_entries', 0)}"
                if getattr(info, "total_entries", 0)
                else ""
            )
            lines.append(
                f"- {guid} | {info.name}{version}{author} | {enabled}{assets}{total}{migrations} | {info.relative_path}"
            )
        lines.append("")
    if duplicates:
        lines.append("重复 GUID 明细：")
        for guid, name, version, author, rel, source_label in duplicate_rows[:100]:
            version_text = f" v{version}" if version and version != "-" else ""
            author_text = f" | {author}" if author and author != "-" else ""
            lines.append(
                f"- [{source_label}] {guid} | {name}{version_text}{author_text} | {rel}"
            )
        if len(duplicate_rows) > 100:
            lines.append(f"... 剩余 {len(duplicate_rows) - 100} 项已省略")
        lines.append("")
    _log_zipmod_report(self, lines)
    self.koi_zipmod_last_index = index
    self.koi_zipmod_last_label = label
    _set_zipmod_preview_rows(self, _preview_rows_from_scan(result, label, ""))
    if hasattr(self, "log"):
        self.log(
            f"[Mod 仓库] {label} 扫描完成：有效 {len(index)}，异常 {len(bad_files)}。"
        )


def export_zipmod_index(self):
    if _zipmod_repository_busy(self):
        QMessageBox.information(self, "提示", "Mod 仓库正在执行其他操作，请等待完成。")
        return
    index = getattr(self, "koi_zipmod_last_index", None)
    if not index:
        QMessageBox.information(
            self,
            "提示",
            "请先扫描一个单独目录后再导出 JSON。全局索引已保存在本机缓存数据库中。",
        )
        return
    label = getattr(self, "koi_zipmod_last_label", "mod").replace(" ", "_")
    path, _ = QFileDialog.getSaveFileName(
        self,
        "导出 Mod 索引",
        f"{label}_index.json",
        "JSON 文件 (*.json);;所有文件 (*.*)",
    )
    if not path:
        return
    save_zipmod_index(Path(path), index)
    if hasattr(self, "log"):
        self.log(f"[Mod 仓库] 已导出索引：{path}")


def clear_zipmod_cache_ui(self):
    if _zipmod_repository_busy(self):
        QMessageBox.information(self, "提示", "Mod 仓库正在执行其他操作，请等待完成。")
        return
    reply = QMessageBox.question(
        self,
        "清空索引数据",
        "将清空本机 OnionProtocol 的 Mod 索引数据与 manifest 缓存。下次扫描或建立索引时会重新生成。继续吗？",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if reply != QMessageBox.StandardButton.Yes:
        return
    try:
        clear_result = clear_zipmod_cache_detail()
        _set_zipmod_status_cache(self, [])
        self.koi_zipmod_preview_default_rows = []
        self.koi_zipmod_preview_default_total = 0
        _set_zipmod_preview_rows(self, [])
        _show_zipmod_mod_usage_table(self)
        _update_zipmod_author_organize_button_state(self)
        update_mod_check_queue_status(self)
        QMessageBox.information(
            self,
            "完成",
            (
                "已清空 Mod 索引与 manifest 缓存。\n\n"
                f"全局索引记录：{clear_result.global_index_count} 条\n"
                f"来源状态记录：{clear_result.global_source_count} 条\n"
                f"manifest 缓存记录：{clear_result.manifest_cache_count} 条\n"
                f"合计清理：{clear_result.total_count} 条"
            ),
        )
        if hasattr(self, "log"):
            self.log(
                f"[Mod 仓库] 已清空索引数据：全局索引 {clear_result.global_index_count}，"
                f"来源状态 {clear_result.global_source_count}，manifest 缓存 {clear_result.manifest_cache_count}，"
                f"合计 {clear_result.total_count}。"
            )
    except Exception as exc:
        QMessageBox.warning(self, "清空失败", str(exc))
