import os
import sys
import re
import shutil
import tempfile
from pathlib import Path

from app.constants import (
    DEFAULT_PACK_COMPRESSION_LEVEL,
    DEFAULT_PACK_DICTIONARY_SIZE,
    DEFAULT_PACK_METHOD,
    DEFAULT_PACK_SOLID_BLOCK_SIZE,
    DEFAULT_PACK_THREAD_COUNT,
    DEFAULT_PACK_WORD_SIZE,
    MAX_LOG_CHARS,
    PACK_COMPRESSION_LEVEL_OPTIONS,
    PACK_DICTIONARY_OPTIONS,
    PACK_LEVEL_PRESETS,
    PACK_METHOD_OPTIONS,
    PACK_THREAD_METHOD_LIMITS,
    PACK_SOLID_BLOCK_OPTIONS,
    PACK_WORD_SIZE_OPTIONS,
)

def compact_output(text):
    """压缩外部命令输出，避免日志窗口被海啸淹没。"""
    if not text:
        return ""
    text = text.strip()
    return text if len(text) <= MAX_LOG_CHARS else text[:MAX_LOG_CHARS] + "\n...（输出过长，已截断）"

def unique_path(path: Path) -> Path:
    """目标文件已存在时自动生成不覆盖的新路径。"""
    path = Path(path)
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    for i in range(1, 10000):
        candidate = path.with_name(f"{stem}_提取保留_{i}{suffix}")
        if not candidate.exists():
            return candidate
    raise RuntimeError(f"无法为 {path} 生成唯一文件名")

def binary_concat(source_a: Path, source_b: Path, target: Path, buffer_size=1024 * 1024):
    """用 Python 原生二进制拼接替代 Windows copy /B，便于捕获错误并兼容特殊路径。"""
    source_a = Path(source_a)
    source_b = Path(source_b)
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    with source_a.open('rb') as f1, source_b.open('rb') as f2, target.open('wb') as out:
        shutil.copyfileobj(f1, out, length=buffer_size)
        shutil.copyfileobj(f2, out, length=buffer_size)
    return target.exists() and target.stat().st_size >= source_a.stat().st_size + source_b.stat().st_size

def parse_pack_layers(text):
    match = re.search(r"\d+", str(text))
    return max(1, min(9, int(match.group(0)))) if match else 1

def normalize_pack_dictionary_size(text):
    """Normalize UI/config dictionary size text to one of the supported combo values."""
    raw = str(text or "").strip().lstrip("*").strip()
    if not raw:
        return DEFAULT_PACK_DICTIONARY_SIZE
    compact = re.sub(r"\s+", "", raw).upper()
    aliases = {}
    for option in PACK_DICTIONARY_OPTIONS:
        option_compact = re.sub(r"\s+", "", option).upper()
        aliases[option_compact] = option
        aliases[option_compact.replace("KB", "K")] = option
        aliases[option_compact.replace("MB", "M")] = option
        aliases[option_compact.replace("GB", "G")] = option
    return aliases.get(compact, DEFAULT_PACK_DICTIONARY_SIZE)

def normalize_pack_compression_level(text):
    raw = str(text or "").strip()
    if not raw:
        return DEFAULT_PACK_COMPRESSION_LEVEL
    match = re.search(r"\d+", raw)
    if not match:
        return DEFAULT_PACK_COMPRESSION_LEVEL
    value = max(0, min(9, int(match.group(0))))
    for option in PACK_COMPRESSION_LEVEL_OPTIONS:
        option_match = re.search(r"\d+", option)
        if option_match and int(option_match.group(0)) == value:
            return option
    return DEFAULT_PACK_COMPRESSION_LEVEL

def pack_compression_level_value(text):
    normalized = normalize_pack_compression_level(text)
    match = re.search(r"\d+", normalized)
    return int(match.group(0)) if match else 5

def normalize_pack_method(text):
    raw = str(text or "").strip().lstrip("*").strip().upper()
    for option in PACK_METHOD_OPTIONS:
        if raw == option.upper():
            return option
    return DEFAULT_PACK_METHOD

def normalize_pack_word_size(text):
    raw = str(text or "").strip().lstrip("*").strip()
    return raw if raw in PACK_WORD_SIZE_OPTIONS else DEFAULT_PACK_WORD_SIZE

def pack_thread_option_limit(method=None, hardware_threads=None):
    """Match 7-Zip GUI thread options: min(hardware threads * 2, method limit)."""
    if hardware_threads is None:
        hardware_threads = os.cpu_count() or 1
    try:
        hardware_threads = max(1, int(hardware_threads))
    except (TypeError, ValueError):
        hardware_threads = 1
    method_name = normalize_pack_method(method or DEFAULT_PACK_METHOD)
    method_limit = PACK_THREAD_METHOD_LIMITS.get(method_name, hardware_threads * 2)
    return max(1, min(hardware_threads * 2, method_limit))

