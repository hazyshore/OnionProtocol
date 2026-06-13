from __future__ import annotations

from datetime import datetime
from typing import Any

from PySide6.QtCore import QObject, Qt, QThread, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core import forum_checkin


ZOD_MOOD_OPTIONS = (
    ("开心", "kx"),
    ("难过", "ng"),
    ("郁闷", "yl"),
    ("无聊", "wl"),
    ("奋斗", "fd"),
)

CHECKIN_RUN_CHECKBOX_STYLE = """
QCheckBox::indicator {
    width: 18px;
    height: 18px;
    min-width: 18px;
    max-width: 18px;
    min-height: 18px;
    max-height: 18px;
    border-radius: 5px;
}
"""


def _now_text() -> str:
    return datetime.now().strftime("%H:%M:%S")


class CheckinWorker(QObject):
    log = Signal(str)
    site_status = Signal(str, str, str)
    progress = Signal(int)
    finished = Signal(dict)

    def __init__(self, sites: list[str], zod_config: dict[str, Any], mguawu_config: dict[str, Any], last_run: dict[str, str], force: bool = False) -> None:
        super().__init__()
        self.sites = list(sites)
        self.zod_config = dict(zod_config)
        self.mguawu_config = dict(mguawu_config)
        self.last_run = dict(last_run)
        self.force = bool(force)

    @Slot()
    def run(self) -> None:
        results: dict[str, dict[str, Any]] = {}
        total = max(len(self.sites), 1)
        for index, site in enumerate(self.sites, start=1):
            if site == "zod":
                results[site] = self._run_zod()
            elif site == "mguawu":
                results[site] = self._run_mguawu()
            self.progress.emit(int(index / total * 100))
        self.finished.emit(results)

    def _run_zod(self) -> dict[str, Any]:
        name = "ZODGame"
        self.site_status.emit("zod", "running", "正在签到")
        self.log.emit(f"[{_now_text()}] {name}: 开始")
        cfg: dict[str, Any] = {}
        try:
            if not self.force and forum_checkin.already_ran_date(self.last_run.get("zod", "")):
                message = "今天已经运行过，已跳过"
                self.log.emit(f"[{_now_text()}] {name}: {message}")
                self.site_status.emit("zod", "success", message)
                return {"success": True, "message": message, "skipped": True}

            cfg = dict(self.zod_config)
            if not str(cfg.get("cookie", "") or "").strip():
                raise forum_checkin.CheckinError("Cookie 未配置，请先保存 ZODGame Cookie")

            self.log.emit(f"[{_now_text()}] {name}: 验证登录状态")
            signer = forum_checkin.ZodSigner(cfg)
            if not signer.verify_login():
                if signer.last_error:
                    raise forum_checkin.CheckinError(f"无法连接 zodgame.xyz: {signer.last_error}")
                raise forum_checkin.CheckinError("Cookie 已过期或登录状态无效")

            self.log.emit(f"[{_now_text()}] {name}: 提交签到")
            result = signer.sign()
            if result.get("success"):
                message = str(result.get("message", "签到完成"))
                self.log.emit(f"[{_now_text()}] {name}: {message}")
                self.site_status.emit("zod", "success", message)
                return {"success": True, "message": message, "mark_ran": True}
            raise forum_checkin.CheckinError(str(result.get("message", "签到失败")))
        except Exception as exc:
            message = str(exc)
            try:
                forum_checkin.notify("ZODGame 签到失败", message, cfg)
            except Exception:
                pass
            self.log.emit(f"[{_now_text()}] {name}: 失败 - {message}")
            self.site_status.emit("zod", "error", message)
            return {"success": False, "message": message}

    def _run_mguawu(self) -> dict[str, Any]:
        name = "麻瓜屋"
        self.site_status.emit("mguawu", "running", "正在签到")
        self.log.emit(f"[{_now_text()}] {name}: 开始")
        cfg: dict[str, Any] = {}
        try:
            if not self.force and forum_checkin.already_ran_date(self.last_run.get("mguawu", "")):
                message = "今天已经运行过，已跳过"
                self.log.emit(f"[{_now_text()}] {name}: {message}")
                self.site_status.emit("mguawu", "success", message)
                return {"success": True, "message": message, "skipped": True}

            cfg = dict(self.mguawu_config)
            if not str(cfg.get("cookie", "") or "").strip():
                raise forum_checkin.CheckinError("Cookie 未配置，请先保存麻瓜屋 Cookie")

            client = forum_checkin.MguawuClient(cfg)
            self.log.emit(f"[{_now_text()}] {name}: 验证登录状态")
            if not client.check_login():
                raise forum_checkin.CheckinError("Cookie 已过期或登录状态无效")

            self.log.emit(f"[{_now_text()}] {name}: 提交签到")
            sign_result = client.sign()
            water_cfg = cfg.get("water_post", {}) if isinstance(cfg.get("water_post", {}), dict) else {}
            if water_cfg.get("enabled"):
                self.log.emit(f"[{_now_text()}] {name}: 执行水帖")
            water_result = client.water_post()

            parts = [str(sign_result.get("message", "") or "")]
            if water_result.get("message"):
                parts.append("水帖: " + str(water_result["message"]))
            message = " | ".join(part for part in parts if part)

            if sign_result.get("success") and water_result.get("success"):
                self.log.emit(f"[{_now_text()}] {name}: {message or '全部完成'}")
                self.site_status.emit("mguawu", "success", message or "全部完成")
                return {"success": True, "message": message, "mark_ran": True}
            raise forum_checkin.CheckinError(message or "部分任务失败")
        except Exception as exc:
            message = str(exc)
            try:
                forum_checkin.notify("麻瓜屋签到失败", message, cfg)
            except Exception:
                pass
            self.log.emit(f"[{_now_text()}] {name}: 失败 - {message}")
            self.site_status.emit("mguawu", "error", message)
            return {"success": False, "message": message}


