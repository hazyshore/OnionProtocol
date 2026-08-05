"""Sideloader process guards and cache maintenance."""

from __future__ import annotations

import csv
import io
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping


SIDELOADER_ZIPMOD_CACHE_NAME = "sideloader_zipmod_cache.bin"
GAME_PROCESS_NAMES = frozenset(
    {
        "charastudio.exe",
        "koikatu.exe",
        "koikatsu.exe",
        "koikatsu party.exe",
        "koikatsu party vr.exe",
        "koikatsusunshine.exe",
        "koikatuvr.exe",
    }
)


@dataclass(frozen=True)
class GameProcessCheck:
    checked: bool = True
    running_processes: tuple[str, ...] = ()
    error: str = ""


@dataclass
class SideloaderCacheCleanupResult:
    deleted_paths: list[str] = field(default_factory=list)
    missing_paths: list[str] = field(default_factory=list)
    skipped_reason: str = ""
    errors: list[str] = field(default_factory=list)


def parse_tasklist_csv(output: str) -> tuple[str, ...]:
    """Extract matching game process names from tasklist CSV output."""
    found: dict[str, str] = {}
    for row in csv.reader(io.StringIO(str(output or ""))):
        if not row:
            continue
        name = str(row[0] or "").strip()
        if name.casefold() in GAME_PROCESS_NAMES:
            found.setdefault(name.casefold(), name)
    return tuple(sorted(found.values(), key=str.casefold))


def check_running_game_processes(
    *,
    runner: Callable[..., object] | None = None,
) -> GameProcessCheck:
    """Check whether KK/KKS or CharaStudio is running.

    ``tasklist`` is used instead of an optional process package so the check
    remains available in a Nuitka build.  A failed check is reported as
    unverified; callers should refuse file moves in that case.
    """
    if os.name != "nt":
        return GameProcessCheck()
    execute = runner or subprocess.run
    kwargs = {
        "check": True,
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0),
        "timeout": 5,
    }
    try:
        completed = execute(["tasklist", "/FO", "CSV", "/NH"], **kwargs)
        output = getattr(completed, "stdout", "")
        return GameProcessCheck(running_processes=parse_tasklist_csv(output))
    except Exception as exc:
        return GameProcessCheck(checked=False, error=str(exc))


def configured_bepinex_paths(config: Mapping[str, object] | None) -> tuple[Path, ...]:
    """Return distinct configured KK/KKS BepInEx directories."""
    cfg = config or {}
    paths: list[Path] = []
    seen: set[str] = set()
    for game in ("kk", "kks"):
        raw_bepinex = str(cfg.get(f"{game}_bepinex", "") or "").strip()
        if not raw_bepinex:
            raw_mods = str(cfg.get(f"{game}_mods", "") or "").strip()
            if raw_mods:
                raw_bepinex = str(Path(raw_mods).expanduser().parent / "BepInEx")
        if not raw_bepinex:
            continue
        path = Path(raw_bepinex).expanduser()
        try:
            key = str(path.resolve(strict=False)).casefold()
        except OSError:
            key = str(path.absolute()).casefold()
        if key in seen:
            continue
        seen.add(key)
        paths.append(path)
    return tuple(paths)


def clear_sideloader_zipmod_cache(
    config: Mapping[str, object] | None,
    *,
    process_check: GameProcessCheck | None = None,
) -> SideloaderCacheCleanupResult:
    """Delete only existing Sideloader metadata caches after file operations."""
    check = process_check or check_running_game_processes()
    result = SideloaderCacheCleanupResult()
    if not check.checked:
        result.errors.append(f"无法确认游戏进程状态：{check.error}")
        return result
    if check.running_processes:
        result.skipped_reason = "检测到游戏仍在运行：" + ", ".join(check.running_processes)
        return result

    for bepinex in configured_bepinex_paths(config):
        cache_dir = bepinex / "cache"
        cache_path = cache_dir / SIDELOADER_ZIPMOD_CACHE_NAME
        cache_paths = []
        if cache_path.is_file():
            cache_paths.append(cache_path)
        try:
            cache_paths.extend(
                sorted(
                    (
                        item
                        for item in cache_dir.glob(f"{SIDELOADER_ZIPMOD_CACHE_NAME}.*")
                        if item.is_file() and item.suffix[1:].isdigit()
                    ),
                    key=lambda item: int(item.suffix[1:]),
                )
            )
        except OSError as exc:
            result.errors.append(f"{cache_dir}: {exc}")
            continue
        if not cache_paths:
            result.missing_paths.append(str(cache_path))
            continue
        for cache_path in cache_paths:
            try:
                cache_path.unlink()
                result.deleted_paths.append(str(cache_path))
            except OSError as exc:
                result.errors.append(f"{cache_path}: {exc}")
    return result
