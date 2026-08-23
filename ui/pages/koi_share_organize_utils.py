from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path

from app.i18n import tr
from core.koi_loader.scene_timeline import inspect_scene_auto_motion, inspect_scene_timeline
from core.koi_loader.zipmod_reader import read_zipmod_manifest
from ui.pages.koi_share_options import _detect_card_info


CHARACTER_CARD_TYPES = {
    "kk_character",
    "kk_character_sp",
    "kk_character_steam",
    "kks_character",
}
SHARE_ORGANIZE_VISIBLE_SUFFIXES = {".png", ".zip", ".zipmod"}


def share_organize_file_type(card_type: str) -> str:
    card_type = str(card_type or "").strip().lower()
    if card_type in CHARACTER_CARD_TYPES:
        return "character"
    if card_type == "clothes":
        return "coordinate"
    if card_type == "scene":
        return "scene"
    return card_type or "unknown"


def share_organize_type_label(file_type: str, game: str) -> str:
    base = {
        "character": tr("share.organize.type.character"),
        "coordinate": tr("share.organize.type.coordinate"),
        "scene": tr("share.organize.type.scene"),
        "png": "PNG",
        "unknown": tr("common.unknown"),
        "error": tr("share.organize.type.error"),
    }.get(str(file_type or ""), str(file_type or tr("common.unknown")))
    game = str(game or "").strip().lower()
    if game in {"kk", "kks"} and file_type in {"character", "coordinate", "scene"}:
        return f"{game.upper()}{base}"
    return base


def share_organize_path_is_visible(path: str | Path) -> bool:
    return Path(str(path or "")).suffix.lower() in SHARE_ORGANIZE_VISIBLE_SUFFIXES


def read_file_magic(path: Path, size: int = 8) -> bytes:
    try:
        with path.open("rb") as handle:
            return handle.read(size)
    except Exception:
        return b""


def is_png_magic(magic: bytes) -> bool:
    return bytes(magic or b"").startswith(b"\x89PNG\r\n\x1a\n")


def mixed_size_label(path: Path) -> str:
    try:
        size = path.stat().st_size
    except Exception:
        return "-"
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    if size >= 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size} B"


def mixed_size_bytes(path: Path) -> int:
    try:
        return int(path.stat().st_size)
    except Exception:
        return 0


def mixed_safe_group_name(row_or_path) -> str:
    if isinstance(row_or_path, dict):
        base = str(row_or_path.get("name") or Path(str(row_or_path.get("path") or "")).stem or row_or_path.get("file_name") or "item")
    else:
        base = Path(str(row_or_path)).stem
    safe = "".join(ch if ch not in '<>:"/\\|?*' and ord(ch) >= 32 else "_" for ch in base).strip(" ._")
    return safe or "item"


def share_scene_author_for_card(path: str | Path, info=None) -> str:
    for attr in ("scene_author", "author", "creator", "maker"):
        text = str(getattr(info, attr, "") or "").strip() if info is not None else ""
        if text:
            return mixed_safe_group_name(text)
    return "未知作者"  # i18n: ignore - stable fallback used in generated folder paths.


def mixed_centralized_subdir(
    kind: str,
    file_type: str = "",
    scene_author: str = "",
    scene_timeline_present: bool = False,
    scene_timeline_classification: str = "static",
) -> str:
    kind = str(kind or "").strip().lower()
    file_type = str(file_type or "").strip().lower()
    if kind == "mod":
        return "Mods"
    if kind != "card":
        return ""
    if file_type == "scene":
        scene_mode = (  # i18n: ignore - stable generated path segment.
            "动态"
            if scene_timeline_present
            else "动态姿势"
            if str(scene_timeline_classification or "") == "dynamic_pose"
            else "静态"
        )
        return f"场景卡/{scene_mode}"  # i18n: ignore - stable generated path segment.
    if file_type in {"coordinate", "clothes"}:
        return "服装卡"  # i18n: ignore - stable generated path segment.
    return "角色卡"  # i18n: ignore - stable generated path segment.