def setup_checkin_page(window):
    self = window
    self.tab_checkin.setObjectName("CheckinPage")
    self.checkin_thread = None
    self.checkin_worker = None

    if not isinstance(getattr(self, "checkin_config", None), dict):
        self.checkin_config, migrated = forum_checkin.legacy_checkin_config()
    else:
        self.checkin_config = forum_checkin.normalize_checkin_config(getattr(self, "checkin_config", {}))
        migrated = []

    layout = QVBoxLayout(self.tab_checkin)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)

    status_row = QHBoxLayout()
    status_row.setContentsMargins(0, 0, 0, 0)
    status_row.setSpacing(8)
    group_zod, zod_layout = self.create_card("", "KoiSharePanel")
    group_mguawu, mguawu_layout = self.create_card("", "KoiSharePanel")
    group_zod.setMinimumHeight(150)
    group_mguawu.setMinimumHeight(150)
    _apply_checkin_card_layout(zod_layout)
    _apply_checkin_card_layout(mguawu_layout)
    _build_status_card(self, zod_layout, "zod", "ZODGame", "每日签到")
    _build_status_card(self, mguawu_layout, "mguawu", "麻瓜屋", "签到 · 水帖关闭")
    status_row.addWidget(group_zod)
    status_row.addWidget(group_mguawu)
    layout.addLayout(status_row)

    middle_row = QHBoxLayout()
    middle_row.setContentsMargins(0, 0, 0, 0)
    middle_row.setSpacing(8)

    group_config, config_layout = self.create_card("签到配置", "KoiSharePanel")
    _apply_checkin_card_layout(config_layout)
    group_config.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    self.checkin_tabs = QTabWidget()
    self.checkin_tabs.setObjectName("KoiShareTabs")
    self.checkin_tabs.addTab(_scroll_page(_build_zod_config_page(self)), "ZODGame")
    self.checkin_tabs.addTab(_scroll_page(_build_mguawu_config_page(self)), "麻瓜屋")
    config_layout.addWidget(self.checkin_tabs, 1)
    middle_row.addWidget(group_config, 3)

    group_log, log_layout = self.create_card("签到运行日志", "KoiShareQueuePanel")
    _apply_checkin_card_layout(log_layout)
    group_log.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    self.checkin_log_text = QTextEdit()
    self.checkin_log_text.setObjectName("LogConsole")
    self.checkin_log_text.setReadOnly(True)
    self.checkin_log_text.setPlaceholderText("签到任务输出会显示在这里。")
    self.checkin_log_text.setMinimumWidth(320)
    self.checkin_log_text.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    log_layout.addWidget(self.checkin_log_text, 1)
    middle_row.addWidget(group_log, 2)
    layout.addLayout(middle_row, 1)

    bottom_row = QHBoxLayout()
    bottom_row.setContentsMargins(0, 0, 0, 0)
    bottom_row.setSpacing(8)
    self.checkin_force_check = QCheckBox("忽略今日已运行标记")
    self.checkin_progress = QProgressBar()
    self.checkin_progress.setObjectName("TaskProgressBar")
    self.checkin_progress.setRange(0, 100)
    self.checkin_progress.setValue(0)
    self.checkin_progress.setTextVisible(False)
    self.checkin_progress.setVisible(False)
    self.btn_checkin_cookie_help = QPushButton("如何获取Cookie")
    self.btn_checkin_cookie_help.clicked.connect(lambda: show_cookie_help(self))
    self.btn_checkin_clear_log = QPushButton("清空日志")
    self.btn_checkin_clear_log.clicked.connect(self.checkin_log_text.clear)
    self.btn_checkin_save = QPushButton("保存配置")
    self.btn_checkin_save.clicked.connect(lambda: save_checkin_configs(self, show_message=True))
    self.btn_checkin_run = QPushButton("运行选中站点")
    self.btn_checkin_run.setObjectName("PrimaryActionButton")
    self.btn_checkin_run.clicked.connect(lambda: run_selected_checkin(self))
    for button in (self.btn_checkin_cookie_help, self.btn_checkin_clear_log, self.btn_checkin_save, self.btn_checkin_run):
        button.setFixedHeight(30)
    self.btn_checkin_cookie_help.setFixedWidth(128)
    self.btn_checkin_clear_log.setFixedWidth(88)
    self.btn_checkin_save.setFixedWidth(88)
    self.btn_checkin_run.setFixedWidth(132)
    bottom_row.addWidget(self.checkin_force_check)
    bottom_row.addWidget(self.btn_checkin_cookie_help)
    bottom_row.addWidget(self.checkin_progress, 1)
    bottom_row.addWidget(self.btn_checkin_clear_log)
    bottom_row.addWidget(self.btn_checkin_save)
    bottom_row.addWidget(self.btn_checkin_run)
    layout.addLayout(bottom_row)

    load_checkin_configs(self)
    refresh_checkin_last_run(self)


