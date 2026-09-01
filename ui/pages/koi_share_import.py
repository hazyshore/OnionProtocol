from __future__ import annotations

import json
import re
import shutil
import tempfile
import zipfile
from pathlib import Path

from app.i18n import tr
from core.koi_loader.zipmod_reader import read_zipmod_manifest

def _share_import_safe_zip_name(name: str) -> str | None:
    normalized = str(name or "").replace("\\", "/")
    if not normalized or "\x00" in normalized:
        return None
    if normalized.startswith("/") or normalized.startswith("//"):
        return None
    first_part = normalized.split("/", 1)[0]
    if re.match(r"^[A-Za-z]:", first_part):
        return None
    parts = [part for part in normalized.split("/") if part]
    if not parts or any(part in {".", ".."} for part in parts):
        return None
    return "/".join(parts)


def _share_import_extract_member(zf: zipfile.ZipFile, item: zipfile.ZipInfo, root: Path) -> None:
    safe_name = _share_import_safe_zip_name(item.filename)
    if not safe_name:
        raise RuntimeError(tr("share.import.unsafe_path", path=item.filename))
    root_resolved = root.resolve(strict=False)
    target = (root / safe_name).resolve(strict=False)
    try:
        target.relative_to(root_resolved)
    except ValueError:
        raise RuntimeError(tr("share.import.outside_path", path=item.filename)) from None
    if item.is_dir():
        target.mkdir(parents=True, exist_ok=True)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with zf.open(item, "r") as src, target.open("wb") as dst:
        shutil.copyfileobj(src, dst)


def _share_import_extract_package(package_path: str | Path) -> tuple[Path, tempfile.TemporaryDirectory | None]:
    package = Path(package_path)
    if package.is_dir():
        return package, None
    temp = tempfile.TemporaryDirectory(prefix="onion_share_import_")
    root = Path(temp.name)
    with zipfile.ZipFile(package, "r") as zf:
        encrypted = [item.filename for item in zf.infolist() if item.flag_bits & 0x1]
        if encrypted:
            temp.cleanup()
            raise RuntimeError(tr("share.import.encrypted_unsupported"))
        try:
            for item in zf.infolist():
                _share_import_extract_member(zf, item, root)
        except Exception:
            temp.cleanup()
            raise
    return root, temp


_SHARE_IMPORT_MOD_DIR_NAMES = {
    "mod", "mods", "zipmod", "zipmods", "kkmod", "kkmods", "kksmod", "kksmods",
    "共享mod", "共享mods", "通用mod", "通用mods",
}


def _share_import_path_has_mod_category(parts: tuple[str, ...]) -> bool:
    """Recognize Mod folders produced by cleanup and common download layouts."""

    for raw in parts:
        folded = str(raw or "").strip().casefold()
        if folded in _SHARE_IMPORT_MOD_DIR_NAMES:
            return True
        # Common author packages use names such as ``人物卡orMOD`` or
        # ``衣服_mod``. Only accept a component ending in a Mod token, avoiding
        # unrelated words such as ``model``.
        if re.search(r"(?:^|[ _()\[\]{}+\-])mods?$", folded):
            return True
    return False


def _share_import_is_valid_zipmod(path: Path) -> bool:
    try:
        manifest = read_zipmod_manifest(path)
    except Exception:
        manifest = None
    return bool(manifest and str(manifest.get("guid") or "").strip())


def _share_import_collect_files(root: Path) -> tuple[list[Path], list[Path]]:
    """Collect cards and Mods from a generated or manually arranged folder.

    Cards remain recursive. Mod candidates are recognized by a valid manifest
    regardless of their parent directory; a ``.zipmod`` suffix is retained as
    a strong fallback so malformed files can be reported during import. Plain
    ZIP archives are accepted only when they are valid ZIPMODs or sit in an
    explicit Mod category, which keeps unrelated downloads out of the plan.
    """

    cards: list[Path] = []
    mods: list[Path] = []
    for path in Path(root).rglob("*"):
        if not path.is_file():
            continue
        rel_parts_tuple = tuple(path.relative_to(root).parts)
        rel_parts = [part.casefold() for part in rel_parts_tuple]
        suffix = path.suffix.lower()
        if suffix == ".png":
            cards.append(path)
        elif suffix in {".zipmod", ".zi_mod", ".zi_"}:
            if _share_import_is_valid_zipmod(path) or _share_import_path_has_mod_category(rel_parts_tuple):
                mods.append(path)
        elif suffix == ".zip":
            if _share_import_is_valid_zipmod(path) or _share_import_path_has_mod_category(rel_parts_tuple):
                mods.append(path)
    return cards, mods


def _share_import_game_from_path(path: Path, root: Path) -> str:
    """Infer an explicit KK/KKS scope from a categorized Mod path."""

    try:
        parts = path.relative_to(root).parts[:-1]
    except Exception:
        parts = path.parts[:-1]
    folded = [str(part).casefold() for part in parts]
    # KKS must be checked before KK because ``kk`` is a substring of ``kks``.
    if any(part in {"kks", "sunshine", "ks", "kksmod", "kksmods"} for part in folded):
        return "kks"
    if any(part in {"kk", "koikatu", "koikatsu", "kkmod", "kkmods"} for part in folded):
        return "kk"
    return ""


