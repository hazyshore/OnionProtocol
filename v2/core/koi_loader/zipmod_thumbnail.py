"""Lazy zipmod thumbnail extraction backed by the shared zipmod cache."""

from __future__ import annotations

import hashlib
import importlib.util
import os
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from .zipmod_cache import (
    _ZIPMOD_THUMBNAIL_CACHE_LOCK,
    _connect,
    _path_key,
    zipmod_thumbnail_cache_dir,
)
from .zipmod_preview_index import read_zipmod_chalist_entries


THUMBNAIL_EXTRACTOR_VERSION = 1
THUMBNAIL_SIZE = 112
_MAX_DIRECT_IMAGE_BYTES = 16 * 1024 * 1024
_MAX_UNITY_BUNDLE_BYTES = 96 * 1024 * 1024
_MAX_THUMB_REFERENCES = 12
_DIRECT_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


@dataclass(frozen=True)
class ZipmodThumbnailResult:
    path: str
    status: str
    thumbnail_path: str = ""
    source_kind: str = ""
    detail: str = ""
    cached: bool = False

    @property
    def available(self) -> bool:
        return self.status == "ready" and bool(self.thumbnail_path)


def default_zipmod_thumbnail_dir(cache_path: str | Path | None = None) -> Path:
    root = zipmod_thumbnail_cache_dir(cache_path)
    root.mkdir(parents=True, exist_ok=True)
    return root


def select_direct_thumbnail_entry(names: Iterable[str]) -> str:
    """Choose an intentional preview image without mistaking material textures for covers."""
    candidates: list[tuple[int, int, str]] = []
    for raw_name in names:
        name = str(raw_name or "").replace("\\", "/")
        lower = name.casefold()
        suffix = Path(lower).suffix
        if suffix not in _DIRECT_IMAGE_SUFFIXES:
            continue
        file_name = Path(lower).name
        parts = {part for part in lower.split("/") if part}
        stem = Path(file_name).stem
        if file_name in {
            "mod.png",
            "mod.jpg",
            "mod.jpeg",
            "thumbnail.png",
            "thumbnail.jpg",
            "thumbnail.jpeg",
            "preview.png",
            "preview.jpg",
            "preview.jpeg",
            "icon.png",
            "icon.jpg",
            "icon.jpeg",
        }:
            score = 0
        elif parts.intersection({"thumb", "thumbnail", "thumbnails", "preview", "previews"}):
            score = 1
        elif any(token in stem for token in ("thumbnail", "preview", "icon", "thumb")):
            score = 2
        else:
            continue
        depth = lower.count("/")
        candidates.append((score, depth, name))
    if not candidates:
        return ""
    return min(candidates, key=lambda item: (item[0], item[1], item[2].casefold()))[2]


