from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import time
import zipfile
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, Mapping

from app.i18n import tr
from core.koi_loader.author_rules import DEFAULT_AUTHOR_RULES, author_for_alias, match_author, parse_author_rules
from core.koi_loader.card_detector import detect_card, detect_card_and_payload
from core.koi_loader.scene_timeline import inspect_scene_auto_motion, inspect_scene_timeline_stream
from core.koi_loader.zipmod_reader import read_zipmod_manifest
def _sanitize_card_filename_part(value: str, fallback: str = "item") -> str:
    """Keep generated paths portable without importing UI modules."""
    text = str(value or "").strip()
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", text)
    text = text.rstrip(" .")
    return text or fallback


_CARD_TYPES = {
    "kk_character",
    "kk_character_sp",
    "kk_character_steam",
    "kks_character",
}
_VISIBLE_SUFFIXES = {".png", ".zip", ".zipmod", ".zi_mod", ".zi_"}
_ZIP_SUFFIXES = {".zip", ".zipmod", ".zi_mod", ".zi_"}
_DEFAULT_TEXTURE_KEYWORDS = (
    "tex", "texture", "overlay", "body overlay", "face overlay", "eye overlay", "eyeover",
    "tattoo", "skin", "detailmask", "alpha", "mask", "normalmap", "normal map", "ramp",
    "diffuse", "albedo", "emission", "specular", "bump", "贴图", "纹理", "材质", "法线", "遮罩",
)
_DEFAULT_HIGHHEEL_KEYWORDS = (
    "heel", "highheel", "high heel", "stiletto", "stiletto heels", "shoe", "shoes", "高跟", "高跟鞋"
)
_DEFAULT_INVALID_FOLDERS = ("UserData", "chara", "card", "cards")
_DEFAULT_GARBAGE_NAMES = (
    "desktop.ini", "Thumbs.db", ".DS_Store", "thumbs.db", ".localized", "$RECYCLE.BIN",
    "System Volume Information", ".Trashes", ".fseventsd", ".Spotlight-V100", ".TemporaryItems",
)
_DEFAULT_IGNORED_EXTENSIONS = (".exe", ".msi", ".bat", ".cmd", ".com", ".scr", ".dll")
_ARCHIVE_EXTENSIONS = {".zip", ".zipmod", ".rar", ".7z", ".tar", ".gz", ".bz2"}
_DOCUMENT_EXTENSIONS = {".txt", ".md", ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".csv", ".json", ".xml"}
_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tga", ".dds", ".psd"}
_TEXTURE_EXTENSIONS = _IMAGE_EXTENSIONS
_MEDIA_EXTENSIONS = {
    ".mp3", ".wav", ".ogg", ".flac", ".m4a", ".aac", ".wma",
    ".mp4", ".mkv", ".avi", ".mov", ".webm", ".wmv", ".flv",
}
_FONT_EXTENSIONS = {".ttf", ".otf", ".woff", ".woff2", ".eot"}
_LOG_EXTENSIONS = {".log", ".trace", ".dmp", ".index"}
_PROGRAM_EXTENSIONS = {
    ".py", ".pyw", ".js", ".jsx", ".ts", ".tsx", ".php", ".phtml",
    ".html", ".htm", ".css", ".scss", ".sass", ".less", ".c", ".h",
    ".cc", ".cpp", ".cxx", ".hpp", ".hlsl", ".shader", ".cs", ".java",
    ".go", ".rs", ".swift", ".m", ".mm", ".sh", ".ps1", ".yml", ".yaml",
}
_POST_PROCESSING_CONFIG_SUFFIXES = {".cfg"}
_POST_PROCESSING_PATH_MARKERS = (
    "postprocessingeffects", "post processing effects", "postprocessing", "post processing",
    "postprocess", "post process", "graphicssettings", "graphics settings",
    "com.illusionmods.graphics", "graphicsmod", "dhh", "后处理", "配色文件", "配色",
)
_POST_PROCESSING_SHORT_PATH_MARKERS = {"ppe", "ppe2", "ppe3", "dhh", "graphics", "graphicsmod"}
_POST_PROCESSING_CONTENT_MARKERS = (
    "[bloom]", "[ambient occlusion]", "[color grading]", "[depth of field]",
    "[vignette]", "[chromatic aberration]", "[sun shafts]", "[screen space reflections]",
)
_POST_PROCESSING_CONTAINER_NAMES = {
    "postprocessingeffects", "post processing effects", "postprocessing", "post processing",
    "postprocess", "post process", "ppe", "ppe2", "ppe3", "后处理", "后处理配置", "配色文件", "配色",
}
_POST_PROCESSING_CONFIG_READ_BYTES = 512 * 1024
_PLUGIN_CONFIG_EXTENSIONS = {".cfg", ".ini", ".json", ".toml", ".xml"}
_PLUGIN_PATH_MARKERS = (
    "bepinex", "plugins", "patchers", "plugin", "插件", "插件配置", "pluginconfig",
)
_DEFAULT_GEN1_KEYWORDS = ("kk", "koikatu", "kkp")
_DEFAULT_GEN2_KEYWORDS = ("kks", "sunshine", "ks")
_KK_ARCHIVE_PATH_KEYWORDS = ("koikatsu", "koikatu", "コイカツ", "恋活")
_MANIFEST_NAME = "onion_cleanup_manifest.json"
_MOVE_JOURNAL_NAME = "onion_cleanup_move_journal.jsonl"
_COPY_CHUNK_SIZE = 8 * 1024 * 1024
_COPY_PROGRESS_BYTES = 64 * 1024 * 1024
_EXECUTE_PROGRESS_SCALE = 10_000
_MANIFEST_ENTRY_INTERVAL = 1_000
_MANIFEST_TIME_INTERVAL_SECONDS = 60.0
_CARD_DETECTION_EXTRA_READ_BYTES = 2 * 1024 * 1024

_CONTEXT_PREVIEW_MARKERS = ("preview", "预览", "thumb", "thumbnail", "render", "pic")
_PREVIEW_FILENAME_MARKERS = (
    "screenshot", "screen shot", "screen_capture", "screencapture",
    "屏幕截图", "截图", "スクリーンショット",
    "read me", "readme", "how to", "setting guide", "work list", "worklist",
    "if have problem",
    "免责声明", "disclaimer", "使用教学", "使用教學", "新手导引", "新手導引",
)
_CONTEXT_TEXTURE_MARKERS = (
    "overlay", "overlays", "texture", "textures", "chara_tex", "studio_tex", "maintex", "tex",
    "normalmap", "normal map", "ramp", "贴图", "纹理", "材质", "法线", "遮罩", "纹", "服装眼睛",
    "eye", "服装",
)
_CONTEXT_HIGHHEEL_MARKERS = (
    "stiletto", "highheel", "high heel", "heels", "bepinex_config_stiletto_heels", "高跟", "鞋"
)
_CONTEXT_NOISE_MARKERS = {
    "kk", "kks", "card", "cards", "chara", "charas", "coordinate", "coordinates", "clothes",
    "mod", "mods", "overlay", "overlays", "texture", "textures", "tex", "maintex", "studio_tex",
    "chara_tex", "preview", "pic", "thumb", "thumbnail", "render", "userdata", "bepinex", "plugins",
    "female", "male", "scene", "scenes", "角色卡", "服装卡", "场景卡", "贴图", "预览", "插件", "插件配置",
}


def _text(value: object) -> str:
    return str(value or "").strip()


