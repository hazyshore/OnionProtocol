from __future__ import annotations

from pathlib import Path
from typing import Dict

from .models import GamePaths


GAME_ROOT_EXECUTABLES = {
    "kk": "Koikatu.exe",
    "kks": "KoikatsuSunshine.exe",
}
GAME_ROOT_REQUIRED_DIRS = ("UserData", "abdata", "BepInEx", "mods")
COMMON_GAME_SUBDIR_NAMES = {
    "userdata": "UserData",
    "mods": "mods",
    "bepinex": "BepInEx",
    "abdata": "abdata",
    "chara": "UserData/chara",
    "female": "UserData/chara/female",
    "male": "UserData/chara/male",
    "coordinate": "UserData/coordinate",
    "studio": "UserData/Studio",
    "scene": "UserData/Studio/scene",
}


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


def expected_game_executable(game_key: str) -> str:
    return GAME_ROOT_EXECUTABLES.get(str(game_key).strip().lower(), "")


def _game_label(game_key: str) -> str:
    return str(game_key).strip().upper()


def _path_text(path) -> str:
    return str(path).strip()


def _directory(path) -> Path:
    return Path(_path_text(path)).expanduser()


def _has_root_executable(root: Path, executable: str) -> bool:
    if not executable:
        return False
    expected = executable.lower()
    try:
        return any(child.is_file() and child.name.lower() == expected for child in root.iterdir())
    except OSError:
        return False


def _detect_root_game(root: Path) -> tuple[str, str] | None:
    for game_key, executable in GAME_ROOT_EXECUTABLES.items():
        if _has_root_executable(root, executable):
            return game_key, executable
    return None


def _can_read_directory(path: Path) -> bool:
    try:
        next(path.iterdir(), None)
        return True
    except StopIteration:
        return True
    except OSError:
        return False


def _resolve_for_compare(path: Path) -> Path:
    try:
        return path.resolve(strict=False)
    except OSError:
        return path.absolute()


def _same_directory(left: Path, right: Path) -> bool:
    return str(_resolve_for_compare(left)).lower() == str(_resolve_for_compare(right)).lower()


def _is_same_or_child_path(child: Path, parent: Path) -> bool:
    child_resolved = _resolve_for_compare(child)
    parent_resolved = _resolve_for_compare(parent)
    child_text = str(child_resolved).lower()
    parent_text = str(parent_resolved).lower()
    try:
        if child_text == parent_text:
            return True
        child_resolved.relative_to(parent_resolved)
        return True
    except ValueError:
        return False


def _nearest_parent_game_root(path: Path) -> Path | None:
    for parent in path.parents:
        if _detect_root_game(parent):
            return parent
    return None


def validate_game_root(root, game_key: str) -> tuple[bool, str]:
    game = str(game_key).strip().lower()
    label = _game_label(game)
    executable = expected_game_executable(game)
    path = _directory(root)
    if not _path_text(root):
        return False, f"请选择 {label} 游戏根目录。"
    if not path.is_dir():
        return False, f"{label} 游戏根目录不存在：{path}"
    if not _can_read_directory(path):
        return False, f"{label} 游戏根目录无法读取，请检查目录权限：{path}"

    parent_root = _nearest_parent_game_root(path)
    if parent_root and not _has_root_executable(path, executable):
        subdir_label = COMMON_GAME_SUBDIR_NAMES.get(path.name.lower(), path.name)
        return False, f"你选到了 {subdir_label} 子目录，请选择包含 {executable} 的游戏根目录：{parent_root}"

    other_detected = [
        (other_game, other_executable)
        for other_game, other_executable in GAME_ROOT_EXECUTABLES.items()
        if other_game != game and _has_root_executable(path, other_executable)
    ]
    if executable and not _has_root_executable(path, executable):
        if other_detected:
            detected_game, detected_executable = other_detected[0]
            return False, f"这是 {_game_label(detected_game)} 游戏根目录（找到 {detected_executable}），不能作为 {label} 根目录。"
        return False, f"{label} 游戏根目录选择不正确，根目录下未找到 {executable}。"
    if other_detected:
        detected = ", ".join(f"{_game_label(game_key)}:{exe}" for game_key, exe in other_detected)
        return False, f"{label} 游戏根目录选择不正确，同时检测到其他游戏启动文件：{detected}。"

    missing_dirs = [name for name in GAME_ROOT_REQUIRED_DIRS if not (path / name).is_dir()]
    if missing_dirs:
        return False, f"{label} 游戏根目录结构不完整，缺少目录：{', '.join(missing_dirs)}。"
    unreadable_dirs = [name for name in GAME_ROOT_REQUIRED_DIRS if not _can_read_directory(path / name)]
    if unreadable_dirs:
        return False, f"{label} 游戏关键目录无法读取，请检查权限：{', '.join(unreadable_dirs)}。"
    return True, ""


def validate_game_root_pair(root, game_key: str, configured_paths: Dict[str, str] | None = None) -> tuple[bool, str]:
    ok, message = validate_game_root(root, game_key)
    if not ok:
        return ok, message
    cfg = configured_paths or {}
    game = str(game_key).strip().lower()
    other_game = "kks" if game == "kk" else "kk" if game == "kks" else ""
    other_root = cfg.get(f"{other_game}_root", "") if other_game else ""
    if other_root and _same_directory(_directory(root), _directory(other_root)):
        return False, f"KK 和 KKS 游戏根目录不能设置为同一个路径：{root}"
    return True, ""


def validate_mod_repository(
    root,
    configured_paths: Dict[str, str] | None = None,
    *,
    repository_key: str = "",
) -> tuple[bool, str]:
    path = _directory(root)
    if not _path_text(root):
        return False, "请选择 Mod 仓库目录。"
    if not path.is_dir():
        return False, f"Mod 仓库目录不存在：{path}"
    if not _can_read_directory(path):
        return False, f"Mod 仓库目录无法读取，请检查目录权限：{path}"
    if _detect_root_game(path):
        return False, "Mod 仓库目录不能选择 KK/KKS 游戏根目录。"

    cfg = configured_paths or {}
    current_key = str(repository_key or "").strip()
    if not current_key:
        for key in ("mod_repository", "mod_repository_2"):
            current_text = str(cfg.get(key, "") or "").strip()
            if current_text and _same_directory(path, _directory(current_text)):
                current_key = key
                break
    for key, label in (("mod_repository", "主 Mod 仓库目录"), ("mod_repository_2", "备用 Mod 仓库目录")):
        if key == current_key:
            continue
        other_text = str(cfg.get(key, "") or "").strip()
        if other_text and _same_directory(path, _directory(other_text)):
            return False, f"Mod 仓库目录不能和{label}相同：{other_text}"

    for game_key, game_label in (("kk", "KK"), ("kks", "KKS")):
        game_root_text = str(cfg.get(f"{game_key}_root", "") or "").strip()
        if not game_root_text:
            continue
        game_root = _directory(game_root_text)
        if game_root.is_dir() and _is_same_or_child_path(path, game_root):
            return False, f"Mod 仓库目录不能放在 {game_label} 游戏目录内部：{game_root}"

    parent_root = _nearest_parent_game_root(path)
    if parent_root:
        return False, f"Mod 仓库目录不能选择游戏目录内部的子目录：{parent_root}"
    return True, ""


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
