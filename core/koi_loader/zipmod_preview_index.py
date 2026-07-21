from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, List, Sequence

from .chalist_parser import ChaListEntry
from .dependency_reader import extract_requirements_from_card
from .models import ZipmodInfo
from .zipmod_cache import load_global_zipmod_scan, lookup_zipmod_hit, scan_zipmods_result_cached


@dataclass(frozen=True)
class ZipmodPreviewSource:
    guid: str
    requested_guid: str = ""
    matched_guid: str = ""
    match_method: str = ""
    name: str = ""
    path: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "guid": self.guid,
            "requested_guid": self.requested_guid,
            "matched_guid": self.matched_guid,
            "match_method": self.match_method,
            "name": self.name,
            "path": self.path,
        }


@dataclass
class ZipmodPreviewIndex:
    mods_root: str = ""
    sources: List[ZipmodPreviewSource] = field(default_factory=list)
    entries: List[ChaListEntry] = field(default_factory=list)
    missing_guids: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    @property
    def zipmod_paths(self) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for source in self.sources:
            key = str(Path(source.path).resolve(strict=False)).lower() if source.path else ""
            if key and key not in seen:
                out.append(source.path)
                seen.add(key)
        return out

    def to_dict(self) -> dict[str, Any]:
        return {
            "mods_root": self.mods_root,
            "sources": [item.to_dict() for item in self.sources],
            "entry_count": len(self.entries),
            "missing_guids": list(self.missing_guids),
            "warnings": list(self.warnings),
        }


def build_card_zipmod_preview_index(
    card_path: str | Path,
    mods_root: str | Path | None,
    *,
    game: str = "kk",
) -> ZipmodPreviewIndex:
    """Resolve the current card's zipmod GUIDs and parse their Sideloader lists."""

    result = ZipmodPreviewIndex(mods_root=str(mods_root or ""))
    root = Path(mods_root) if mods_root else None
    if root is None or not root.is_dir():
        if root:
            result.warnings.append(f"Mods directory does not exist: {root}")
        return result

    try:
        requirements = extract_requirements_from_card(card_path)
    except Exception as exc:
        result.warnings.append(f"Failed to read card mod GUIDs: {exc}")
        return result
    if not requirements:
        return result

    source_key = f"{str(game or 'kk').strip().lower() or 'kk'}_mods"
    scan = load_global_zipmod_scan(source_key, root)
    if scan is None:
        scan = scan_zipmods_result_cached(root)
        if scan.warnings:
            result.warnings.extend(scan.warnings[:10])

    seen_paths: set[str] = set()
    for req in requirements:
        hit = lookup_zipmod_hit(scan.index, req.guid)
        if hit is None:
            result.missing_guids.append(req.guid)
            continue
        info = hit.info
        path = str(getattr(info, "path", "") or "")
        key = str(Path(path).resolve(strict=False)).lower() if path else ""
        source = ZipmodPreviewSource(
            guid=str(getattr(info, "guid", "") or hit.primary_guid or hit.matched_guid),
            requested_guid=hit.requested_guid,
            matched_guid=hit.matched_guid,
            match_method=hit.match_method,
            name=str(getattr(info, "name", "") or getattr(info, "file_name", "") or ""),
            path=path,
        )
        if key and key not in seen_paths:
            result.sources.append(source)
            seen_paths.add(key)

    for source in result.sources:
        try:
            result.entries.extend(read_zipmod_chalist_entries(source))
        except Exception as exc:
            result.warnings.append(f"Failed to parse zipmod list: {Path(source.path).name}: {exc}")
    return result


def read_zipmod_chalist_entries(source: ZipmodPreviewSource | ZipmodInfo | str | Path) -> list[ChaListEntry]:
    path = Path(getattr(source, "path", source))
    guid = str(getattr(source, "guid", "") or "").strip().lower()
    if not guid and isinstance(source, ZipmodInfo):
        guid = str(source.guid or "").strip().lower()
    entries: list[ChaListEntry] = []
    with zipfile.ZipFile(path, "r") as zf:
        for name in _iter_chalist_csv_names(zf):
            try:
                entries.extend(_parse_sideloader_csv(zf.read(name), zipmod_path=path, zip_entry=name, guid=guid))
            except Exception:
                continue
    return entries


