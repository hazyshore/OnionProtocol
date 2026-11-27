from __future__ import annotations

from pathlib import Path
from typing import Dict

from app.i18n import tr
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
        return False, tr("path.game.choose_root", game=label)
    if not path.is_dir():
        return False, tr("path.game.root_missing", game=label, path=path)
    if not _can_read_directory(path):
        return False, tr("path.game.root_unreadable", game=label, path=path)

    parent_root = _nearest_parent_game_root(path)
    if parent_root and not _has_root_executable(path, executable):
        subdir_label = COMMON_GAME_SUBDIR_NAMES.get(path.name.lower(), path.name)
        return False, tr("path.game.subfolder_selected", subfolder=subdir_label, executable=executable, root=parent_root)

    other_detected = [
        (other_game, other_executable)
        for other_game, other_executable in GAME_ROOT_EXECUTABLES.items()
        if other_game != game and _has_root_executable(path, other_executable)
    ]
    if executable and not _has_root_executable(path, executable):
        if other_detected:
            detected_game, detected_executable = other_detected[0]
            return False, tr("path.game.wrong_game", detected_game=_game_label(detected_game), executable=detected_executable, game=label)
        return False, tr("path.game.executable_missing", game=label, executable=executable)
    if other_detected:
        detected = ", ".join(f"{_game_label(game_key)}:{exe}" for game_key, exe in other_detected)
        return False, tr("path.game.other_executable", game=label, detected=detected)

    missing_dirs = [name for name in GAME_ROOT_REQUIRED_DIRS if not (path / name).is_dir()]
    if missing_dirs:
        return False, tr("path.game.dirs_missing", game=label, directories=", ".join(missing_dirs))
    unreadable_dirs = [name for name in GAME_ROOT_REQUIRED_DIRS if not _can_read_directory(path / name)]
    if unreadable_dirs:
        return False, tr("path.game.dirs_unreadable", game=label, directories=", ".join(unreadable_dirs))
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
        return False, tr("path.game.same_root", path=root)
    return True, ""


def validate_mod_repository(
    root,
    configured_paths: Dict[str, str] | None = None,
    *,
    repository_key: str = "",
) -> tuple[bool, str]:
    path = _directory(root)
    if not _path_text(root):
        return False, tr("path.repository.choose")
    if not path.is_dir():
        return False, tr("path.repository.missing", path=path)
    if not _can_read_directory(path):
        return False, tr("path.repository.unreadable", path=path)
    if _detect_root_game(path):
        return False, tr("path.repository.game_root")

    cfg = configured_paths or {}
    current_key = str(repository_key or "").strip()
    if not current_key:
        for key in ("mod_repository", "mod_repository_2"):
            current_text = str(cfg.get(key, "") or "").strip()
            if current_text and _same_directory(path, _directory(current_text)):
                current_key = key
                break
    for key, label in (("mod_repository", tr("path.repository.primary")), ("mod_repository_2", tr("path.repository.secondary"))):
        if key == current_key:
            continue
        other_text = str(cfg.get(key, "") or "").strip()
        if other_text and _same_directory(path, _directory(other_text)):
            return False, tr("path.repository.duplicate", label=label, path=other_text)

    for game_key, game_label in (("kk", "KK"), ("kks", "KKS")):
        game_root_text = str(cfg.get(f"{game_key}_root", "") or "").strip()
        if not game_root_text:
            continue
        game_root = _directory(game_root_text)
        if game_root.is_dir() and _is_same_or_child_path(path, game_root):
            return False, tr("path.repository.inside_game", game=game_label, path=game_root)

    parent_root = _nearest_parent_game_root(path)
    if parent_root:
        return False, tr("path.repository.game_subfolder", path=parent_root)
    return True, ""


def detect_game_type(root) -> str:
    root = Path(root)
    if not root.is_dir():
        return tr("path.game.directory_missing")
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
        return tr("path.game.possible")
    return tr("path.game.unrecognized")


def path_status(path: str) -> str:
    if not path:
        return tr("path.status.not_set")
    p = Path(path)
    return tr("path.status.found") if p.exists() else tr("path.status.missing")
