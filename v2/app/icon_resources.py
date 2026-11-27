from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QResource

try:
    from app import resources_rc  # noqa: F401
except Exception:
    resources_rc = None


QT_ICONS_DIR = ":/icons"
QT_APP_ICON = ":/icon.ico"


def normalize_resource_path(path: str | Path) -> str:
    text = str(path or "")
    if text.startswith(":/"):
        return text.replace("\\", "/")
    return text


def is_qt_resource_path(path: str | Path) -> bool:
    return normalize_resource_path(path).startswith(":/")


def icon_exists(path: str | Path) -> bool:
    text = normalize_resource_path(path)
    if not text:
        return False
    if is_qt_resource_path(text):
        return QResource(text).isValid()
    try:
        return Path(text).is_file()
    except Exception:
        return False


def icon_dir_available() -> bool:
    return icon_exists(f"{QT_ICONS_DIR}/koi.svg")


def app_icon_path(fallback: str | Path = "") -> str:
    return QT_APP_ICON if icon_exists(QT_APP_ICON) else normalize_resource_path(fallback)


def icon_file_path(file_name: str, icons_dir: str | Path = "") -> str:
    name = str(file_name or "").replace("\\", "/").lstrip("/")
    if not name:
        return ""
    resource_path = f"{QT_ICONS_DIR}/{name}"
    if icon_exists(resource_path):
        return resource_path
    if icons_dir:
        base = normalize_resource_path(icons_dir)
        if is_qt_resource_path(base):
            candidate = f"{base.rstrip('/')}/{name}"
            return candidate if icon_exists(candidate) else ""
        candidate = Path(str(icons_dir)) / name
        return str(candidate) if icon_exists(candidate) else ""
    return ""
