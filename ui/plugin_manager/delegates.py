from __future__ import annotations

from PySide6.QtCore import QElapsedTimer, QEvent, QModelIndex, QObject, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPainter
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

from ui.themes import theme_color


class PluginEnabledSwitchDelegate(QStyledItemDelegate):
    toggleRequested = Signal(object, bool)

    def __init__(self, parent: QObject, theme_provider=None) -> None:
        super().__init__(parent)
        self._theme_provider = theme_provider
        self._pending: set[str] = set()
        self._animation: dict[str, dict[str, object]] = {}
        self._visual_state: dict[str, float] = {}
        self._clock = QElapsedTimer()
        self._clock.start()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._advance_animation)

    def set_pending(self, record, pending: bool) -> None:
        key = self.record_key(record)
        if pending:
            self._pending.add(key)
        else:
            self._pending.discard(key)
        view = self.parent()
        if view is not None:
            view.viewport().update()

    def animate(self, record, enabled: bool, *, duration_ms: int = 220) -> None:
        key = self.record_key(record)
        fallback = 1.0 if bool(getattr(record, "enabled", False)) else 0.0
        start = self._current_position(key, fallback)
        target = 1.0 if enabled else 0.0
        self._visual_state[key] = start
        self._animation[key] = {
            "start": start,
            "target": target,
            "started": self._clock.elapsed(),
            "duration": max(1, int(duration_ms)),
        }
        if not self._timer.isActive():
            self._timer.start()

    def settle(self, record, enabled: bool) -> None:
        key = self.record_key(record)
        value = 1.0 if enabled else 0.0
        self._animation.pop(key, None)
        self._visual_state[key] = value
        view = self.parent()
        if view is not None:
            view.viewport().update()

    def initStyleOption(self, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        super().initStyleOption(option, index)
        option.text = ""

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        clean = QStyleOptionViewItem(option)
        clean.state &= ~QStyle.StateFlag.State_HasFocus
        super().paint(painter, clean, index)
        record = index.data(Qt.ItemDataRole.UserRole)
        if record is None:
            return

        enabled = bool(getattr(record, "enabled", False))
        key = self.record_key(record)
        position = self._current_position(key, 1.0 if enabled else 0.0)
        theme = self._theme_provider() if callable(self._theme_provider) else None
        track_off = QColor(theme_color(theme, "field_border"))
        track_on = QColor(theme_color(theme, "accent"))
        thumb = QColor(theme_color(theme, "panel_bg"))
        border = QColor(theme_color(theme, "button_border"))
        rect = self.switch_rect(option)
        radius = rect.height() / 2.0
        knob_size = rect.height() - 6.0
        knob_x = rect.left() + 3.0 + position * (rect.width() - knob_size - 6.0)
        knob = QRectF(knob_x, rect.top() + 3.0, knob_size, knob_size)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._mix(track_off, track_on, position))
        painter.drawRoundedRect(rect, radius, radius)
        painter.setPen(border)
        painter.setBrush(thumb)
        painter.drawEllipse(knob)
        painter.restore()

    def editorEvent(self, event, model, option, index) -> bool:
        if not index.isValid():
            return False
        activate = False
        if event.type() == QEvent.Type.MouseButtonRelease and isinstance(event, QMouseEvent):
            activate = event.button() == Qt.MouseButton.LeftButton and self.switch_rect(option).contains(event.position())
        elif event.type() == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            activate = event.key() in {Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter}
        if not activate:
            return False
        record = index.data(Qt.ItemDataRole.UserRole)
        if record is None:
            return False
        if self.record_key(record) in self._pending:
            return True
        self.toggleRequested.emit(index, not bool(getattr(record, "enabled", False)))
        return True

    @staticmethod
    def switch_rect(option: QStyleOptionViewItem) -> QRectF:
        width, height = 42.0, 22.0
        return QRectF(
            option.rect.center().x() - width / 2.0,
            option.rect.center().y() - height / 2.0,
            width,
            height,
        )

    @staticmethod
    def _mix(start: QColor, end: QColor, amount: float) -> QColor:
        amount = max(0.0, min(1.0, amount))
        return QColor(
            round(start.red() + (end.red() - start.red()) * amount),
            round(start.green() + (end.green() - start.green()) * amount),
            round(start.blue() + (end.blue() - start.blue()) * amount),
            round(start.alpha() + (end.alpha() - start.alpha()) * amount),
        )

    def _advance_animation(self) -> None:
        active = False
        now = self._clock.elapsed()
        for key, state in list(self._animation.items()):
            duration = max(1, int(state["duration"]))
            progress = max(0.0, min(1.0, (now - int(state["started"])) / duration))
            eased = 1.0 - (1.0 - progress) ** 3
            start = float(state["start"])
            target = float(state["target"])
            self._visual_state[key] = start + (target - start) * eased
            if progress >= 1.0:
                self._visual_state[key] = target
                self._animation.pop(key, None)
                continue
            active = True
        view = self.parent()
        if view is not None:
            view.viewport().update()
        if not active:
            self._timer.stop()

    def _current_position(self, key: str, fallback: float) -> float:
        return float(self._visual_state.get(key, fallback))

    @staticmethod
    def record_key(record) -> str:
        path = str(getattr(record, "path", "") or "").replace("\\", "/").casefold()
        for suffix in (".dll.disabled", ".dll", ".dl_"):
            if path.endswith(suffix):
                path = path[:-len(suffix)]
                break
        guids = sorted(
            str(getattr(declaration, "guid", "")).strip().casefold()
            for declaration in (getattr(record, "declarations", None) or [])
            if str(getattr(declaration, "guid", "")).strip()
        )
        if guids:
            return "plugin:" + path + "|" + "|".join(guids)
        return "path:" + path