def _share_import_load_info(root: Path) -> dict[str, dict[str, str]]:
    info_path = Path(root) / "onion_share_info.json"
    if not info_path.is_file():
        return {}
    try:
        data = json.loads(info_path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    out: dict[str, dict[str, str]] = {}
    for item in data.get("cards") or []:
        if not isinstance(item, dict):
            continue
        meta = {
            "game": str(item.get("game") or "").strip().lower(),
            "gender": str(item.get("gender") or "").strip().lower(),
            "file_type": str(item.get("file_type") or "").strip().lower(),
        }
        for key in (item.get("archive_path"), item.get("file_name")):
            key = str(key or "").replace("\\", "/").strip().lower()
            if key:
                out[key] = meta
    return out


def _share_import_meta_for_card(root: Path, card: Path, info_map: dict[str, dict[str, str]]) -> dict[str, str]:
    keys = []
    try:
        keys.append(str(card.relative_to(root)).replace("\\", "/").lower())
    except Exception:
        pass
    keys.append(card.name.lower())
    for key in keys:
        meta = info_map.get(key)
        if meta:
            return meta
    return {}


def _share_import_game_from_card(info) -> str:
    card_type = str(getattr(info, "card_type", "") or "").lower()
    if card_type.startswith("kks"):
        return "kks"
    if card_type.startswith("kk"):
        return "kk"
    return ""


def _share_import_gender_from_card(path: Path, info) -> str:
    gender = str(getattr(info, "gender", "") or "").strip().lower()
    if gender in {"female", "male"}:
        return gender
    try:
        from core.koi_loader.character_data import KoiCharacterData

        sex = int(KoiCharacterData.load(path).parameter().get("sex"))
        if sex == 1:
            return "female"
        if sex == 0:
            return "male"
    except Exception:
        pass
    name = path.name.lower()
    if any(token in name for token in ("female", "chara_f", "koikatu_f")):
        return "female"
    if any(token in name for token in ("male", "chara_m", "koikatu_m")):
        return "male"
    return "female"


def _share_import_target_for_card(self, path: Path, info, imported_meta: dict[str, str] | None = None) -> tuple[Path | None, str, str]:
    imported_meta = imported_meta or {}
    card_type = str(imported_meta.get("file_type") or getattr(info, "card_type", "") or "").strip().lower()
    game = str(imported_meta.get("game") or "").lower() or _share_import_game_from_card(info)
    if game not in {"kk", "kks"} and card_type in {"clothes", "scene"}:
        game = "kk"
    if game not in {"kk", "kks"}:
        return None, game, tr("share.import.game_unknown")
    cfg = getattr(self, "koi_paths", {}) or {}
    if card_type in {"clothes", "coordinate"}:
        target = str(cfg.get(f"{game}_coordinate", "") or "").strip()
        if not target:
            return None, game, tr("share.import.coordinate_path_missing", game=game.upper())
        return Path(target), game, ""
    if card_type == "scene":
        target = str(cfg.get(f"{game}_scene", "") or "").strip()
        if not target:
            return None, game, tr("share.import.scene_path_missing", game=game.upper())
        return Path(target), game, ""
    gender = str(imported_meta.get("gender") or "").lower() or _share_import_gender_from_card(path, info)
    if gender not in {"female", "male"}:
        return None, game, tr("share.import.gender_unknown")
    target = str(cfg.get(f"{game}_{gender}", "") or "").strip()
    if not target:
        return None, game, tr("share.import.character_path_missing", game=game.upper(), gender=gender)
    return Path(target), game, ""


def _share_import_mod_targets(self, games: set[str]) -> tuple[list[Path], list[str]]:
    cfg = getattr(self, "koi_paths", {}) or {}
    targets: list[Path] = []
    missing: list[str] = []
    for game in sorted(g for g in games if g in {"kk", "kks"}):
        raw = str(cfg.get(f"{game}_mods", "") or "").strip()
        if raw:
            targets.append(Path(raw))
        else:
            missing.append(tr("share.import.mods_path_missing", game=game.upper()))
    return targets, missing


def _share_import_mod_target_map(self, games: set[str]) -> tuple[dict[str, Path], list[str]]:
    cfg = getattr(self, "koi_paths", {}) or {}
    targets: dict[str, Path] = {}
    missing: list[str] = []
    for game in sorted(g for g in games if g in {"kk", "kks"}):
        raw = str(cfg.get(f"{game}_mods", "") or "").strip()
        if raw:
            targets[game] = Path(raw)
        else:
            missing.append(tr("share.import.mods_path_missing", game=game.upper()))
    return targets, missing


def _share_copy_skip_existing(source: Path, target_dir: Path) -> tuple[str, str]:
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        dst = target_dir / source.name
        if dst.exists():
            return "skipped", str(dst)
        shutil.copy2(source, dst)
        return "copied", str(dst)
    except Exception as exc:
        return "error", f"{source.name}：{exc}"