def _apply_checkin_card_layout(card_layout):
    card_layout.setContentsMargins(20, 14, 20, 14)
    card_layout.setSpacing(7)


def _build_status_card(self, layout, site: str, title: str, feature_text: str) -> None:
    title_row = QHBoxLayout()
    title_row.setContentsMargins(0, 0, 0, 0)
    title_row.setSpacing(8)
    title_label = QLabel(title)
    title_label.setObjectName("CheckinSiteTitle")
    status = QLabel("待命")
    status.setObjectName("QueueCountBadge")
    status.setAlignment(Qt.AlignmentFlag.AlignCenter)
    status.setMinimumWidth(76)
    status.setMinimumHeight(28)
    title_row.addWidget(title_label, 1)
    title_row.addStretch(1)
    title_row.addWidget(status, 0, Qt.AlignmentFlag.AlignTop)
    layout.addLayout(title_row)

    summary = QLabel(feature_text)
    summary.setObjectName("CheckinFeatureSummary")
    summary.setWordWrap(True)
    layout.addWidget(summary)
    if site == "mguawu":
        setattr(self, "checkin_mguawu_feature_summary", summary)

    condition_row = QHBoxLayout()
    condition_row.setContentsMargins(0, 4, 0, 0)
    condition_row.setSpacing(12)
    enabled = QCheckBox("参与运行")
    enabled.setObjectName("CheckinRunCheck")
    enabled.setChecked(True)
    enabled.setFixedHeight(24)
    enabled.setStyleSheet(CHECKIN_RUN_CHECKBOX_STYLE)
    condition_row.addWidget(enabled)
    condition_row.addStretch(1)
    layout.addLayout(condition_row)

    layout.addStretch(1)

    last = QLabel("上次：-")
    last.setObjectName("CheckinLastRunLabel")
    last.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    layout.addWidget(last)

    setattr(self, f"checkin_{site}_enabled", enabled)
    setattr(self, f"checkin_{site}_status", status)
    setattr(self, f"checkin_{site}_last_run", last)


