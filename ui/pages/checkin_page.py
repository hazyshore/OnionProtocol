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

from app.i18n import tr
from core import forum_checkin
from ui.tab_utils import make_tool_tabs_transparent


ZOD_MOOD_CODES = ("kx", "ng", "yl", "wl", "fd")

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
        self.site_status.emit("zod", "running", tr("checkin.status.signing"))
        self.log.emit(tr("checkin.log.site", time=_now_text(), site=name, message=tr("checkin.action.start")))
        cfg: dict[str, Any] = {}
        try:
            if not self.force and forum_checkin.already_ran_date(self.last_run.get("zod", "")):
                message = tr("checkin.result.already_ran")
                self.log.emit(tr("checkin.log.site", time=_now_text(), site=name, message=message))
                self.site_status.emit("zod", "success", message)
                return {"success": True, "message": message, "skipped": True}

            cfg = dict(self.zod_config)
            if not str(cfg.get("cookie", "") or "").strip():
                raise forum_checkin.CheckinError(tr("checkin.error.cookie_missing", site=name))

            self.log.emit(tr("checkin.log.site", time=_now_text(), site=name, message=tr("checkin.action.verify_login")))
            signer = forum_checkin.ZodSigner(cfg)
            if not signer.verify_login():
                if signer.last_error:
                    raise forum_checkin.CheckinError(tr("checkin.error.connect", host="zodgame.xyz", error=signer.last_error))
                raise forum_checkin.CheckinError(tr("checkin.error.login_invalid"))

            self.log.emit(tr("checkin.log.site", time=_now_text(), site=name, message=tr("checkin.action.submit")))
            result = signer.sign()
            if result.get("success"):
                message = str(result.get("message", tr("checkin.result.completed")))
                self.log.emit(tr("checkin.log.site", time=_now_text(), site=name, message=message))
                self.site_status.emit("zod", "success", message)
                return {"success": True, "message": message, "mark_ran": True}
            raise forum_checkin.CheckinError(str(result.get("message", tr("checkin.result.failed"))))
        except Exception as exc:
            message = str(exc)
            try:
                forum_checkin.notify(tr("checkin.notify.failed", site=name), message, cfg)
            except Exception:
                pass
            self.log.emit(tr("checkin.log.failure", time=_now_text(), site=name, message=message))
            self.site_status.emit("zod", "error", message)
            return {"success": False, "message": message}

    def _run_mguawu(self) -> dict[str, Any]:
        name = tr("checkin.site.mguawu")
        self.site_status.emit("mguawu", "running", tr("checkin.status.signing"))
        self.log.emit(tr("checkin.log.site", time=_now_text(), site=name, message=tr("checkin.action.start")))
        cfg: dict[str, Any] = {}
        try:
            if not self.force and forum_checkin.already_ran_date(self.last_run.get("mguawu", "")):
                message = tr("checkin.result.already_ran")
                self.log.emit(tr("checkin.log.site", time=_now_text(), site=name, message=message))
                self.site_status.emit("mguawu", "success", message)
                return {"success": True, "message": message, "skipped": True}

            cfg = dict(self.mguawu_config)
            if not str(cfg.get("cookie", "") or "").strip():
                raise forum_checkin.CheckinError(tr("checkin.error.cookie_missing", site=name))

            client = forum_checkin.MguawuClient(cfg)
            self.log.emit(tr("checkin.log.site", time=_now_text(), site=name, message=tr("checkin.action.verify_login")))
            if not client.check_login():
                raise forum_checkin.CheckinError(tr("checkin.error.login_invalid"))

            self.log.emit(tr("checkin.log.site", time=_now_text(), site=name, message=tr("checkin.action.submit")))
            sign_result = client.sign()
            water_cfg = cfg.get("water_post", {}) if isinstance(cfg.get("water_post", {}), dict) else {}
            if water_cfg.get("enabled"):
                self.log.emit(tr("checkin.log.site", time=_now_text(), site=name, message=tr("checkin.action.water_post")))
            water_result = client.water_post()

            parts = [str(sign_result.get("message", "") or "")]
            if water_result.get("message"):
                parts.append(tr("checkin.result.water_post", message=water_result["message"]))
            message = " | ".join(part for part in parts if part)

            if sign_result.get("success") and water_result.get("success"):
                completed = message or tr("checkin.result.all_completed")
                self.log.emit(tr("checkin.log.site", time=_now_text(), site=name, message=completed))
                self.site_status.emit("mguawu", "success", completed)
                return {"success": True, "message": message, "mark_ran": True}
            raise forum_checkin.CheckinError(message or tr("checkin.result.partial_failure"))
        except Exception as exc:
            message = str(exc)
            try:
                forum_checkin.notify(tr("checkin.notify.failed", site=name), message, cfg)
            except Exception:
                pass
            self.log.emit(tr("checkin.log.failure", time=_now_text(), site=name, message=message))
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
    _build_status_card(self, zod_layout, "zod", "ZODGame", tr("checkin.feature.daily"))
    _build_status_card(self, mguawu_layout, "mguawu", tr("checkin.site.mguawu"), tr("checkin.feature.water_disabled"))
    status_row.addWidget(group_zod)
    status_row.addWidget(group_mguawu)
    layout.addLayout(status_row)

    middle_row = QHBoxLayout()
    middle_row.setContentsMargins(0, 0, 0, 0)
    middle_row.setSpacing(8)

    group_config, config_layout = self.create_card(tr("checkin.config.title"), "KoiSharePanel")
    _apply_checkin_card_layout(config_layout)
    group_config.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    self.checkin_tabs = QTabWidget(group_config)
    self.checkin_tabs.setObjectName("KoiShareTabs")
    make_tool_tabs_transparent(self.checkin_tabs)
    self.checkin_tabs.addTab(_scroll_page(_build_zod_config_page(self, group_config), group_config), "ZODGame")
    self.checkin_tabs.addTab(_scroll_page(_build_mguawu_config_page(self, group_config), group_config), tr("checkin.site.mguawu"))
    config_layout.addWidget(self.checkin_tabs, 1)
    middle_row.addWidget(group_config, 3)

    group_log, log_layout = self.create_card(tr("checkin.log.title"), "KoiShareQueuePanel")
    _apply_checkin_card_layout(log_layout)
    group_log.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    self.checkin_log_text = QTextEdit(group_log)
    self.checkin_log_text.setObjectName("LogConsole")
    self.checkin_log_text.setReadOnly(True)
    self.checkin_log_text.setPlaceholderText(tr("checkin.log.placeholder"))
    self.checkin_log_text.setMinimumWidth(320)
    self.checkin_log_text.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    log_layout.addWidget(self.checkin_log_text, 1)
    middle_row.addWidget(group_log, 2)
    layout.addLayout(middle_row, 1)

    bottom_row = QHBoxLayout()
    bottom_row.setContentsMargins(0, 0, 0, 0)
    bottom_row.setSpacing(8)
    self.checkin_force_check = QCheckBox(tr("checkin.force"), self.tab_checkin)
    self.checkin_progress = QProgressBar(self.tab_checkin)
    self.checkin_progress.setObjectName("TaskProgressBar")
    self.checkin_progress.setRange(0, 100)
    self.checkin_progress.setValue(0)
    self.checkin_progress.setTextVisible(False)
    self.checkin_progress.setVisible(False)
    self.btn_checkin_cookie_help = QPushButton(tr("checkin.cookie_help.button"), self.tab_checkin)
    self.btn_checkin_cookie_help.clicked.connect(lambda: show_cookie_help(self))
    self.btn_checkin_clear_log = QPushButton(tr("checkin.clear_log"), self.tab_checkin)
    self.btn_checkin_clear_log.clicked.connect(self.checkin_log_text.clear)
    self.btn_checkin_save = QPushButton(tr("checkin.save"), self.tab_checkin)
    self.btn_checkin_save.clicked.connect(lambda: save_checkin_configs(self, show_message=True))
    self.btn_checkin_run = QPushButton(tr("checkin.run"), self.tab_checkin)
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
    parent = layout.parentWidget()
    title_row = QHBoxLayout()
    title_row.setContentsMargins(0, 0, 0, 0)
    title_row.setSpacing(8)
    title_label = QLabel(title, parent)
    title_label.setObjectName("CheckinSiteTitle")
    status = QLabel(tr("checkin.status.idle"), parent)
    status.setObjectName("QueueCountBadge")
    status.setAlignment(Qt.AlignmentFlag.AlignCenter)
    status.setMinimumWidth(76)
    status.setMinimumHeight(28)
    title_row.addWidget(title_label, 1)
    title_row.addStretch(1)
    title_row.addWidget(status, 0, Qt.AlignmentFlag.AlignTop)
    layout.addLayout(title_row)

    summary = QLabel(feature_text, parent)
    summary.setObjectName("CheckinFeatureSummary")
    summary.setWordWrap(True)
    layout.addWidget(summary)
    if site == "mguawu":
        setattr(self, "checkin_mguawu_feature_summary", summary)

    condition_row = QHBoxLayout()
    condition_row.setContentsMargins(0, 4, 0, 0)
    condition_row.setSpacing(12)
    enabled = QCheckBox(tr("checkin.enabled"), parent)
    enabled.setChecked(True)
    enabled.setFixedHeight(24)
    condition_row.addWidget(enabled)
    condition_row.addStretch(1)
    layout.addLayout(condition_row)

    layout.addStretch(1)

    last = QLabel(tr("checkin.last_run", value="-"), parent)
    last.setObjectName("CheckinLastRunLabel")
    last.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    layout.addWidget(last)

    setattr(self, f"checkin_{site}_enabled", enabled)
    setattr(self, f"checkin_{site}_status", status)
    setattr(self, f"checkin_{site}_last_run", last)


