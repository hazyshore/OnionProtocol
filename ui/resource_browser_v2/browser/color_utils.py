# 卡片浏览器颜色工具：让自绘路径能读取 stylesheet 风格的颜色 token。
from __future__ import annotations

import re

from PySide6.QtGui import QColor


_RGBA_RE = re.compile(
    r"rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})(?:\s*,\s*([0-9.]+))?\s*\)",
    re.IGNORECASE,
)


def resource_browser_qcolor(value: object, fallback: str = "") -> QColor:
    text = str(value or "").strip()
    if text:
        match = _RGBA_RE.fullmatch(text)
        if match:
            red = max(0, min(255, int(match.group(1))))
            green = max(0, min(255, int(match.group(2))))
            blue = max(0, min(255, int(match.group(3))))
            alpha_text = match.group(4)
            if alpha_text is None:
                alpha = 255
            else:
                raw_alpha = float(alpha_text)
                alpha = int(round(raw_alpha * 255)) if raw_alpha <= 1.0 else int(round(raw_alpha))
                alpha = max(0, min(255, alpha))
            return QColor(red, green, blue, alpha)
        color = QColor(text)
        if color.isValid():
            return color
    return QColor(fallback)