def pack_thread_options(method=None, hardware_threads=None):
    return tuple(str(value) for value in range(1, pack_thread_option_limit(method, hardware_threads) + 1))

def default_pack_thread_count(method=None, hardware_threads=None):
    options = pack_thread_options(method, hardware_threads)
    return DEFAULT_PACK_THREAD_COUNT if DEFAULT_PACK_THREAD_COUNT in options else options[-1]

def normalize_pack_thread_count(text, method=None, hardware_threads=None):
    raw = str(text or "").strip()
    options = pack_thread_options(method, hardware_threads)
    return raw if raw in options else default_pack_thread_count(method, hardware_threads)

def normalize_pack_solid_block_size(text):
    raw = str(text or "").strip().lstrip("*").strip()
    if not raw:
        return DEFAULT_PACK_SOLID_BLOCK_SIZE
    if raw in PACK_SOLID_BLOCK_OPTIONS:
        return raw
    compact = re.sub(r"\s+", "", raw).upper()
    aliases = {}
    for option in PACK_SOLID_BLOCK_OPTIONS:
        option_compact = re.sub(r"\s+", "", option).upper()
        aliases[option_compact] = option
        aliases[option_compact.replace("MB", "M")] = option
        aliases[option_compact.replace("GB", "G")] = option
    return aliases.get(compact, DEFAULT_PACK_SOLID_BLOCK_SIZE)

def pack_tool_size(text, default="32m"):
    normalized = str(text or "").strip()
    match = re.fullmatch(r"(\d+)\s*(KB|MB|GB)", normalized, re.IGNORECASE)
    if not match:
        return default
    number, unit = match.groups()
    suffix = {"KB": "k", "MB": "m", "GB": "g"}.get(unit.upper(), "m")
    return f"{number}{suffix}"

def pack_dictionary_tool_size(text):
    return pack_tool_size(normalize_pack_dictionary_size(text), default="32m")

def pack_dictionary_7z_switch(text):
    return f"-md={pack_dictionary_tool_size(text)}"

def pack_7z_compression_switch(text=None):
    return f"-mx={pack_compression_level_value(text or DEFAULT_PACK_COMPRESSION_LEVEL)}"

def pack_solid_block_7z_switch(text):
    normalized = normalize_pack_solid_block_size(text)
    if normalized == "非固实":
        return "-ms=off"
    if normalized == "固实":
        return "-ms=on"
    return f"-ms={pack_tool_size(normalized, default='8g')}"

def pack_level_preset(text):
    level = pack_compression_level_value(text)
    return dict(PACK_LEVEL_PRESETS.get(level, PACK_LEVEL_PRESETS[5]))

def pack_7z_option_switches(level, method, dictionary_size, word_size, solid_block_size, thread_count=None):
    level_value = pack_compression_level_value(level)
    method_name = normalize_pack_method(method)
    switches = [f"-mx={level_value}"]
    if thread_count is not None:
        switches.append(f"-mmt={normalize_pack_thread_count(thread_count, method_name)}")
    if level_value == 0:
        return switches
    switches.append(f"-m0={method_name.lower()}")
    if method_name in {"LZMA", "LZMA2"}:
        switches.append(pack_dictionary_7z_switch(dictionary_size))
        switches.append(f"-mfb={normalize_pack_word_size(word_size)}")
    switches.append(pack_solid_block_7z_switch(solid_block_size))
    return switches