def _scroll_page(page: QWidget, parent=None) -> QScrollArea:
    scroll = QScrollArea(parent)
    scroll.setObjectName("CheckinConfigScroll")
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.viewport().setObjectName("CheckinConfigViewport")
    scroll.setWidget(page)
    return scroll


def _build_zod_config_page(self, parent=None) -> QWidget:
    page = QWidget(parent)
    page.setObjectName("CheckinConfigPage")
    grid = _form_grid(page)

    self.checkin_zod_site = _line_edit("https://zodgame.xyz", page)
    self.checkin_zod_cookie = _text_edit(tr("checkin.cookie.placeholder"), 92, page)
    self.checkin_zod_mood = QComboBox(page)
    self.checkin_zod_mood.setObjectName("ValueComboBox")
    self.checkin_zod_mood.setMinimumHeight(38)
    for code in ZOD_MOOD_CODES:
        self.checkin_zod_mood.addItem(tr(f"checkin.mood.{code}"), code)
        self.checkin_zod_mood.setItemData(
            self.checkin_zod_mood.count() - 1,
            tr("checkin.mood.tooltip", code=code),
            Qt.ItemDataRole.ToolTipRole,
        )
    self.checkin_zod_todaysay = _line_edit("random", page)

    _add_form_row(grid, 0, tr("checkin.field.site_url"), self.checkin_zod_site)
    _add_form_row(grid, 1, "Cookie", self.checkin_zod_cookie)
    _add_form_row(grid, 2, tr("checkin.field.mood"), self.checkin_zod_mood)
    _add_form_row(grid, 3, tr("checkin.field.message"), self.checkin_zod_todaysay)
    grid.setRowStretch(4, 1)
    return page