def _scroll_page(page: QWidget) -> QScrollArea:
    scroll = QScrollArea()
    scroll.setObjectName("CheckinConfigScroll")
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.viewport().setObjectName("CheckinConfigViewport")
    scroll.setWidget(page)
    return scroll


def _build_zod_config_page(self) -> QWidget:
    page = QWidget()
    page.setObjectName("CheckinConfigPage")
    grid = _form_grid(page)

    self.checkin_zod_site = _line_edit("https://zodgame.xyz")
    self.checkin_zod_cookie = _text_edit("粘贴新的 Cookie；留空保存时会保留当前已保存 Cookie", 92)
    self.checkin_zod_mood = QComboBox()
    self.checkin_zod_mood.setObjectName("ValueComboBox")
    self.checkin_zod_mood.setMinimumHeight(38)
    for label, code in ZOD_MOOD_OPTIONS:
        self.checkin_zod_mood.addItem(label, code)
        self.checkin_zod_mood.setItemData(self.checkin_zod_mood.count() - 1, f"提交给网站的心情代码：{code}", Qt.ItemDataRole.ToolTipRole)
    self.checkin_zod_todaysay = _line_edit("random")

    _add_form_row(grid, 0, "站点地址", self.checkin_zod_site)
    _add_form_row(grid, 1, "Cookie", self.checkin_zod_cookie)
    _add_form_row(grid, 2, "心情", self.checkin_zod_mood)
    _add_form_row(grid, 3, "签到文字", self.checkin_zod_todaysay)
    grid.setRowStretch(4, 1)
    return page


def _build_mguawu_config_page(self) -> QWidget:
    page = QWidget()
    page.setObjectName("CheckinConfigPage")
    grid = _form_grid(page)

    self.checkin_mguawu_site = _line_edit("https://mguawu.org")
    self.checkin_mguawu_cookie = _text_edit("粘贴新的 Cookie；留空保存时会保留当前已保存 Cookie", 92)
    self.checkin_water_enabled = QCheckBox("启用水帖")
    self.checkin_water_enabled.setMinimumHeight(34)
    self.checkin_water_enabled.toggled.connect(lambda checked: _set_mguawu_water_state(self, checked))
    self.checkin_water_url = _line_edit("")
    self.checkin_water_content = _text_edit("支持 {date} 占位符", 92)

    _add_form_row(grid, 0, "站点地址", self.checkin_mguawu_site)
    _add_form_row(grid, 1, "Cookie", self.checkin_mguawu_cookie)
    _add_form_row(grid, 2, "水帖", self.checkin_water_enabled)
    _add_form_row(grid, 3, "水帖 URL", self.checkin_water_url)
    _add_form_row(grid, 4, "水帖内容", self.checkin_water_content)
    grid.setRowStretch(5, 1)
    return page


def _form_grid(page: QWidget) -> QGridLayout:
    grid = QGridLayout(page)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(12)
    grid.setVerticalSpacing(12)
    grid.setColumnStretch(1, 1)
    return grid


def _line_edit(placeholder: str) -> QLineEdit:
    line = QLineEdit()
    line.setObjectName("PathLineEdit")
    line.setPlaceholderText(placeholder)
    line.setMinimumHeight(38)
    return line


def _text_edit(placeholder: str, height: int) -> QTextEdit:
    edit = QTextEdit()
    edit.setPlaceholderText(placeholder)
    edit.setFixedHeight(height)
    edit.setAcceptRichText(False)
    return edit


def _set_combo_current_data(combo: QComboBox, value: str, fallback: str) -> None:
    index = combo.findData(value)
    if index < 0:
        index = combo.findData(fallback)
    combo.setCurrentIndex(max(0, index))


