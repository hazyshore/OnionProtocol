from __future__ import annotations

from pathlib import Path
from typing import Dict

from .models import GamePaths


def derive_game_paths(root, game_key: str = "kk") -> Dict[str, str]:
    root_text = str(root).strip()
    if not root_text:
        return GamePaths().as_config(game_key)
    base = Path(root_text).expanduser()
    return GamePaths(
        root=str(base),
        mods=str(base / "mods"),
        bepinex=str(base / "BepInEx"),
        female=str(base / "UserData" / "chara" / "female"),
        male=str(base / "UserData" / "chara" / "male"),
        coordinate=str(base / "UserData" / "coordinate"),
        scene=str(base / "UserData" / "Studio" / "scene"),
    ).as_config(game_key)


def detect_game_type(root) -> str:
    root = Path(root)
    if not root.is_dir():
        return "未找到目录"
    exe_map = {
        "KoikatsuSunshine.exe": "KKS",
        "Koikatu.exe": "KK",
        "Koikatsu Party.exe": "KK Steam",
        "Koikatsu Party VR.exe": "KK Steam VR",
    }
    for exe, label in exe_map.items():
        if (root / exe).exists():
            return label
    if (root / "UserData").exists() or (root / "mods").exists():
        return "可能是 KK/KKS 目录"
    return "未识别"


def path_status(path: str) -> str:
    if not path:
        return "未设置"
    p = Path(path)
    return "已找到" if p.exists() else "未找到"
