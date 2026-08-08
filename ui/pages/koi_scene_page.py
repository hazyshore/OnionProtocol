import multiprocessing
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QThread, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QMessageBox, QProgressBar, QPushButton, QTextEdit, QVBoxLayout, QSizePolicy, QComboBox, QWidget

from app.i18n import tr
from core.koi_tools import (
    analyze_scene_mod_dependencies,
    export_scene_info_json,
    extract_scene_characters,
    inspect_scene_card_process_job,
    is_scene_card_file,
    scene_dependency_report_to_text,
    scene_info_to_text,
    format_timeline_duration,
)


_SCENE_EXTRACT_DIR_KEY = "koi_scene_extract_dir"


class _SceneAnalysisWorker(QObject):
    progress = Signal(int, str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, path: str):
        super().__init__()
        self.path = str(path)

    @Slot()
    def run(self) -> None:
        process = None
        receiver = None
        sender = None
        terminal_message_received = False
        try:
            context = multiprocessing.get_context("spawn")
            receiver, sender = context.Pipe(duplex=False)
            process = context.Process(
                target=inspect_scene_card_process_job,
                args=(self.path, sender),
                daemon=True,
            )
            process.start()
            sender.close()
            sender = None

            while process.is_alive() or receiver.poll():
                if not receiver.poll(0.1):
                    continue
                try:
                    message = receiver.recv()
                except EOFError:
                    break
                if not isinstance(message, tuple) or not message:
                    continue
                kind = message[0]
                if kind == "progress" and len(message) >= 3:
                    self.progress.emit(int(message[1]), str(message[2]))
                elif kind == "finished" and len(message) >= 2:
                    terminal_message_received = True
                    self.finished.emit(message[1])
                    break
                elif kind == "failed" and len(message) >= 2:
                    terminal_message_received = True
                    self.failed.emit(str(message[1]))
                    break

            process.join()
            if not terminal_message_received:
                self.failed.emit(tr("scene.error.process_exit", code=process.exitcode))
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            if sender is not None:
                try:
                    sender.close()
                except Exception:
                    pass
            if receiver is not None:
                try:
                    receiver.close()
                except Exception:
                    pass
            if process is not None and process.is_alive():
                process.terminate()
                process.join()


class _SceneAnalysisUiBridge(QObject):
    """Receive worker signals on the GUI thread before touching widgets."""

    def __init__(self, owner, path: str, thread: QThread):
        super().__init__(owner)
        self.owner = owner
        self.path = str(path)
        self.thread = thread

    @Slot(int, str)
    def on_progress(self, value: int, stage: str) -> None:
        _update_scene_analysis_progress(self.owner, value, stage)

    @Slot(object)
    def on_finished(self, info) -> None:
        _scene_analysis_succeeded(self.owner, self.path, info)

    @Slot(str)
    def on_failed(self, message: str) -> None:
        _scene_analysis_failed(self.owner, self.path, message)

    @Slot()
    def on_thread_finished(self) -> None:
        _scene_analysis_thread_finished(self.owner, self.thread, self)


class _SceneCardDropFilter(QObject):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner

    def eventFilter(self, source, event) -> bool:
        event_type = event.type()
        if event_type in (QEvent.Type.DragEnter, QEvent.Type.DragMove):
            path = _scene_card_path_from_drop_event(self.owner, event, require_scene=True)
            if path:
                event.acceptProposedAction()
                return True
            event.ignore()
            return True
        if event_type == QEvent.Type.Drop:
            path = _scene_card_path_from_drop_event(self.owner, event, require_scene=True)
            if not path:
                event.ignore()
                return True
            event.acceptProposedAction()
            _set_scene_path(self.owner, path, source_label=tr("scene.source.dropped"))
            analyze_scene_card(self.owner)
            return True
        return super().eventFilter(source, event)


