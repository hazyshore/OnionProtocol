

from app.i18n import tr
import os
import re
import subprocess
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

from app.constants import CREATE_NO_WINDOW, SYSTEM_ENCODING


@dataclass
class ToolVersionInfo:
    name: str
    path: str
    version: str = ""
    status: str = "missing"  # ok / warn / missing
    detail: str = ""
    latest_reference: str = ""
    min_recommended: str = ""

    @property
    def found(self):
        return bool(self.path)

    @property
    def is_warning(self):
        return self.status == "warn"


def parse_version_tuple(value):
    """把 7.22 / 26.01 / 7.22.0 解析成可比较的整数元组。"""
    if not value:
        return ()
    nums = re.findall(r"\d+", str(value))
    if not nums:
        return ()
    return tuple(int(x) for x in nums[:4])


def compare_versions(left, right):
    """比较版本号。left < right 返回 -1；相等返回 0；left > right 返回 1。"""
    a = list(parse_version_tuple(left))
    b = list(parse_version_tuple(right))
    if not a or not b:
        return None
    size = max(len(a), len(b))
    a += [0] * (size - len(a))
    b += [0] * (size - len(b))
    if a < b:
        return -1
    if a > b:
        return 1
    return 0


def _extract_version_from_text(text):
    """从命令输出或文件版本字符串中提取类似 7.22 / 26.01 的版本号。"""
    if not text:
        return ""
    # 优先匹配 7-Zip 26.01 / WinRAR 7.22 / FileVersion 7.22.0
    patterns = [
        r"(?:7-Zip|WinRAR|RAR)\s+([0-9]+(?:\.[0-9]+){1,3})",
        r"([0-9]+(?:\.[0-9]+){1,3})",
    ]
    for pattern in patterns:
        m = re.search(pattern, str(text), re.IGNORECASE)
        if m:
            return m.group(1)
    return ""


def get_windows_file_version(exe_path):
    """读取 Windows 可执行文件版本信息。绿色版/精简版可能没有该信息。"""
    if os.name != "nt" or not exe_path:
        return ""
    path = str(exe_path)
    try:
        size = ctypes.windll.version.GetFileVersionInfoSizeW(path, None)
        if not size:
            return ""
        data = ctypes.create_string_buffer(size)
        if not ctypes.windll.version.GetFileVersionInfoW(path, 0, size, data):
            return ""

        value = wintypes.LPVOID()
        value_len = wintypes.UINT()
        if not ctypes.windll.version.VerQueryValueW(data, "\\", ctypes.byref(value), ctypes.byref(value_len)):
            return ""

        class VS_FIXEDFILEINFO(ctypes.Structure):
            _fields_ = [
                ("dwSignature", wintypes.DWORD),
                ("dwStrucVersion", wintypes.DWORD),
                ("dwFileVersionMS", wintypes.DWORD),
                ("dwFileVersionLS", wintypes.DWORD),
                ("dwProductVersionMS", wintypes.DWORD),
                ("dwProductVersionLS", wintypes.DWORD),
                ("dwFileFlagsMask", wintypes.DWORD),
                ("dwFileFlags", wintypes.DWORD),
                ("dwFileOS", wintypes.DWORD),
                ("dwFileType", wintypes.DWORD),
                ("dwFileSubtype", wintypes.DWORD),
                ("dwFileDateMS", wintypes.DWORD),
                ("dwFileDateLS", wintypes.DWORD),
            ]

        info = ctypes.cast(value, ctypes.POINTER(VS_FIXEDFILEINFO)).contents
        major = info.dwFileVersionMS >> 16
        minor = info.dwFileVersionMS & 0xFFFF
        patch = info.dwFileVersionLS >> 16
        build = info.dwFileVersionLS & 0xFFFF
        parts = [major, minor, patch, build]
        while len(parts) > 2 and parts[-1] == 0:
            parts.pop()
        return ".".join(str(x) for x in parts)
    except Exception:
        return ""


def get_7zip_command_version(exe_path):
    """通过 7z.exe 输出读取版本。"""
    if not exe_path:
        return ""
    try:
        result = subprocess.run(
            [str(exe_path)],
            capture_output=True,
            text=True,
            encoding=SYSTEM_ENCODING,
            errors="replace",
            creationflags=CREATE_NO_WINDOW,
            timeout=8,
        )
        text = (result.stdout or "") + "\n" + (result.stderr or "")
        return _extract_version_from_text(text)
    except Exception:
        return ""


def detect_tool_version(name, exe_path, min_recommended="", latest_reference="", command_probe=False):
    """检测压缩工具版本并给出兼容性状态。"""
    exe_path = str(exe_path or "")
    if not exe_path:
        return ToolVersionInfo(
            name=name,
            path="",
            status="missing",
            detail=tr("report.detect_tool_version.text_fcea792624", value1=name),
            latest_reference=latest_reference,
            min_recommended=min_recommended,
        )

    version = ""
    if command_probe:
        version = get_7zip_command_version(exe_path)
    if not version:
        version = get_windows_file_version(exe_path)

    if not version:
        return ToolVersionInfo(
            name=name,
            path=exe_path,
            version="",
            status="warn",
            detail=tr("report.detect_tool_version.text_1c87b75114", value1=name),
            latest_reference=latest_reference,
            min_recommended=min_recommended,
        )

    cmp_min = compare_versions(version, min_recommended) if min_recommended else None
    if cmp_min == -1:
        return ToolVersionInfo(
            name=name,
            path=exe_path,
            version=version,
            status="warn",
            detail=tr("report.detect_tool_version.text_3f26602c0a", value1=name, value2=version, value3=min_recommended),
            latest_reference=latest_reference,
            min_recommended=min_recommended,
        )

    return ToolVersionInfo(
        name=name,
        path=exe_path,
        version=version,
        status="ok",
        detail=tr("report.detect_tool_version.text_1a540531c1", value1=name, value2=version),
        latest_reference=latest_reference,
        min_recommended=min_recommended,
    )


def format_tool_version_log(info):
    """生成启动日志文本。

    启动日志只记录本机实际检测结果，避免每次启动都显示
    “最新参考版本”造成更新焦虑。参考版本仍保留在检测数据中，
    仅用于内部判断或设置页展示。
    """
    if not info or not info.found:
        return tr("report.format_tool_version_log.text_69ebff9d40", value1=info.name if info else tr("report.format_tool_version_log.text_48d49f26ef"))

    lines = [tr("report.format_tool_version_log.text_986e5dd8a0", value1=info.name, value2=info.path)]
    if info.version:
        lines.append(tr("report.format_tool_version_log.text_016d0bf68f", value1=info.version))
    else:
        lines.append(tr("report.format_tool_version_log.text_fd966ec01d"))

    if info.status == "warn":
        lines.append(f"   ⚠️ {info.detail}")

    return "\n".join(lines)


def build_environment_warnings(*infos):
    warnings = []
    for info in infos:
        if info and info.found and info.status == "warn":
            warnings.append(info.detail)
    return warnings
