# 卡片浏览器 v2 文件 helper：提供复制、重命名和路径去重等无 UI 文件工具。
from __future__ import annotations


from app.i18n import tr
import re
import shutil
from pathlib import Path


_INVALID_FILENAME_CHARS_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_RESERVED_WINDOWS_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


# 这个函数块负责处理路径match键，供卡片浏览器 v2 调用链复用。
def _path_match_key(path: str | Path) -> str:
    return str(path or "").replace("\\", "/").rstrip("/").lower()


# 这个函数块负责处理sanitize卡片filenamepart，供卡片浏览器 v2 调用链复用。
def _sanitize_card_filename_part(value: str, fallback: str = "") -> str:
    text = str(value or "").strip()
    text = _INVALID_FILENAME_CHARS_RE.sub("_", text)
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"_+", "_", text)
    text = text.strip(" ._")
    if not text:
        text = str(fallback or "").strip(" ._")
    if not text:
        return ""
    if text.upper() in _RESERVED_WINDOWS_NAMES:
        text = f"{text}_card"
    return text[:120].strip(" ._")


# 这个函数块负责处理重命名unique目标，供卡片浏览器 v2 调用链复用。
def _rename_unique_target(source: Path, desired: Path, reserved: set[str]) -> Path:
    source_key = _path_match_key(source)
    desired = desired.with_suffix(".png")
    if _path_match_key(desired) == source_key:
        return desired
    if _path_match_key(desired) not in reserved and not desired.exists():
        return desired
    stem = desired.stem
    parent = desired.parent
    for index in range(2, 10000):
        candidate = parent / f"{stem}_{index:03d}.png"
        key = _path_match_key(candidate)
        if key == source_key:
            return candidate
        if key not in reserved and not candidate.exists():
            return candidate
    raise RuntimeError(tr("card_browser.rename_unique_target.text_f17cbc518f", value1=desired.name))




# 这个函数块负责处理复制oneunique，供卡片浏览器 v2 调用链复用。
def _copy_one_unique(source: str | Path, target_dir: str | Path, preferred_name: str | None = None) -> tuple[bool, str, str]:
    """Copy one file without overwriting. Return ok, final_path, error."""
    import shutil

    src = Path(source)
    target = Path(target_dir)
    if not src.is_file():
        return False, "", tr("card_browser.copy_one_unique.text_c5c84d23a1", value1=src)
    try:
        target.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        return False, "", tr("card_browser.copy_one_unique.text_4522a159bf", value1=target, value2=exc)

    name = preferred_name or src.name
    name = _INVALID_FILENAME_CHARS_RE.sub("_", str(name)).strip(" ._") or src.name
    dst = target / name
    if dst.exists():
        stem = dst.stem
        suffix = dst.suffix or src.suffix
        for index in range(2, 10000):
            candidate = target / f"{stem}_{index:03d}{suffix}"
            if not candidate.exists():
                dst = candidate
                break
    try:
        shutil.copy2(src, dst)
        return True, str(dst), ""
    except Exception as exc:
        return False, "", f"{src.name}：{exc}"


# 这个函数块负责处理复制or移动oneunique，供卡片浏览器 v2 调用链复用。
def _copy_or_move_one_unique(
    source: str | Path,
    target_dir: str | Path,
    *,
    move: bool = False,
    preferred_name: str | None = None,
) -> tuple[bool, str, str]:
    """Copy or move one file without overwriting. Return ok, final_path, error."""
    src = Path(source)
    target = Path(target_dir)
    if not src.is_file():
        return False, "", tr("card_browser.copy_one_unique.text_c5c84d23a1", value1=src)
    try:
        target.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        return False, "", tr("card_browser.copy_one_unique.text_4522a159bf", value1=target, value2=exc)

    name = preferred_name or src.name
    name = _INVALID_FILENAME_CHARS_RE.sub("_", str(name)).strip(" ._") or src.name
    dst = target / name
    if dst.exists():
        stem = dst.stem
        suffix = dst.suffix or src.suffix
        for index in range(2, 10000):
            candidate = target / f"{stem}_{index:03d}{suffix}"
            if not candidate.exists():
                dst = candidate
                break
    try:
        if move:
            shutil.move(str(src), str(dst))
        else:
            shutil.copy2(src, dst)
        return True, str(dst), ""
    except Exception as exc:
        action = tr("card_browser.folder_ops.finish_file_operation.text_591f3aa55f") if move else tr("card_browser.folder_ops.show_folder_tree_context_menu.text_4edd1d0087")
        return False, "", tr("card_browser.copy_or_move_one_unique.text_c789317600", value1=src.name, value2=action, value3=exc)


# 这个函数块负责处理复制oneskipexisting，供卡片浏览器 v2 调用链复用。
def _copy_one_skip_existing(source: str | Path, target_dir: str | Path) -> tuple[str, str, str]:
    """Copy one file to target_dir. Return status copied/skipped/error, final_path, error."""
    import shutil

    src = Path(source)
    target = Path(target_dir)
    if not src.is_file():
        return "error", "", tr("card_browser.copy_one_unique.text_c5c84d23a1", value1=src)
    try:
        target.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        return "error", "", tr("card_browser.copy_one_unique.text_4522a159bf", value1=target, value2=exc)
    dst = target / src.name
    if dst.exists():
        return "skipped", str(dst), tr("card_browser.copy_one_skip_existing.text_19c091cec7")
    try:
        shutil.copy2(src, dst)
        return "copied", str(dst), ""
    except Exception as exc:
        return "error", "", f"{src.name}：{exc}"




# 这个函数块负责处理复制文件skipexisting，供卡片浏览器 v2 调用链复用。
def _copy_files_skip_existing(paths, target_dir):
    import shutil
    target = Path(target_dir)
    target.mkdir(parents=True, exist_ok=True)
    copied = 0
    skipped = []
    errors = []
    seen_sources = set()
    for raw in paths:
        src = Path(raw)
        if not src.is_file():
            errors.append(tr("card_browser.copy_one_unique.text_c5c84d23a1", value1=src))
            continue
        key = str(src.resolve(strict=False)).lower()
        if key in seen_sources:
            continue
        seen_sources.add(key)
        dst = target / src.name
        if dst.exists():
            skipped.append(str(dst))
            continue
        try:
            shutil.copy2(src, dst)
            copied += 1
        except Exception as exc:
            errors.append(f"{src.name}: {exc}")
    return copied, skipped, errors