def setup_koi_scene_page(window):
    self = window
    self.tab_koi_scene.setObjectName("KoiScenePage")
    layout = QVBoxLayout(self.tab_koi_scene)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)

    group_actions, actions_layout = self.create_card(tr("scene.analysis.title"), "KoiSharePanel")
    _apply_scene_card_layout(actions_layout)
    hint = QLabel(
        tr("scene.analysis.hint")
    )
    hint.setObjectName("ToolHintLabel")
    hint.setWordWrap(True)
    actions_layout.addWidget(hint)

    row = QHBoxLayout()
    btn_select = QPushButton(tr("scene.select"))
    btn_select.setObjectName("PrimaryActionButton")
    btn_select.clicked.connect(lambda: select_scene_card(self))
    btn_analyze = QPushButton(tr("scene.analyze"))
    btn_analyze.clicked.connect(lambda: analyze_scene_card(self))
    btn_extract = QPushButton(tr("scene.extract"))
    btn_extract.clicked.connect(lambda: extract_scene_embedded_characters(self))
    btn_export = QPushButton(tr("scene.export_json"))
    btn_export.clicked.connect(lambda: export_scene_json(self))
    self.koi_scene_action_buttons = (btn_select, btn_analyze, btn_extract, btn_export)
    for button in (btn_select, btn_analyze, btn_extract, btn_export):
        button.setFixedHeight(30)
    row.addWidget(btn_select)
    row.addWidget(btn_analyze)
    row.addWidget(btn_extract)
    row.addWidget(btn_export)
    row.addStretch(1)
    actions_layout.addLayout(row)

    self.koi_scene_path_label = QLabel(tr("scene.not_selected"))
    self.koi_scene_path_label.setObjectName("ToolHintLabel")
    self.koi_scene_path_label.setWordWrap(True)
    actions_layout.addWidget(self.koi_scene_path_label)

    self.koi_scene_progress = QProgressBar()
    # Reuse the app-painted task progress style so packaged builds never fall
    # back to the native Windows progress-bar appearance.
    self.koi_scene_progress.setObjectName("TaskProgressBar")
    self.koi_scene_progress.setRange(0, 100)
    self.koi_scene_progress.setValue(0)
    self.koi_scene_progress.setTextVisible(True)
    self.koi_scene_progress.setVisible(False)
    actions_layout.addWidget(self.koi_scene_progress)
    layout.addWidget(group_actions)

    group_timeline, timeline_layout = self.create_card(tr("timeline.ui.title"), "KoiSharePanel")
    _apply_scene_card_layout(timeline_layout)
    self.koi_scene_timeline_summary = QLabel(tr("timeline.ui.placeholder"))
    self.koi_scene_timeline_summary.setObjectName("ToolHintLabel")
    self.koi_scene_timeline_summary.setWordWrap(True)
    timeline_layout.addWidget(self.koi_scene_timeline_summary)
    layout.addWidget(group_timeline)

    group_mods, mods_layout = self.create_card(tr("scene.dependencies.title"), "KoiSharePanel")
    _apply_scene_card_layout(mods_layout)
    mod_hint = QLabel(tr("scene.dependencies.hint"))
    mod_hint.setObjectName("ToolHintLabel")
    mod_hint.setWordWrap(True)
    mods_layout.addWidget(mod_hint)

    mod_row = QHBoxLayout()
    self.koi_scene_game_combo = QComboBox()
    self.koi_scene_game_combo.setObjectName("ValueComboBox")
    self.koi_scene_game_combo.addItem("KK", "kk")
    self.koi_scene_game_combo.addItem("KKS", "kks")
    btn_check_mods = QPushButton(tr("scene.dependencies.check"))
    btn_check_mods.clicked.connect(lambda: check_scene_mods(self))
    btn_export_mods = QPushButton(tr("scene.dependencies.export"))
    btn_export_mods.clicked.connect(lambda: export_scene_mod_report(self))
    for button in (btn_check_mods, btn_export_mods):
        button.setFixedHeight(30)
    mod_row.addWidget(self.koi_scene_game_combo)
    mod_row.addWidget(btn_check_mods)
    mod_row.addWidget(btn_export_mods)
    mod_row.addStretch(1)
    mods_layout.addLayout(mod_row)
    layout.addWidget(group_mods)

    group_result, result_layout = self.create_card(tr("scene.results.title"), "KoiShareQueuePanel")
    _apply_scene_card_layout(result_layout)
    group_result.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    self.koi_scene_result = QTextEdit()
    self.koi_scene_result.setReadOnly(True)
    self.koi_scene_result.setMinimumHeight(300)
    self.koi_scene_result.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    self.koi_scene_result.setPlaceholderText(tr("scene.results.placeholder"))
    result_layout.addWidget(self.koi_scene_result)
    layout.addWidget(group_result, 1)
    _install_scene_card_drop_filter(self)