def load_or_extract_zipmod_thumbnail(
    path: str | Path,
    *,
    cache_path: str | Path | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> ZipmodThumbnailResult:
    target = Path(path)
    try:
        stat = target.stat()
    except OSError as exc:
        return ZipmodThumbnailResult(str(target), "error", detail=str(exc))

    cached = _load_cached_result(target, stat.st_size, stat.st_mtime_ns, cache_path)
    if cached is not None:
        return cached

    cache_root = default_zipmod_thumbnail_dir(cache_path)
    digest = hashlib.sha1(
        f"{_path_key(target)}|{stat.st_size}|{stat.st_mtime_ns}|{THUMBNAIL_EXTRACTOR_VERSION}".encode(
            "utf-8", errors="ignore"
        )
    ).hexdigest()
    output_path = cache_root / f"{digest}.png"

    result = _extract_zipmod_thumbnail(target, output_path)
    with _ZIPMOD_THUMBNAIL_CACHE_LOCK:
        if cancelled is not None and cancelled():
            _discard_generated_thumbnail(result)
            return ZipmodThumbnailResult(str(target), "cancelled")
        _write_cached_result(
            target,
            stat.st_size,
            stat.st_mtime_ns,
            result,
            cache_path,
        )
    return result


def _discard_generated_thumbnail(result: ZipmodThumbnailResult) -> None:
    path = Path(result.thumbnail_path) if result.thumbnail_path else None
    if path is None or not path.is_file():
        return
    try:
        path.unlink()
    except OSError:
        pass


def _load_cached_result(
    path: Path,
    file_size: int,
    mtime_ns: int,
    cache_path: str | Path | None,
) -> ZipmodThumbnailResult | None:
    conn = _connect(cache_path)
    try:
        row = conn.execute(
            """
            SELECT file_size, mtime_ns, extractor_version, status,
                   thumbnail_path, source_kind, detail
            FROM zipmod_thumbnail_cache
            WHERE path_key=?
            """,
            (_path_key(path),),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    if (
        int(row[0] or 0) != int(file_size)
        or int(row[1] or 0) != int(mtime_ns)
        or int(row[2] or 0) != THUMBNAIL_EXTRACTOR_VERSION
    ):
        return None
    thumbnail_path = str(row[4] or "")
    if str(row[3] or "") == "ready" and not Path(thumbnail_path).is_file():
        return None
    if str(row[3] or "") == "error":
        return None
    return ZipmodThumbnailResult(
        path=str(path),
        status=str(row[3] or "no_preview"),
        thumbnail_path=thumbnail_path,
        source_kind=str(row[5] or ""),
        detail=str(row[6] or ""),
        cached=True,
    )


def _write_cached_result(
    path: Path,
    file_size: int,
    mtime_ns: int,
    result: ZipmodThumbnailResult,
    cache_path: str | Path | None,
) -> None:
    conn = _connect(cache_path)
    try:
        previous = conn.execute(
            "SELECT thumbnail_path FROM zipmod_thumbnail_cache WHERE path_key=?",
            (_path_key(path),),
        ).fetchone()
        conn.execute(
            """
            INSERT OR REPLACE INTO zipmod_thumbnail_cache(
                path_key, path, file_size, mtime_ns, extractor_version,
                status, thumbnail_path, source_kind, detail, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                _path_key(path),
                str(path),
                int(file_size),
                int(mtime_ns),
                THUMBNAIL_EXTRACTOR_VERSION,
                result.status,
                result.thumbnail_path,
                result.source_kind,
                result.detail,
                time.time(),
            ),
        )
        conn.commit()
    finally:
        conn.close()
    previous_path = Path(str(previous[0] or "")) if previous else None
    if (
        previous_path is not None
        and previous_path != Path(result.thumbnail_path or "")
        and previous_path.is_file()
    ):
        try:
            previous_path.unlink()
        except OSError:
            pass


def _extract_zipmod_thumbnail(path: Path, output_path: Path) -> ZipmodThumbnailResult:
    try:
        with zipfile.ZipFile(path, "r") as archive:
            direct_name = select_direct_thumbnail_entry(archive.namelist())
            if direct_name:
                info = archive.getinfo(direct_name)
                if int(info.file_size or 0) <= _MAX_DIRECT_IMAGE_BYTES:
                    image = _image_from_bytes(archive.read(direct_name))
                    if image is not None:
                        _save_square_thumbnail(image, output_path)
                        return ZipmodThumbnailResult(
                            str(path),
                            "ready",
                            str(output_path),
                            "direct",
                            direct_name,
                        )
    except (OSError, RuntimeError, ValueError, zipfile.BadZipFile) as exc:
        return ZipmodThumbnailResult(str(path), "error", detail=str(exc))

    try:
        unity_result = _extract_referenced_unity_thumbnail(path, output_path)
        if unity_result is not None:
            return unity_result
    except Exception as exc:
        return ZipmodThumbnailResult(str(path), "error", detail=str(exc))
    return ZipmodThumbnailResult(str(path), "no_preview")


def _image_from_bytes(raw: bytes):
    from io import BytesIO

    try:
        from PIL import Image
    except Exception:
        return None

    try:
        image = Image.open(BytesIO(raw))
        image.load()
        return image.convert("RGBA")
    except Exception:
        return None


def _extract_referenced_unity_thumbnail(
    path: Path,
    output_path: Path,
) -> ZipmodThumbnailResult | None:
    if importlib.util.find_spec("UnityPy") is None:
        return None
    entries = read_zipmod_chalist_entries(path)
    references: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for entry in entries:
        bundle = str(getattr(entry, "thumb_ab", "") or "").strip()
        texture = str(getattr(entry, "thumb_tex", "") or "").strip()
        key = (bundle.casefold(), texture.casefold())
        if not bundle or not texture or key in seen:
            continue
        seen.add(key)
        references.append((bundle, texture))
        if len(references) >= _MAX_THUMB_REFERENCES:
            break
    if not references:
        return None

    import UnityPy  # type: ignore

    with zipfile.ZipFile(path, "r") as archive:
        names = archive.namelist()
        grouped: dict[str, list[str]] = {}
        display_names: dict[str, str] = {}
        for bundle, texture in references:
            member = _resolve_zip_member(names, bundle)
            if not member:
                continue
            key = member.casefold()
            grouped.setdefault(key, []).append(texture)
            display_names[key] = member
        for member_key, texture_names in grouped.items():
            member = display_names[member_key]
            info = archive.getinfo(member)
            if int(info.file_size or 0) > _MAX_UNITY_BUNDLE_BYTES:
                continue
            environment = UnityPy.load(archive.read(member))
            wanted = {_texture_key(name): name for name in texture_names}
            for obj in getattr(environment, "objects", []) or []:
                type_name = str(getattr(getattr(obj, "type", None), "name", ""))
                if type_name not in {"Texture2D", "Sprite"}:
                    continue
                try:
                    data = obj.read()
                    name = str(getattr(data, "m_Name", "") or getattr(data, "name", "") or "")
                    image = getattr(data, "image", None)
                    if callable(image):
                        image = image()
                    if image is None:
                        continue
                    if _texture_key(name) not in wanted:
                        continue
                    _save_square_thumbnail(image, output_path)
                    return ZipmodThumbnailResult(
                        str(path),
                        "ready",
                        str(output_path),
                        "unity",
                        f"{member}::{name}",
                    )
                except Exception:
                    continue
    return None


def _resolve_zip_member(names: Iterable[str], reference: str) -> str:
    normalized = _normalize_member(reference)
    if not normalized:
        return ""
    by_name = {
        _normalize_member(name): str(name)
        for name in names
        if str(name or "") and not str(name).endswith("/")
    }
    candidates = [normalized]
    if not normalized.startswith("abdata/"):
        candidates.append(f"abdata/{normalized}")
    for candidate in list(candidates):
        if not Path(candidate).suffix:
            candidates.extend([f"{candidate}.unity3d", f"{candidate}.assetbundle"])
    for candidate in candidates:
        match = by_name.get(candidate)
        if match:
            return match
    suffixes = tuple(f"/{candidate}" for candidate in candidates)
    matches = [raw for key, raw in by_name.items() if key.endswith(suffixes)]
    return matches[0] if len(matches) == 1 else ""


def _normalize_member(value: str) -> str:
    return str(value or "").replace("\\", "/").strip().strip("/").casefold()


def _texture_key(value: str) -> str:
    return Path(str(value or "").strip()).stem.casefold()


def _save_square_thumbnail(image, output_path: Path) -> None:
    from PIL import Image, ImageDraw, ImageOps

    converted = image.convert("RGBA")
    if converted.width <= 0 or converted.height <= 0:
        raise ValueError("empty image")
    fitted = ImageOps.fit(
        converted,
        (THUMBNAIL_SIZE, THUMBNAIL_SIZE),
        method=Image.Resampling.LANCZOS,
        centering=(0.5, 0.5),
    )
    mask = Image.new("L", fitted.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, THUMBNAIL_SIZE - 1, THUMBNAIL_SIZE - 1),
        radius=12,
        fill=255,
    )
    fitted.putalpha(mask)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = output_path.with_suffix(".tmp.png")
    fitted.save(temporary, format="PNG", optimize=True)
    os.replace(temporary, output_path)
