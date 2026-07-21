from __future__ import annotations

from pathlib import Path

from app.i18n import tr
from core.koi_tools import detect_card
from core.koi_loader.g_pack_baseline import (
    BUILTIN_GUID_BASELINE_MARKER,
    builtin_guid_baseline_label,
    is_builtin_guid_baseline_path,
)

_G_PACK_BASELINE_JSON_NAME = "G大整合_guid_mod.json"  # i18n: ignore - canonical bundled data file name.
_SHARE_CHARACTER_CARD_TYPES = {
    "kk_character",
    "kk_character_sp",
    "kk_character_steam",
    "kks_character",
}
_SHARE_ALLOWED_CARD_TYPES = _SHARE_CHARACTER_CARD_TYPES | {"clothes", "scene"}


def _gender_from_character_parameter(card: str | Path) -> str:
    try:
        from core.koi_loader.character_data import KoiCharacterData

        data = KoiCharacterData.load(Path(card))
        raw = data.parameter().get("sex")
        sex = int(raw)
    except Exception:
        return ""
    if sex == 1:
        return "female"
    if sex == 0:
        return "male"
    return ""


def _paths_for_game(self, game: str) -> tuple[str, str]:
    cfg = getattr(self, "koi_paths", {}) or {}
    return str(cfg.get(f"{game}_mods", "") or ""), str(cfg.get("mod_repository", "") or "")


def _checkbox_checked(self, attr_name: str, default: bool = True) -> bool:
    checkbox = getattr(self, attr_name, None)
    return bool(checkbox.isChecked()) if checkbox is not None else default


def _share_package_layout(self) -> str:
    button = getattr(self, "koi_share_layout_centralized", None)
    return "centralized" if button is not None and button.isChecked() else "grouped"


def _share_folder_only(self) -> bool:
    button = getattr(self, "koi_share_folder_only", None)
    return bool(button is not None and button.isChecked())


def _share_export_gender_for_card(self, card: str | Path, game: str, info=None) -> str:
    path = Path(card)
    card_type = str(getattr(info, "card_type", "") or "").strip().lower() if info is not None else ""
    if card_type and card_type not in _SHARE_CHARACTER_CARD_TYPES:
        return ""
    cfg = getattr(self, "koi_paths", {}) or {}
    for gender in ("female", "male"):
        raw = str(cfg.get(f"{game}_{gender}", "") or "").strip()
        if raw and _is_path_inside(path, raw):
            return gender
    if info is not None:
        gender = str(getattr(info, "gender", "") or "").strip().lower()
        if gender in {"female", "male"}:
            return gender
    name = path.name.lower()
    if any(token in name for token in ("female", "chara_f", "koikatu_f")):
        return "female"
    if any(token in name for token in ("male", "chara_m", "koikatu_m")):
        return "male"
    return _gender_from_character_parameter(path) or "female"


def _game_from_configured_card_path(self, card: str | Path) -> str:
    path = Path(card)
    cfg = getattr(self, "koi_paths", {}) or {}
    for game in ("kk", "kks"):
        for suffix in ("root", "female", "male", "coordinate", "scene"):
            raw = str(cfg.get(f"{game}_{suffix}", "") or "").strip()
            if raw and _is_path_inside(path, raw):
                return game
    return ""


def _is_path_inside(child: str | Path, parent: str | Path) -> bool:
    try:
        child_path = Path(child).resolve()
        parent_path = Path(parent).resolve()
        return child_path == parent_path or parent_path in child_path.parents
    except Exception:
        return False


def _configured_mod_dirs(self) -> list[Path]:
    cfg = getattr(self, "koi_paths", {}) or {}
    out: list[Path] = []
    for key in ("kk_mods", "kks_mods"):
        raw = str(cfg.get(key, "") or "").strip()
        if raw:
            out.append(Path(raw))
    return out


def _folder_only_block_reason(self, cards: list[str], output_dir: str | Path) -> str:
    mod_dirs = _configured_mod_dirs(self)
    for mod_dir in mod_dirs:
        if _is_path_inside(output_dir, mod_dir) or _is_path_inside(mod_dir, output_dir):
            return tr("share.folder_only.mods_output_blocked", path=mod_dir)
    for card in cards:
        for mod_dir in mod_dirs:
            if _is_path_inside(card, mod_dir):
                return tr("share.folder_only.card_in_mods", name=Path(card).name)
    return ""


def _g_pack_baseline_json_path(self) -> str:
    line = getattr(self, "koi_share_g_pack_json_line", None)
    line_path = line.text().strip() if line is not None else ""
    if is_builtin_guid_baseline_path(line_path):
        return BUILTIN_GUID_BASELINE_MARKER
    if line_path and Path(line_path).is_file():
        return line_path
    configured = str((getattr(self, "koi_paths", {}) or {}).get("g_pack_baseline_json", "") or "").strip()
    if configured and Path(configured).is_file():
        return configured
    return BUILTIN_GUID_BASELINE_MARKER


def _g_pack_baseline_display_text(path: str) -> str:
    return builtin_guid_baseline_label() if is_builtin_guid_baseline_path(path) else str(path or "")




def _detect_card_info(card: str | Path):
    path = Path(card)
    try:
        return detect_card(
            path,
            use_optional_kkloader=False,
            compute_sha256=False,
            extract_dependencies=False,
        )
    except TypeError:
        return detect_card(path)


def _game_from_card(self, card: str | Path) -> str:
    info = _detect_card_info(card)
    if not getattr(info, "is_card", False):
        raise ValueError(getattr(info, "note", tr("share.queue.reject.not_card")) or tr("share.queue.reject.not_card"))
    card_type = str(getattr(info, "card_type", "") or "")
    if card_type == "kks_character":
        return "kks"
    if card_type in {"kk_character", "kk_character_sp", "kk_character_steam"}:
        return "kk"
    if card_type in {"clothes", "scene"}:
        return _game_from_configured_card_path(self, card) or "kk"
    label = str(getattr(info, "card_label", "") or card_type or tr("common.unknown"))
    raise ValueError(tr("share.package.unsupported_card", type=label))