def _combo_current_data(combo: QComboBox, fallback: str) -> str:
    value = combo.currentData()
    return str(value or fallback)


def _add_form_row(grid: QGridLayout, row: int, label_text: str, widget: QWidget) -> None:
    label = QLabel(label_text)
    label.setObjectName("FormLabel")
    label.setMinimumWidth(108)
    label.setMinimumHeight(34)
    label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
    grid.addWidget(label, row, 0)
    grid.addWidget(widget, row, 1)


def _disabled_notify(value: Any) -> dict[str, Any]:
    notify = value if isinstance(value, dict) else {}
    return {
        "enabled": False,
        "serverchan_key": str(notify.get("serverchan_key", "") or ""),
        "bark_url": str(notify.get("bark_url", "") or ""),
    }


def load_checkin_configs(self) -> None:
    config = forum_checkin.normalize_checkin_config(getattr(self, "checkin_config", {}))
    self.checkin_config = config
    zod = config["zod"]
    mguawu = config["mguawu"]

    self.checkin_zod_site.setText(str(zod.get("site_url", "https://zodgame.xyz") or "https://zodgame.xyz"))
    _set_combo_current_data(self.checkin_zod_mood, str(zod.get("mood", "kx") or "kx"), "kx")
    self.checkin_zod_todaysay.setText(str(zod.get("todaysay", "random") or "random"))
    _set_cookie_state_label(self, "zod", str(zod.get("cookie", "") or "").strip())

    self.checkin_mguawu_site.setText(str(mguawu.get("site_url", "https://mguawu.org") or "https://mguawu.org"))
    water = mguawu.get("water_post", {}) if isinstance(mguawu.get("water_post", {}), dict) else {}
    self.checkin_water_enabled.setChecked(bool(water.get("enabled", False)))
    _set_mguawu_water_state(self, self.checkin_water_enabled.isChecked())
    self.checkin_water_url.setText(str(water.get("url", "") or ""))
    self.checkin_water_content.setPlainText(str(water.get("content", "") or ""))
    _set_cookie_state_label(self, "mguawu", str(mguawu.get("cookie", "") or "").strip())


def save_checkin_configs(self, show_message: bool = False) -> bool:
    try:
        config = forum_checkin.normalize_checkin_config(getattr(self, "checkin_config", {}))
        zod = dict(config["zod"])
        zod_cookie = self.checkin_zod_cookie.toPlainText().strip()
        zod["site_url"] = self.checkin_zod_site.text().strip() or "https://zodgame.xyz"
        if zod_cookie:
            zod["cookie"] = zod_cookie
        zod["mood"] = _combo_current_data(self.checkin_zod_mood, "kx")
        zod["todaysay"] = self.checkin_zod_todaysay.text().strip() or "random"
        zod["notify"] = _disabled_notify(zod.get("notify", {}))

        mguawu = dict(config["mguawu"])
        mguawu_cookie = self.checkin_mguawu_cookie.toPlainText().strip()
        mguawu["site_url"] = self.checkin_mguawu_site.text().strip() or "https://mguawu.org"
        if mguawu_cookie:
            mguawu["cookie"] = mguawu_cookie
        mguawu["water_post"] = {
            "enabled": self.checkin_water_enabled.isChecked(),
            "url": self.checkin_water_url.text().strip(),
            "content": self.checkin_water_content.toPlainText().strip(),
        }
        mguawu["notify"] = _disabled_notify(mguawu.get("notify", {}))
        self.checkin_config = forum_checkin.normalize_checkin_config(
            {"zod": zod, "mguawu": mguawu, "last_run": config.get("last_run", {})}
        )
        if hasattr(self, "save_config"):
            self.save_config()

        self.checkin_zod_cookie.clear()
        self.checkin_mguawu_cookie.clear()
        append_checkin_log(self, f"[{_now_text()}] 配置已保存。")
        _refresh_cookie_state_labels(self, zod, mguawu)
        if show_message:
            QMessageBox.information(self, "完成", "签到配置已保存。")
        return True
    except Exception as exc:
        append_checkin_log(self, f"[{_now_text()}] 配置保存失败：{exc}")
        return False


