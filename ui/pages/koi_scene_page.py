from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QTextEdit, QVBoxLayout, QSizePolicy, QComboBox, QWidget

from core.koi_tools import (
    analyze_scene_mod_dependencies,
    export_scene_info_json,
    extract_scene_characters,
    inspect_scene_card,
    scene_dependency_report_to_text,
    scene_info_to_text,
)


_SCENE_EXTRACT_DIR_KEY = "koi_scene_extract_dir"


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
            _set_scene_path(self.owner, path, source_label="拖入场景卡")
            analyze_scene_card(self.owner)
            return True
        return super().eventFilter(source, event)


def setup_koi_scene_page(window):
    self = window
    self.tab_koi_scene.setObjectName("KoiScenePage")
    layout = QVBoxLayout(self.tab_koi_scene)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)

    group_actions, actions_layout = self.create_card("场景卡分析", "KoiSharePanel")
    _apply_scene_card_layout(actions_layout)
    hint = QLabel(
        "选择 KK/KKS Studio 场景卡 PNG，识别场景版本、声明对象数、内嵌角色线索、疑似 Mod 依赖，并可提取场景中的内嵌角色卡。"
    )
    hint.setObjectName("ToolHintLabel")
    hint.setWordWrap(True)
    actions_layout.addWidget(hint)

    row = QHBoxLayout()
    btn_select = QPushButton("选择场景卡")
    btn_select.setObjectName("PrimaryActionButton")
    btn_select.clicked.connect(lambda: select_scene_card(self))
    btn_analyze = QPushButton("分析场景")
    btn_analyze.clicked.connect(lambda: analyze_scene_card(self))
    btn_extract = QPushButton("提取内嵌角色")
    btn_extract.clicked.connect(lambda: extract_scene_embedded_characters(self))
    btn_export = QPushButton("导出场景 JSON")
    btn_export.clicked.connect(lambda: export_scene_json(self))
    for button in (btn_select, btn_analyze, btn_extract, btn_export):
        button.setFixedHeight(30)
    row.addWidget(btn_select)
    row.addWidget(btn_analyze)
    row.addWidget(btn_extract)
    row.addWidget(btn_export)
    row.addStretch(1)
    actions_layout.addLayout(row)

    self.koi_scene_path_label = QLabel("未选择场景卡。")
    self.koi_scene_path_label.setObjectName("ToolHintLabel")
    self.koi_scene_path_label.setWordWrap(True)
    actions_layout.addWidget(self.koi_scene_path_label)
    layout.addWidget(group_actions)

    group_mods, mods_layout = self.create_card("场景卡 Mod 依赖检查", "KoiSharePanel")
    _apply_scene_card_layout(mods_layout)
    mod_hint = QLabel("根据场景卡附加数据中的 GUID 线索，对比已设置的 KK/KKS Mods 目录与本地 Mod 仓库。该检查为只读启发式分析。")
    mod_hint.setObjectName("ToolHintLabel")
    mod_hint.setWordWrap(True)
    mods_layout.addWidget(mod_hint)

    mod_row = QHBoxLayout()
    self.koi_scene_game_combo = QComboBox()
    self.koi_scene_game_combo.setObjectName("ValueComboBox")
    self.koi_scene_game_combo.addItem("KK", "kk")
    self.koi_scene_game_combo.addItem("KKS", "kks")
    btn_check_mods = QPushButton("检查场景缺失 Mod")
    btn_check_mods.clicked.connect(lambda: check_scene_mods(self))
    btn_export_mods = QPushButton("导出依赖报告 TXT")
    btn_export_mods.clicked.connect(lambda: export_scene_mod_report(self))
    for button in (btn_check_mods, btn_export_mods):
        button.setFixedHeight(30)
    mod_row.addWidget(self.koi_scene_game_combo)
    mod_row.addWidget(btn_check_mods)
    mod_row.addWidget(btn_export_mods)
    mod_row.addStretch(1)
    mods_layout.addLayout(mod_row)
    layout.addWidget(group_mods)

    group_result, result_layout = self.create_card("场景分析结果", "KoiShareQueuePanel")
    _apply_scene_card_layout(result_layout)
    group_result.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    self.koi_scene_result = QTextEdit()
    self.koi_scene_result.setReadOnly(True)
    self.koi_scene_result.setMinimumHeight(300)
    self.koi_scene_result.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    self.koi_scene_result.setPlaceholderText("场景卡分析结果会显示在这里。")
    result_layout.addWidget(self.koi_scene_result)
    layout.addWidget(group_result, 1)
    _install_scene_card_drop_filter(self)


def _apply_scene_card_layout(card_layout):
    card_layout.setContentsMargins(18, 14, 18, 14)
    card_layout.setSpacing(7)


def select_scene_card(self):
    path, _ = QFileDialog.getOpenFileName(
        self,
        "选择 KK/KKS Studio 场景卡",
        "",
        "PNG 场景卡 (*.png);;所有文件 (*.*)",
    )
    if not path:
        return
    _set_scene_path(self, path, source_label="已选择场景卡")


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
        info = inspect_scene_card(path)
        ok = bool(info.is_png and info.is_scene)
    except Exception:
        ok = False
    cache[key] = ok
    if len(cache) > 64:
        cache.clear()
        cache[key] = ok
    return ok


