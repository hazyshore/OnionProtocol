from __future__ import annotations


from app.i18n import tr

import time
import uuid

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy, QSlider

from ui.qt_lifecycle import qt_is_valid
from ui.themes import default_theme, theme_color


CARD_BROWSER_PAGE_INDEX = 2

_DEFAULT_STATUS_TEXT = tr("card_browser.send_card_paths_to_share_center.text_fb54b56c3a")
_STATUS_STYLES = {
    "normal": "#50fa7b",
    "empty": "#f1fa8c",
    "scan": "#f1fa8c",
    "thumbnail": "#8be9fd",
    "cache": "#a6e3a1",
    "warning": "#ffb86c",
    "error": "#ff5555",
}
_STATUS_THEME_TOKENS = {
    "normal": "success_text",
    "empty": "warning",
    "scan": "warning",
    "thumbnail": "accent",
    "cache": "success_text",
    "warning": "warning",
    "error": "danger",
}
_ROLE_RANK = {
    "fallback": 0,
    "background": 1,
    "foreground": 2,
}


class CardBrowserTitleToolbarController:
    """Owns the card browser controls embedded in the main title bar."""

    def __init__(self, window):
        self.window = window
        self.toolbar = None
        self.btn_kk = None
        self.btn_kks = None
        self.thumb_minus = None
        self.thumb_slider = None
        self.thumb_plus = None
        self.search = None
        self.status_label = None
        self._status_sources: dict[str, dict[str, object]] = {}
        self._status_tokens: dict[str, str] = {}
        self._default_title_margins = None

    def setup(self) -> None:
        top_bar = getattr(self.window, "top_bar", None)
        title_layout = getattr(top_bar, "title_area_layout", None)
        if title_layout is None or self.toolbar is not None:
            return

        toolbar = QFrame()
        toolbar.setObjectName("CardBrowserTitleToolbar")
        toolbar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        toolbar.setFixedHeight(44)
        toolbar_layout = QHBoxLayout(toolbar)
        toolbar_layout.setContentsMargins(0, 0, 0, 0)
        toolbar_layout.setSpacing(10)

        menu_button = QPushButton("☰")
        menu_button.setObjectName("CardBrowserTitleIconButton")
        menu_button.setFixedSize(30, 30)
        menu_button.setEnabled(False)
        toolbar_layout.addWidget(menu_button)

        title = QLabel(tr("card_browser.send_card_paths_to_share_center.text_fb54b56c3a"))
        title.setObjectName("CardBrowserTitleText")
        title.setMinimumWidth(96)
        toolbar_layout.addWidget(title)
        self.status_label = title
        self._render_status()

        toolbar_layout.addStretch(1)

        thumb_control = QFrame()
        thumb_control.setObjectName("CardBrowserTitleThumbControl")
        thumb_control.setFixedSize(226, 36)
        thumb_layout = QHBoxLayout(thumb_control)
        thumb_layout.setContentsMargins(10, 0, 10, 0)
        thumb_layout.setSpacing(8)

        self.thumb_minus = QPushButton("-")
        self.thumb_minus.setObjectName("CardBrowserTitleThumbButton")
        self.thumb_minus.setFixedSize(22, 28)
        self.thumb_minus.clicked.connect(lambda: self.nudge_thumb(-12))
        thumb_layout.addWidget(self.thumb_minus, 0, Qt.AlignmentFlag.AlignVCenter)

        self.thumb_slider = QSlider(Qt.Orientation.Horizontal)
        self.thumb_slider.setObjectName("CardBrowserTitleThumbSlider")
        self.thumb_slider.setRange(84, 208)
        self.thumb_slider.setValue(168)
        self.thumb_slider.setFixedSize(134, 22)
        self.thumb_slider.valueChanged.connect(self.on_thumb_changed)
        thumb_layout.addWidget(self.thumb_slider, 0, Qt.AlignmentFlag.AlignVCenter)

        self.thumb_plus = QPushButton("+")
        self.thumb_plus.setObjectName("CardBrowserTitleThumbButton")
        self.thumb_plus.setFixedSize(22, 28)
        self.thumb_plus.clicked.connect(lambda: self.nudge_thumb(12))
        thumb_layout.addWidget(self.thumb_plus, 0, Qt.AlignmentFlag.AlignVCenter)

        toolbar_layout.addWidget(thumb_control)

        self.search = QLineEdit()
        self.search.setObjectName("CardBrowserTitleSearch")
        self.search.setPlaceholderText(tr("card_browser.setup_ui.text_0af8a5b1d4"))
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(300)
        self.search.textChanged.connect(self.on_search_changed)
        toolbar_layout.addWidget(self.search)

        button_count = 3
        insert_index = max(1, title_layout.count() - button_count)
        title_layout.insertWidget(insert_index, toolbar, 1)
        toolbar.hide()

        self.toolbar = toolbar
        self._publish_legacy_attributes()

    def _publish_legacy_attributes(self) -> None:
        self.window.card_browser_title_toolbar = self.toolbar
        self.window.card_browser_title_btn_kk = self.btn_kk
        self.window.card_browser_title_btn_kks = self.btn_kks
        self.window.card_browser_title_thumb_minus = self.thumb_minus
        self.window.card_browser_title_thumb_slider = self.thumb_slider
        self.window.card_browser_title_thumb_plus = self.thumb_plus
        self.window.card_browser_title_search = self.search
        self.window.card_browser_title_status_label = self.status_label

    def _render_status(self) -> None:
        label = self.status_label
        if label is None:
            return
        if self._status_sources:
            source, task = max(
                self._status_sources.items(),
                key=lambda item: (
                    _ROLE_RANK.get(str(item[1].get("role", "foreground")), 2),
                    int(item[1].get("priority", 10) or 10),
                    float(item[1].get("started_at", 0.0) or 0.0),
                    item[0],
                ),
            )
            task["rendered"] = True
            text = str(task.get("text", "") or "")
            state = str(task.get("state", "normal") or "normal")
        else:
            text, state = _DEFAULT_STATUS_TEXT, "normal"
        text = self._normalize_status_text(text, state)
        theme = getattr(self.window, "current_theme", None) or default_theme()
        token = _STATUS_THEME_TOKENS.get(str(state or "normal"), "success_text")
        color = theme_color(theme, token)
        label.setText(text)
        label.setToolTip(text)
        label.setStyleSheet(
            "QLabel#CardBrowserTitleText {"
            f" color: {color};"
            " background: transparent;"
            " font-size: 15px;"
            " font-weight: 900;"
            " }"
        )

    def _normalize_status_text(self, text: str = "", state: str = "normal") -> str:
        value = str(text or _DEFAULT_STATUS_TEXT).strip() or _DEFAULT_STATUS_TEXT
        state_text = str(state or "normal").strip().lower()
        if state_text == "thumbnail":
            return tr("card_browser.prewarm_thumbnail_cache_background.text_6c47f2df55")
        if value.startswith(tr("card_browser.show_scan_progress.text_b37d3cfc62")) or value.startswith(tr("ui.normalize_status_text.text_9d4fe916c9")):
            return tr("card_browser.show_scan_progress.text_b37d3cfc62")
        return value

    def _status_role_for(self, source: str, state: str, role: str = "") -> str:
        value = str(role or "").strip().lower()
        if value in _ROLE_RANK:
            return value
        state_text = str(state or "").strip().lower()
        source_text = str(source or "").strip().lower()
        if state_text == "empty" or source_text == "empty":
            return "fallback"
        if state_text == "thumbnail" or "thumbnail" in source_text:
            return "background"
        return "foreground"

    def set_status(
        self,
        text: str = "",
        state: str = "normal",
        *,
        source: str = "manual",
        priority: int = 10,
        role: str = "",
        min_visible_ms: int = 0,
    ) -> str:
        source = str(source or "manual")
        state_text = str(state or "normal")
        task = self._status_sources.get(source)
        token = str(task.get("token", "")) if task else ""
        if task is not None and not bool(task.get("active", True)):
            task = None
            token = ""
        if not token:
            token = f"{source}:{uuid.uuid4().hex}"
        if task is None:
            task = {
                "started_at": time.monotonic(),
                "rendered": False,
            }
        task.update(
            {
                "token": token,
                "text": self._normalize_status_text(text, state_text),
                "state": state_text,
                "priority": int(priority),
                "role": self._status_role_for(source, state_text, role),
                "min_visible_ms": max(0, int(min_visible_ms)),
                "active": True,
            }
        )
        self._status_sources[source] = task
        self._status_tokens[token] = source
        self._render_status()
        return token

    def clear_status(self, source: str = "manual") -> None:
        self._clear_status_source(str(source or "manual"), force=True)
        self._render_status()

    def _clear_status_source(self, source: str, *, force: bool = False) -> None:
        task = self._status_sources.get(source)
        if task is None:
            return
        token = str(task.get("token", "") or "")
        if token:
            self._status_tokens.pop(token, None)
        if force:
            self._status_sources.pop(source, None)
            return
        if str(task.get("role", "") or "") == "background" and self._active_foreground_status_exists(source):
            self._status_sources.pop(source, None)
            return
        if not bool(task.get("rendered", False)):
            self._status_sources.pop(source, None)
            return
        task["active"] = False
        started = float(task.get("started_at", time.monotonic()) or time.monotonic())
        min_ms = max(0, int(task.get("min_visible_ms", 0) or 0))
        delay_ms = max(0, min_ms - int((time.monotonic() - started) * 1000))
        if delay_ms <= 0:
            self._status_sources.pop(source, None)
            return
        QTimer.singleShot(delay_ms, lambda task_source=source, task_token=token: self._clear_held_status(task_source, task_token))

    def _clear_held_status(self, source: str, token: str) -> None:
        task = self._status_sources.get(source)
        if task is None:
            return
        if str(task.get("token", "") or "") != str(token or ""):
            return
        if bool(task.get("active", False)):
            return
        self._status_sources.pop(source, None)
        if token:
            self._status_tokens.pop(token, None)
        self._render_status()

    def _active_foreground_status_exists(self, ignored_source: str = "") -> bool:
        for source, task in self._status_sources.items():
            if source == ignored_source:
                continue
            if str(task.get("role", "") or "") != "foreground":
                continue
            if bool(task.get("active", True)):
                return True
        return False

    def start_status_task(
        self,
        name: str,
        *,
        text: str = "",
        state: str = "normal",
        priority: int = 10,
        role: str = "foreground",
        min_visible_ms: int = 0,
    ) -> str:
        source = f"task:{str(name or 'task').strip() or 'task'}:{uuid.uuid4().hex}"
        return self.set_status(
            text,
            state,
            source=source,
            priority=priority,
            role=role,
            min_visible_ms=min_visible_ms,
        )

    def finish_status_task(self, token: str) -> None:
        source = self._status_tokens.get(str(token or ""))
        if source:
            self._clear_status_source(source, force=False)
            self._render_status()

    def _background_task_source(self, name: str) -> str:
        key = str(name or "background").strip() or "background"
        return f"background:{key}"

    def set_background_task_active(
        self,
        name: str,
        active: bool = True,
        *,
        text: str = "",
        state: str = "thumbnail",
        priority: int = 85,
        min_visible_ms: int = 1200,
    ) -> None:
        key = str(name or "background").strip() or "background"
        source = self._background_task_source(key)
        if active:
            self.set_status(
                text or tr("card_browser.prewarm_thumbnail_cache_background.text_6c47f2df55"),
                state,
                source=source,
                priority=priority,
                role="background",
                min_visible_ms=min_visible_ms,
            )
            return
        self._clear_status_source(source, force=False)
        self._render_status()

    def background_task_active(self, name: str) -> bool:
        task = self._status_sources.get(self._background_task_source(name))
        return bool(task and task.get("active", False))

    def _browser_has_folder(self, browser) -> bool:
        if browser is None:
            return False
        try:
            if str(getattr(browser, "folder", "") or "").strip():
                return True
            if list(getattr(browser, "_index_roots", []) or []):
                return True
            folder_paths = getattr(browser, "_folder_paths_by_key", {}) or {}
            return any(str(value or "").strip() for value in folder_paths.values())
        except RuntimeError:
            return False
        except Exception:
            return False

    def sync_empty_folder_status(self) -> None:
        browser = self.current_browser()
        if self._browser_has_folder(browser):
            self.clear_status("empty")
        elif browser is None or self._window_has_recent_folder():
            self.clear_status("empty")
        else:
            self.set_status(tr("ui.sync_empty_folder_status.text_1360587dd6"), "empty", source="empty", priority=1)

    def _window_has_recent_folder(self) -> bool:
        combo = getattr(self.window, "koi_manage_folder_line", None)
        if combo is None:
            return False
        try:
            if str(combo.currentText() or "").strip():
                return True
        except Exception:
            return False
        return False

    def _set_title_area_left_margin(self, visible: bool) -> None:
        top_bar = getattr(self.window, "top_bar", None)
        title_layout = getattr(top_bar, "title_area_layout", None)
        if title_layout is None:
            return
        margins = title_layout.contentsMargins()
        if self._default_title_margins is None:
            self._default_title_margins = (
                margins.left(),
                margins.top(),
                margins.right(),
                margins.bottom(),
            )
        left, top, right, bottom = self._default_title_margins
        title_layout.setContentsMargins(2 if visible else left, top, right, bottom)

    def current_browser(self):
        browser = getattr(self.window, "koi_manage_embedded_resource_browser", None)
        try:
            if bool(getattr(browser, "_managed_embed_removing", False)):
                return None
            if browser is not None and not qt_is_valid(browser):
                return None
            if browser is not None:
                browser.isVisible()
        except RuntimeError:
            return None
        return browser

    def choose_userdata(self, game: str) -> None:
        callback = getattr(self.window, "koi_manage_choose_userdata_folder", None)
        if callable(callback):
            callback(game)

    def on_search_changed(self, text: str) -> None:
        browser = self.current_browser()
        if browser is None or not hasattr(browser, "search_line"):
            return
        if browser.search_line.text() != text:
            browser.search_line.setText(text)

    def on_thumb_changed(self, value: int) -> None:
        browser = self.current_browser()
        if browser is None or not hasattr(browser, "thumb_slider"):
            return
        if browser.thumb_slider.value() != int(value):
            browser.thumb_slider.setValue(int(value))

    def nudge_thumb(self, delta: int) -> None:
        if self.thumb_slider is None:
            return
        value = self.thumb_slider.value() + int(delta)
        self.thumb_slider.setValue(max(self.thumb_slider.minimum(), min(self.thumb_slider.maximum(), value)))

    def sync(self) -> None:
        toolbar = self.toolbar
        top_bar = getattr(self.window, "top_bar", None)
        content_stack = getattr(self.window, "content_stack", None)
        if toolbar is None or content_stack is None:
            return

        visible = content_stack.currentIndex() == CARD_BROWSER_PAGE_INDEX
        toolbar.setVisible(visible)
        self._set_title_area_left_margin(visible)
        if top_bar is not None and hasattr(top_bar, "set_window_title_visible"):
            top_bar.set_window_title_visible(not visible)
        elif top_bar is not None and hasattr(top_bar, "title_label"):
            top_bar.title_label.setVisible(not visible)
        if not visible:
            return

        browser = self.current_browser()
        self.sync_empty_folder_status()
        if browser is None:
            return

        if self.thumb_slider is not None and hasattr(browser, "thumb_slider"):
            blocker = QSignalBlocker(self.thumb_slider)
            try:
                self.thumb_slider.setRange(browser.thumb_slider.minimum(), browser.thumb_slider.maximum())
                self.thumb_slider.setValue(browser.thumb_slider.value())
            finally:
                del blocker

        if self.search is not None and hasattr(browser, "search_line"):
            blocker = QSignalBlocker(self.search)
            try:
                self.search.setText(browser.search_line.text())
            finally:
                del blocker