def _build_mguawu_config_page(self, parent=None) -> QWidget:
    page = QWidget(parent)
    page.setObjectName("CheckinConfigPage")
    grid = _form_grid(page)

    self.checkin_mguawu_site = _line_edit("https://mguawu.org", page)
    self.checkin_mguawu_cookie = _text_edit(tr("checkin.cookie.placeholder"), 92, page)
    self.checkin_water_enabled = QCheckBox(tr("checkin.water.enabled"), page)
    self.checkin_water_enabled.setMinimumHeight(34)
    self.checkin_water_enabled.toggled.connect(lambda checked: _set_mguawu_water_state(self, checked))
    self.checkin_water_url = _line_edit("", page)
    self.checkin_water_content = _text_edit(tr("checkin.water.content_placeholder"), 92, page)

    _add_form_row(grid, 0, tr("checkin.field.site_url"), self.checkin_mguawu_site)
    _add_form_row(grid, 1, "Cookie", self.checkin_mguawu_cookie)
    _add_form_row(grid, 2, tr("checkin.field.water_post"), self.checkin_water_enabled)
    _add_form_row(grid, 3, tr("checkin.field.water_url"), self.checkin_water_url)
    _add_form_row(grid, 4, tr("checkin.field.water_content"), self.checkin_water_content)
    grid.setRowStretch(5, 1)
    return page


def _form_grid(page: QWidget) -> QGridLayout:
    grid = QGridLayout(page)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(12)
    grid.setVerticalSpacing(12)
    grid.setColumnStretch(1, 1)
    return grid


def _line_edit(placeholder: str, parent=None) -> QLineEdit:
    line = QLineEdit(parent)
    line.setObjectName("PathLineEdit")
    line.setPlaceholderText(placeholder)
    line.setMinimumHeight(38)
    return line