def mixed_target_label(
    kind: str,
    output_root: str,
    layout_mode: str = "centralized",
    group_name: str = "",
    file_type: str = "",
    scene_author: str = "",
    scene_timeline_present: bool = False,
    scene_timeline_classification: str = "static",
) -> tuple[str, str, str]:
    output_root = str(output_root or "").strip()
    layout_mode = "grouped" if layout_mode == "grouped" else "centralized"
    if kind == "card":
        target_subdir = (
            mixed_centralized_subdir(
                kind,
                file_type,
                scene_author,
                scene_timeline_present,
                scene_timeline_classification,
            )
            if file_type == "scene" or layout_mode == "centralized"
            else f"{mixed_safe_group_name(group_name)}/card"
        )
        target = str(Path(output_root) / target_subdir) if output_root else tr("share.organize.output_not_selected")
        return (target, tr("share.organize.copy_to", path=target_subdir), target_subdir)
    if kind == "mod":
        target_subdir = (
            f"{mixed_safe_group_name(group_name)}/mods"
            if layout_mode == "grouped"
            else mixed_centralized_subdir(kind, file_type, scene_author)
        )
        target = str(Path(output_root) / target_subdir) if output_root else tr("share.organize.output_not_selected")
        return (target, tr("share.organize.copy_to", path=target_subdir), target_subdir)
    return (tr("share.organize.status.skip"), tr("share.organize.status.skip"), "")


def classify_mixed_file(
    path: Path,
    root: Path,
    output_root: str,
    layout_mode: str = "centralized",
) -> dict[str, object] | None:
    suffix = path.suffix.lower()
    if suffix not in SHARE_ORGANIZE_VISIBLE_SUFFIXES:
        return None
    magic = read_file_magic(path)
    kind = "skip"
    file_type = ""
    game = ""
    scene_author = ""
    scene_timeline_present = False
    scene_timeline_classification = "static"
    type_label = tr("share.organize.type.unrecognized")
    name = path.stem
    status_code = "skip"
    status = tr("share.organize.status.skip")

    is_zip_like = magic.startswith(b"PK") or zipfile.is_zipfile(path)
    is_png_like = suffix == ".png" or is_png_magic(magic)
    if is_png_like and not is_zip_like:
        try:
            info = _detect_card_info(path)
            if getattr(info, "is_card", False):
                file_type = share_organize_file_type(str(getattr(info, "card_type", "") or ""))
                game = "kks" if str(getattr(info, "card_type", "") or "").startswith("kks") else "kk"
                kind = "card"
                type_label = share_organize_type_label(file_type, game)
                name = str(getattr(info, "character_name", "") or path.stem)
                if file_type == "scene":
                    scene_author = share_scene_author_for_card(path, info)
                    try:
                        timeline = inspect_scene_timeline(path)
                    except Exception:
                        timeline = None
                    if timeline is not None:
                        scene_timeline_present = bool(timeline.timeline_present)
                        scene_timeline_classification = str(timeline.classification or "static")
                        if not scene_timeline_present and not str(timeline.parse_error or ""):
                            motion = inspect_scene_auto_motion(path)
                            if motion.present:
                                scene_timeline_classification = "dynamic_pose"
                status_code = "pending"
                status = tr("share.organize.status.pending")
            elif getattr(info, "is_png", False):
                type_label = tr("share.organize.type.plain_png")
                status_code = "skipped_plain_png"
                status = tr("share.organize.status.skipped_plain_png")
            else:
                type_label = "PNG"
                status_code = "skipped_png"
                status = tr("share.organize.status.skipped_png")
        except Exception as exc:
            if is_png_magic(magic):
                type_label = "PNG"
                status_code = "png_detect_error"
                status = tr("share.organize.status.png_error", error=exc)
            else:
                return None
    elif is_zip_like:
        manifest = None
        try:
            manifest = read_zipmod_manifest(path)
        except Exception:
            manifest = None
        if manifest and manifest.get("guid"):
            kind = "mod"
            file_type = "mod"
            type_label = tr("share.organize.type.disguised_zipmod") if suffix == ".png" else "zipmod"
            name = str(manifest.get("name") or path.stem)
            status_code = "pending"
            status = tr("share.organize.status.pending")
        else:
            if suffix == ".png":
                type_label = tr("share.organize.type.disguised_archive")
            elif suffix == ".zip":
                type_label = "zip"
            elif suffix == ".zipmod":
                type_label = "zipmod"
            else:
                return None
            status_code = "skipped_archive"
            status = tr("share.organize.status.skipped_archive")
    elif suffix in {".zipmod", ".zip"}:
        type_label = "zipmod" if suffix == ".zipmod" else "zip"
        status_code = "skipped_archive"
        status = tr("share.organize.status.skipped_archive")
    else:
        return None

    group_name = mixed_safe_group_name(name or path)
    target_label, action_label, target_subdir = mixed_target_label(
        kind,
        output_root,
        layout_mode,
        group_name,
        file_type,
        scene_author,
        scene_timeline_present,
        scene_timeline_classification,
    )
    return {
        "path": str(path),
        "file_name": path.name,
        "type_label": type_label,
        "name": name or "-",
        "game": game,
        "file_type": file_type,
        "scene_author": scene_author,
        "scene_timeline_present": scene_timeline_present,
        "scene_timeline_classification": scene_timeline_classification,
        "suffix": suffix or "-",
        "target_label": target_label,
        "action_label": action_label,
        "target_kind": kind,
        "target_subdir": target_subdir,
        "group_name": group_name,
        "size_label": mixed_size_label(path),
        "size_bytes": mixed_size_bytes(path),
        "status": status,
        "status_code": status_code,
    }


