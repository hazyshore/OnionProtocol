from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRandomGenerator, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QCursor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget


class _ElidingLabel(QLabel):
    def __init__(self, text="", parent=None):
        self._full_text = str(text or "")
        super().__init__("", parent)
        self._refresh_text()

    def setText(self, text) -> None:
        self._full_text = str(text or "")
        self._refresh_text()

    def fullText(self) -> str:
        return self._full_text

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._refresh_text()

    def _refresh_text(self) -> None:
        width = max(0, self.contentsRect().width())
        shown = self._full_text
        if width > 0:
            shown = self.fontMetrics().elidedText(
                self._full_text,
                Qt.TextElideMode.ElideRight,
                width,
            )
        super().setText(shown)


class StartupSplash(QWidget):
    """Small, self-contained startup surface shown before the main UI is built."""

    _DESIGN_WIDTH = 760
    _DESIGN_HEIGHT = 460
    _BACKDROP_HEIGHT = 320
    _CORNER_RADIUS = 14.0

    def __init__(self, resource_root: str | Path, parent=None):
        flags = (
            Qt.WindowType.SplashScreen
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        super().__init__(parent, flags)
        self.setObjectName("StartupSplash")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setWindowTitle("OnionProtocol Startup")
        self.setFixedSize(self._scaled_window_size())

        self._resource_root = Path(resource_root)
        self._background_path = self._find_background_path()
        self._background = QPixmap(str(self._background_path)) if self._background_path else QPixmap()
        self._logo = QIcon(str(self._resource_root / "icon.ico")).pixmap(72, 72)
        self._progress_value = 0
        self._finish_animation = None
        self._finish_completed = False

        self._build_ui()
        self._center_on_screen()

    @property
    def progress_value(self) -> int:
        return self._progress_value

    @property
    def has_background_image(self) -> bool:
        return not self._background.isNull()

    @property
    def background_path(self) -> Path | None:
        return self._background_path

    def _scaled_window_size(self):
        screen = QApplication.primaryScreen()
        if screen is None:
            return QSize(self._DESIGN_WIDTH, self._DESIGN_HEIGHT)
        available = screen.availableGeometry().size()
        scale = min(
            1.0,
            max(0.65, (available.width() - 40) / self._DESIGN_WIDTH),
            max(0.65, (available.height() - 40) / self._DESIGN_HEIGHT),
        )
        return QSize(round(self._DESIGN_WIDTH * scale), round(self._DESIGN_HEIGHT * scale))

    def _find_background_path(self) -> Path | None:
        icons_dir = self._resource_root / "icons"
        backgrounds_dir = icons_dir / "splash_backgrounds"
        try:
            candidates = sorted(
                path
                for path in backgrounds_dir.iterdir()
                if path.is_file() and path.suffix.casefold() in {".png", ".jpg", ".jpeg", ".webp"}
            )
        except OSError:
            candidates = []
        if candidates:
            index = QRandomGenerator.global_().bounded(len(candidates))
            return candidates[index]
        for filename in (
            "splash_background.png",
            "splash_background.jpg",
            "splash_background.jpeg",
            "splash_background.webp",
        ):
            candidate = icons_dir / filename
            if candidate.is_file():
                return candidate
        return None

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(1, 1, 1, 1)
        layout.setSpacing(0)

        backdrop_spacer = QWidget(self)
        backdrop_spacer.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        backdrop_spacer.setFixedHeight(round(self.height() * self._BACKDROP_HEIGHT / self._DESIGN_HEIGHT))
        layout.addWidget(backdrop_spacer)

        footer = QWidget(self)
        footer.setObjectName("StartupSplashFooter")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(30, 18, 30, 18)
        footer_layout.setSpacing(18)

        self.logo_label = QLabel(footer)
        self.logo_label.setObjectName("StartupSplashLogo")
        self.logo_label.setFixedSize(64, 64)
        self.logo_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if not self._logo.isNull():
            self.logo_label.setPixmap(
                self._logo.scaled(
                    60,
                    60,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        footer_layout.addWidget(self.logo_label)

        product_panel = QWidget(footer)
        product_panel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        product_box = QVBoxLayout(product_panel)
        product_box.setSpacing(3)
        product_box.setContentsMargins(0, 0, 0, 0)
        self.product_label = _ElidingLabel("OnionProtocol", product_panel)
        self.product_label.setObjectName("StartupSplashProduct")
        self.product_label.setMinimumWidth(0)
        self.product_label.setStyleSheet("color: #f4f5f7; font-size: 24px; font-weight: 700;")
        self.channel_label = _ElidingLabel("", product_panel)
        self.channel_label.setObjectName("StartupSplashChannel")
        self.channel_label.setMinimumWidth(0)
        self.channel_label.setStyleSheet("color: #868b98; font-size: 11px;")
        product_box.addWidget(self.product_label)
        product_box.addWidget(self.channel_label)
        footer_layout.addWidget(product_panel, 1)

        status_panel = QWidget(footer)
        status_panel.setFixedWidth(220)
        status_box = QVBoxLayout(status_panel)
        status_box.setSpacing(5)
        status_box.setContentsMargins(0, 0, 0, 0)
        self.status_label = _ElidingLabel("", status_panel)
        self.status_label.setObjectName("StartupSplashStatus")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.status_label.setStyleSheet("color: #c8cbd2; font-size: 12px;")
        self.version_label = _ElidingLabel("", status_panel)
        self.version_label.setObjectName("StartupSplashVersion")
        self.version_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.version_label.setStyleSheet("color: #f4f5f7; font-size: 18px; font-weight: 700;")
        status_box.addWidget(self.status_label)
        status_box.addWidget(self.version_label)
        footer_layout.addWidget(status_panel)
        layout.addWidget(footer, 1)

    def _center_on_screen(self) -> None:
        screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        if screen is None:
            return
        available = screen.availableGeometry()
        self.move(available.center() - self.rect().center())

    def set_product_info(self, product_name: str, version: str, channel: str = "") -> None:
        primary_name, secondary_name = self._split_product_name(product_name)
        secondary_parts = [part for part in (secondary_name, str(channel or "").strip()) if part]
        self.product_label.setText(primary_name)
        self.version_label.setText(str(version or ""))
        self.channel_label.setText(" · ".join(secondary_parts))

    @staticmethod
    def _split_product_name(product_name: str) -> tuple[str, str]:
        text = str(product_name or "OnionProtocol").strip()
        for opening, closing in (("（", "）"), ("(", ")")):
            if opening in text and text.endswith(closing):
                primary, secondary = text.rsplit(opening, 1)
                primary = primary.strip()
                secondary = secondary[:-1].strip()
                if primary and secondary:
                    return primary, secondary
        return text, ""

    def set_progress(self, value: int, text: str = "") -> None:
        try:
            requested = int(value)
        except (TypeError, ValueError):
            requested = self._progress_value
        self._progress_value = max(self._progress_value, min(100, max(0, requested)))
        if text:
            self.status_label.setText(str(text))
        self.status_label.repaint()
        self.repaint()

    def finish(self, main_window=None) -> None:
        if main_window is not None:
            main_window.raise_()
        try:
            animation = QPropertyAnimation(self, b"windowOpacity", self)
            animation.setDuration(160)
            animation.setStartValue(max(0.0, self.windowOpacity()))
            animation.setEndValue(0.0)
            animation.setEasingCurve(QEasingCurve.Type.OutCubic)
            animation.finished.connect(self._complete_finish)
            self._finish_animation = animation
            animation.start()
        except RuntimeError:
            self._complete_finish()

    def abort(self) -> None:
        animation = self._finish_animation
        if animation is not None:
            animation.stop()
        self._complete_finish()

    def _complete_finish(self) -> None:
        if self._finish_completed:
            return
        self._finish_completed = True
        self.hide()
        self.close()
        self.deleteLater()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            outer = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
            radius = min(self._CORNER_RADIUS, outer.height() / 2.0)
            surface = QPainterPath()
            surface.addRoundedRect(outer, radius, radius)

            painter.save()
            painter.setClipPath(surface)
            backdrop_height = round(self.height() * self._BACKDROP_HEIGHT / self._DESIGN_HEIGHT)
            backdrop = QRectF(outer.left(), outer.top(), outer.width(), backdrop_height)
            if self.has_background_image:
                scaled = self._background.scaled(
                    int(outer.width()),
                    int(outer.height()),
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                left = round((scaled.width() - outer.width()) / 2)
                top = round((scaled.height() - outer.height()) / 2)
                source = QRectF(left, top, outer.width(), outer.height())
                painter.drawPixmap(outer, scaled, source)
                painter.fillRect(backdrop, QColor(8, 8, 12, 38))
            else:
                gradient = QLinearGradient(outer.topLeft(), outer.bottomRight())
                gradient.setColorAt(0.0, QColor("#171a22"))
                gradient.setColorAt(0.48, QColor("#33233f"))
                gradient.setColorAt(1.0, QColor("#152d2a"))
                painter.fillRect(outer, gradient)
                if not self._logo.isNull():
                    watermark = self._logo.scaled(
                        132,
                        132,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                    painter.setOpacity(0.16)
                    painter.drawPixmap(
                        round((self.width() - watermark.width()) / 2),
                        round((backdrop_height - watermark.height()) / 2),
                        watermark,
                    )
                    painter.setOpacity(1.0)

            footer_top = backdrop_height
            painter.fillRect(
                QRectF(outer.left(), footer_top, outer.width(), outer.bottom() - footer_top + 1),
                QColor(7, 9, 14, 190),
            )
            painter.fillRect(QRectF(outer.left(), footer_top, outer.width(), 1), QColor(70, 74, 86, 185))
            painter.restore()

            painter.setPen(QPen(QColor("#383b46"), 1.0))
            painter.drawPath(surface)
        finally:
            painter.end()
        super().paintEvent(event)
