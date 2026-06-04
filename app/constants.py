import os
import locale

# ==========================================
# 全局安全参数 / 通用常量
# ==========================================
CREATE_NO_WINDOW = 0x08000000 if os.name == 'nt' else 0
SYSTEM_ENCODING = locale.getpreferredencoding(False) or 'utf-8'
COMMAND_TIMEOUT_SECONDS = 60 * 60  # 单个外部命令最长运行 1 小时，避免 WinRAR/7-Zip 卡死线程
MAX_LOG_CHARS = 1200
UNPACK_SPACE_MULTIPLIER = 3
PACK_SPACE_BASE_MULTIPLIER = 2
PACK_DICTIONARY_OPTIONS = ("4 MB", "32 MB", "128 MB", "1 GB", "2 GB", "4 GB", "6 GB", "8 GB", "12 GB", "16 GB")
DEFAULT_PACK_DICTIONARY_SIZE = "32 MB"

# WinRAR / 7-Zip 额外扫描盘符：保持 C 盘优先，C 盘常规路径找不到后再检查 D/E/F。
EXTRA_TOOL_SCAN_DRIVES = ("D", "E", "F")
EXTRA_TOOL_SCAN_PARENT_DIRS = (
    "Program Files",
    "Program Files (x86)",
    "Program Files (x64)",
    "Software",
    "Softwares",
    "Tools",
    "Apps",
)

# ==========================================
# 压缩工具版本检测
# ==========================================
WINRAR_MIN_RECOMMENDED_VERSION = "7.00"
WINRAR_LATEST_REFERENCE_VERSION = "7.22"
SEVENZIP_MIN_RECOMMENDED_VERSION = "25.00"
SEVENZIP_LATEST_REFERENCE_VERSION = "26.01"