def _apply_scene_card_layout(card_layout):
    card_layout.setContentsMargins(18, 14, 18, 14)
    card_layout.setSpacing(7)


def select_scene_card(self):
    path, _ = QFileDialog.getOpenFileName(
        self,
        tr("scene.dialog.select_title"),
        "",
        tr("scene.dialog.png_filter"),
    )
    if not path:
        return
    _set_scene_path(self, path, source_label=tr("scene.source.selected"))


def _install_scene_card_drop_filter(self):
    drop_filter = _SceneCardDropFilter(self)
    self.koi_scene_drop_filter = drop_filter
    self.koi_scene_drop_check_cache = {}
    widgets = [self.tab_koi_scene]
    widgets.extend(self.tab_koi_scene.findChildren(QWidget))
    for widget in widgets:
        try:
            widget.setAcceptDrops(True)
            widget.installEventFilter(drop_filter)
        except Exception:
            pass


def _drop_event_local_files(event) -> list[str]:
    mime = event.mimeData() if event is not None else None
    if mime is None or not mime.hasUrls():
        return []
    paths: list[str] = []
    for url in mime.urls():
        path = url.toLocalFile()
        if path:
            paths.append(path)
    return paths


def _scene_drop_cache_key(path: str) -> tuple[str, int, int]:
    p = Path(path)
    try:
        stat = p.stat()
        return str(p.resolve(strict=False)).lower(), int(stat.st_size), int(stat.st_mtime_ns)
    except Exception:
        return str(p).lower(), -1, -1


def _is_scene_card_drop_path(self, path: str) -> bool:
    if not path or Path(path).suffix.lower() != ".png":
        return False
    cache = getattr(self, "koi_scene_drop_check_cache", None)
    if not isinstance(cache, dict):
        cache = {}
        self.koi_scene_drop_check_cache = cache
    key = _scene_drop_cache_key(path)
    if key in cache:
        return bool(cache[key])
    try:
        ok = bool(is_scene_card_file(path))
    except Exception:
        ok = False
    cache[key] = ok
    if len(cache) > 64:
        cache.clear()
        cache[key] = ok
    return ok


def _scene_card_path_from_drop_event(self, event, *, require_scene: bool) -> str:
    if _scene_analysis_busy(self):
        return ""
    paths = _drop_event_local_files(event)
    if len(paths) != 1:
        return ""
    path = paths[0]
    if not Path(path).is_file():
        return ""
    if require_scene and not _is_scene_card_drop_path(self, path):
        return ""
    return path


def _set_scene_path(self, path: str, *, source_label: str = "") -> None:
    self.koi_scene_path = path
    self.koi_scene_last_info = None
    self.koi_scene_last_mod_report = None
    if hasattr(self, "koi_scene_path_label"):
        self.koi_scene_path_label.setText(path)
    if hasattr(self, "koi_scene_timeline_summary"):
        self.koi_scene_timeline_summary.setText(tr("timeline.ui.placeholder"))
    if hasattr(self, "log"):
        self.log(tr("scene.log.selected", source=source_label or tr("scene.source.selected"), path=path))


def _scene_path(self) -> str:
    return str(getattr(self, "koi_scene_path", "") or "")


def _fallback_scene_extract_dir(scene_path: str) -> str:
    path = Path(scene_path)
    return str(path.with_name(f"{path.stem}_scene_characters"))


def _default_scene_extract_dir(self, scene_path: str) -> str:
    cfg = getattr(self, "koi_paths", {}) or {}
    remembered = str(cfg.get(_SCENE_EXTRACT_DIR_KEY, "") or "").strip()
    if remembered and Path(remembered).is_dir():
        return remembered
    return _fallback_scene_extract_dir(scene_path)


def _remember_scene_extract_dir(self, output_dir: str) -> None:
    if not output_dir:
        return
    cfg = getattr(self, "koi_paths", {}) or {}
    if not isinstance(cfg, dict):
        cfg = {}
    self.koi_paths = cfg
    cfg[_SCENE_EXTRACT_DIR_KEY] = str(Path(output_dir))
    save_config = getattr(self, "save_config", None)
    if callable(save_config):
        save_config()


def _scene_analysis_busy(self) -> bool:
    thread = getattr(self, "koi_scene_analysis_thread", None)
    return bool(thread is not None and thread.isRunning())