def _refresh_cookie_state_labels(self, zod: dict[str, Any], mguawu: dict[str, Any]) -> None:
    _set_cookie_state_label(self, "zod", str(zod.get("cookie", "") or "").strip())
    _set_cookie_state_label(self, "mguawu", str(mguawu.get("cookie", "") or "").strip())


def _set_cookie_state_label(self, site: str, cookie: str) -> None:
    label = getattr(self, f"checkin_{site}_cookie_state", None)
    saved = bool(str(cookie or "").strip())
    if label is not None:
        label.setText("Cookie 已保存" if saved else "Cookie 未保存")
        label.setProperty("cookieSaved", saved)
        label.style().unpolish(label)
        label.style().polish(label)
        label.update()
    _set_ready_hint(self, site, saved)


def _set_ready_hint(self, site: str, ready: bool) -> None:
    label = getattr(self, f"checkin_{site}_ready_hint", None)
    if label is None:
        return
    label.setText("配置就绪" if ready else "先保存 Cookie 后运行")
    label.setProperty("ready", bool(ready))
    label.style().unpolish(label)
    label.style().polish(label)
    label.update()


def _set_mguawu_water_state(self, enabled: bool) -> None:
    label = getattr(self, "checkin_mguawu_feature_summary", None)
    if label is None:
        return
    label.setText("签到 · 水帖已启用" if enabled else "签到 · 水帖关闭")
    label.setProperty("waterEnabled", bool(enabled))
    label.style().unpolish(label)
    label.style().polish(label)
    label.update()


def refresh_checkin_last_run(self) -> None:
    config = forum_checkin.normalize_checkin_config(getattr(self, "checkin_config", {}))
    last_run = config.get("last_run", {})
    self.checkin_zod_last_run.setText(f"上次：{forum_checkin.format_last_run_value(last_run.get('zod', ''))}")
    self.checkin_mguawu_last_run.setText(f"上次：{forum_checkin.format_last_run_value(last_run.get('mguawu', ''))}")


def run_selected_checkin(self) -> None:
    thread = getattr(self, "checkin_thread", None)
    if thread is not None and thread.isRunning():
        return

    sites: list[str] = []
    if self.checkin_zod_enabled.isChecked():
        sites.append("zod")
    if self.checkin_mguawu_enabled.isChecked():
        sites.append("mguawu")
    if not sites:
        QMessageBox.information(self, "提示", "请至少选择一个要运行的站点。")
        return
    if not save_checkin_configs(self):
        return

    update_checkin_site_status(self, "zod", "idle", "等待任务")
    update_checkin_site_status(self, "mguawu", "idle", "等待任务")
    self.checkin_progress.setValue(0)
    _set_checkin_busy(self, True)

    self.checkin_thread = QThread(self)
    config = forum_checkin.normalize_checkin_config(getattr(self, "checkin_config", {}))
    self.checkin_worker = CheckinWorker(
        sites,
        config["zod"],
        config["mguawu"],
        config.get("last_run", {}),
        self.checkin_force_check.isChecked(),
    )
    self.checkin_worker.moveToThread(self.checkin_thread)
    self.checkin_thread.started.connect(self.checkin_worker.run)
    self.checkin_worker.log.connect(lambda text: append_checkin_log(self, text))
    self.checkin_worker.site_status.connect(lambda site, state, message: update_checkin_site_status(self, site, state, message))
    self.checkin_worker.progress.connect(self.checkin_progress.setValue)
    self.checkin_worker.finished.connect(lambda results: on_checkin_finished(self, results))
    self.checkin_worker.finished.connect(self.checkin_thread.quit)
    self.checkin_worker.finished.connect(self.checkin_worker.deleteLater)
    self.checkin_thread.finished.connect(self.checkin_thread.deleteLater)
    self.checkin_thread.finished.connect(lambda: _clear_checkin_thread(self))
    self.checkin_thread.start()


def append_checkin_log(self, message: str) -> None:
    if hasattr(self, "checkin_log_text"):
        self.checkin_log_text.append(str(message))
    if hasattr(self, "log"):
        self.log(f"[签到助手] {message}")


