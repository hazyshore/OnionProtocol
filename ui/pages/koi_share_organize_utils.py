from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path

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
        "character": "角色卡",
        "coordinate": "服装卡",
        "scene": "场景卡",
        "png": "PNG",
        "unknown": "未知",
        "error": "错误",
    }.get(str(file_type or ""), str(file_type or "未知"))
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
    return "未知作者"


def mixed_centralized_subdir(kind: str, file_type: str = "", scene_author: str = "") -> str:
    kind = str(kind or "").strip().lower()
    file_type = str(file_type or "").strip().lower()
    if kind == "mod":
        return "Mods"
    if kind != "card":
        return ""
    if file_type == "scene":
        author = mixed_safe_group_name(scene_author or "未知作者")
        return f"场景卡/{author}"
    if file_type in {"coordinate", "clothes"}:
        return "服装卡"
    return "角色卡"


def mixed_target_label(
    kind: str,
    output_root: str,
    layout_mode: str = "centralized",
    group_name: str = "",
    file_type: str = "",
    scene_author: str = "",
) -> tuple[str, str, str]:
    output_root = str(output_root or "").strip()
    layout_mode = "grouped" if layout_mode == "grouped" else "centralized"
    if kind == "card":
        target_subdir = (
            f"{mixed_safe_group_name(group_name)}/card"
            if layout_mode == "grouped"
            else mixed_centralized_subdir(kind, file_type, scene_author)
        )
        target = str(Path(output_root) / target_subdir) if output_root else "未选择输出文件夹"
        return (target, f"复制到 {target_subdir}/", target_subdir)
    if kind == "mod":
        target_subdir = (
            f"{mixed_safe_group_name(group_name)}/mods"
            if layout_mode == "grouped"
            else mixed_centralized_subdir(kind, file_type, scene_author)
        )
        target = str(Path(output_root) / target_subdir) if output_root else "未选择输出文件夹"
        return (target, f"复制到 {target_subdir}/", target_subdir)
    return ("跳过", "跳过", "")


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
    type_label = "未识别"
    name = path.stem
    status = "跳过"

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
                status = "待整理"
            elif getattr(info, "is_png", False):
                type_label = "普通 PNG 图片"
                status = "跳过普通图片"
            else:
                type_label = "PNG"
                status = "跳过 PNG"
        except Exception as exc:
            if is_png_magic(magic):
                type_label = "PNG"
                status = f"PNG 识别异常：{exc}"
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
            type_label = "伪装 zipmod" if suffix == ".png" else "zipmod"
            name = str(manifest.get("name") or path.stem)
            status = "待整理"
        else:
            if suffix == ".png":
                type_label = "伪装成 PNG 的压缩包"
            elif suffix == ".zip":
                type_label = "zip"
            elif suffix == ".zipmod":
                type_label = "zipmod"
            else:
                return None
            status = "跳过压缩包"
    elif suffix in {".zipmod", ".zip"}:
        type_label = "zipmod" if suffix == ".zipmod" else "zip"
        status = "跳过压缩包"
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
    )
    return {
        "path": str(path),
        "file_name": path.name,
        "type_label": type_label,
        "name": name or "-",
        "game": game,
        "file_type": file_type,
        "scene_author": scene_author,
        "suffix": suffix or "-",
        "target_label": target_label,
        "action_label": action_label,
        "target_kind": kind,
        "target_subdir": target_subdir,
        "group_name": group_name,
        "size_label": mixed_size_label(path),
        "size_bytes": mixed_size_bytes(path),
        "status": status,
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
        return False, "源文件不存在，跳过"
    if not share_organize_path_is_visible(source):
        return False, "跳过外层压缩包"
    current = classify_mixed_file(source, source.parent, "", "centralized")
    if current is None or str(current.get("target_kind") or "") not in {"card", "mod"}:
        return False, "跳过压缩包"
    current_kind = str(current.get("target_kind") or "")
    row_kind = str(row.get("target_kind") or "")
    if row_kind != current_kind:
        return False, "扫描结果已过期，跳过"
    if current_kind == "mod" and str(current.get("file_type") or "") != "mod":
        return False, "跳过外层压缩包"
    return True, ""
