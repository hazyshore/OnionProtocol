from __future__ import annotations


try:
    from shiboken6 import isValid as _shiboken_is_valid
except Exception:  # pragma: no cover - shiboken is present with PySide6.
    _shiboken_is_valid = None


def qt_is_valid(obj) -> bool:
    if obj is None:
        return False
    if _shiboken_is_valid is None:
        return True
    try:
        return bool(_shiboken_is_valid(obj))
    except RuntimeError:
        return False