def show_cookie_help(self) -> None:
    site_index = self.checkin_tabs.currentIndex() if hasattr(self, "checkin_tabs") else 0
    site_name = "麻瓜屋" if site_index == 1 else "ZODGame"
    site_url = "https://mguawu.org" if site_index == 1 else "https://zodgame.xyz"
    request_name = "mguawu.org" if site_index == 1 else "zodgame.xyz"
    guide = (
        f"[{_now_text()}] 如何获取 {site_name} Cookie\n"
        f"适用于 Chrome / Edge 浏览器。\n\n"
        f"1. 打开网站并确认已经登录：{site_url}\n"
        "2. 打开开发者工具：按 F12；如果 F12 没反应，可以右键网页空白处，选择“检查”。\n"
        "3. 在开发者工具顶部切到“网络”或“Network”标签页。\n"
        "4. 保持开发者工具打开，按 F5 刷新网页。刷新后，网络请求列表会出现很多条记录。\n"
        f"5. 在请求列表里选择主页请求，名称通常是 `{request_name}`，类型通常是“文档 / document”。\n"
        "   不要选择 js、css、png、svg、字体、thumbnail 等静态资源请求。\n"
        "6. 点中这条主页请求后，在右侧详情区域打开“标头”或“Headers”。\n"
        "7. 在“标头 / Headers”里面找到“请求标头 / Request Headers”。\n"
        "8. 在“请求标头 / Request Headers”中找到 `Cookie` 字段。\n"
        "9. 复制 `Cookie` 右侧的完整内容。只复制值，不要复制 `Cookie:` 这个字段名。\n"
        "10. 回到签到助手，把复制的内容粘贴到 Cookie 输入框，然后点击“保存配置”。\n\n"
        "如果找不到 Cookie：\n"
        "- 先确认网页右上角已经是登录状态。\n"
        "- 回到“网络 / Network”页后再刷新一次网页。\n"
        "- 优先选择名称是站点域名、类型是“文档 / document”的请求。\n\n"
        "安全提醒：Cookie 等同登录凭证，不要发给别人，不要公开展示。"
    )
    append_checkin_log(self, guide)
    if hasattr(self, "checkin_log_text"):
        self.checkin_log_text.setFocus()


def update_checkin_site_status(self, site: str, state: str, message: str) -> None:
    status = getattr(self, f"checkin_{site}_status", None)
    if status is not None:
        status_text = {"idle": "待命", "running": "运行中", "success": "完成", "error": "失败"}.get(state, "待命")
        status.setText(status_text)
        status.setProperty("checkinState", state)
        status.style().unpolish(status)
        status.style().polish(status)
        status.update()


def on_checkin_finished(self, results: dict[str, dict[str, Any]]) -> None:
    config = forum_checkin.normalize_checkin_config(getattr(self, "checkin_config", {}))
    changed = False
    for site, result in results.items():
        if result.get("success") and result.get("mark_ran"):
            config["last_run"][site] = forum_checkin.today_text()
            changed = True
    if changed:
        self.checkin_config = config
        if hasattr(self, "save_config"):
            self.save_config()
    _set_checkin_busy(self, False)
    refresh_checkin_last_run(self)
    failed = [site for site, result in results.items() if not result.get("success")]
    append_checkin_log(self, f"[{_now_text()}] 任务结束：{'存在失败项' if failed else '全部完成'}")


def _set_checkin_busy(self, busy: bool) -> None:
    if hasattr(self, "checkin_progress"):
        self.checkin_progress.setVisible(bool(busy))
        if not busy:
            self.checkin_progress.setValue(0)
    for widget in (
        self.btn_checkin_run,
        self.btn_checkin_save,
        self.btn_checkin_clear_log,
        self.btn_checkin_cookie_help,
        self.checkin_zod_enabled,
        self.checkin_mguawu_enabled,
        self.checkin_force_check,
    ):
        widget.setEnabled(not busy)


def _clear_checkin_thread(self) -> None:
    self.checkin_thread = None
    self.checkin_worker = None
