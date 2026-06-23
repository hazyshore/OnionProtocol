import os
import locale

# ==========================================
# 全局安全参数 / 通用常量
# ==========================================
CREATE_NO_WINDOW = 0x08000000 if os.name == 'nt' else 0
SYSTEM_ENCODING = locale.getpreferredencoding(False) or 'utf-8'
COMMAND_TIMEOUT_SECONDS = 60 * 60  # 单个外部命令最长运行 1 小时，避免 WinRAR/7-Zip 卡死线程
MAX_LOG_CHARS = 1200
PACK_DICTIONARY_OPTIONS = (
    "64 KB",
    "256 KB",
    "1 MB",
    "2 MB",
    "3 MB",
    "4 MB",
    "6 MB",
    "8 MB",
    "12 MB",
    "16 MB",
    "24 MB",
    "32 MB",
    "48 MB",
    "64 MB",
    "96 MB",
    "128 MB",
    "192 MB",
    "256 MB",
    "384 MB",
    "512 MB",
    "768 MB",
    "1 GB",
    "1536 MB",
    "2 GB",
    "2048 MB",
    "3072 MB",
    "3840 MB",
    "4 GB",
    "6 GB",
    "8 GB",
    "12 GB",
    "16 GB",
)
DEFAULT_PACK_DICTIONARY_SIZE = "32 MB"
PACK_COMPRESSION_LEVEL_OPTIONS = (
    "0 - 仅存储",
    "1 - 极速压缩",
    "2",
    "3 - 快速压缩",
    "4",
    "5 - 标准压缩",
    "6",
    "7 - 最大压缩",
    "8",
    "9 - 极限压缩",
)
DEFAULT_PACK_COMPRESSION_LEVEL = "5 - 标准压缩"
PACK_METHOD_OPTIONS = ("LZMA2", "LZMA", "PPMd", "BZip2")
DEFAULT_PACK_METHOD = "LZMA2"
PACK_THREAD_METHOD_LIMITS = {
    "LZMA2": 512,
    "LZMA": 2,
    "PPMd": 1,
    "BZip2": 64,
}
PACK_WORD_SIZE_OPTIONS = ("8", "12", "16", "24", "32", "48", "64", "96", "128", "192", "256", "273")
DEFAULT_PACK_WORD_SIZE = "32"
PACK_SOLID_BLOCK_OPTIONS = (
    "非固实",
    "1 MB",
    "2 MB",
    "4 MB",
    "8 MB",
    "16 MB",
    "32 MB",
    "64 MB",
    "128 MB",
    "256 MB",
    "512 MB",
    "1 GB",
    "2 GB",
    "4 GB",
    "8 GB",
    "16 GB",
    "32 GB",
    "64 GB",
    "固实",
)
DEFAULT_PACK_SOLID_BLOCK_SIZE = "8 GB"
PACK_THREAD_OPTIONS = tuple(
    str(value)
    for value in range(
        1,
        min(max(1, (os.cpu_count() or 1) * 2), PACK_THREAD_METHOD_LIMITS[DEFAULT_PACK_METHOD]) + 1,
    )
)
DEFAULT_PACK_THREAD_COUNT = "20"
PACK_LEVEL_PRESETS = {
    0: {"method": "", "dictionary": "", "word": "", "solid": "", "threads": "20"},
    1: {"method": "LZMA2", "dictionary": "256 KB", "word": "32", "solid": "64 MB", "threads": "20"},
    2: {"method": "LZMA2", "dictionary": "1 MB", "word": "32", "solid": "256 MB", "threads": "20"},
    3: {"method": "LZMA2", "dictionary": "4 MB", "word": "32", "solid": "1 GB", "threads": "20"},
    4: {"method": "LZMA2", "dictionary": "16 MB", "word": "32", "solid": "4 GB", "threads": "20"},
    5: {"method": "LZMA2", "dictionary": "32 MB", "word": "32", "solid": "8 GB", "threads": "20"},
    6: {"method": "LZMA2", "dictionary": "64 MB", "word": "32", "solid": "16 GB", "threads": "20"},
    7: {"method": "LZMA2", "dictionary": "128 MB", "word": "64", "solid": "16 GB", "threads": "20"},
    8: {"method": "LZMA2", "dictionary": "256 MB", "word": "64", "solid": "16 GB", "threads": "18"},
    9: {"method": "LZMA2", "dictionary": "256 MB", "word": "64", "solid": "16 GB", "threads": "16"},
}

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
