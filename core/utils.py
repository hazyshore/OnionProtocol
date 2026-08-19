

from app.i18n import tr
import os
import sys
import re
import shutil
import tempfile
from pathlib import Path

from app.constants import MAX_LOG_CHARS
from core.pack_options import (
    default_pack_thread_count,
    normalize_pack_compression_level,
    normalize_pack_dictionary_size,
    normalize_pack_method,
    normalize_pack_solid_block_size,
    normalize_pack_thread_count,
    normalize_pack_word_size,
    pack_7z_compression_switch,
    pack_7z_option_switches,
    pack_compression_level_value,
    pack_dictionary_7z_switch,
    pack_dictionary_tool_size,
    pack_level_preset,
    pack_solid_block_7z_switch,
    pack_thread_option_limit,
    pack_thread_options,
    pack_tool_size,
    parse_pack_layers,
)

def compact_output(text):
    """压缩外部命令输出，避免日志窗口被海啸淹没。"""
    if not text:
        return ""
    text = text.strip()
    return text if len(text) <= MAX_LOG_CHARS else text[:MAX_LOG_CHARS] + tr("report.compact_output.text_6c7ade3b27")

def unique_path(path: Path) -> Path:
    """目标文件已存在时自动生成不覆盖的新路径。"""
    path = Path(path)
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    for i in range(1, 10000):
        candidate = path.with_name(f"{stem}_提取保留_{i}{suffix}")  # i18n: ignore - canonical generated recovery file name
        if not candidate.exists():
            return candidate
    raise RuntimeError(tr("report.unique_path.text_68e4051c58", value1=path))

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

def get_onion_temp_root(output_dir=None) -> Path:
    """返回 OnionProtocol 专用临时目录根。

    任务提供输出目录时，临时根放在输出目录同级，使大型中间产物跟随
    输出磁盘；未提供时保留 LOCALAPPDATA 作为兼容回退。
    """
    if output_dir is not None and str(output_dir).strip():
        output = Path(output_dir).expanduser().resolve(strict=False)
        return output.parent / ".OnionProtocol_Temp"
    base = os.environ.get("LOCALAPPDATA")
    if base:
        return Path(base).expanduser() / "OnionProtocol" / "tmp"
    return Path(tempfile.gettempdir()).expanduser() / "OnionProtocol" / "tmp"

def create_task_temp_dir(prefix: str, output_dir=None) -> Path:
    """创建单次任务专用临时目录。"""
    root = get_onion_temp_root(output_dir)
    root.mkdir(parents=True, exist_ok=True)
    safe_prefix = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(prefix or "task")).strip("._-") or "task"
    return Path(tempfile.mkdtemp(prefix=f"{safe_prefix}_", dir=root))

def cleanup_task_temp_dir(path: Path, output_dir=None) -> None:
    """删除任务临时目录，并在专用临时根为空时一并移除根目录。"""
    target = Path(path).expanduser().resolve(strict=False)
    root = get_onion_temp_root(output_dir).expanduser().resolve(strict=False)
    if target == root or not path_is_relative_to(target, root):
        raise RuntimeError(tr("report.cleanup_task_temp_dir.text_a3d2c679bf", value1=path))
    shutil.rmtree(target, ignore_errors=True)
    try:
        # rmdir 只会删除空目录；其他任务或保留的中间产物仍在时会安全失败。
        root.rmdir()
    except OSError:
        pass

def format_bytes(size_bytes) -> str:
    """把字节数格式化为易读容量。"""
    try:
        size = float(size_bytes)
    except (TypeError, ValueError):
        return tr("report.to_text.text_d9c32a4c3d")
    if size < 0:
        return tr("report.to_text.text_d9c32a4c3d")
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
