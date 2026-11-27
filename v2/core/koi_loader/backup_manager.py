from __future__ import annotations


from app.i18n import tr

import shutil
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import List

from .errors import SafeWriteError
from .safe_writer import backup_file


@dataclass
class KoiBackupInfo:
    path: str
    file_name: str
    original_guess: str
    size: int
    modified_time: float

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _guess_original_from_backup(path: Path) -> str:
    name = path.name
    marker = ".backup_"
    if marker not in name:
        return ""
    stem_part, rest = name.split(marker, 1)
    suffix = path.suffix
    return str(path.with_name(stem_part + suffix))


def find_card_backups(source: str | Path) -> List[KoiBackupInfo]:
    source_path = Path(source)
    folder = source_path.parent if source_path.parent.exists() else Path.cwd()
    pattern = f"{source_path.stem}.backup_*{source_path.suffix}"
    backups: list[KoiBackupInfo] = []
    for path in folder.glob(pattern):
        try:
            stat = path.stat()
        except Exception:
            continue
        backups.append(KoiBackupInfo(
            path=str(path),
            file_name=path.name,
            original_guess=str(source_path),
            size=int(stat.st_size),
            modified_time=float(stat.st_mtime),
        ))
    backups.sort(key=lambda item: item.modified_time, reverse=True)
    return backups


def restore_backup_to_target(backup_path: str | Path, target_path: str | Path) -> str:
    backup = Path(backup_path)
    target = Path(target_path)
    if not backup.is_file():
        raise SafeWriteError(tr("report.restore_backup_to_target.text_d6a36f6126", value1=backup))
    if not target.parent.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        backup_file(target)
    shutil.copy2(backup, target)
    return str(target)
