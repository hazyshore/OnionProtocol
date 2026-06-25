from __future__ import annotations

import os
import uuid
from pathlib import Path


def path_key(path: str | Path, *, resolve: bool = False) -> str:
    if not str(path or "").strip():
        return ""
    try:
        value = Path(path).resolve(strict=False) if resolve else Path(path)
        text = str(value)
    except Exception:
        text = str(path)
    return os.path.normcase(text).replace("\\", "/").rstrip("/").lower()


def resolved_path_key(path: str | Path) -> str:
    return path_key(path, resolve=True)


def path_is_inside(path: str | Path, folder: str | Path) -> bool:
    try:
        Path(path).resolve(strict=False).relative_to(Path(folder).resolve(strict=False))
        return True
    except Exception:
        return False


def unique_destination(folder: str | Path, source: str | Path, reserved: set[str] | None = None) -> Path:
    target_folder = Path(folder)
    source_path = Path(source)
    reserved_keys = reserved if reserved is not None else set()
    target = target_folder / source_path.name
    stem = source_path.stem
    suffix = source_path.suffix
    index = 1
    while resolved_path_key(target) in reserved_keys or target.exists():
        if source_path.is_file():
            target = target_folder / f"{stem} ({index}){suffix}"
        else:
            target = target_folder / f"{source_path.name} ({index})"
        index += 1
    reserved_keys.add(resolved_path_key(target))
    return target


def rename_path_on_disk(source: str | Path, target: str | Path, *, temp_prefix: str = ".onion_rename") -> None:
    source_path = Path(source)
    target_path = Path(target)
    if resolved_path_key(source_path) != resolved_path_key(target_path):
        source_path.rename(target_path)
        return

    temp = source_path.with_name(f"{temp_prefix}_{uuid.uuid4().hex}{source_path.suffix}")
    source_path.rename(temp)
    try:
        temp.rename(target_path)
    except Exception:
        if temp.exists() and not source_path.exists():
            temp.rename(source_path)
        raise