def _set_scene_analysis_busy(self, busy: bool) -> None:
    for button in getattr(self, "koi_scene_action_buttons", ()):
        button.setEnabled(not busy)
    progress = getattr(self, "koi_scene_progress", None)
    if progress is not None:
        progress.setVisible(busy)
        if busy:
            progress.setValue(0)
            progress.setFormat(tr("scene.progress.starting"))


def _update_scene_analysis_progress(self, value: int, stage: str) -> None:
    progress = getattr(self, "koi_scene_progress", None)
    if progress is None:
        return
    label = tr(f"scene.progress.{stage}")
    progress.setValue(max(0, min(int(value), 100)))
    progress.setFormat(f"{label}  %p%")


def _apply_scene_analysis(self, info) -> None:
    self.koi_scene_last_info = info
    self.koi_scene_result.setPlainText(scene_info_to_text(info))
    if hasattr(self, "koi_scene_timeline_summary"):
        timeline = info.timeline
        self.koi_scene_timeline_summary.setText(
            tr(
                "timeline.ui.summary",
                classification=tr(f"timeline.classification.{timeline.classification}"),
                present=tr("common.yes") if timeline.timeline_present else tr("common.no"),
                duration=format_timeline_duration(timeline.duration_seconds, known=timeline.duration_known),
                sfx=tr("common.yes") if timeline.sfx_detected else tr("common.no"),
                confidence=tr(f"timeline.confidence.{timeline.classification_confidence}"),
                tracks=timeline.interpolable_count,
                keyframes=timeline.keyframe_count,
                character=timeline.character_motion_track_count,
                presets=timeline.studio_animation_reference_count,
            )
        )
    if hasattr(self, "log"):
        self.log(
            tr(
                "scene.log.analyzed",
                objects=info.object_count if info.object_count >= 0 else "-",
                characters=info.embedded_character_count,
                dependencies=info.required_mod_count,
            )
        )


def _scene_analysis_succeeded(self, path: str, info) -> None:
    if path != _scene_path(self):
        return
    _apply_scene_analysis(self, info)
    callback = getattr(self, "koi_scene_analysis_on_success", None)
    self.koi_scene_analysis_on_success = None
    if callable(callback):
        callback(info)


def _scene_analysis_failed(self, path: str, message: str) -> None:
    self.koi_scene_analysis_on_success = None
    if path == _scene_path(self):
        QMessageBox.warning(self, tr("scene.error.analysis"), message)


def _scene_analysis_thread_finished(self, thread: QThread, bridge: QObject | None = None) -> None:
    if getattr(self, "koi_scene_analysis_thread", None) is not thread:
        return
    self.koi_scene_analysis_thread = None
    self.koi_scene_analysis_worker = None
    self.koi_scene_analysis_bridge = None
    _set_scene_analysis_busy(self, False)
    progress = getattr(self, "koi_scene_progress", None)
    if progress is not None:
        progress.setValue(100)
        QTimer.singleShot(650, lambda: progress.setVisible(False) if not _scene_analysis_busy(self) else None)
    if bridge is not None:
        bridge.deleteLater()


def analyze_scene_card(self, on_success=None):
    path = _scene_path(self)
    if not path:
        QMessageBox.information(self, tr("scene.info.title"), tr("scene.prompt.select"))
        return
    if _scene_analysis_busy(self):
        return

    self.koi_scene_analysis_on_success = on_success
    _set_scene_analysis_busy(self, True)
    self.koi_scene_result.setPlainText(tr("scene.progress.started"))

    thread = QThread(self)
    worker = _SceneAnalysisWorker(path)
    bridge = _SceneAnalysisUiBridge(self, path, thread)
    self.koi_scene_analysis_thread = thread
    self.koi_scene_analysis_worker = worker
    self.koi_scene_analysis_bridge = bridge
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    worker.progress.connect(bridge.on_progress)
    worker.finished.connect(bridge.on_finished)
    worker.failed.connect(bridge.on_failed)
    worker.finished.connect(thread.quit)
    worker.failed.connect(thread.quit)
    worker.finished.connect(worker.deleteLater)
    worker.failed.connect(worker.deleteLater)
    thread.finished.connect(bridge.on_thread_finished)
    thread.finished.connect(thread.deleteLater)
    thread.start()


