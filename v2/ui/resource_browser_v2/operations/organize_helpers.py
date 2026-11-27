# 卡片浏览器整理 helper：提供当前文件夹整理所需的角色/服装关联和 Mod 查找工具。
from __future__ import annotations


from app.i18n import tr
from pathlib import Path
from types import SimpleNamespace

from core.koi_loader.zipmod_cache import lookup_zipmod_info

_G_PACK_BASELINE_JSON_NAME = tr("card_browser.module.text_44d08ea7f1")

_COORDINATE_FOLDER_NAMES = {
    "coordinate",
    "coordinates",
    "coord",
    "coords",
    tr("card_browser.module.text_931a5af2cc"),
    tr("card_browser.organize_current_manage_folder.text_65bef0dc74"),
    tr("card_browser.module.text_8cb46dad40"),
    tr("card_browser.module.text_2e34963bf8"),
    tr("card_browser.module.text_be459dadf1"),
    tr("card_browser.module.text_c8619fd37e"),
}
_COORDINATE_NAME_HINTS = (
    "coordinate",
    "coordinates",
    "coord",
    "coords",
    "outfit",
    "clothes",
    "costume",
    tr("card_browser.module.text_931a5af2cc"),
    tr("card_browser.organize_current_manage_folder.text_65bef0dc74"),
    tr("card_browser.module.text_8cb46dad40"),
    tr("card_browser.module.text_2e34963bf8"),
    tr("card_browser.module.text_be459dadf1"),
    tr("card_browser.module.text_c8619fd37e"),
)


def _organize_report_item_counts(report) -> dict[str, int]:
    counts = {
        "character": 0,
        "coordinate": 0,
        "scene": 0,
        "other": 0,
        "kk": 0,
        "kks": 0,
    }
    for item in getattr(report, "items", []) or []:
        file_type = str(getattr(item, "file_type", "") or "")
        if file_type in {"character", "coordinate", "scene"}:
            counts[file_type] += 1
        else:
            counts["other"] += 1
        game = str(getattr(item, "game", "") or "").lower()
        if game in {"kk", "kks"}:
            counts[game] += 1
    return counts


def _write_text_report(path: Path, lines: list[str]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines), encoding="utf-8")
    except Exception:
        pass


def _manage_g_pack_baseline_json_path(self) -> str:
    configured = str((getattr(self, "koi_paths", {}) or {}).get("g_pack_baseline_json", "") or "").strip()
    if configured and Path(configured).is_file():
        return configured
    try:
        from core.koi_loader.g_pack_baseline import BUILTIN_GUID_BASELINE_MARKER

        return BUILTIN_GUID_BASELINE_MARKER
    except Exception:
        return configured


def _load_manage_g_pack_baseline(self):
    path = _manage_g_pack_baseline_json_path(self)
    if not path:
        return None, "", ""
    try:
        from core.koi_loader.g_pack_baseline import load_guid_baseline

        return load_guid_baseline(path), path, ""
    except Exception as exc:
        return None, path, str(exc)


def _organize_fill_mods_enabled(self) -> bool:
    check = getattr(self, "koi_manage_organize_fill_mods_check", None)
    return bool(check is not None and check.isChecked())


def _organize_move_sources_enabled(self) -> bool:
    check = getattr(self, "koi_manage_organize_move_sources_check", None)
    return bool(check is not None and check.isChecked())


def _norm_name(value: str | Path) -> str:
    text = str(value or "").lower()
    for token in _COORDINATE_NAME_HINTS:
        text = text.replace(token.lower(), "")
    for char in "\\/:*?\"<>|[]()（）【】{}._- 　":
        text = text.replace(char, "")
    return text.strip()


def _is_under(path: Path, parent: Path) -> bool:
    try:
        path = path.resolve(strict=False)
        parent = parent.resolve(strict=False)
        return path == parent or parent in path.parents
    except Exception:
        return False


def _role_name_from_item(item) -> str:
    for attr in ("name", "nickname", "file_name"):
        value = str(getattr(item, attr, "") or "").strip()
        if value:
            return Path(value).stem
    return Path(str(getattr(item, "path", "") or "")).stem


def _role_root_for_card(path: Path) -> Path:
    parent = path.parent
    if parent.name.lower() == "card":
        return parent.parent
    return parent