def _file_sha256(path: Path, chunk_size: int = 4 * 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _unique_collision_destination(target: Path) -> Path:
    index = 2
    candidate = target
    while candidate.exists():
        candidate = target.with_name(f"{target.stem}_{index}{target.suffix}")
        index += 1
    return candidate


def resolve_organize_destination(target_dir: Path, source: Path, *, strict_hash: bool = False) -> tuple[Path | None, str]:
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / source.name
    if not target.exists():
        return target, "new"
    try:
        source_size = source.stat().st_size
        target_size = target.stat().st_size
    except Exception:
        return _unique_collision_destination(target), "renamed_stat_error"
    if source_size != target_size:
        return _unique_collision_destination(target), "renamed_size"
    if not strict_hash:
        return None, "skipped_same_size"
    try:
        if _file_sha256(source) == _file_sha256(target):
            return None, "skipped_same_hash"
    except Exception:
        return _unique_collision_destination(target), "renamed_hash_error"
    return _unique_collision_destination(target), "renamed_hash"


def unique_organize_destination(target_dir: Path, source: Path) -> Path | None:
    target, _status = resolve_organize_destination(target_dir, source, strict_hash=False)
    return target


def mixed_row_is_currently_actionable(row: dict[str, object]) -> tuple[bool, str]:
    source = Path(str(row.get("path") or ""))
    if not source.is_file():
        return False, tr("share.organize.status.source_missing")
    if not share_organize_path_is_visible(source):
        return False, tr("share.organize.status.skipped_outer_archive")
    current = classify_mixed_file(source, source.parent, "", "centralized")
    if current is None or str(current.get("target_kind") or "") not in {"card", "mod"}:
        return False, tr("share.organize.status.skipped_archive")
    current_kind = str(current.get("target_kind") or "")
    row_kind = str(row.get("target_kind") or "")
    if row_kind != current_kind:
        return False, tr("share.organize.status.stale_scan")
    if current_kind == "mod" and str(current.get("file_type") or "") != "mod":
        return False, tr("share.organize.status.skipped_outer_archive")
    return True, ""