def _text_edit(placeholder: str, height: int, parent=None) -> QTextEdit:
    edit = QTextEdit(parent)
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
        append_checkin_log(self, tr("checkin.log.config_saved", time=_now_text()))
        _refresh_cookie_state_labels(self, zod, mguawu)
        if show_message:
            QMessageBox.information(self, tr("common.completed"), tr("checkin.config.saved"))
        return True
    except Exception as exc:
        append_checkin_log(self, tr("checkin.log.config_save_failed", time=_now_text(), error=exc))
        return False


def _refresh_cookie_state_labels(self, zod: dict[str, Any], mguawu: dict[str, Any]) -> None:
    _set_cookie_state_label(self, "zod", str(zod.get("cookie", "") or "").strip())
    _set_cookie_state_label(self, "mguawu", str(mguawu.get("cookie", "") or "").strip())


def _set_cookie_state_label(self, site: str, cookie: str) -> None:
    label = getattr(self, f"checkin_{site}_cookie_state", None)
    saved = bool(str(cookie or "").strip())
    if label is not None:
        label.setText(tr("checkin.cookie.saved") if saved else tr("checkin.cookie.not_saved"))
        label.setProperty("cookieSaved", saved)
        label.style().unpolish(label)
        label.style().polish(label)
        label.update()
    _set_ready_hint(self, site, saved)


def _set_ready_hint(self, site: str, ready: bool) -> None:
    label = getattr(self, f"checkin_{site}_ready_hint", None)
    if label is None:
        return
    label.setText(tr("checkin.ready") if ready else tr("checkin.ready.save_cookie"))
    label.setProperty("ready", bool(ready))
    label.style().unpolish(label)
    label.style().polish(label)
    label.update()


def _set_mguawu_water_state(self, enabled: bool) -> None:
    label = getattr(self, "checkin_mguawu_feature_summary", None)
    if label is None:
        return
    label.setText(tr("checkin.feature.water_enabled") if enabled else tr("checkin.feature.water_disabled"))
    label.setProperty("waterEnabled", bool(enabled))
    label.style().unpolish(label)
    label.style().polish(label)
    label.update()


def refresh_checkin_last_run(self) -> None:
    config = forum_checkin.normalize_checkin_config(getattr(self, "checkin_config", {}))
    last_run = config.get("last_run", {})
    self.checkin_zod_last_run.setText(tr("checkin.last_run", value=forum_checkin.format_last_run_value(last_run.get("zod", ""))))
    self.checkin_mguawu_last_run.setText(tr("checkin.last_run", value=forum_checkin.format_last_run_value(last_run.get("mguawu", ""))))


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
        QMessageBox.information(self, tr("common.information"), tr("checkin.error.no_site"))
        return
    if not save_checkin_configs(self):
        return

    update_checkin_site_status(self, "zod", "idle", tr("checkin.status.waiting"))
    update_checkin_site_status(self, "mguawu", "idle", tr("checkin.status.waiting"))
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
        self.log(tr("checkin.log.app", message=message))


def show_cookie_help(self) -> None:
    site_index = self.checkin_tabs.currentIndex() if hasattr(self, "checkin_tabs") else 0
    site_name = tr("checkin.site.mguawu") if site_index == 1 else "ZODGame"
    site_url = "https://mguawu.org" if site_index == 1 else "https://zodgame.xyz"
    request_name = "mguawu.org" if site_index == 1 else "zodgame.xyz"
    guide = tr(
        "checkin.cookie_help.guide",
        time=_now_text(),
        site=site_name,
        url=site_url,
        request=request_name,
    )
    append_checkin_log(self, guide)
    if hasattr(self, "checkin_log_text"):
        self.checkin_log_text.setFocus()


def update_checkin_site_status(self, site: str, state: str, message: str) -> None:
    status = getattr(self, f"checkin_{site}_status", None)
    if status is not None:
        status_text = {
            "idle": tr("checkin.status.idle"),
            "running": tr("checkin.status.running"),
            "success": tr("checkin.status.success"),
            "error": tr("checkin.status.error"),
        }.get(state, tr("checkin.status.idle"))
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
    result = tr("checkin.result.has_failures") if failed else tr("checkin.result.all_completed")
    append_checkin_log(self, tr("checkin.log.task_finished", time=_now_text(), result=result))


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
