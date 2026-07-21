from __future__ import annotations


from app.i18n import tr

import shutil
from datetime import datetime
from pathlib import Path
from typing import Iterable, List, Tuple

from .errors import SafeWriteError


def make_backup_path(path: Path, backup_dir: Path | None = None) -> Path:
    path = Path(path)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    directory = Path(backup_dir) if backup_dir else path.parent
    directory.mkdir(parents=True, exist_ok=True)
    return directory / f"{path.stem}.backup_{stamp}{path.suffix}"


def backup_file(path: Path, backup_dir: Path | None = None) -> Path:
    path = Path(path)
    if not path.is_file():
        raise SafeWriteError(tr("report.backup_file.text_726b4fd138", value1=path))
    backup = make_backup_path(path, backup_dir)
    shutil.copy2(path, backup)
    return backup


def copy_files_preserve_names(files: Iterable[Path], target_dir: Path) -> Tuple[int, List[str]]:
    target_dir = Path(target_dir)
    copied = 0
    errors: List[str] = []
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        return 0, [tr("report.copy_files_preserve_names.text_4522a159bf", value1=target_dir, value2=exc)]
    for src in files:
        src = Path(src)
        try:
            dst = target_dir / src.name
            if dst.exists():
                stem, suffix = dst.stem, dst.suffix
                for i in range(1, 10000):
                    candidate = target_dir / f"{stem}_{i}{suffix}"
                    if not candidate.exists():
                        dst = candidate
                        break
            shutil.copy2(src, dst)
            copied += 1
        except Exception as exc:
            errors.append(f"{src.name}: {exc}")
    return copied, errors


def atomic_write_bytes(path: Path, data: bytes, backup: bool = True) -> Path | None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    backup_path = backup_file(path) if backup and path.exists() else None
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        tmp.write_bytes(data)
        tmp.replace(path)
        return backup_path
    except Exception as exc:
        try:
            if tmp.exists():
                tmp.unlink()
        except Exception:
            pass
        raise SafeWriteError(tr("report.atomic_write_bytes.text_0164f6fc1c", value1=path, value2=exc)) from exc