def get_app_dir() -> Path:
    """返回软件所在目录：脚本模式为 main.py 所在目录，打包后为 exe 所在目录。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    try:
        return Path(sys.argv[0]).resolve().parent
    except Exception:
        return Path.cwd()

def is_same_path(path_a, path_b) -> bool:
    try:
        return Path(path_a).expanduser().resolve(strict=False) == Path(path_b).expanduser().resolve(strict=False)
    except Exception:
        return str(path_a) == str(path_b)

def path_is_relative_to(path, root) -> bool:
    try:
        Path(path).expanduser().resolve(strict=False).relative_to(Path(root).expanduser().resolve(strict=False))
        return True
    except Exception:
        return False

def paths_overlap(path_a, path_b) -> bool:
    """判断两个路径是否存在父子包含关系。"""
    try:
        a = Path(path_a).expanduser().resolve(strict=False)
        b = Path(path_b).expanduser().resolve(strict=False)
    except Exception:
        return False
    return a == b or path_is_relative_to(a, b) or path_is_relative_to(b, a)

def get_onion_temp_root() -> Path:
    """返回 OnionProtocol 专用临时目录根，避免任务目录落在当前工作目录。"""
    base = os.environ.get("LOCALAPPDATA")
    if base:
        return Path(base).expanduser() / "OnionProtocol" / "tmp"
    return Path(tempfile.gettempdir()).expanduser() / "OnionProtocol" / "tmp"

def create_task_temp_dir(prefix: str) -> Path:
    """创建单次任务专用临时目录。"""
    root = get_onion_temp_root()
    root.mkdir(parents=True, exist_ok=True)
    safe_prefix = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(prefix or "task")).strip("._-") or "task"
    return Path(tempfile.mkdtemp(prefix=f"{safe_prefix}_", dir=root))

def cleanup_task_temp_dir(path: Path) -> None:
    """只允许删除 OnionProtocol 专用临时根目录下的任务目录。"""
    target = Path(path).expanduser().resolve(strict=False)
    root = get_onion_temp_root().expanduser().resolve(strict=False)
    if target == root or not path_is_relative_to(target, root):
        raise RuntimeError(f"拒绝清理非 OnionProtocol 临时目录：{path}")
    shutil.rmtree(target, ignore_errors=True)

def format_bytes(size_bytes) -> str:
    """把字节数格式化为易读容量。"""
    try:
        size = float(size_bytes)
    except (TypeError, ValueError):
        return "未知"
    if size < 0:
        return "未知"
    units = ["B", "KB", "MB", "GB", "TB", "PB"]
    for unit in units:
        if size < 1024 or unit == units[-1]:
            if unit == "B":
                return f"{int(size)} {unit}"
            return f"{size:.2f} {unit}"
        size /= 1024

def existing_parent(path: Path) -> Path:
    """返回 path 自身或最接近的已存在父目录，用于磁盘空间检测。"""
    path = Path(path).expanduser()
    if path.exists():
        return path if path.is_dir() else path.parent
    current = path
    while not current.exists() and current.parent != current:
        current = current.parent
    return current if current.exists() else Path.cwd()

def disk_free_bytes(path: Path):
    """读取 path 所在磁盘剩余空间，失败时返回 None。"""
    try:
        target = existing_parent(Path(path))
        return shutil.disk_usage(str(target)).free
    except Exception:
        return None

def disk_key(path: Path):
    """用于判断两个路径是否位于同一磁盘/分区。"""
    try:
        target = existing_parent(Path(path))
        resolved = target.resolve(strict=False)
        if os.name == 'nt':
            return (resolved.drive or str(resolved.anchor)).upper()
        return os.stat(target).st_dev
    except Exception:
        try:
            return str(Path(path).resolve(strict=False).anchor)
        except Exception:
            return str(path)

def safe_file_size(path: Path) -> int:
    try:
        return Path(path).stat().st_size if Path(path).is_file() else 0
    except Exception:
        return 0

def folder_size(path: Path) -> int:
    """递归统计文件夹体积；遇到不可读文件时跳过，保证 UI 不被小错误卡住。"""
    total = 0
    path = Path(path)
    if not path.is_dir():
        return 0
    for root, dirs, files in os.walk(path):
        for filename in files:
            try:
                total += (Path(root) / filename).stat().st_size
            except Exception:
                continue
    return total

def collect_output_inventory(path: Path):
    """采集目录当前内容，用于任务结束后判断是否真的产生了新输出。"""
    root = Path(path)
    inventory = {"files": {}, "dirs": set()}
    if not root.exists():
        return inventory
    try:
        for item in root.rglob("*"):
            try:
                rel = str(item.relative_to(root))
                if item.is_file():
                    stat = item.stat()
                    inventory["files"][rel] = (stat.st_size, getattr(stat, "st_mtime_ns", int(stat.st_mtime * 1e9)))
                elif item.is_dir():
                    inventory["dirs"].add(rel)
            except Exception:
                continue
    except Exception:
        pass
    return inventory

def compare_output_inventory(before, after):
    """对比目录内容变化，返回新增/变更文件、目录数量和新增/变更文件体积。"""
    before_files = before.get("files", {})
    after_files = after.get("files", {})
    before_dirs = before.get("dirs", set())
    after_dirs = after.get("dirs", set())

    new_or_changed_files = []
    total_size = 0
    for rel, meta in after_files.items():
        if rel not in before_files or before_files[rel] != meta:
            new_or_changed_files.append(rel)
            try:
                total_size += int(meta[0])
            except Exception:
                pass

    new_dirs = [rel for rel in after_dirs if rel not in before_dirs]
    return {
        "files": new_or_changed_files,
        "dirs": new_dirs,
        "file_count": len(new_or_changed_files),
        "dir_count": len(new_dirs),
        "total_size": total_size,
        "has_output": bool(new_or_changed_files or new_dirs),
    }