def export_scene_json(self):
    info = getattr(self, "koi_scene_last_info", None)
    path = _scene_path(self)
    if info is None:
        if not path:
            QMessageBox.information(self, tr("scene.info.title"), tr("scene.prompt.select_analyze"))
            return
        analyze_scene_card(self, on_success=lambda _info: export_scene_json(self))
        return
    default = str(Path(info.path).with_suffix(".koi_scene.json"))
    target, _ = QFileDialog.getSaveFileName(self, tr("scene.dialog.export_json"), default, tr("scene.dialog.json_filter"))
    if not target:
        return
    try:
        saved = export_scene_info_json(info, target)
        if hasattr(self, "log"):
            self.log(tr("scene.log.json_exported", path=saved))
        QMessageBox.information(self, tr("scene.completed.title"), tr("scene.completed.exported", path=saved))
    except Exception as exc:
        QMessageBox.warning(self, tr("scene.error.export"), str(exc))


def extract_scene_embedded_characters(self):
    path = _scene_path(self)
    if not path:
        QMessageBox.information(self, tr("scene.info.title"), tr("scene.prompt.select"))
        return
    cfg = getattr(self, "koi_paths", {}) or {}
    remembered_dir = str(cfg.get(_SCENE_EXTRACT_DIR_KEY, "") or "").strip()
    output_dir = remembered_dir if remembered_dir and Path(remembered_dir).is_dir() else ""
    if not output_dir:
        default_dir = _default_scene_extract_dir(self, path)
        output_dir = QFileDialog.getExistingDirectory(self, tr("scene.dialog.extract_folder"), default_dir)
        if not output_dir:
            return
        _remember_scene_extract_dir(self, output_dir)
    try:
        files = extract_scene_characters(path, output_dir)
        if not files:
            QMessageBox.information(self, tr("scene.extract.none_title"), tr("scene.extract.none"))
            return
        text = tr("scene.extract.result", files="\n".join(files))
        self.koi_scene_result.setPlainText(text)
        if hasattr(self, "log"):
            self.log(tr("scene.log.extracted", count=len(files), path=output_dir))
        QDesktopServices.openUrl(QUrl.fromLocalFile(output_dir))
    except Exception as exc:
        QMessageBox.warning(self, tr("scene.error.extract"), str(exc))


def _selected_game(self) -> str:
    combo = getattr(self, "koi_scene_game_combo", None)
    if combo is None:
        return "kk"
    return str(combo.currentData() or "kk")


def _paths_from_settings(self, game: str):
    cfg = getattr(self, "koi_paths", {}) or {}
    return cfg.get(f"{game}_mods", ""), cfg.get("mod_repository", "")


def check_scene_mods(self):
    path = _scene_path(self)
    if not path:
        QMessageBox.information(self, tr("scene.info.title"), tr("scene.prompt.select"))
        return
    game = _selected_game(self)
    mods, repo = _paths_from_settings(self, game)
    if not mods:
        QMessageBox.information(self, tr("scene.info.title"), tr("scene.prompt.settings"))
        return
    try:
        report = analyze_scene_mod_dependencies(path, mods, repo, game=game)
        self.koi_scene_last_mod_report = report
        self.koi_scene_result.setPlainText(scene_dependency_report_to_text(report))
        if hasattr(self, "log"):
            self.log(tr("scene.log.dependencies", required=len(report.required), missing=len(report.missing), available=len(report.available)))
    except Exception as exc:
        QMessageBox.warning(self, tr("scene.error.check"), str(exc))


def export_scene_mod_report(self):
    report = getattr(self, "koi_scene_last_mod_report", None)
    if report is None:
        QMessageBox.information(self, tr("scene.info.title"), tr("scene.prompt.check_first"))
        return
    default = str(Path(report.card_path).with_suffix(".scene_mod_report.txt"))
    target, _ = QFileDialog.getSaveFileName(self, tr("scene.dialog.export_report"), default, tr("scene.dialog.text_filter"))
    if not target:
        return
    try:
        text = scene_dependency_report_to_text(report)
        Path(target).write_text(text, encoding="utf-8")
        if hasattr(self, "log"):
            self.log(tr("scene.log.report_exported", path=target))
        QMessageBox.information(self, tr("scene.completed.title"), tr("scene.completed.exported", path=target))
    except Exception as exc:
        QMessageBox.warning(self, tr("scene.error.export"), str(exc))