def _scene_card_path_from_drop_event(self, event, *, require_scene: bool) -> str:
    paths = _drop_event_local_files(event)
    if len(paths) != 1:
        return ""
    path = paths[0]
    if not Path(path).is_file():
        return ""
    if require_scene and not _is_scene_card_drop_path(self, path):
        return ""
    return path


def _set_scene_path(self, path: str, *, source_label: str = "已选择场景卡") -> None:
    self.koi_scene_path = path
    self.koi_scene_last_info = None
    self.koi_scene_last_mod_report = None
    if hasattr(self, "koi_scene_path_label"):
        self.koi_scene_path_label.setText(path)
    if hasattr(self, "log"):
        self.log(f"[场景卡工具] {source_label}：{path}")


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


def analyze_scene_card(self):
    path = _scene_path(self)
    if not path:
        QMessageBox.information(self, "提示", "请先选择场景卡。")
        return
    try:
        info = inspect_scene_card(path)
        self.koi_scene_last_info = info
        self.koi_scene_result.setPlainText(scene_info_to_text(info))
        if hasattr(self, "log"):
            self.log(f"[场景卡工具] 分析完成：对象数 {info.object_count if info.object_count >= 0 else '-'}，内嵌角色 {info.embedded_character_count}，疑似依赖 {info.required_mod_count}。")
    except Exception as exc:
        QMessageBox.warning(self, "分析失败", str(exc))


def export_scene_json(self):
    info = getattr(self, "koi_scene_last_info", None)
    path = _scene_path(self)
    if info is None:
        if not path:
            QMessageBox.information(self, "提示", "请先选择并分析场景卡。")
            return
        info = inspect_scene_card(path)
        self.koi_scene_last_info = info
    default = str(Path(info.path).with_suffix(".koi_scene.json"))
    target, _ = QFileDialog.getSaveFileName(self, "导出场景 JSON", default, "JSON 文件 (*.json);;所有文件 (*.*)")
    if not target:
        return
    try:
        saved = export_scene_info_json(info, target)
        if hasattr(self, "log"):
            self.log(f"[场景卡工具] 已导出场景 JSON：{saved}")
        QMessageBox.information(self, "完成", f"已导出：\n{saved}")
    except Exception as exc:
        QMessageBox.warning(self, "导出失败", str(exc))


def extract_scene_embedded_characters(self):
    path = _scene_path(self)
    if not path:
        QMessageBox.information(self, "提示", "请先选择场景卡。")
        return
    default_dir = _default_scene_extract_dir(self, path)
    output_dir = QFileDialog.getExistingDirectory(self, "选择角色卡提取目录", default_dir)
    if not output_dir:
        return
    _remember_scene_extract_dir(self, output_dir)
    try:
        files = extract_scene_characters(path, output_dir)
        if not files:
            QMessageBox.information(self, "没有可提取角色", "未发现可提取的内嵌角色卡。")
            return
        text = "已提取角色卡：\n" + "\n".join(files)
        self.koi_scene_result.setPlainText(text)
        if hasattr(self, "log"):
            self.log(f"[场景卡工具] 已提取 {len(files)} 张内嵌角色卡到：{output_dir}")
        QDesktopServices.openUrl(QUrl.fromLocalFile(output_dir))
    except Exception as exc:
        QMessageBox.warning(self, "提取失败", str(exc))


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
        QMessageBox.information(self, "提示", "请先选择场景卡。")
        return
    game = _selected_game(self)
    mods, repo = _paths_from_settings(self, game)
    if not mods:
        QMessageBox.information(self, "提示", "请先在软件设置里配置对应游戏根目录或 Mods 目录。")
        return
    try:
        report = analyze_scene_mod_dependencies(path, mods, repo, game=game)
        self.koi_scene_last_mod_report = report
        self.koi_scene_result.setPlainText(scene_dependency_report_to_text(report))
        if hasattr(self, "log"):
            self.log(f"[场景卡工具] 场景依赖检查完成：所需 {len(report.required)}，缺失 {len(report.missing)}，仓库可补齐 {len(report.available)}。")
    except Exception as exc:
        QMessageBox.warning(self, "检查失败", str(exc))


def export_scene_mod_report(self):
    report = getattr(self, "koi_scene_last_mod_report", None)
    if report is None:
        QMessageBox.information(self, "提示", "请先执行场景缺失 Mod 检查。")
        return
    default = str(Path(report.card_path).with_suffix(".scene_mod_report.txt"))
    target, _ = QFileDialog.getSaveFileName(self, "导出场景依赖报告", default, "文本文件 (*.txt);;所有文件 (*.*)")
    if not target:
        return
    try:
        text = scene_dependency_report_to_text(report)
        Path(target).write_text(text, encoding="utf-8")
        if hasattr(self, "log"):
            self.log(f"[场景卡工具] 已导出场景依赖报告：{target}")
        QMessageBox.information(self, "完成", f"已导出：\n{target}")
    except Exception as exc:
        QMessageBox.warning(self, "导出失败", str(exc))
