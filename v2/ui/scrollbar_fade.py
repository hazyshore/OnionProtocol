from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPropertyAnimation, Qt, QTimer
from PySide6.QtWidgets import QApplication, QAbstractScrollArea, QGraphicsOpacityEffect, QScrollBar, QWidget

from ui.floating_scrollbars import (
    FloatingScrollBars,
    OVERLAY_SCROLLBAR_INSTALLED_PROPERTY,
    OVERLAY_SCROLLBAR_OBJECT_NAME,
)


_FLOATING_SCROLLBAR_NAME = "ResourceBrowserFloatingScrollBar"
_INSTALL_PROPERTY = "_onion_scrollbar_fade_installed"
_FILTER_PROPERTY = "_onion_scrollbar_fade_filter_installed"


class _ScrollBarFadeState:
    def __init__(self, owner: QObject, bar: QScrollBar):
        self.effect = QGraphicsOpacityEffect(bar)
        self.effect.setOpacity(0.0)
        bar.setGraphicsEffect(self.effect)

        self.animation = QPropertyAnimation(self.effect, b"opacity", owner)
        self.animation.setDuration(180)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)

        self.hide_timer = QTimer(owner)
        self.hide_timer.setSingleShot(True)
        self.hide_timer.setInterval(900)


class ScrollBarFadeController(QObject):
    """Apply the resource-browser fade behavior to ordinary Qt scrollbars."""

    def __init__(self, app: QApplication):
        super().__init__(app)
        self._enabled = True
        self._states: dict[QScrollBar, _ScrollBarFadeState] = {}
        self._bar_areas: dict[QScrollBar, QAbstractScrollArea] = {}
        self._overlays: dict[QAbstractScrollArea, FloatingScrollBars] = {}
        app.aboutToQuit.connect(self.dispose)

    def scan_existing_widgets(self) -> None:
        """Compatibility no-op.

        Global QApplication.allWidgets() scanning can recurse inside Shiboken in
        Nuitka builds.  Call register_widget/register_widgets for explicit
        scroll areas instead.
        """
        return

    def register_widget(self, widget) -> None:
        self._register_from_object(widget)

    def register_widgets(self, widgets) -> None:
        for widget in widgets:
            if widget is not None:
                self.register_widget(widget)

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        if not self._enabled or QApplication.closingDown():
            return False
        try:
            event_type = event.type()
            if event_type in {QEvent.Type.Enter, QEvent.Type.MouseMove, QEvent.Type.Wheel}:
                for bar in self._bars_for_object(watched):
                    self._fade_to(bar, 1.0)
                    self._schedule_hide(bar)
            elif event_type == QEvent.Type.Leave:
                for bar in self._bars_for_object(watched):
                    QTimer.singleShot(40, lambda current=bar: self._hide_if_idle(current))
        except Exception:
            return False

        return False

    def _register_from_object(self, obj) -> None:
        if not self._enabled or QApplication.closingDown():
            return
        if isinstance(obj, QAbstractScrollArea):
            self._register_area(obj)
        elif isinstance(obj, QScrollBar):
            self._register_bar(obj)
        elif isinstance(obj, QWidget):
            for area in obj.findChildren(QAbstractScrollArea):
                self._register_area(area)
            for bar in obj.findChildren(QScrollBar):
                self._register_bar(bar)

    def _register_area(self, area: QAbstractScrollArea) -> None:
        if self._install_overlay_scrollbars(area):
            return
        self._install_filter(area)
        self._install_filter(area.viewport())
        self._register_bar(area.verticalScrollBar(), area)
        self._register_bar(area.horizontalScrollBar(), area)

    def _install_overlay_scrollbars(self, area: QAbstractScrollArea) -> bool:
        if area is None or QApplication.closingDown():
            return False
        if bool(area.property(OVERLAY_SCROLLBAR_INSTALLED_PROPERTY)):
            return True
        if area.findChild(QScrollBar, _FLOATING_SCROLLBAR_NAME) is not None:
            return True

        vertical_policy = area.verticalScrollBarPolicy()
        horizontal_policy = area.horizontalScrollBarPolicy()
        use_vertical = vertical_policy != Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        use_horizontal = horizontal_policy != Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        if not use_vertical and not use_horizontal:
            return False

        try:
            overlay = FloatingScrollBars(area, vertical=use_vertical, horizontal=use_horizontal)
        except Exception:
            return False
        self._overlays[area] = overlay
        area.destroyed.connect(lambda _obj=None, current=area: self._overlays.pop(current, None))
        return True

    def _register_bar(self, bar: QScrollBar | None, area: QAbstractScrollArea | None = None) -> None:
        if not self._enabled or QApplication.closingDown():
            return
        if bar is None or bar.objectName() in {_FLOATING_SCROLLBAR_NAME, OVERLAY_SCROLLBAR_OBJECT_NAME}:
            return
        if bool(bar.property(_INSTALL_PROPERTY)):
            if area is not None:
                self._bar_areas[bar] = area
            return
        if bar.graphicsEffect() is not None:
            return

        if area is None:
            area = self._area_for_bar(bar)
        if area is not None and bool(area.property(OVERLAY_SCROLLBAR_INSTALLED_PROPERTY)):
            return
        if area is not None:
            self._bar_areas[bar] = area

        try:
            state = _ScrollBarFadeState(self, bar)
        except Exception:
            return
        self._states[bar] = state
        bar.setProperty(_INSTALL_PROPERTY, True)
        self._install_filter(bar)
        state.hide_timer.timeout.connect(lambda current=bar: self._hide_if_idle(current))
        bar.valueChanged.connect(lambda _value, current=bar: self._on_bar_activity(current))
        bar.rangeChanged.connect(lambda _minimum, _maximum, current=bar: self._on_bar_range_changed(current))
        bar.destroyed.connect(lambda _obj=None, current=bar: self._forget_bar(current))
        self._on_bar_range_changed(bar)

    def _install_filter(self, obj) -> None:
        if obj is None or bool(obj.property(_FILTER_PROPERTY)):
            return
        obj.installEventFilter(self)
        obj.setProperty(_FILTER_PROPERTY, True)

    def _area_for_bar(self, bar: QScrollBar) -> QAbstractScrollArea | None:
        parent = bar.parent()
        while parent is not None:
            if isinstance(parent, QAbstractScrollArea):
                return parent
            parent = parent.parent()
        return None

    def _bars_for_object(self, obj) -> list[QScrollBar]:
        if isinstance(obj, QScrollBar):
            self._register_bar(obj)
            return [obj]
        if isinstance(obj, QAbstractScrollArea):
            self._register_area(obj)
            return [obj.verticalScrollBar(), obj.horizontalScrollBar()]

        bars: list[QScrollBar] = []
        for bar, area in list(self._bar_areas.items()):
            try:
                if obj is area.viewport():
                    bars.extend([area.verticalScrollBar(), area.horizontalScrollBar()])
                    break
            except RuntimeError:
                self._forget_bar(bar)
        return [bar for bar in bars if bar is not None]

    def _on_bar_activity(self, bar: QScrollBar) -> None:
        self._fade_to(bar, 1.0)
        self._schedule_hide(bar)

    def _on_bar_range_changed(self, bar: QScrollBar) -> None:
        if not self._bar_can_scroll(bar):
            self._fade_to(bar, 0.0)
        elif self._area_under_mouse(bar):
            self._fade_to(bar, 1.0)
        else:
            self._fade_to(bar, 0.0)

    def _fade_to(self, bar: QScrollBar, opacity: float) -> None:
        state = self._states.get(bar)
        if state is None:
            return
        if opacity > 0 and not self._bar_can_scroll(bar):
            opacity = 0.0
        state.animation.stop()
        state.animation.setStartValue(state.effect.opacity())
        state.animation.setEndValue(float(opacity))
        state.animation.start()

    def _schedule_hide(self, bar: QScrollBar) -> None:
        state = self._states.get(bar)
        if state is not None:
            state.hide_timer.start()

    def _hide_if_idle(self, bar: QScrollBar) -> None:
        if not self._area_under_mouse(bar):
            self._fade_to(bar, 0.0)

    def _area_under_mouse(self, bar: QScrollBar) -> bool:
        area = self._bar_areas.get(bar)
        try:
            if bar.underMouse():
                return True
            if area is not None and (area.underMouse() or area.viewport().underMouse()):
                return True
        except RuntimeError:
            self._forget_bar(bar)
        return False

    def _bar_can_scroll(self, bar: QScrollBar) -> bool:
        try:
            return bar.isVisible() and bar.maximum() > bar.minimum()
        except RuntimeError:
            self._forget_bar(bar)
            return False

    def _forget_bar(self, bar: QScrollBar) -> None:
        self._states.pop(bar, None)
        self._bar_areas.pop(bar, None)

    def dispose(self) -> None:
        self._enabled = False
        for state in list(self._states.values()):
            state.animation.stop()
            state.hide_timer.stop()
        self._states.clear()
        self._bar_areas.clear()
        self._overlays.clear()


def install_global_scrollbar_fade(app: QApplication | None = None) -> ScrollBarFadeController | None:
    app = app or QApplication.instance()
    if app is None:
        return None
    existing = getattr(app, "_onion_scrollbar_fade_controller", None)
    if existing is not None:
        return existing
    controller = ScrollBarFadeController(app)
    app._onion_scrollbar_fade_controller = controller
    return controller


def install_scrollbar_fade_for_widgets(*widgets, app: QApplication | None = None) -> ScrollBarFadeController | None:
    controller = install_global_scrollbar_fade(app)
    if controller is not None:
        controller.register_widgets(widgets)
    return controller