def _sha256(path: Path, chunk_size: int = 4 * 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


class _CleanupCancelled(Exception):
    pass


def _copy_file_with_sha256(
    source: Path,
    target: Path,
    progress: Callable[[int], bool] | None = None,
) -> str:
    """Atomically copy a file while hashing the bytes already being read."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, raw = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    temp_path = Path(raw)
    digest = hashlib.sha256()
    try:
        with os.fdopen(fd, "wb") as target_handle, source.open("rb") as source_handle:
            while True:
                chunk = source_handle.read(_COPY_CHUNK_SIZE)
                if not chunk:
                    break
                target_handle.write(chunk)
                digest.update(chunk)
                if progress is not None and progress(len(chunk)) is False:
                    raise _CleanupCancelled()
        shutil.copystat(source, temp_path)
        temp_path.replace(target)
        return digest.hexdigest()
    finally:
        temp_path.unlink(missing_ok=True)


def _same_volume(source: Path, target_parent: Path) -> bool:
    """Return whether an atomic rename can move source into target_parent."""
    try:
        return source.stat().st_dev == target_parent.stat().st_dev
    except Exception:
        return False


def _format_cleanup_bytes(value: float) -> str:
    size = max(float(value or 0.0), 0.0)
    for suffix in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0 or suffix == "TB":
            return f"{size:.0f} {suffix}" if suffix == "B" else f"{size:.1f} {suffix}"
        size /= 1024.0
    return f"{size:.1f} TB"


def _safe_name(value: object, fallback: str = "item") -> str:
    return _sanitize_card_filename_part(_text(value), fallback=fallback) or fallback


def _path_key(path: Path) -> str:
    try:
        return str(path.resolve(strict=False)).casefold()
    except Exception:
        return str(path).casefold()


def _is_inside(child: Path, parent: Path) -> bool:
    try:
        child = child.resolve(strict=False)
        parent = parent.resolve(strict=False)
        return child == parent or parent in child.parents
    except Exception:
        return False


def _contains_keyword(path: Path, keywords: Iterable[str]) -> str:
    haystack = str(path).replace("\\", "/").casefold()
    for raw in keywords:
        token = _text(raw).casefold()
        if token and token in haystack:
            return _text(raw)
    return ""


def _generation_for_path(path: Path, gen1: Iterable[str], gen2: Iterable[str]) -> tuple[str, str]:
    text = str(path).replace("\\", "/").casefold()
    # Match generation-two markers first and keep kk from matching kks.
    for raw in gen2:
        token = _text(raw).casefold()
        if token and (
            re.search(rf"(?<![a-z]){re.escape(token)}(?![a-z])", text)
            if token in {"kk", "kks", "ks"}
            else token in text
        ):
            return "gen2", _text(raw)
    for raw in gen1:
        token = _text(raw).casefold()
        if not token:
            continue
        if token == "kk" and "kks" in text:
            continue
        if (
            re.search(rf"(?<![a-z]){re.escape(token)}(?![a-z])", text)
            if token in {"kk", "kks", "ks"}
            else token in text
        ):
            return "gen1", _text(raw)
    return "unknown", ""


def _path_parts(path: Path) -> tuple[str, ...]:
    return tuple(part for part in str(path).replace("\\", "/").split("/") if part)


def _context_game_generation(path: Path) -> tuple[str, str, str]:
    """Infer game/generation from explicit author-package folder conventions."""
    parts = _path_parts(path)
    for raw in parts:
        folded = raw.casefold()
        compact = re.sub(r"[^a-z0-9]+", "", folded)
        if (
            "koikatsusun" in compact
            or "sunshine" in compact
            or "kks" in compact
            or re.search(r"card\s*\(?\s*kks\s*\)?", folded)
        ):
            return "kks", "gen2", raw
    for raw in parts:
        folded = raw.casefold()
        compact = re.sub(r"[^a-z0-9]+", "", folded)
        if (
            "koikatu" in compact
            or "kkcoorde" in compact
            or re.search(r"card\s*\(?\s*kk\s*\)?", folded)
            or re.search(r"(?:^|[^a-z])kk(?:$|[^a-z])", folded)
        ):
            return "kk", "gen1", raw
    return "", "unknown", ""


def _has_context_marker(part: str, marker: str) -> bool:
    folded = part.casefold()
    marker = marker.casefold()
    if marker in {"eye", "服装"}:
        return folded == marker
    if marker in {"pic", "tex", "shoe", "kk", "kks", "纹"}:
        return folded == marker or bool(re.search(rf"(?<![a-z]){re.escape(marker)}(?![a-z])", folded))
    return marker in folded


def _context_category(path: Path) -> tuple[str, str]:
    """Return a high-confidence semantic directory hint and its source part."""
    for raw in reversed(_path_parts(path)[:-1]):
        folded = raw.casefold().strip()
        if any(_has_context_marker(raw, marker) for marker in _CONTEXT_HIGHHEEL_MARKERS):
            return "highheel", raw
        if any(_has_context_marker(raw, marker) for marker in _CONTEXT_PREVIEW_MARKERS):
            return "preview", raw
        if any(_has_context_marker(raw, marker) for marker in _CONTEXT_TEXTURE_MARKERS):
            return "texture", raw
        if re.fullmatch(r"(?:top|bottom|coat|dress|clothes?|outfit)\d*", folded):
            return "texture", raw
    return "", ""


def _preview_filename_marker(path: Path) -> str:
    folded = path.stem.casefold()
    return next((marker for marker in _PREVIEW_FILENAME_MARKERS if marker.casefold() in folded), "")


def _hashed_transparent_png_marker(path: Path) -> str:
    """Recognize opaque-name material exports without decoding the full PNG."""
    if path.suffix.casefold() != ".png" or not re.fullmatch(r"[0-9a-fA-F]{32}|[0-9a-fA-F]{40}|[0-9a-fA-F]{64}", path.stem):
        return ""
    try:
        with path.open("rb") as handle:
            header = handle.read(26)
    except Exception:
        return ""
    if len(header) < 26 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        return ""
    width = int.from_bytes(header[16:20], "big")
    height = int.from_bytes(header[20:24], "big")
    color_type = header[25]
    if width == height and 512 <= width <= 8192 and color_type in {4, 6}:
        return "hashed_transparent_png"
    return ""


def _texture_filename_marker(path: Path) -> str:
    """Recognize common standalone texture names without broad path matches."""
    # Real-world download repositories overwhelmingly use JPEG for previews
    # and instructions.  JPEG can still be recognized from an explicit
    # texture folder/keyword, but a generic filename such as ``top40.jpg`` is
    # not strong enough on its own.
    if path.suffix.casefold() in {".jpg", ".jpeg"}:
        return ""
    hashed_marker = _hashed_transparent_png_marker(path)
    if hashed_marker:
        return hashed_marker
    stem = path.stem.casefold().strip()
    compact = re.sub(r"[^a-z0-9]+", "", stem)
    if re.search(
        r"(?:^|[^a-z])eye(?:[_ .-]?(?:l|r|left|right|base|old))?(?:[_ .-]?\d+)?$",
        stem,
    ):
        return "eye"
    if re.search(r"(?:^|[^a-z])eye(?:left|right|base|old)(?:\d+)?$", compact):
        return "eye"
    if re.search(r"(?:^|[^a-z])(?:s[_ .-]?)?face(?:[_ .-]?\d+)?$", stem):
        return "face"
    if re.search(r"(?:^|[^a-z])cloth\d*(?:[_ .-][a-z0-9]+)*$", stem):
        return "cloth"
    if re.fullmatch(r"bra[_ .-]?[ab](?:[_ .-]?\d+)?", stem):
        return "bra"
    if re.search(r"(?:^|[^a-z])(?:neck|uv|ear)(?:[_ .-][a-z0-9]+)*$", stem):
        return "body_part"
    if re.search(r"(?:^|[^a-z])(?:hair|body)[_ .-]?color(?:[_ .-][a-z0-9]+)*$", stem):
        return "color_map"
    if re.search(r"(?:^|[^a-z])(?:tatto+|hitomi)(?:[_ .-][a-z0-9]+)*$", stem):
        return "body_texture"
    if re.search(r"(?:^|[^a-z])(?:swim[_ .-]?bra|bunnysuit|bunny)$", stem):
        return "clothing"
    if re.fullmatch(r"(?:[a-z0-9]+[_ .-])?swim", stem) or compact.endswith("bodyover"):
        return "body_overlay"
    if stem == "pumpkin ass":
        return "body_texture"
    if re.fullmatch(r".+[_-]me", stem):
        return "material_map"
    if stem in {"目", "ハイライト", "耳朵"} or stem.endswith("髪"):
        return "body_texture"
    if re.fullmatch(r"(?:coat|top|bottom|dress|outfit)\d*", compact):
        return re.sub(r"\d+$", "", compact)
    return ""


def _context_author(path: Path) -> str:
    for raw in reversed(_path_parts(path)[:-1]):
        match = re.search(r"[\[【]([^\]】]{1,80})[\]】]", raw)
        if match:
            return _text(match.group(1))
    match = re.search(r"[\[【]([^\]】]{1,80})[\]】]", path.name)
    return _text(match.group(1)) if match else ""


def _context_name(path: Path) -> str:
    """Use a nearby package/character folder as a metadata fallback."""
    for raw in reversed(_path_parts(path)[:-1]):
        folded = raw.casefold().strip()
        compact = re.sub(r"[^a-z0-9]+", "", folded)
        if not folded or folded.endswith(":") or folded in _CONTEXT_NOISE_MARKERS:
            continue
        if re.search(r"^\d*\s*(?:kk|kks)?\s*card(?:$|[ _(-])", folded) or compact in {"card", "cards", "kkcard", "kkscard"}:
            continue
        if re.fullmatch(r"[0-9 _.,()\-]+", raw) or re.fullmatch(r"[0-9一二三四五六七八九十]+月[①-⑩]?", raw):
            continue
        if any(_has_context_marker(raw, marker) for marker in _CONTEXT_PREVIEW_MARKERS + _CONTEXT_TEXTURE_MARKERS + _CONTEXT_HIGHHEEL_MARKERS):
            continue
        candidate = re.sub(r"^[\[【][^\]】]{1,80}[\]】]\s*", "", raw).strip()
        candidate = re.sub(r"^\d{4}[-_][^ ]*\s+", "", candidate)
        candidate = re.sub(r"^\d{1,2}月[①-⑩]?\s*", "", candidate)
        candidate = re.sub(r"\s*\((?:headmod|no headmod|head mod|test)\)\s*$", "", candidate, flags=re.IGNORECASE).strip()
        if candidate and compact not in _CONTEXT_NOISE_MARKERS and len(candidate) >= 2:
            return candidate
    return ""


def _context_reason(path: Path) -> str:
    game, generation, game_marker = _context_game_generation(path)
    category, category_marker = _context_category(path)
    author = _context_author(path)
    name = _context_name(path)
    hints: list[str] = []
    if game_marker:
        hints.append(f"game:{game_marker}")
    if category_marker:
        hints.append(f"folder:{category_marker}")
    if author:
        hints.append(f"author:{author}")
    if name:
        hints.append(f"package:{name}")
    return ";".join(hints)


def _post_processing_config_reason(path: Path, relative_path: Path) -> str:
    """Return a high-confidence reason when a CFG is a visual post-processing preset."""
    if path.suffix.casefold() not in _POST_PROCESSING_CONFIG_SUFFIXES:
        return ""
    normalized = str(relative_path).replace("\\", "/").casefold()
    compact = re.sub(r"[^a-z0-9]+", "", normalized)
    for marker in _POST_PROCESSING_PATH_MARKERS:
        marker_folded = marker.casefold()
        marker_compact = re.sub(r"[^a-z0-9]+", "", marker_folded)
        if marker_folded in normalized or (marker_compact and marker_compact in compact):
            return f"path:{marker}"
    for part in _path_parts(relative_path):
        folded = part.casefold().strip()
        stem = Path(folded).stem
        if folded in _POST_PROCESSING_SHORT_PATH_MARKERS or stem in _POST_PROCESSING_SHORT_PATH_MARKERS:
            return f"path:{part}"
    try:
        with path.open("rb") as handle:
            raw = handle.read(_POST_PROCESSING_CONFIG_READ_BYTES)
    except Exception:
        return ""
    text = raw.decode("utf-8-sig", errors="ignore").casefold()
    if "postprocessingeffects" in re.sub(r"[^a-z0-9]+", "", text):
        return "content:postprocessingeffects"
    matches = [marker for marker in _POST_PROCESSING_CONTENT_MARKERS if marker in text]
    if len(matches) >= 2:
        return "content:" + ",".join(matches[:3])
    return ""


def _post_processing_relative(relative: str) -> str:
    """Remove a redundant leading category folder while preserving author/package layers."""
    parts = list(Path(relative).parts)
    while len(parts) > 1 and parts[0].casefold().strip() in _POST_PROCESSING_CONTAINER_NAMES:
        parts.pop(0)
    return Path(*parts).as_posix() if parts else Path(relative).name


def _relative_context_path(path: Path, options: "CleanupOptions") -> Path:
    try:
        return path.relative_to(Path(options.source_root))
    except Exception:
        return path


def _apply_context_hints(entry: "CleanupEntry", path: Path, options: "CleanupOptions") -> None:
    context_path = _relative_context_path(path, options)
    if entry.kind in {"mod", "mod_dir"}:
        # ZIPMODs in the supported workflow are shared by KK and KKS.  Do not
        # force a generation guess merely because their package folder lacks a
        # game marker.
        entry.game = ""
        entry.generation = "shared"
    context_game, context_generation, _game_marker = _context_game_generation(context_path)
    if entry.kind not in {"mod", "mod_dir"} and not entry.game and context_game:
        entry.game = context_game
    if entry.kind not in {"mod", "mod_dir"} and entry.generation == "unknown" and context_generation != "unknown":
        entry.generation = context_generation
    context_author = _context_author(context_path)
    if context_author and not entry.author:
        entry.author = context_author
    package_name = _context_name(context_path)
    if package_name and not entry.package_name:
        entry.package_name = package_name
    context = _context_reason(context_path)
    if context:
        entry.context = context
        entry.reason = f"{entry.reason};context:{context}" if entry.reason else f"context:{context}"
    if entry.kind not in {"mod", "mod_dir"} and not options.split_generations:
        entry.generation = "all"


def _game_from_card_type(card_type: str) -> str:
    card_type = _text(card_type).casefold()
    if card_type.startswith("kks"):
        return "kks"
    if card_type.startswith("kk"):
        return "kk"
    return ""


def _zip_has_abdata(path: Path) -> bool:
    try:
        with zipfile.ZipFile(path, "r") as archive:
            return any(part.replace("\\", "/").casefold().split("/", 1)[0] == "abdata" for part in archive.namelist())
    except Exception:
        return False


def _zip_manifest(path: Path) -> dict[str, object] | None:
    try:
        return read_zipmod_manifest(path)
    except Exception:
        return None


def _manifest_from_directory(path: Path) -> dict[str, object] | None:
    manifest_path = next((candidate for candidate in path.rglob("manifest.xml") if candidate.is_file()), None)
    if manifest_path is None:
        return None
    try:
        import xml.etree.ElementTree as ET

        root = ET.fromstring(manifest_path.read_bytes())
        values = {child.tag.casefold(): _text(child.text) for child in root.iter() if child is not root}
        if not values.get("guid"):
            return None
        return {
            "guid": values.get("guid", ""),
            "name": values.get("name", "") or path.name,
            "author": values.get("author", ""),
            "version": values.get("version", ""),
            "manifest_path": str(manifest_path.relative_to(path)).replace("\\", "/"),
        }
    except Exception:
        return None


def _archive_member_names(path: Path) -> list[str]:
    with zipfile.ZipFile(path, "r") as archive:
        return [name for name in archive.namelist() if name and not name.endswith("/")]


def _archive_contains_nested_zipmod(path: Path) -> bool:
    """Return whether an otherwise unrecognized archive bundles ZIPMOD files."""
    try:
        return any(Path(name).suffix.casefold() == ".zipmod" for name in _archive_member_names(path))
    except Exception:
        return False


def _other_file_bucket(suffix: str) -> str:
    """Choose a useful bucket for files that are not cards or Mods."""
    suffix = suffix.casefold()
    if suffix in _ARCHIVE_EXTENSIONS:
        return "压缩包"
    if suffix in _DOCUMENT_EXTENSIONS:
        return "文档"
    if suffix in _MEDIA_EXTENSIONS:
        return "媒体"
    if suffix in _FONT_EXTENSIONS:
        return "字体"
    if suffix in _LOG_EXTENSIONS:
        return "日志"
    if suffix in _IMAGE_EXTENSIONS:
        return "图片"
    if suffix in _PROGRAM_EXTENSIONS:
        return "程序与源码"
    return "未识别"


def _directory_size(path: Path) -> int:
    total = 0
    for item in path.rglob("*"):
        if item.is_file():
            try:
                total += item.stat().st_size
            except Exception:
                pass
    return total


def _directory_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    for item in sorted((candidate for candidate in path.rglob("*") if candidate.is_file()), key=lambda value: value.as_posix().casefold()):
        rel = item.relative_to(path).as_posix().encode("utf-8", errors="surrogatepass")
        digest.update(len(rel).to_bytes(4, "little"))
        digest.update(rel)
        with item.open("rb") as handle:
            for chunk in iter(lambda: handle.read(4 * 1024 * 1024), b""):
                digest.update(chunk)
    return digest.hexdigest()


def _clean_relative_path(relative: str, invalid_folders: Iterable[str], flatten_generations: bool) -> str:
    invalid = {name.casefold() for name in invalid_folders}
    generation_dirs = {"_一代", "_二代", "一代", "二代", "gen1", "gen2"}
    parts: list[str] = []
    for part in Path(relative).parts:
        if part.casefold() in invalid:
            continue
        if flatten_generations and part.casefold() in {value.casefold() for value in generation_dirs}:
            continue
        if parts and parts[-1].casefold() == part.casefold():
            continue
        parts.append(part)
    return Path(*parts).as_posix() if parts else Path(relative).name


def _copy_archive_normalized(source: Path, target: Path) -> tuple[bool, str]:
    """Copy a zip-like Mod while removing one redundant common root directory."""
    try:
        with zipfile.ZipFile(source, "r") as archive:
            names = archive.namelist()
            files = [name.replace("\\", "/") for name in names if name and not name.endswith("/")]
            if not files:
                return False, "empty archive"
            prefixes = {name.split("/", 1)[0] for name in files}
            common_root = next(iter(prefixes)) if len(prefixes) == 1 and all("/" in name for name in files) else ""
            target.parent.mkdir(parents=True, exist_ok=True)
            temp = target.with_suffix(target.suffix + ".tmp")
            # Most valid ZIPMOD files are already correctly rooted.  Keep their
            # original compressed bytes instead of needlessly inflating and
            # recompressing every member; this is the hot path for large Mods.
            if not common_root:
                shutil.copy2(source, temp)
                temp.replace(target)
                return True, "copied"
            with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as output:
                for info in archive.infolist():
                    if info.is_dir():
                        continue
                    name = info.filename.replace("\\", "/")
                    if common_root and name.startswith(common_root + "/"):
                        name = name[len(common_root) + 1:]
                    if not name or name.startswith("../") or "/../" in name:
                        continue
                    output.writestr(name, archive.read(info))
            temp.replace(target)
            return True, "normalized" if common_root else "copied"
    except Exception as exc:
        return False, str(exc)


def _pack_mod_directory(source: Path, target: Path) -> tuple[bool, str]:
    try:
        manifest = _manifest_from_directory(source)
        if not manifest:
            return False, "manifest.xml or GUID missing"
        has_abdata = any(candidate.is_dir() and candidate.name.casefold() == "abdata" for candidate in source.rglob("*"))
        if not has_abdata:
            return False, "abdata missing"
        manifest_path = Path(str(manifest.get("manifest_path") or "manifest.xml"))
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_suffix(target.suffix + ".tmp")
        with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as output:
            for path in source.rglob("*"):
                if not path.is_file():
                    continue
                rel = path.relative_to(source).as_posix()
                output.write(path, rel)
        temp.replace(target)
        return True, "packed"
    except Exception as exc:
        return False, str(exc)


def _create_unique_target(target: Path, source_hash: str, strict_hash: bool) -> tuple[Path | None, str]:
    if not target.exists():
        return target, "new"
    try:
        if strict_hash and target.is_file() and _sha256(target) == source_hash:
            return None, "same_hash"
        if not strict_hash and target.is_file() and target.stat().st_size == 0:
            return None, "same_size"
    except Exception:
        pass
    index = 2
    candidate = target
    while candidate.exists():
        candidate = target.with_name(f"{target.stem}_{index}{target.suffix}")
        index += 1
    return candidate, "renamed"


@dataclass
class CleanupOptions:
    source_root: str
    # ``output_parent`` is the user-selected location.  A timestamped task
    # directory is created inside it.  ``output_root`` stores that resolved
    # task directory so scans, execution and manifest recovery reuse the same
    # path instead of adding another wrapper on every normalization pass.
    output_root: str = ""
    output_parent: str = ""
    recursive: bool = True
    normalize_mods: bool = False
    split_scene_timeline: bool = True
    skip_unrelated_archives: bool = True
    skip_unrelated_resources: bool = False
    preserve_top_level_folders: bool = False
    author_grouping: str = ""
    author_rules: str = DEFAULT_AUTHOR_RULES
    split_generations: bool = True
    remove_invalid_layers: bool = True
    flatten_generations: bool = False
    clean_garbage: bool = False
    strict_duplicate_check: bool = True
    move_source_files: bool = False
    texture_keywords: tuple[str, ...] = _DEFAULT_TEXTURE_KEYWORDS
    highheel_keywords: tuple[str, ...] = _DEFAULT_HIGHHEEL_KEYWORDS
    invalid_folders: tuple[str, ...] = _DEFAULT_INVALID_FOLDERS
    garbage_names: tuple[str, ...] = _DEFAULT_GARBAGE_NAMES
    ignored_extensions: tuple[str, ...] = _DEFAULT_IGNORED_EXTENSIONS
    gen1_keywords: tuple[str, ...] = _DEFAULT_GEN1_KEYWORDS
    gen2_keywords: tuple[str, ...] = _DEFAULT_GEN2_KEYWORDS

    def normalized(self) -> "CleanupOptions":
        grouping = self.author_grouping or ("preserve" if self.preserve_top_level_folders else "none")
        if grouping not in {"none", "preserve", "rules"}:
            grouping = "none"
        if grouping == "rules":
            parse_author_rules(self.author_rules)
        source = Path(self.source_root).resolve(strict=False)
        if self.output_root:
            output = Path(self.output_root).resolve(strict=False)
            output_parent = Path(self.output_parent).resolve(strict=False) if self.output_parent else output.parent
        else:
            output_parent = Path(self.output_parent).resolve(strict=False) if self.output_parent else source.parent
            output = output_parent / f"{_safe_name(source.name, '整理目标文件夹')}_整理_{datetime.now():%Y%m%d_%H%M%S}"
        return CleanupOptions(
            source_root=str(source), output_root=str(output), output_parent=str(output_parent), recursive=bool(self.recursive),
            normalize_mods=bool(self.normalize_mods),
            split_scene_timeline=bool(self.split_scene_timeline),
            skip_unrelated_archives=bool(self.skip_unrelated_archives),
            skip_unrelated_resources=bool(self.skip_unrelated_resources),
            preserve_top_level_folders=grouping == "preserve",
            author_grouping=grouping,
            author_rules=self.author_rules,
            split_generations=bool(self.split_generations), remove_invalid_layers=bool(self.remove_invalid_layers),
            flatten_generations=bool(self.flatten_generations), clean_garbage=bool(self.clean_garbage),
            strict_duplicate_check=bool(self.strict_duplicate_check),
            move_source_files=bool(self.move_source_files),
            texture_keywords=tuple(self.texture_keywords or _DEFAULT_TEXTURE_KEYWORDS),
            highheel_keywords=tuple(self.highheel_keywords or _DEFAULT_HIGHHEEL_KEYWORDS),
            invalid_folders=tuple(self.invalid_folders or _DEFAULT_INVALID_FOLDERS),
            garbage_names=tuple(self.garbage_names or _DEFAULT_GARBAGE_NAMES),
            ignored_extensions=tuple(self.ignored_extensions or _DEFAULT_IGNORED_EXTENSIONS),
            gen1_keywords=tuple(self.gen1_keywords or _DEFAULT_GEN1_KEYWORDS),
            gen2_keywords=tuple(self.gen2_keywords or _DEFAULT_GEN2_KEYWORDS),
        )


@dataclass
class CleanupEntry:
    source: str
    relative_source: str
    kind: str
    game: str = ""
    generation: str = "unknown"
    name: str = ""
    author: str = ""
    package_name: str = ""
    context: str = ""
    source_group: str = ""
    category: str = "其他文件"
    target: str = ""
    reason: str = ""
    size_bytes: int = 0
    source_sha256: str = ""
    status: str = "pending"
    error: str = ""
    # Scene-card Timeline details are persisted so a cleanup can be audited
    # or resumed without losing the reason for the dynamic/static grouping.
    scene_timeline_present: bool = False
    scene_timeline_classification: str = "static"
    scene_timeline_duration_seconds: float = 0.0
    scene_timeline_duration_known: bool = False
    scene_auto_motion_present: bool = False
    scene_auto_motion_sources: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass
class CleanupPlan:
    options: CleanupOptions
    entries: list[CleanupEntry] = field(default_factory=list)
    scanned_files: int = 0
    scanned_bytes: int = 0
    skipped_paths: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": "onion.resource_cleanup.v1",
            "options": asdict(self.options),
            "entries": [entry.to_dict() for entry in self.entries],
            "scanned_files": self.scanned_files,
            "scanned_bytes": self.scanned_bytes,
            "skipped_paths": list(self.skipped_paths),
            "warnings": list(self.warnings),
        }


@dataclass
class CleanupResult:
    plan: CleanupPlan
    output_root: str
    copied: int = 0
    moved: int = 0
    source_garbage_recycled: int = 0
    empty_directories_removed: int = 0
    skipped: int = 0
    normalized: int = 0
    mod_packed: int = 0
    mod_restructured: int = 0
    mod_standardized: int = 0
    ignored: int = 0
    awaiting_review: int = 0
    errors: int = 0
    cancelled: bool = False
    warnings: list[str] = field(default_factory=list)
    report_path: str = ""
    manifest_path: str = ""


def validate_cleanup_paths(options: CleanupOptions) -> str:
    normalized = options.normalized()
    source = Path(normalized.source_root)
    output = Path(normalized.output_root)
    if not source.is_dir():
        return tr("share.cleanup.invalid_source", path=source)
    if _is_inside(output, source):
        return tr("share.cleanup.output_inside_source")
    return ""


def _iter_paths(root: Path, recursive: bool) -> Iterable[Path]:
    iterator = root.rglob("*") if recursive else root.iterdir()
    for path in iterator:
        if path.is_file():
            yield path


def _is_ignored_cleanup_path(path: Path, root: Path, options: CleanupOptions) -> bool:
    try:
        relatives = path.relative_to(root).parts
    except Exception:
        return False
    special_prefixes = ("onionprotocol_整理_", "onionprotocol_备份_")
    garbage_dirs = {name.casefold() for name in options.garbage_names}
    for part in relatives[:-1] if path.is_file() else relatives:
        folded = part.casefold()
        if folded in garbage_dirs or any(folded.startswith(prefix) for prefix in special_prefixes):
            return True
    return False


def _target_relative(entry: CleanupEntry) -> str:
    # Only game-specific resources need a KK/KKS top-level directory. Shared
    # resources live directly in the cleanup root instead of under an extra
    # ``共享`` wrapper directory.
    scope = entry.game.upper() if entry.game in {"kk", "kks"} else ""
    scope_prefix = f"{scope}/" if scope else ""
    generation = (
        "通用" if entry.generation == "shared"
        else "全部" if entry.generation == "all"
        else entry.generation if entry.generation in {"gen1", "gen2"}
        else "待确认"
    )
    if entry.category == "角色卡":
        # Keep character cards flat for quick browsing and bulk import.  Name
        # collisions are handled by the normal target collision logic instead
        # of creating one directory per card.
        return f"{scope_prefix}角色卡/{Path(entry.source).name}"
    if entry.category == "场景卡":
        if not entry.scene_timeline_classification:
            return f"场景卡/{Path(entry.source).name}"
        # A real Timeline remains ``动态``. Scenes without Timeline but with a
        # saved Studio/VMD playback state form the separate ``动态姿势`` class.
        scene_mode = (
            "动态"
            if entry.scene_timeline_present
            else "动态姿势"
            if entry.scene_auto_motion_present or entry.scene_timeline_classification == "dynamic_pose"
            else "静态"
        )
        # Scene cards are shared by KK and KKS; do not split their output by
        # the game detector result.
        return f"场景卡/{scene_mode}/{Path(entry.source).name}"
    if entry.category == "服装卡":
        return f"{scope_prefix}服装卡/{Path(entry.source).name}"
    if entry.kind in {"mod", "mod_dir"} or entry.category == "Mod":
        # Mods are shared by KK and KKS; keep the output flat for direct use.
        return f"Mod/{Path(entry.source).stem}.zipmod"
    if entry.category in {"贴图", "高跟"}:
        # Generic overlays and Stiletto definitions often do not carry a
        # game marker.  They are still useful shared resources; do not put
        # them into a misleading generation-review directory.
        if entry.generation == "unknown":
            return f"{entry.category}/{entry.relative_source}"
        return f"{scope_prefix}{entry.category}/{generation}/{entry.relative_source}"
    if entry.category == "后处理配置":
        # Configuration presets are retained for manual use only.  Cleanup
        # never writes them into a live BepInEx/config directory.
        return f"后处理配置/{_post_processing_relative(entry.relative_source)}"
    if entry.category == "插件":
        return f"插件/{entry.relative_source}"
    return f"{scope_prefix}其他文件/{entry.relative_source}"


def _entry_for_mod_directory(path: Path, root: Path, options: CleanupOptions) -> CleanupEntry | None:
    direct_files = {candidate.name.casefold() for candidate in path.iterdir() if candidate.is_file()}
    direct_dirs = {candidate.name.casefold() for candidate in path.iterdir() if candidate.is_dir()}
    if "manifest.xml" not in direct_files or "abdata" not in direct_dirs:
        return None
    manifest = _manifest_from_directory(path)
    if not manifest:
        return None
    has_abdata = any(candidate.is_dir() and candidate.name.casefold() == "abdata" for candidate in path.rglob("*"))
    if not has_abdata:
        return None
    relative = path.relative_to(root).as_posix()
    cleaned_relative = _clean_relative_path(relative, options.invalid_folders if options.remove_invalid_layers else (), options.flatten_generations)
    generation, _marker = _generation_for_path(path, options.gen1_keywords, options.gen2_keywords)
    if not options.split_generations:
        generation = "all"
    author = _text(manifest.get("author"))
    if not author:
        author = _context_author(_relative_context_path(path, options)) or "未知作者"
    entry = CleanupEntry(
        source=str(path),
        relative_source=cleaned_relative,
        kind="mod_dir",
        generation=generation,
        name=_text(manifest.get("name")) or path.name,
        author=author,
        category="Mod",
        reason="directory:manifest+abdata" + (";manifest:author" if _text(manifest.get("author")) else ""),
        size_bytes=_directory_size(path),
    )
    if not _text(manifest.get("version")):
        entry.reason += ";manifest:version_missing"
    _apply_context_hints(entry, path, options)
    entry.target = _target_relative(entry)
    return entry


def _is_ignored_extension(path: Path, options: CleanupOptions) -> bool:
    suffix = path.suffix.casefold()
    ignored_extensions = {
        str(ext).casefold() if str(ext).startswith(".") else f".{str(ext).casefold()}"
        for ext in options.ignored_extensions
    }
    return suffix in ignored_extensions


def _plugin_reason(path: Path, relative_path: Path) -> str:
    """Recognize BepInEx/plugin files without parsing executable metadata."""

    suffix = path.suffix.casefold()
    # ``Path.suffix`` for ``foo.dll.disabled`` is ``.disabled``; inspect the
    # complete filename for disabled plugin assemblies.
    name = path.name.casefold()
    is_plugin_binary = suffix in {".dll", ".dl_"} or name.endswith(".dll.disabled")
    parts = [part.casefold().strip() for part in relative_path.parts]
    marker = next(
        (part for part in parts if any(token in part for token in _PLUGIN_PATH_MARKERS)),
        "",
    )
    if is_plugin_binary and marker:
        return f"binary:{marker}"
    if suffix in _PLUGIN_CONFIG_EXTENSIONS and marker:
        # Config files in BepInEx/config or plugin-named folders are plugin
        # settings. Keep post-processing configs ahead of this check below.
        return f"config:{marker}"
    return ""


def _archive_has_kk_path_marker(path: Path, options: CleanupOptions) -> bool:
    try:
        candidate = path.relative_to(Path(options.source_root))
    except Exception:
        candidate = Path(path.name)
    generation, _marker = _generation_for_path(candidate, options.gen1_keywords, options.gen2_keywords)
    if generation != "unknown":
        return True
    text = str(candidate).replace("\\", "/").casefold()
    return any(keyword.casefold() in text for keyword in _KK_ARCHIVE_PATH_KEYWORDS)


def _is_kk_related_entry(entry: CleanupEntry, path: Path, options: CleanupOptions) -> bool:
    """Return whether an entry has high-confidence KK/KKS relevance."""
    # When the broad filter is enabled, anything that still resolves to the
    # generic catch-all bucket is intentionally excluded.  This includes
    # preview/readme files and outer distribution archives that merely contain
    # a nested ZIPMOD; only the actual recognized resources are organized.
    if entry.category == "其他文件":
        return False
    if entry.kind in {
        "card", "mod", "mod_dir", "texture", "highheel", "post_processing_config",
        "plugin",
    }:
        return True
    if entry.game in {"kk", "kks"} or entry.generation in {"gen1", "gen2", "shared"}:
        return True
    if path.suffix.casefold() == ".zipmod":
        # A malformed or incomplete ZIPMOD still belongs in the review flow.
        return True
    return _archive_has_kk_path_marker(path, options)


def _apply_author_grouping(
    entry: CleanupEntry,
    path: Path,
    root: Path,
    options: CleanupOptions,
) -> None:
    """Apply exactly one author grouping strategy to the classified target."""
    if options.author_grouping == "rules" and entry.target:
        # Mods stay in the shared root Mod folder, regardless of manifest,
        # filename or parent-folder author hints. Keep their metadata intact.
        if entry.kind in {"mod", "mod_dir"} or entry.category == "Mod":
            return
        relative = path.relative_to(root)
        author, evidence = match_author(relative, options.author_rules)
        entry.author = author
        if evidence == "conflict":
            entry.reason += ";" + tr("share.cleanup.author_rules.conflict")
            return
        if not author:
            return
        group = _safe_name(author, "")
        entry.source_group = group
        entry.author = author
        target_parts = list(Path(entry.target).parts)
        # Generic resources already retain their relative folders. Remove an
        # exact author folder before placing that author at the output root.
        for part in relative.parts[:-1]:
            folder_author = author_for_alias(part, options.author_rules)
            if folder_author == author and part in target_parts[:-1]:
                target_parts.remove(part)
                break
        entry.target = (Path(group) / Path(*target_parts)).as_posix()
        entry.reason += ";" + tr("share.cleanup.author_rules.matched", author=author,
                                 source=tr(f"share.cleanup.author_rules.source.{evidence}"))
        return
    if not options.preserve_top_level_folders or not entry.target:
        return
    try:
        parts = path.relative_to(root).parts
    except Exception:
        return
    # Files placed directly in the selected root have no author grouping.
    if len(parts) < 2:
        return
    raw_group = _text(parts[0])
    folded = raw_group.casefold()
    blocked = {
        *{name.casefold() for name in options.invalid_folders},
        *{name.casefold() for name in options.garbage_names},
    }
    if not raw_group or folded in blocked:
        return
    group = _safe_name(raw_group, "")
    if not group:
        return
    entry.source_group = group
    if not entry.author:
        entry.author = group
    target_parts = list(Path(entry.target).parts)
    # Targets that preserve a relative path (textures, documents, archives,
    # etc.) already contain the source's first folder deeper in the path.
    # Remove that one occurrence before adding the author wrapper, otherwise
    # output would become ``Alucid/贴图/Alucid/...``.
    for index, part in enumerate(target_parts[:-1]):
        if part.casefold() == group.casefold():
            target_parts.pop(index)
            break
    inner_target = Path(*target_parts).as_posix()
    entry.target = f"{group}/{inner_target}"
    entry.reason = (
        f"{entry.reason};source_group:{group}"
        if entry.reason
        else f"source_group:{group}"
    )


def _entry_for_path(
    path: Path,
    root: Path,
    options: CleanupOptions,
    *,
    cancel: Callable[[], bool] | None = None,
) -> CleanupEntry | None:
    source_relative = path.relative_to(root)
    relative = _clean_relative_path(source_relative.as_posix(), options.invalid_folders if options.remove_invalid_layers else (), options.flatten_generations)
    suffix = path.suffix.casefold()
    try:
        size = path.stat().st_size
    except Exception:
        size = 0
    entry = CleanupEntry(source=str(path), relative_source=relative, kind="other", size_bytes=size)
    garbage_name = {name.casefold() for name in options.garbage_names}
    if path.name.casefold() in garbage_name:
        entry.category = "其他文件"
        entry.reason = "garbage_name"
        entry.target = f"待确认/垃圾文件/{relative}"
        entry.status = "review" if not options.clean_garbage else "pending"
        return entry

    plugin_reason = _plugin_reason(path, source_relative)
    plugin_binary = path.name.casefold().endswith(".dll.disabled") or path.suffix.casefold() in {".dll", ".dl_"}
    if plugin_reason and plugin_binary:
        entry.kind = "plugin"
        entry.category = "插件"
        entry.reason = f"plugin:{plugin_reason}"
        entry.generation, _ = _generation_for_path(path, options.gen1_keywords, options.gen2_keywords)
        _apply_context_hints(entry, path, options)
        entry.target = _target_relative(entry)
        return entry

    if _is_ignored_extension(path, options):
        return None

    if suffix == ".png":
        card_payload = None
        try:
            if options.split_scene_timeline:
                info, card_payload = detect_card_and_payload(
                    path,
                    extra_read_limit=_CARD_DETECTION_EXTRA_READ_BYTES,
                    use_optional_kkloader=False,
                    compute_sha256=False,
                    extract_dependencies=False,
                )
            else:
                info = detect_card(path, use_optional_kkloader=False, compute_sha256=False, extract_dependencies=False)
        except TypeError:
            info = detect_card(path)
        except Exception:
            info = None
        if info is not None and getattr(info, "is_card", False):
            card_type = _text(getattr(info, "card_type", "")).casefold()
            entry.kind = "card"
            entry.game = _game_from_card_type(card_type)
            entry.generation = "gen2" if entry.game == "kks" else "gen1" if entry.game == "kk" else "unknown"
            context_path = _relative_context_path(path, options)
            entry.name = _text(getattr(info, "character_name", "")) or _context_name(context_path) or path.stem
            entry.author = _text(getattr(info, "scene_author", "")) or _text(getattr(info, "author", ""))
            entry.category = "角色卡" if card_type in _CARD_TYPES else "服装卡" if card_type == "clothes" else "场景卡"
            entry.reason = f"card:{card_type}"
            if entry.category == "场景卡":
                if not options.split_scene_timeline:
                    entry.scene_timeline_classification = ""
                    entry.reason += ";scene_timeline:disabled"
                    _apply_context_hints(entry, path, options)
                    entry.target = _target_relative(entry)
                    return entry
                # Reuse the scene-card tool's bounded PNG payload parser.  A
                # card is dynamic only when a real Timeline payload was
                # found; animation is a richer Timeline classification but
                # remains part of the same dynamic output bucket.
                try:
                    timeline = inspect_scene_timeline_stream(
                        path,
                        png_size=int(getattr(card_payload, "png_size", 0) or 0),
                        extra_size=(
                            int(getattr(card_payload, "extra_size", 0) or 0)
                            if card_payload is not None
                            else None
                        ),
                        cancel=cancel,
                    )
                except Exception as exc:
                    timeline = None
                    entry.error = f"scene timeline inspection failed: {exc}"
                if timeline is not None:
                    entry.scene_timeline_present = bool(getattr(timeline, "timeline_present", False))
                    entry.scene_timeline_classification = _text(
                        getattr(timeline, "classification", "static")
                    ) or "static"
                    entry.scene_timeline_duration_seconds = float(
                        getattr(timeline, "duration_seconds", 0.0) or 0.0
                    )
                    entry.scene_timeline_duration_known = bool(
                        getattr(timeline, "duration_known", False)
                    )
                    mode = "dynamic" if entry.scene_timeline_present else "static"
                    entry.reason += f";scene_timeline:{mode}"
                    parse_error = _text(getattr(timeline, "parse_error", ""))
                    warnings = [
                        _text(warning)
                        for warning in (getattr(timeline, "warnings", None) or [])
                        if _text(warning)
                    ]
                    if parse_error:
                        entry.error = (entry.error + "; " if entry.error else "") + f"scene timeline: {parse_error}"
                    if warnings:
                        entry.reason += ";scene_timeline_warning:" + "|".join(warnings)
                    if not entry.scene_timeline_present and not parse_error:
                        # Reuse the card detector's payload when it contains
                        # the complete scene. Larger scenes are read once more
                        # only when Timeline was absent and this third class
                        # actually needs the ordinary Studio object stream.
                        motion_extra = None
                        motion_extra_complete = True
                        motion_png_size = 0
                        motion_extra_size = None
                        if card_payload is not None:
                            payload_extra = bytes(getattr(card_payload, "extra_bytes", b"") or b"")
                            motion_extra_size = int(getattr(card_payload, "extra_size", 0) or 0)
                            motion_png_size = int(getattr(card_payload, "png_size", 0) or 0)
                            motion_extra = payload_extra
                            motion_extra_complete = motion_extra_size == len(payload_extra)
                        motion = inspect_scene_auto_motion(
                            path,
                            extra_bytes=motion_extra,
                            extra_complete=motion_extra_complete,
                            png_size=motion_png_size,
                            extra_size=motion_extra_size,
                        )
                        if motion.present:
                            entry.scene_auto_motion_present = True
                            entry.scene_auto_motion_sources = list(motion.sources)
                            entry.scene_timeline_classification = "dynamic_pose"
                            entry.reason += ";scene_auto_motion:" + "|".join(motion.sources)
                        elif motion.parse_error:
                            entry.reason += ";scene_auto_motion_warning:" + motion.parse_error
            if not entry.author:
                entry.author = _context_author(context_path)
            _apply_context_hints(entry, path, options)
            entry.target = _target_relative(entry)
            return entry
        context_kind, context_marker = _context_category(source_relative)
        filename_preview = _preview_filename_marker(path)
        filename_texture = _texture_filename_marker(path) if suffix in _TEXTURE_EXTENSIONS else ""
        keyword = _contains_keyword(source_relative, options.texture_keywords) if suffix in _TEXTURE_EXTENSIONS else ""
        if (filename_preview or context_kind == "preview") and suffix in _IMAGE_EXTENSIONS:
            entry.kind = "preview"
            entry.reason = (
                f"preview_filename:{filename_preview}"
                if filename_preview
                else f"preview_folder:{context_marker}"
            )
            _apply_context_hints(entry, path, options)
            # Keep preview images together regardless of whether the image is
            # PNG (handled in this card-probe branch) or another image type.
            entry.target = f"其他文件/图片/{relative}"
            return entry
        if filename_texture or keyword or context_kind == "texture":
            entry.category = "贴图"
            entry.kind = "texture"
            entry.reason = f"texture:{filename_texture or keyword or context_marker}"
            entry.generation, _ = _generation_for_path(path, options.gen1_keywords, options.gen2_keywords)
            _apply_context_hints(entry, path, options)
            entry.target = _target_relative(entry)
            return entry

    if suffix in _ZIP_SUFFIXES:
        if not zipfile.is_zipfile(path):
            entry.category = "待确认/格式错误"
            entry.reason = "invalid_archive"
            entry.status = "review"
            entry.error = "invalid or damaged archive"
            entry.target = f"待确认/格式错误/{relative}"
            return entry
        manifest = _zip_manifest(path)
        if manifest and _text(manifest.get("guid")):
            entry.kind = "mod"
            entry.category = "Mod"
            entry.author = _text(manifest.get("author"))
            if not entry.author:
                match = re.search(r"[\[【]([a-zA-Z0-9\u4e00-\u9fff]+)[\]】]", path.name)
                entry.author = match.group(1) if match else "未知作者"
            entry.name = _text(manifest.get("name")) or path.stem
            entry.reason = "manifest:guid"
            if _text(manifest.get("author")):
                entry.reason += ";manifest:author"
            if not _text(manifest.get("version")):
                # A missing version is metadata debt, not a reason to block a
                # valid GUID-bearing Mod from being copied into the shared
                # repository.
                entry.reason += ";manifest:version_missing"
            entry.generation, _ = _generation_for_path(path, options.gen1_keywords, options.gen2_keywords)
            _apply_context_hints(entry, path, options)
            entry.target = _target_relative(entry)
            return entry
        contains_nested_zipmod = _archive_contains_nested_zipmod(path)
        if (
            options.skip_unrelated_archives
            and suffix == ".zip"
            and not contains_nested_zipmod
            and not _archive_has_kk_path_marker(path, options)
        ):
            return None
        entry.category = "其他文件"
        entry.reason = "archive:nested_zipmod" if contains_nested_zipmod else "plain_archive"
        _apply_context_hints(entry, path, options)
        entry.target = f"其他文件/压缩包/{relative}"
        return entry

    if (
        options.skip_unrelated_archives
        and suffix in _ARCHIVE_EXTENSIONS
        and not _archive_has_kk_path_marker(path, options)
    ):
        return None

    context_kind, context_marker = _context_category(source_relative)
    filename_preview = _preview_filename_marker(path)
    filename_texture = _texture_filename_marker(path) if suffix in _TEXTURE_EXTENSIONS else ""
    keyword = _contains_keyword(source_relative, options.texture_keywords) if suffix in _TEXTURE_EXTENSIONS else ""
    post_processing_reason = _post_processing_config_reason(path, Path(root.name) / Path(relative))
    if post_processing_reason:
        entry.kind = "post_processing_config"
        entry.category = "后处理配置"
        entry.reason = f"post_processing_config:{post_processing_reason}"
        context_path = _relative_context_path(path, options)
        entry.author = _context_author(context_path) or _context_name(context_path)
    elif plugin_reason:
        entry.kind = "plugin"
        entry.category = "插件"
        entry.reason = f"plugin:{plugin_reason}"
    elif (filename_preview or context_kind == "preview") and suffix in _IMAGE_EXTENSIONS:
        entry.kind = "preview"
        entry.reason = (
            f"preview_filename:{filename_preview}"
            if filename_preview
            else f"preview_folder:{context_marker}"
        )
    elif filename_texture or keyword or (context_kind == "texture" and suffix in _TEXTURE_EXTENSIONS):
        entry.kind = "texture"
        entry.category = "贴图"
        entry.reason = f"texture:{filename_texture or keyword or context_marker}"
    elif suffix == ".txt" and (
        _contains_keyword(source_relative, options.highheel_keywords) or context_kind == "highheel"
    ):
        entry.kind = "highheel"
        entry.category = "高跟"
        entry.reason = f"highheel:{_contains_keyword(source_relative, options.highheel_keywords) or context_marker}"
    else:
        entry.reason = "unrecognized"
    entry.generation, _ = _generation_for_path(path, options.gen1_keywords, options.gen2_keywords)
    _apply_context_hints(entry, path, options)
    if entry.category == "其他文件":
        entry.target = f"其他文件/{_other_file_bucket(suffix)}/{relative}"
    else:
        entry.target = _target_relative(entry)
    return entry


def scan_cleanup(
    options: CleanupOptions,
    progress: Callable[[int, int, str], bool] | None = None,
    cancel: Callable[[], bool] | None = None,
) -> CleanupPlan:
    options = options.normalized()
    reason = validate_cleanup_paths(options)
    if reason:
        raise ValueError(reason)
    root = Path(options.source_root)
    plan = CleanupPlan(options=options)
    raw_mod_dirs: list[Path] = []
    directory_iterator = root.rglob("*") if options.recursive else root.iterdir()
    for candidate in directory_iterator:
        if cancel is not None and cancel():
            break
        if not candidate.is_dir() or _is_ignored_cleanup_path(candidate, root, options):
            continue
        entry = _entry_for_mod_directory(candidate, root, options)
        if entry is not None:
            _apply_author_grouping(entry, candidate, root, options)
            raw_mod_dirs.append(candidate)
            plan.entries.append(entry)
            plan.scanned_files += 1
            plan.scanned_bytes += entry.size_bytes
    paths = [
        path for path in _iter_paths(root, options.recursive)
        if not _is_ignored_cleanup_path(path, root, options) and not any(_is_inside(path, mod_dir) for mod_dir in raw_mod_dirs)
    ]
    total = max(len(paths) + len(raw_mod_dirs), 1)
    offset = len(raw_mod_dirs)
    for index, path in enumerate(paths, 1):
        if cancel is not None and cancel():
            break
        if progress is not None and progress(index - 1, total, path.name) is False:
            break
        try:
            if _is_ignored_extension(path, options) and not _plugin_reason(path, path.relative_to(root)):
                plan.skipped_paths.append(path.relative_to(root).as_posix())
                continue
            entry = _entry_for_path(path, root, options, cancel=cancel)
            if cancel is not None and cancel():
                break
            if entry is not None:
                if options.skip_unrelated_resources and not _is_kk_related_entry(entry, path, options):
                    plan.skipped_paths.append(path.relative_to(root).as_posix())
                else:
                    _apply_author_grouping(entry, path, root, options)
                    plan.entries.append(entry)
                    plan.scanned_files += 1
                    plan.scanned_bytes += entry.size_bytes
            elif options.skip_unrelated_archives and path.suffix.casefold() in _ARCHIVE_EXTENSIONS:
                plan.skipped_paths.append(path.relative_to(root).as_posix())
        except Exception as exc:
            plan.warnings.append(f"{path.name}: {exc}")
        if progress is not None and (index == 1 or index % 25 == 0):
            if progress(index + offset, total, path.name) is False:
                break
    return plan


def _move_to_recycle_bin(path: Path) -> str:
    """Move a file to the platform recycle bin when available."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        class _SHFILEOPSTRUCT(ctypes.Structure):
            _fields_ = [
                ("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT),
                ("pFrom", wintypes.LPCWSTR), ("pTo", wintypes.LPCWSTR),
                ("fFlags", wintypes.WORD), ("fAnyOperationsAborted", wintypes.BOOL),
                ("hNameMappings", wintypes.LPVOID), ("lpszProgressTitle", wintypes.LPCWSTR),
            ]

        struct = _SHFILEOPSTRUCT()
        struct.wFunc = 3  # FO_DELETE
        struct.pFrom = str(path) + "\0\0"
        struct.fFlags = 0x0040 | 0x0010  # FOF_ALLOWUNDO | FOF_NOCONFIRMATION
        result = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(struct))
        if result == 0 and not path.exists():
            return "recycle_bin"
        raise OSError(f"recycle-bin operation failed: {result}")
    raise OSError("recycle bin is unavailable on this platform")


def _write_json_atomic(path: Path, value: Mapping[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, raw = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2)
        Path(raw).replace(path)
    finally:
        if Path(raw).exists():
            Path(raw).unlink(missing_ok=True)


def _append_json_line_durable(path: Path, value: Mapping[str, object]) -> None:
    """Durably append one small recovery event without rewriting the plan."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n"
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())


def _move_target_verified(
    source: Path,
    target: Path,
    entry: CleanupEntry,
    *,
    normalized_mod: bool,
) -> bool:
    """Verify the completed output before a source is permanently removed."""
    if not target.is_file():
        return False
    if normalized_mod:
        if not zipfile.is_zipfile(target):
            return False
        try:
            with zipfile.ZipFile(target, "r") as archive:
                if archive.testzip() is not None:
                    return False
        except Exception:
            return False
        manifest = _zip_manifest(target)
        return bool(
            manifest
            and _text(manifest.get("guid"))
            and _zip_has_abdata(target)
        )
    if not source.is_file():
        return False
    # Regular files are written to a temporary file and atomically promoted by
    # ``_copy_file_with_sha256``.  Re-reading the whole destination here made a
    # cross-volume move perform two complete passes over the output disk.  A
    # successful atomic promotion plus source/target size equality verifies
    # the copy without another hundreds-of-gigabytes read pass; the SHA-256
    # calculated from the source stream remains available for duplicates and
    # the recovery journal.
    try:
        return source.stat().st_size == target.stat().st_size
    except Exception:
        return False


def _manifest_payload(result: CleanupResult, stage: str) -> dict[str, object]:
    return {
        "schema": "onion.resource_cleanup.v1",
        "stage": stage,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "output_root": result.output_root,
        "stats": {
            "copied": result.copied, "moved": result.moved, "skipped": result.skipped,
            "source_garbage_recycled": result.source_garbage_recycled,
            "empty_directories_removed": result.empty_directories_removed,
            "normalized": result.normalized,
            "mod_packed": result.mod_packed, "mod_restructured": result.mod_restructured,
            "mod_standardized": result.mod_standardized,
            "awaiting_review": result.awaiting_review,
            "ignored": result.ignored,
            "errors": result.errors,
        },
        "warnings": list(result.warnings),
        "plan": result.plan.to_dict(),
    }


def cleanup_records_root() -> Path:
    """Durable task history, separate from organized resources and caches."""
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    return (Path(base) / "OnionProtocol" if base else Path.home() / ".OnionProtocol") / "cleanup_tasks"


def _cleanup_record_directory(output: str | Path) -> Path:
    output = Path(output).resolve(strict=False)
    key = hashlib.sha256(_path_key(output).encode("utf-8")).hexdigest()
    return cleanup_records_root() / f"{_safe_name(output.name)[:80]}_{key[:24]}"


def cleanup_manifest_path(path: str | Path) -> Path:
    """Resolve an output directory or an explicit modern/legacy manifest."""
    target = Path(path)
    if target.is_dir():
        internal = _cleanup_record_directory(target) / _MANIFEST_NAME
        return internal if internal.is_file() else target / _MANIFEST_NAME
    return target


def execute_cleanup(
    plan: CleanupPlan,
    *,
    cancel: Callable[[], bool] | None = None,
    progress: Callable[[int, int, str], bool] | None = None,
) -> CleanupResult:
    options = plan.options.normalized()
    reason = validate_cleanup_paths(options)
    if reason:
        raise ValueError(reason)
    output = Path(options.output_root)
    output.mkdir(parents=True, exist_ok=True)
    result = CleanupResult(
        plan=plan,
        output_root=str(output),
        ignored=len(plan.skipped_paths),
    )
    record_directory = _cleanup_record_directory(output)
    # Internal records must never be created among source or output resources.
    if _is_inside(record_directory, Path(options.source_root)) or _is_inside(record_directory, output):
        raise ValueError(tr("share.cleanup.records_overlap"))
    record_directory.mkdir(parents=True, exist_ok=True)
    manifest_path = record_directory / _MANIFEST_NAME
    journal_path = record_directory / _MOVE_JOURNAL_NAME
    legacy_journal = output / _MOVE_JOURNAL_NAME
    if legacy_journal.is_file() and not journal_path.exists():
        shutil.copy2(legacy_journal, journal_path)
    result.manifest_path = str(manifest_path)
    # Keep a lightweight size index so strict duplicate checking can detect
    # identical files even when their source names (and therefore requested
    # targets) differ.  Hashing is deferred until a same-size candidate is
    # encountered to avoid making the normal cleanup path slower.
    global_hashes: dict[tuple[str, int], list[tuple[str, str]]] = {}
    source_cleanup_directories: set[Path] = set()

    def _remember_source_cleanup_directories(source: Path) -> None:
        source_root = Path(options.source_root)
        candidate = source.parent
        while candidate != source_root and _is_inside(candidate, source_root):
            source_cleanup_directories.add(candidate)
            candidate = candidate.parent

    def _cleanup_empty_source_directories() -> None:
        if not options.move_source_files:
            return
        garbage_names = {name.casefold() for name in options.garbage_names}
        for directory in sorted(
            source_cleanup_directories,
            key=lambda item: len(item.parts),
            reverse=True,
        ):
            if not directory.is_dir() or directory.is_symlink():
                continue
            try:
                children = list(directory.iterdir())
            except Exception as exc:
                result.warnings.append(f"source cleanup: {directory}: {exc}")
                continue
            for child in children:
                if not child.is_file() or child.name.casefold() not in garbage_names:
                    continue
                try:
                    _move_to_recycle_bin(child)
                    result.source_garbage_recycled += 1
                except Exception as exc:
                    result.warnings.append(f"source garbage: {child}: {exc}")
            try:
                directory.rmdir()
                result.empty_directories_removed += 1
            except OSError:
                # The folder still contains an ignored or failed item and must
                # remain untouched.
                pass

    def _remember_hash(source_path: Path, source_hash: str, target_path: Path, group: str) -> None:
        if not source_path.is_file():
            return
        try:
            size = source_path.stat().st_size
        except Exception:
            return
        target_name = str(target_path.relative_to(output))
        candidates = global_hashes.setdefault((group.casefold(), size), [])
        if not any(existing_target == target_name for _, existing_target in candidates):
            candidates.append((source_hash, target_name))

    total_bytes = max(sum(max(int(entry.size_bytes or 0), 0) for entry in plan.entries), 1)
    processed_bytes = 0
    current_entry_bytes = 0
    last_progress_bytes = 0
    started_at = time.monotonic()
    last_manifest_at = started_at

    def _move_source_after_verification(
        source: Path,
        target: Path,
        entry: CleanupEntry,
        *,
        normalized_mod: bool,
    ) -> None:
        if not options.move_source_files:
            return
        source_root = Path(options.source_root)
        if source == source_root or not _is_inside(source, source_root):
            entry.status = "move_failed"
            entry.error = (entry.error + "; " if entry.error else "") + "source is outside cleanup root"
            result.errors += 1
            return
        try:
            verified = _move_target_verified(
                source,
                target,
                entry,
                normalized_mod=normalized_mod,
            )
        except Exception as exc:
            verified = False
            verification_error = str(exc)
        else:
            verification_error = "target verification failed"
        if not verified:
            entry.status = "move_failed"
            entry.error = (entry.error + "; " if entry.error else "") + verification_error
            result.errors += 1
            return
        # Persist a compact verified-destination event before deleting
        # anything.  The old implementation rewrote the complete (often tens
        # of megabytes) manifest twice per file, which dominated transfer time
        # on large plans.  The append-only journal retains the same recovery
        # boundary with only a few hundred bytes of I/O.
        entry.status = "move_verified"
        try:
            _append_json_line_durable(
                journal_path,
                {
                    "at": datetime.now().isoformat(timespec="seconds"),
                    "status": "move_verified",
                    "source": entry.source,
                    "target": entry.target,
                    "source_sha256": entry.source_sha256,
                    "size_bytes": entry.size_bytes,
                },
            )
        except Exception as exc:
            entry.status = "move_failed"
            entry.error = (entry.error + "; " if entry.error else "") + f"write move journal: {exc}"
            result.errors += 1
            return
        try:
            if source.is_dir():
                shutil.rmtree(source)
            else:
                source.unlink()
        except Exception as exc:
            entry.status = "move_failed"
            entry.error = (entry.error + "; " if entry.error else "") + f"remove source: {exc}"
            result.errors += 1
            return
        entry.status = "moved"
        result.moved += 1
        _remember_source_cleanup_directories(source)

    def _try_atomic_source_move(source: Path, target: Path, entry: CleanupEntry) -> bool | None:
        """Move a regular file by rename when both paths share one volume.

        ``None`` means the paths are on different volumes and the caller must
        use the copy path.  A boolean means the atomic-move path handled the
        entry, successfully or otherwise.
        """
        if not options.move_source_files or not source.is_file():
            return None
        target.parent.mkdir(parents=True, exist_ok=True)
        if not _same_volume(source, target.parent):
            return None
        try:
            source_size = source.stat().st_size
            entry.status = "move_verified"
            _append_json_line_durable(
                journal_path,
                {
                    "at": datetime.now().isoformat(timespec="seconds"),
                    "status": "move_verified",
                    "source": entry.source,
                    "target": entry.target,
                    "source_sha256": entry.source_sha256,
                    "size_bytes": source_size,
                },
            )
            source.replace(target)
            if not target.is_file() or target.stat().st_size != source_size:
                raise OSError("atomic move target verification failed")
        except Exception as exc:
            entry.status = "move_failed"
            entry.error = (entry.error + "; " if entry.error else "") + f"atomic move: {exc}"
            result.errors += 1
            return False
        entry.status = "moved"
        result.moved += 1
        _remember_source_cleanup_directories(source)
        return True

    def _emit_progress(name: str, *, force: bool = False) -> bool:
        nonlocal last_progress_bytes
        if progress is None:
            return True
        if not force and processed_bytes - last_progress_bytes < _COPY_PROGRESS_BYTES:
            return True
        last_progress_bytes = processed_bytes
        elapsed = max(time.monotonic() - started_at, 0.001)
        speed = processed_bytes / elapsed
        current = min(int(processed_bytes * _EXECUTE_PROGRESS_SCALE / total_bytes), _EXECUTE_PROGRESS_SCALE)
        message = tr(
            "share.cleanup.progress.copying",
            name=name,
            done=_format_cleanup_bytes(processed_bytes),
            total=_format_cleanup_bytes(total_bytes),
            speed=_format_cleanup_bytes(speed),
        )
        return progress(current, _EXECUTE_PROGRESS_SCALE, message) is not False

    def _copy_progress(delta: int) -> bool:
        nonlocal processed_bytes, current_entry_bytes
        processed_bytes += max(int(delta or 0), 0)
        current_entry_bytes += max(int(delta or 0), 0)
        if cancel is not None and cancel():
            return False
        return _emit_progress(Path(plan.entries[current_index - 1].source).name)

    # Persist the read-only scan plan once before execution.  Subsequent
    # per-file move durability is handled by the compact journal; the complete
    # manifest is only checkpointed periodically and once at completion.
    _write_json_atomic(manifest_path, _manifest_payload(result, "executing"))
    last_manifest_at = time.monotonic()
    current_index = 0
    for index, entry in enumerate(plan.entries, 1):
        current_index = index
        current_entry_bytes = 0
        if cancel is not None and cancel():
            result.cancelled = True
            break
        source = Path(entry.source)
        if not source.exists() or (not source.is_file() and entry.kind != "mod_dir"):
            entry.status = "missing"
            entry.error = "source missing"
            result.errors += 1
            continue
        try:
            needs_source_hash = source.is_dir() or (entry.kind in {"mod", "mod_dir"} and options.normalize_mods)
            if not needs_source_hash and options.strict_duplicate_check:
                needs_source_hash = (output / entry.target).exists()
            if needs_source_hash:
                entry.source_sha256 = _directory_sha256(source) if source.is_dir() else _sha256(source)
            if entry.status == "review" and not options.clean_garbage:
                if not entry.source_sha256:
                    entry.source_sha256 = _sha256(source)
                result.awaiting_review += 1
                result.skipped += 1
                continue
            if entry.status == "stale":
                result.awaiting_review += 1
                result.skipped += 1
                continue
            if options.strict_duplicate_check and source.is_file() and entry.status != "review":
                try:
                    source_size = source.stat().st_size
                except Exception:
                    source_size = -1
                duplicate_group = entry.source_group.casefold() if options.author_grouping != "none" else ""
                same_size_candidates = global_hashes.get((duplicate_group, source_size), [])
                if same_size_candidates:
                    entry.source_sha256 = _sha256(source)
                    duplicate = ""
                    for candidate_index, (known_hash, target_name) in enumerate(same_size_candidates):
                        if not known_hash:
                            candidate_path = output / target_name
                            if candidate_path.is_file():
                                known_hash = _sha256(candidate_path)
                                same_size_candidates[candidate_index] = (known_hash, target_name)
                        if known_hash == entry.source_sha256:
                            duplicate = target_name
                            break
                    if duplicate:
                        entry.target = duplicate
                        entry.status = "skipped"
                        entry.reason = f"{entry.reason};duplicate_hash:{duplicate}"
                        result.skipped += 1
                        _move_source_after_verification(
                            source,
                            output / duplicate,
                            entry,
                            normalized_mod=False,
                        )
                        continue
            is_garbage = entry.reason == "garbage_name"
            if is_garbage and options.clean_garbage:
                try:
                    entry.status = _move_to_recycle_bin(source)
                    result.moved += 1
                    if options.move_source_files:
                        _remember_source_cleanup_directories(source)
                except Exception as exc:
                    entry.status = "review"
                    entry.error = str(exc)
                    result.awaiting_review += 1
                continue
            target = output / entry.target
            if entry.kind in {"mod", "mod_dir"} and options.normalize_mods:
                requested = target.with_suffix(".zipmod")
                if requested.exists() and options.strict_duplicate_check:
                    if entry.source_sha256 and _sha256(requested) == entry.source_sha256:
                        entry.status = "skipped"
                        _remember_hash(source, entry.source_sha256, requested, entry.source_group)
                        result.skipped += 1
                        _move_source_after_verification(
                            source,
                            requested,
                            entry,
                            normalized_mod=True,
                        )
                        continue
                    probe = requested.with_name(f".{requested.name}.probe")
                    ok_probe, _probe_mode = (
                        _pack_mod_directory(source, probe)
                        if entry.kind == "mod_dir"
                        else _copy_archive_normalized(source, probe)
                    )
                    if ok_probe:
                        try:
                            if _sha256(requested) == _sha256(probe):
                                probe.unlink(missing_ok=True)
                                entry.status = "skipped"
                                _remember_hash(source, entry.source_sha256, requested, entry.source_group)
                                result.skipped += 1
                                _move_source_after_verification(
                                    source,
                                    requested,
                                    entry,
                                    normalized_mod=True,
                                )
                                continue
                        finally:
                            probe.unlink(missing_ok=True)
                target, collision = _create_unique_target(requested, entry.source_sha256, False)
                assert target is not None
                entry.target = target.relative_to(output).as_posix()
                ok, mode = _pack_mod_directory(source, target) if entry.kind == "mod_dir" else _copy_archive_normalized(source, target)
                if not ok:
                    entry.status = "review"
                    entry.error = mode
                    result.awaiting_review += 1
                    continue
                entry.status = "normalized"
                result.normalized += 1
                _remember_hash(source, entry.source_sha256, target, entry.source_group)
                if mode == "packed":
                    result.mod_packed += 1
                elif mode == "normalized":
                    result.mod_restructured += 1
                else:
                    result.mod_standardized += 1
                if collision == "renamed":
                    entry.reason = f"{entry.reason};renamed"
                _move_source_after_verification(
                    source,
                    target,
                    entry,
                    normalized_mod=True,
                )
            else:
                target, collision = _create_unique_target(target, entry.source_sha256, options.strict_duplicate_check)
                if target is None:
                    entry.status = "skipped"
                    _remember_hash(source, entry.source_sha256, output / entry.target, entry.source_group)
                    result.skipped += 1
                    _move_source_after_verification(
                        source,
                        output / entry.target,
                        entry,
                        normalized_mod=False,
                    )
                    continue
                entry.target = target.relative_to(output).as_posix()
                atomic_move = _try_atomic_source_move(source, target, entry)
                if atomic_move is not None:
                    if atomic_move:
                        result.copied += 1
                        _remember_hash(target, entry.source_sha256, target, entry.source_group)
                    continue
                entry.source_sha256 = _copy_file_with_sha256(source, target, _copy_progress)
                entry.status = "copied"
                result.copied += 1
                _remember_hash(source, entry.source_sha256, target, entry.source_group)
                if collision == "renamed":
                    entry.reason = f"{entry.reason};renamed"
                _move_source_after_verification(
                    source,
                    target,
                    entry,
                    normalized_mod=False,
                )
        except _CleanupCancelled:
            result.cancelled = True
        except Exception as exc:
            entry.status = "error"
            entry.error = str(exc)
            result.errors += 1
        finally:
            if not result.cancelled:
                processed_bytes += max(int(entry.size_bytes or 0) - current_entry_bytes, 0)
                if not _emit_progress(source.name, force=True):
                    result.cancelled = True
            now = time.monotonic()
            if index % _MANIFEST_ENTRY_INTERVAL == 0 or now - last_manifest_at >= _MANIFEST_TIME_INTERVAL_SECONDS:
                _write_json_atomic(manifest_path, _manifest_payload(result, "executing"))
                last_manifest_at = now
        if result.cancelled:
            break
    _cleanup_empty_source_directories()
    result.report_path = str(output / "cleanup_report.txt")
    lines = [
        "OnionProtocol Resource Cleanup Report",
        "=" * 42,
        f"Source: {options.source_root}",
        f"Output: {output}",
        f"Task records: {record_directory}",
        f"Copied: {result.copied}",
        f"Moved: {result.moved}",
        f"Source garbage recycled: {result.source_garbage_recycled}",
        f"Empty source directories removed: {result.empty_directories_removed}",
        f"Skipped: {result.skipped}",
        f"Mods processed: {result.normalized}",
        f"  Packed raw Mod directories: {result.mod_packed}",
        f"  Fixed redundant archive roots: {result.mod_restructured}",
        f"  Standard Mod outputs: {result.mod_standardized}",
        f"Awaiting review: {result.awaiting_review}",
        f"Errors: {result.errors}",
        f"Ignored files: {result.ignored}",
    ]
    if plan.warnings:
        lines.extend(["", "Warnings:", *[f"- {item}" for item in plan.warnings[:100]]])
    if result.warnings:
        lines.extend(["", "Source cleanup warnings:", *[f"- {item}" for item in result.warnings[:100]]])
    if any(entry.error for entry in plan.entries):
        lines.extend(["", "Entry errors:", *[f"- {entry.relative_source}: {entry.error}" for entry in plan.entries if entry.error][:100]])
    Path(result.report_path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    _write_json_atomic(manifest_path, _manifest_payload(result, "completed" if not result.cancelled else "cancelled"))
    if not result.cancelled:
        processed_bytes = total_bytes
        _emit_progress("", force=True)
    return result


def load_cleanup_manifest(path: str | Path) -> dict[str, object]:
    target = cleanup_manifest_path(path)
    return json.loads(target.read_text(encoding="utf-8"))


def _load_move_journal(path: Path) -> dict[str, dict[str, object]]:
    """Load the latest durable move event for each source path.

    A process can stop midway through the final line, so malformed trailing
    records are ignored while all earlier durable records remain usable.
    """
    latest: dict[str, dict[str, object]] = {}
    if not path.is_file():
        return latest
    try:
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                try:
                    event = json.loads(line)
                except Exception:
                    continue
                if not isinstance(event, dict) or not _text(event.get("source")):
                    continue
                latest[_path_key(Path(_text(event.get("source"))))] = event
    except Exception:
        return {}
    return latest


def cleanup_plan_from_manifest(path: str | Path) -> CleanupPlan:
    manifest_path = cleanup_manifest_path(path)
    payload = load_cleanup_manifest(manifest_path)
    move_events = _load_move_journal(manifest_path.parent / _MOVE_JOURNAL_NAME)
    raw_plan = payload.get("plan") if isinstance(payload, dict) else None
    if not isinstance(raw_plan, dict):
        raise ValueError("cleanup plan missing")
    raw_options = raw_plan.get("options")
    if not isinstance(raw_options, dict):
        raise ValueError("cleanup options missing")
    # Older cleanup manifests may contain the removed backup/move settings.
    # Ignore those keys so interrupted legacy tasks can still be reopened.
    compatible_options = dict(raw_options)
    for removed_key in ("backup_root", "backup_enabled", "move_sources"):
        compatible_options.pop(removed_key, None)
    options = CleanupOptions(**compatible_options).normalized()
    entries: list[CleanupEntry] = []
    for item in raw_plan.get("entries") or []:
        if not isinstance(item, dict):
            continue
        compatible_entry = dict(item)
        compatible_entry.pop("backup_mode", None)
        entry = CleanupEntry(**compatible_entry)
        move_event = move_events.get(_path_key(Path(entry.source)))
        if move_event and entry.status not in {"copied", "moved", "normalized", "skipped"}:
            event_target = _text(move_event.get("target"))
            if event_target:
                entry.target = event_target
            event_hash = _text(move_event.get("source_sha256"))
            if event_hash:
                entry.source_sha256 = event_hash
            if _text(move_event.get("status")) == "move_verified":
                entry.status = "move_verified"
        source = Path(entry.source)
        target = Path(options.output_root) / entry.target
        if entry.status in {"copied", "moved", "normalized", "skipped"} and target.exists():
            continue
        if entry.status == "move_verified" and target.exists() and not source.exists():
            continue
        if source.exists() and entry.source_sha256:
            current_hash = _directory_sha256(source) if source.is_dir() else _sha256(source)
            if current_hash != entry.source_sha256:
                entry.status = "stale"
                entry.error = "source changed since manifest was written"
        else:
            entry.status = "pending"
        entries.append(entry)
    return CleanupPlan(
        options=options,
        entries=entries,
        scanned_files=int(raw_plan.get("scanned_files") or len(entries)),
        scanned_bytes=int(raw_plan.get("scanned_bytes") or 0),
        skipped_paths=list(raw_plan.get("skipped_paths") or []),
        warnings=list(raw_plan.get("warnings") or []),
    )


__all__ = [
    "CleanupEntry", "CleanupOptions", "CleanupPlan", "CleanupResult", "execute_cleanup",
    "cleanup_records_root", "cleanup_manifest_path",
    "cleanup_plan_from_manifest", "load_cleanup_manifest", "scan_cleanup", "validate_cleanup_paths",
]