def extract_zipmod_bundle(
    zipmod_paths: Sequence[str | Path],
    main_ab: str,
    cache_root: str | Path,
) -> Path | None:
    """Find MainAB inside the card's zipmods and extract it to a local cache path."""

    raw = str(main_ab or "").replace("\\", "/").strip().lstrip("/")
    if not raw:
        return None
    cache_dir = Path(cache_root)
    for zipmod_path in zipmod_paths:
        path = Path(zipmod_path)
        if not path.is_file():
            continue
        try:
            with zipfile.ZipFile(path, "r") as zf:
                match = _find_bundle_entry(zf, raw)
                if not match:
                    continue
                info = zf.getinfo(match)
                stat = path.stat()
                digest = hashlib.sha1(f"{path.resolve(strict=False)}|{stat.st_mtime_ns}|{stat.st_size}|{match}".encode("utf-8", errors="ignore")).hexdigest()[:16]
                suffix = Path(match).suffix or Path(raw).suffix or ".unity3d"
                target = cache_dir / digest / _safe_cache_name(Path(match).stem, "bundle")
                target = target.with_suffix(suffix)
                if target.is_file() and target.stat().st_size == int(info.file_size):
                    return target
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(zf.read(match))
                return target
        except Exception:
            continue
    return None


def _iter_chalist_csv_names(zf: zipfile.ZipFile) -> list[str]:
    names: list[str] = []
    for info in zf.infolist():
        if info.is_dir():
            continue
        name = info.filename.replace("\\", "/")
        lower = name.lower()
        if not lower.endswith(".csv"):
            continue
        is_character_list = "abdata/list/characustom" in lower or "/list/characustom" in lower
        is_studio_item_list = "abdata/studio/info/" in lower and Path(lower).name.startswith("itemlist_")
        if not is_character_list and not is_studio_item_list:
            continue
        names.append(info.filename)
    return sorted(names, key=str.lower)


def _parse_sideloader_csv(raw: bytes, *, zipmod_path: Path, zip_entry: str, guid: str = "") -> list[ChaListEntry]:
    text = _decode_csv_text(raw)
    rows = list(csv.reader(io.StringIO(text)))
    rows = [[cell.strip().strip("\ufeff") for cell in row] for row in rows if any(str(cell).strip() for cell in row)]
    if _is_studio_itemlist_csv(rows, zip_entry):
        return _parse_studio_itemlist_csv(rows, zipmod_path=zipmod_path, zip_entry=zip_entry, guid=guid)
    if len(rows) < 4:
        return []
    header_index = next((i for i, row in enumerate(rows) if row and row[0].strip().lower() == "id"), -1)
    if header_index < 0 or header_index + 1 >= len(rows):
        return []
    category_no = _as_int(rows[0][0] if rows and rows[0] else -1, -1)
    source_file = rows[2][0] if len(rows) > 2 and rows[2] else ""
    list_name = _list_name_from_csv_source(source_file, zip_entry)
    header = [str(cell or "").strip() for cell in rows[header_index]]
    entries: list[ChaListEntry] = []
    for row in rows[header_index + 1 :]:
        if not row or not str(row[0] or "").strip():
            continue
        values = {header[i]: row[i] if i < len(row) else "" for i in range(len(header))}
        entry_id = _as_int(values.get("ID"), -1)
        if entry_id < 0:
            continue
        raw_info = {str(k): _jsonable(v) for k, v in values.items() if str(k or "").strip()}
        raw_info["__zipmod_path"] = str(zipmod_path)
        raw_info["__zipmod_entry"] = zip_entry
        if guid:
            raw_info["__zipmod_guid"] = guid
        entries.append(
            ChaListEntry(
                list_name=list_name,
                id=entry_id,
                category_no=category_no,
                name=str(values.get("Name") or ""),
                main_ab=str(values.get("MainAB") or ""),
                main_data=str(values.get("MainData") or ""),
                thumb_ab=str(values.get("ThumbAB") or ""),
                thumb_tex=str(values.get("ThumbTex") or ""),
                source_path=f"{zipmod_path}!{zip_entry}",
                raw_info=raw_info,
            )
        )
    return entries


def _is_studio_itemlist_csv(rows: list[list[str]], zip_entry: str) -> bool:
    if not rows:
        return False
    lower_entry = str(zip_entry or "").replace("\\", "/").lower()
    if "abdata/studio/info/" not in lower_entry or not Path(lower_entry).name.startswith("itemlist_"):
        return False
    header = {str(cell or "").strip().lower() for cell in rows[0]}
    # i18n: ignore - Japanese Studio item-list source headers
    return "管理番号" in header or "bundle path" in header or "バンドルパス" in header


