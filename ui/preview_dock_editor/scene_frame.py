from __future__ import annotations

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QTabBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)


class SceneAxisGizmo(QWidget):
    reset_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("PreviewSceneAxisGizmo")
        self.setFixedSize(92, 82)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Reset Scene view")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.reset_requested.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor("#181818"), 1))
        painter.setBrush(QColor(38, 38, 38, 214))
        painter.drawRoundedRect(2, 2, self.width() - 4, self.height() - 4, 4, 4)

        center = QPointF(46.0, 48.0)
        axes = (
            ("Y", QPointF(46.0, 16.0), "#8bd450"),
            ("X", QPointF(21.0, 59.0), "#f06a5b"),
            ("Z", QPointF(71.0, 59.0), "#67a9ff"),
        )
        font = QFont(painter.font())
        font.setBold(True)
        font.setPointSize(max(8, font.pointSize()))
        painter.setFont(font)
        for label, end, color in axes:
            axis_color = QColor(color)
            painter.setPen(QPen(axis_color, 3))
            painter.drawLine(center, end)
            painter.setBrush(axis_color)
            painter.setPen(QPen(QColor("#111111"), 1))
            painter.drawEllipse(end, 8, 8)
            painter.setPen(QColor("#f4f4f4"))
            painter.drawText(int(end.x() - 8), int(end.y() - 20), 16, 14, Qt.AlignmentFlag.AlignCenter, label)

        painter.setBrush(QColor("#d8d8d8"))
        painter.setPen(QPen(QColor("#1a1a1a"), 1))
        painter.drawEllipse(center, 6, 6)
        painter.end()


class SceneToolStrip(QFrame):
    tool_changed = Signal(str)
    focus_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("PreviewSceneToolStrip")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        group = QButtonGroup(self)
        group.setExclusive(True)
        for label, tool, tooltip, checked in (
            ("Q", "view", "View tool", True),
            ("W", "move", "Move tool", False),
            ("E", "rotate", "Rotate tool", False),
            ("R", "scale", "Scale tool", False),
            ("T", "rect", "Rect tool", False),
        ):
            button = self._make_button(label, tooltip)
            button.setCheckable(True)
            button.setChecked(checked)
            button.clicked.connect(lambda _checked=False, value=tool: self.tool_changed.emit(value))
            group.addButton(button)
            layout.addWidget(button)

        layout.addSpacing(6)
        focus = self._make_button("F", "Focus selected model")
        focus.clicked.connect(self.focus_requested.emit)
        layout.addWidget(focus)
        layout.addStretch(1)

    def _make_button(self, label: str, tooltip: str) -> QToolButton:
        button = QToolButton(self)
        button.setObjectName("PreviewSceneToolButton")
        button.setText(label)
        button.setToolTip(tooltip)
        button.setFixedSize(30, 30)
        return button


class SceneViewportFrame(QWidget):
    tool_changed = Signal(str)
    focus_requested = Signal()

    def __init__(self, viewer: QWidget, parent=None):
        super().__init__(parent)
        self.setObjectName("PreviewSceneFrame")
        self.viewer = viewer

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        tabs = QTabBar(self)
        tabs.setObjectName("PreviewSceneTabs")
        tabs.setDocumentMode(True)
        tabs.setExpanding(False)
        tabs.addTab("Scene")
        tabs.addTab("Game")
        tabs.setTabEnabled(1, False)

        tab_row = QHBoxLayout()
        tab_row.setContentsMargins(0, 0, 0, 0)
        tab_row.setSpacing(0)
        tab_row.addWidget(tabs, 0)
        tab_row.addStretch(1)
        layout.addLayout(tab_row)

        viewport = QWidget(self)
        viewport.setObjectName("PreviewSceneViewport")
        stack = QGridLayout(viewport)
        stack.setContentsMargins(0, 0, 0, 0)
        stack.setSpacing(0)
        stack.addWidget(viewer, 0, 0)

        self.tool_strip = SceneToolStrip(viewport)
        self.tool_strip.tool_changed.connect(self.tool_changed.emit)
        self.tool_strip.focus_requested.connect(self.focus_requested.emit)
        stack.addWidget(self.tool_strip, 0, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        self.axis_gizmo = SceneAxisGizmo(viewport)
        self.axis_gizmo.reset_requested.connect(self.focus_requested.emit)
        stack.addWidget(self.axis_gizmo, 0, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)

        self.mode_badge = QLabel("Persp", viewport)
        self.mode_badge.setObjectName("PreviewSceneModeBadge")
        stack.addWidget(self.mode_badge, 0, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom)
        layout.addWidget(viewport, 1)

    def set_scene_tool(self, tool: str) -> None:
        labels = {
            "view": "View",
            "move": "Move",
            "rotate": "Rotate",
            "scale": "Scale",
            "rect": "Rect",
        }
        self.mode_badge.setText(f"Persp | {labels.get(tool, tool)}")