def _coordinate_root_for_card(path: Path) -> Path:
    parent = path.parent
    if parent.name.lower() in _COORDINATE_FOLDER_NAMES:
        return parent.parent
    return parent


def _coordinate_link_score(coord_item, char_item) -> tuple[int, str]:
    coord_path = Path(str(getattr(coord_item, "path", "") or ""))
    char_path = Path(str(getattr(char_item, "path", "") or ""))
    if not coord_path or not char_path:
        return 0, ""

    coord_parent = coord_path.parent
    coord_root = _coordinate_root_for_card(coord_path)
    role_root = _role_root_for_card(char_path)

    if coord_parent.name.lower() in _COORDINATE_FOLDER_NAMES:
        package_root = coord_parent.parent
        if _is_under(char_path, package_root / "card"):
            return 98, tr("card_browser.coordinate_link_score.text_d25d0c049b")
        if _is_under(char_path, package_root) and role_root == package_root:
            return 90, tr("card_browser.coordinate_link_score.text_a4a9746c1d")

    coord_root_name = _norm_name(coord_root.name)
    role_root_name = _norm_name(role_root.name)
    if coord_root.parent == role_root.parent and coord_root_name and role_root_name:
        if coord_root_name == role_root_name:
            return 90, tr("card_browser.coordinate_link_score.text_d974fe283d")
        if coord_root_name.startswith(role_root_name) or role_root_name.startswith(coord_root_name):
            return 84, tr("card_browser.coordinate_link_score.text_ad7d040441")

    role_name = _norm_name(_role_name_from_item(char_item))
    coord_name = _norm_name(coord_path.stem)
    if role_name and coord_name and role_name in coord_name:
        return 72, tr("card_browser.coordinate_link_score.text_54ca18abe5")
    return 0, ""


def infer_coordinate_role_links(report) -> dict[str, tuple[object, int, str]]:
    items = list(getattr(report, "items", []) or [])
    characters = [
        item for item in items
        if str(getattr(item, "file_type", "") or "") == "character"
        and str(getattr(item, "game", "") or "").strip().lower() in {"kk", "kks"}
    ]
    coordinates = [
        item for item in items
        if str(getattr(item, "file_type", "") or "") == "coordinate"
        and str(getattr(item, "game", "") or "").strip().lower() in {"kk", "kks"}
    ]
    links: dict[str, tuple[object, int, str]] = {}
    for coord in coordinates:
        scored: list[tuple[int, str, object]] = []
        for char in characters:
            if str(getattr(coord, "game", "") or "").strip().lower() != str(getattr(char, "game", "") or "").strip().lower():
                continue
            score, reason = _coordinate_link_score(coord, char)
            if score >= 85:
                scored.append((score, reason, char))
        if not scored:
            continue
        scored.sort(key=lambda row: row[0], reverse=True)
        best = scored[0]
        if len(scored) > 1 and scored[1][0] >= best[0] - 4:
            continue
        links[str(getattr(coord, "path", "") or "")] = (best[2], best[0], best[1])
    return links


def _organize_lookup_mod_info(guid: str, source_index: dict, dep_report, fill_mods: bool, baseline):
    raw_guid = str(guid or "").strip().lower()
    if not raw_guid:
        return None, "missing", None
    if fill_mods and baseline is not None:
        hit = baseline.lookup(raw_guid)
        if hit is not None:
            return None, "g_pack", hit

    info = lookup_zipmod_info(source_index, raw_guid)[0]
    if info is not None:
        return info, "current_folder", None
    if not fill_mods or dep_report is None:
        return None, "missing", None

    resolution = dep_report.resolution_for(raw_guid) if hasattr(dep_report, "resolution_for") else None
    if resolution is not None and getattr(resolution, "path", ""):
        resolved_path = Path(str(resolution.path))
        if resolved_path.is_file():
            return SimpleNamespace(path=str(resolved_path)), str(resolution.source or resolution.status or "external"), None

    info = lookup_zipmod_info(getattr(dep_report, "game_index", {}) or {}, raw_guid)[0]
    if info is not None:
        return info, "game_mods", None
    info = lookup_zipmod_info(getattr(dep_report, "repo_index", {}) or {}, raw_guid)[0]
    if info is not None:
        return info, "repository", None
    return None, "missing", None