def _parse_studio_itemlist_csv(rows: list[list[str]], *, zipmod_path: Path, zip_entry: str, guid: str = "") -> list[ChaListEntry]:
    if len(rows) < 2:
        return []
    header = [str(cell or "").strip() for cell in rows[0]]
    entries: list[ChaListEntry] = []
    for row in rows[1:]:
        values = {header[i]: row[i] if i < len(row) else "" for i in range(len(header))}
        # i18n: exclude-start - Japanese Studio item-list source fields
        entry_id = _as_int(_value_any(values, "管理番号", "ID", "Id", "id"), -1)
        if entry_id < 0:
            continue
        category_no = _as_int(_value_any(values, "中間項目", "Category", "category"), _studio_category_from_entry(zip_entry))
        bundle_path = str(_value_any(values, "バンドルパス", "BundlePath", "bundle_path") or "").strip()
        manifest_root = str(_value_any(values, "マニフェスト", "Manifest", "manifest") or "").strip()
        main_ab = _join_ab_path(manifest_root, bundle_path)
        raw_info = {str(k): _jsonable(v) for k, v in values.items() if str(k or "").strip()}
        raw_info["__list_kind"] = "studio_item"
        raw_info["__zipmod_path"] = str(zipmod_path)
        raw_info["__zipmod_entry"] = zip_entry
        if guid:
            raw_info["__zipmod_guid"] = guid
        entries.append(
            ChaListEntry(
                list_name="studio_item",
                id=entry_id,
                category_no=category_no,
                name=str(_value_any(values, "名称", "Name", "name") or ""),
                main_ab=main_ab,
                main_data=str(_value_any(values, "ファイルパス", "FilePath", "file_path") or ""),
                source_path=f"{zipmod_path}!{zip_entry}",
                raw_info=raw_info,
            )
        )
        # i18n: exclude-end
    return entries


def _find_bundle_entry(zf: zipfile.ZipFile, main_ab: str) -> str:
    candidates = _bundle_name_candidates(main_ab)
    names = [info.filename for info in zf.infolist() if not info.is_dir()]
    by_norm = {_norm_zip_name(name): name for name in names}
    for candidate in candidates:
        found = by_norm.get(_norm_zip_name(candidate))
        if found:
            return found
    suffixes = tuple("/" + _norm_zip_name(candidate) for candidate in candidates)
    scored: list[tuple[int, str]] = []
    for name in names:
        norm = _norm_zip_name(name)
        if any(norm.endswith(suffix) for suffix in suffixes):
            score = 0 if norm.startswith("abdata/") else 1
            if "/thumb/" in norm or "/thumbnail/" in norm:
                score += 10
            scored.append((score, name))
    if not scored:
        return ""
    scored.sort(key=lambda item: (item[0], item[1].lower()))
    return scored[0][1]


def _bundle_name_candidates(main_ab: str) -> list[str]:
    raw = str(main_ab or "").replace("\\", "/").strip().lstrip("/")
    if not raw:
        return []
    bases = [raw]
    if not raw.lower().startswith("abdata/"):
        bases.append(f"abdata/{raw}")
    expanded: list[str] = []
    for base in bases:
        expanded.append(base)
        if not Path(base).suffix:
            expanded.append(f"{base}.unity3d")
            expanded.append(f"{base}.assetbundle")
    out: list[str] = []
    seen: set[str] = set()
    for item in expanded:
        key = _norm_zip_name(item)
        if key and key not in seen:
            out.append(item)
            seen.add(key)
    return out


def _list_name_from_csv_source(source_file: str, zip_entry: str) -> str:
    source = str(source_file or "").replace("\\", "/").strip()
    if source:
        return Path(source).stem
    stem = Path(str(zip_entry or "").replace("\\", "/")).stem
    return stem


def _value_any(values: dict[str, str], *names: str) -> str:
    lowered = {str(key).strip().lower(): value for key, value in values.items()}
    for name in names:
        if name in values:
            return values[name]
        value = lowered.get(str(name).strip().lower())
        if value is not None:
            return value
    return ""


def _studio_category_from_entry(zip_entry: str) -> int:
    stem = Path(str(zip_entry or "").replace("\\", "/")).stem
    parts = [part for part in stem.split("_") if part]
    for part in reversed(parts):
        value = _as_int(part, -1)
        if value >= 0:
            return value
    return -1


def _join_ab_path(root: str, bundle_path: str) -> str:
    bundle = str(bundle_path or "").replace("\\", "/").strip().lstrip("/")
    prefix = str(root or "").replace("\\", "/").strip().strip("/")
    if not bundle:
        return ""
    if not prefix or bundle.lower().startswith(prefix.lower() + "/"):
        return bundle
    return f"{prefix}/{bundle}"


def _decode_csv_text(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "cp932", "shift_jis"):
        try:
            return raw.decode(encoding)
        except Exception:
            continue
    return raw.decode("utf-8", errors="replace")


def _norm_zip_name(value: str) -> str:
    return str(value or "").replace("\\", "/").strip().lstrip("/").lower()


def _safe_cache_name(value: str, fallback: str) -> str:
    text = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value or "").strip()).strip("._")
    return text or fallback


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(str(value).strip())
    except Exception:
        return int(default)


def _jsonable(value: Any) -> Any:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    try:
        json.dumps(value)
        return value
    except Exception:
        return str(value)
