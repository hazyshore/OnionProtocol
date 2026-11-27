# 卡片浏览器详情 helper：提供详情页渲染所需的格式化和图像工具。
from __future__ import annotations


from app.i18n import tr
import ctypes
import ctypes.wintypes
import os
import subprocess
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices

_WINDOWS_RESERVED_FILENAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


# 这个函数块负责选择路径inexplorer目标，统一维护选择集合和视觉状态。
def _select_path_in_explorer(path: Path) -> bool:
    if os.name != "nt":
        return False
    try:
        native = str(path.resolve(strict=False))
        shell32 = ctypes.windll.shell32
        shell32.ILCreateFromPathW.argtypes = [ctypes.wintypes.LPCWSTR]
        shell32.ILCreateFromPathW.restype = ctypes.c_void_p
        shell32.ILClone.argtypes = [ctypes.c_void_p]
        shell32.ILClone.restype = ctypes.c_void_p
        shell32.ILRemoveLastID.argtypes = [ctypes.c_void_p]
        shell32.ILRemoveLastID.restype = ctypes.wintypes.BOOL
        shell32.ILFindLastID.argtypes = [ctypes.c_void_p]
        shell32.ILFindLastID.restype = ctypes.c_void_p
        shell32.SHOpenFolderAndSelectItems.argtypes = [
            ctypes.c_void_p,
            ctypes.wintypes.UINT,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.wintypes.DWORD,
        ]
        shell32.SHOpenFolderAndSelectItems.restype = ctypes.c_long
        shell32.ILFree.argtypes = [ctypes.c_void_p]
        shell32.ILFree.restype = None

        full_pidl = shell32.ILCreateFromPathW(native)
        if not full_pidl:
            return False
        parent_pidl = None
        try:
            parent_pidl = shell32.ILClone(full_pidl)
            child_pidl = shell32.ILFindLastID(full_pidl)
            if not parent_pidl or not child_pidl or not shell32.ILRemoveLastID(parent_pidl):
                return int(shell32.SHOpenFolderAndSelectItems(full_pidl, 0, None, 0)) == 0
            child_array = (ctypes.c_void_p * 1)(child_pidl)
            return int(shell32.SHOpenFolderAndSelectItems(parent_pidl, 1, child_array, 0)) == 0
        finally:
            if parent_pidl:
                shell32.ILFree(parent_pidl)
            shell32.ILFree(full_pidl)
    except Exception:
        return False


# 这个函数块负责选择路径inexplorerfallback目标，统一维护选择集合和视觉状态。
def _select_path_in_explorer_fallback(path: Path) -> bool:
    if os.name != "nt":
        return False
    try:
        native = str(path.resolve(strict=False))
        subprocess.Popen(["explorer.exe", "/select,", native])
        return True
    except Exception:
        return False


# 这个函数块负责处理打开路径parentinexplorer，服务浏览器网格、侧栏或详情的当前运行路径。
def _open_path_parent_in_explorer(path: Path) -> bool:
    try:
        target = path.parent if path.is_file() else path
        if not target.exists():
            return False
        if os.name == "nt":
            subprocess.Popen(["explorer.exe", str(target.resolve(strict=False))])
            return True
        return QDesktopServices.openUrl(QUrl.fromLocalFile(str(target.resolve(strict=False))))
    except Exception:
        return False


# 这个函数块负责处理safe详情filename，服务浏览器网格、侧栏或详情的当前运行路径。
def _safe_detail_filename(raw: str, current_suffix: str) -> tuple[str, str]:
    value = str(raw or "").strip().strip('"')
    if not value:
        return "", tr("card_browser.safe_detail_filename.text_db3ba1f96d")
    if any(char in value for char in '<>:"/\\|?*') or any(ord(char) < 32 for char in value):
        return "", tr("card_browser.safe_detail_filename.text_f3a92f683e")
    if value != value.rstrip(" ."):
        return "", tr("card_browser.safe_detail_filename.text_19ce498a68")

    candidate = Path(value)
    if candidate.name != value:
        return "", tr("card_browser.safe_detail_filename.text_9923cd3a9e")

    suffix = str(current_suffix or "")
    if candidate.suffix:
        if suffix and candidate.suffix.lower() != suffix.lower():
            return "", tr("card_browser.safe_detail_filename.text_c3b0f5ce8b", value1=suffix)
        filename = value
    else:
        filename = value + suffix

    stem = Path(filename).stem.strip().upper()
    if stem in _WINDOWS_RESERVED_FILENAMES:
        return "", tr("card_browser.safe_detail_filename.text_51b98c7618")
    return filename, ""


# 这个函数块负责处理safe详情文件夹name，服务浏览器网格、侧栏或详情的当前运行路径。
def _safe_detail_folder_name(raw: str) -> tuple[str, str]:
    value = str(raw or "").strip().strip('"')
    if not value:
        return "", tr("card_browser.safe_detail_folder_name.text_e47cd1b0fe")
    if value in {".", ".."}:
        return "", tr("card_browser.safe_detail_folder_name.text_a7ddc4bba7")
    if any(char in value for char in '<>:"/\\|?*') or any(ord(char) < 32 for char in value):
        return "", tr("card_browser.safe_detail_folder_name.text_11f251557a")
    if value != value.rstrip(" ."):
        return "", tr("card_browser.safe_detail_folder_name.text_752c1590a3")

    candidate = Path(value)
    if candidate.name != value:
        return "", tr("card_browser.safe_detail_folder_name.text_6d60b5783b")
    if candidate.stem.strip().upper() in _WINDOWS_RESERVED_FILENAMES:
        return "", tr("card_browser.safe_detail_folder_name.text_fcc20a6e17")
    return value, ""
