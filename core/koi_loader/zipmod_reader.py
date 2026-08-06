from __future__ import annotations


from app.i18n import tr

import csv
import io
import json
import os
import re
import zipfile
import xml.etree.ElementTree as ET
from difflib import SequenceMatcher
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from .models import ZipmodInfo, ZipmodScanResult
from .png_reader import file_sha256

ZIPMOD_SUFFIXES = {".zipmod", ".zip", ".zipmodzip", ".zi_mod", ".zi_"}
ASSET_EXTS = {".unity3d", ".assetbundle", ".bundle", ".assets"}
TEXTURE_EXTS = {".png", ".jpg", ".jpeg", ".tga", ".bmp", ".dds", ".webp", ".psd"}
TEXT_EXTS = {".txt", ".csv", ".xml", ".json", ".bytes", ".ini", ".cfg", ".yaml", ".yml"}
LIST_HINTS = ("abdata/list", "/list/", "characustom", "list")
BUNDLE_HINTS = ("abdata/", "chara/", "studio/", "map/", "custom/", "h/", "sound/", "list/")
THUMBNAIL_HINTS = ("thumbnail", "thumb", "preview", "icon")
GUID_TEXT_RE = re.compile(r"(?i)\b(?:com|org|net|jp|kk|kks|sideloader|illusionmods)[a-z0-9_.-]{5,}\b")
ZIPMOD_METADATA_VERSION = 3
MAX_SHADER_BUNDLE_BYTES = 256 * 1024 * 1024
STUDIO_ITEM_LIST_MIN_COLUMNS = 17


def _xml_tag_name(tag: str) -> str:
    return str(tag).split("}")[-1].lower()


def _first_text(root, *names: str) -> str:
    wanted = {n.lower() for n in names}
    for elem in root.iter():
        if _xml_tag_name(elem.tag) in wanted:
            return (elem.text or "").strip()
    return ""


def _first_attr(root, *names: str) -> str:
    wanted = {name.lower() for name in names}
    for elem in root.iter():
        for key, value in elem.attrib.items():
            if key.lower() in wanted:
                return str(value).strip()
    return ""


def _clean_manifest_guid(value: object) -> str:
    return str(value or "").strip().strip("\x00\r\n\t .,;:'\"[]{}()<>/\\").lower()


def _guid_from_mapping(mapping: dict[str, str], *names: str) -> str:
    wanted = {name.replace("-", "").replace("_", "").lower() for name in names}
    for key, value in mapping.items():
        normalized = str(key or "").replace("-", "").replace("_", "").lower()
        if normalized in wanted:
            return _clean_manifest_guid(value)
    return ""


def _collect_migration_guids(root, primary_guid: str = "") -> tuple[List[str], List[Dict[str, str]]]:
    """Collect old GUID aliases from Sideloader ``migrationInfo`` entries.

    KKManager treats ``guidOld`` as an alias that can be satisfied by the current
    zipmod when ``guidNew`` points at the manifest GUID.  Keep a tiny fallback
    regex only inside migration-looking nodes, but prefer explicit attributes so
    unrelated GUID-like text does not become a false alias.
    """
    primary = _clean_manifest_guid(primary_guid)
    guids: set[str] = set()
    pairs: list[dict[str, str]] = []

    def add_pair(old_guid: str, new_guid: str = "", migration_type: str = "") -> None:
        old = _clean_manifest_guid(old_guid)
        new = _clean_manifest_guid(new_guid)
        if not old or old == primary:
            return
        # If guidNew is present and does not point at this manifest, keep the
        # pair for diagnostics but do not use it as an alias for this zipmod.
        if new and primary and new != primary:
            pairs.append({"guidOld": old, "guidNew": new, "migrationType": str(migration_type or "")})
            return
        guids.add(old)
        pairs.append({"guidOld": old, "guidNew": new or primary, "migrationType": str(migration_type or "")})

    for elem in root.iter():
        tag = _xml_tag_name(elem.tag)
        attrs = {str(k): str(v) for k, v in elem.attrib.items()}
        lowered_tag = tag.lower()
        lowered_blob = " ".join([lowered_tag, " ".join(k.lower() for k in attrs), str(elem.text or "").lower()])
        looks_migration = "migration" in lowered_blob or "guidold" in lowered_blob or "oldguid" in lowered_blob
        if not looks_migration:
            continue

        old_guid = _guid_from_mapping(attrs, "guidOld", "oldGuid", "old")
        new_guid = _guid_from_mapping(attrs, "guidNew", "newGuid", "new")
        migration_type = _guid_from_mapping(attrs, "migrationType", "type") or str(attrs.get("migrationType") or attrs.get("type") or "")
        if old_guid:
            add_pair(old_guid, new_guid, migration_type)
            continue

        # Some manifests use child text or loosely formatted migration snippets.
        # As a fallback, collect GUID-looking strings only from migration nodes;
        # never sweep the whole manifest for aliases.
        hay = " ".join([tag, str(elem.text or ""), " ".join(attrs.values())])
        found = [_clean_manifest_guid(m.group(0)) for m in GUID_TEXT_RE.finditer(hay)]
        for candidate in found:
            if candidate and candidate != primary:
                add_pair(candidate, "", "fallback")

    unique_pairs: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for pair in pairs:
        key = (pair.get("guidOld", ""), pair.get("guidNew", ""), pair.get("migrationType", ""))
        if key not in seen:
            seen.add(key)
            unique_pairs.append(pair)
    return sorted(guids), unique_pairs


def _collect_material_editor_shader_entries(root) -> List[Dict[str, str]]:
    entries: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for elem in root.iter():
        if _xml_tag_name(elem.tag) != "shader":
            continue
        attrs = {str(key).lower(): str(value or "").strip() for key, value in elem.attrib.items()}
        name = attrs.get("name", "")
        if not name:
            continue
        asset_bundle = attrs.get("assetbundle", "")
        key = (name.casefold(), asset_bundle.casefold())
        if key in seen:
            continue
        seen.add(key)
        entries.append({"name": name, "asset_bundle": asset_bundle})
    return sorted(entries, key=lambda item: (item["name"].casefold(), item["asset_bundle"].casefold()))


def _collect_material_editor_shaders(root) -> List[str]:
    return [item["name"] for item in _collect_material_editor_shader_entries(root)]


def _normalized_zip_member(value: object) -> str:
    return str(value or "").replace("\\", "/").strip().lstrip("./").casefold()


def _resolve_shader_bundle_member(
    names: Iterable[str], asset_bundle: str, manifest_name: str
) -> str:
    reference = _normalized_zip_member(asset_bundle)
    if not reference:
        return ""
    members = {
        _normalized_zip_member(name): str(name)
        for name in names
        if str(name or "") and not str(name).endswith("/")
    }
    manifest_parent = _normalized_zip_member(Path(str(manifest_name or "").replace("\\", "/")).parent.as_posix())
    candidates = [reference, f"abdata/{reference}"]
    if manifest_parent and manifest_parent != ".":
        candidates.extend(
            [
                f"{manifest_parent}/{reference}",
                f"{manifest_parent}/abdata/{reference}",
            ]
        )
    for candidate in candidates:
        if candidate in members:
            return members[candidate]
    suffix = f"/{reference}"
    matches = [raw for key, raw in members.items() if key.endswith(suffix)]
    return matches[0] if len(matches) == 1 else ""


def _shader_name_signature(value: object) -> str:
    return "".join(ch for ch in str(value or "").casefold() if ch.isalnum())


def _runtime_shader_alias_matches(registered_name: str, runtime_name: str) -> bool:
    registered = _shader_name_signature(registered_name)
    runtime = _shader_name_signature(runtime_name)
    if not registered or not runtime:
        return False
    if registered == runtime or registered.startswith(runtime) or runtime.startswith(registered):
        return True
    return SequenceMatcher(None, registered, runtime).ratio() >= 0.72


def _shader_runtime_names_from_bundle(raw: bytes) -> List[str]:
    try:
        import UnityPy  # type: ignore

        environment = UnityPy.load(raw)
    except Exception:
        return []
    names: set[str] = set()
    for obj in getattr(environment, "objects", []) or []:
        try:
            if str(getattr(getattr(obj, "type", None), "name", "")) != "Shader":
                continue
            tree = obj.read_typetree()
            parsed = tree.get("m_ParsedForm") if isinstance(tree, dict) else None
            runtime_name = str(
                (parsed.get("m_Name") if isinstance(parsed, dict) else "")
                or (tree.get("m_Name") if isinstance(tree, dict) else "")
                or ""
            ).strip()
            if runtime_name:
                names.add(runtime_name)
        except Exception:
            continue
    return sorted(names, key=str.casefold)


def _collect_material_editor_runtime_shaders(
    zf: zipfile.ZipFile,
    entries: Iterable[Dict[str, str]],
    *,
    manifest_name: str,
) -> List[str]:
    bundle_cache: dict[str, list[str]] = {}
    runtime_names: set[str] = set()
    archive_names = zf.namelist()
    for entry in entries:
        registered_name = str(entry.get("name") or "").strip()
        member = _resolve_shader_bundle_member(
            archive_names,
            str(entry.get("asset_bundle") or ""),
            manifest_name,
        )
        if not registered_name or not member:
            continue
        member_key = _normalized_zip_member(member)
        if member_key not in bundle_cache:
            try:
                info = zf.getinfo(member)
                if int(info.file_size or 0) > MAX_SHADER_BUNDLE_BYTES:
                    bundle_cache[member_key] = []
                else:
                    bundle_cache[member_key] = _shader_runtime_names_from_bundle(
                        zf.read(member)
                    )
            except Exception:
                bundle_cache[member_key] = []
        candidates = bundle_cache[member_key]
        if len(candidates) == 1:
            runtime_names.add(candidates[0])
            continue
        runtime_names.update(
            candidate
            for candidate in candidates
            if _runtime_shader_alias_matches(registered_name, candidate)
        )
    return sorted(runtime_names, key=str.casefold)


def _collect_content_profile(file_names: List[str], material_editor_shaders: Iterable[str]) -> tuple[List[str], List[str]]:
    flags: set[str] = set()
    evidence: list[str] = []

    def add(flag: str, reason: str) -> None:
        flags.add(flag)
        if reason and reason not in evidence and len(evidence) < 16:
            evidence.append(reason)

    if any(str(item or "").strip() for item in material_editor_shaders):
        add("shader", "manifest:MaterialEditor/Shader")

    for raw_name in file_names:
        name = str(raw_name or "").replace("\\", "/").strip("/")
        lower = name.lower()
        parts = {part for part in lower.split("/") if part}
        if "abdata/list/characustom" in lower or "/list/characustom" in lower:
            add("character_custom", name)
        if (
            lower.startswith(("abdata/studio/", "studio/", "abdata/map/", "map/"))
            or "/studio/info/" in lower
            or Path(lower).name.startswith("itemlist_")
        ):
            add("map_or_studio", name)
        if any(token in parts for token in {"animation", "animations", "anim", "anims", "pose", "poses"}):
            add("pose_or_animation", name)
        if "uncensor" in lower or "uncensorselector" in lower:
            add("uncensor_or_base", name)
        if "shader" in parts or any(part.endswith("shaders") for part in parts):
            add("shader", name)
    return sorted(flags), evidence


def _is_studio_item_list_name(name: str) -> bool:
    normalized = str(name or "").replace("\\", "/").strip("/")
    lower = normalized.casefold()
    return (
        "/studio/info/" in f"/{lower}"
        and Path(lower).name.startswith("itemlist_")
        and lower.endswith(".csv")
    )


def _decode_studio_csv(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "cp932"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8-sig", errors="replace")


def _studio_csv_issues(zf: zipfile.ZipFile, names: Iterable[str]) -> List[Dict[str, object]]:
    issues: list[dict[str, object]] = []
    for name in names:
        if not _is_studio_item_list_name(name):
            continue
        try:
            text = _decode_studio_csv(zf.read(name))
            reader = csv.reader(io.StringIO(text, newline=""), strict=True)
            rows: list[tuple[int, list[str]]] = []
            for row in reader:
                rows.append((int(reader.line_num or len(rows) + 1), row))
        except Exception as exc:
            issues.append(
                {
                    "kind": "parse_error",
                    "path": str(name),
                    "line": 0,
                    "actual_columns": 0,
                    "expected_columns": STUDIO_ITEM_LIST_MIN_COLUMNS,
                    "bad_row_count": 0,
                    "details": f"{type(exc).__name__}: {exc}",
                }
            )
            continue

        if not rows:
            issues.append(
                {
                    "kind": "empty_file",
                    "path": str(name),
                    "line": 0,
                    "actual_columns": 0,
                    "expected_columns": STUDIO_ITEM_LIST_MIN_COLUMNS,
                    "bad_row_count": 0,
                    "details": "",
                }
            )
            continue

        header_line, header = rows[0]
        if len(header) < STUDIO_ITEM_LIST_MIN_COLUMNS:
            issues.append(
                {
                    "kind": "short_header",
                    "path": str(name),
                    "line": header_line,
                    "actual_columns": len(header),
                    "expected_columns": STUDIO_ITEM_LIST_MIN_COLUMNS,
                    "bad_row_count": 0,
                    "details": "",
                }
            )

        bad_rows = [(line, row) for line, row in rows[1:] if len(row) < STUDIO_ITEM_LIST_MIN_COLUMNS]
        if bad_rows:
            first_line, first_row = bad_rows[0]
            issues.append(
                {
                    "kind": "short_row",
                    "path": str(name),
                    "line": first_line,
                    "actual_columns": len(first_row),
                    "expected_columns": STUDIO_ITEM_LIST_MIN_COLUMNS,
                    "bad_row_count": len(bad_rows),
                    "details": "",
                }
            )
    return issues


def parse_manifest_xml(raw: bytes) -> Dict[str, object]:
    try:
        root = ET.fromstring(raw)
    except Exception:
        return {}
    guid = (_first_text(root, "guid") or _first_attr(root, "guid")).strip()
    migration_guids, migration_pairs = _collect_migration_guids(root, guid)
    material_editor_shader_entries = _collect_material_editor_shader_entries(root)
    material_editor_shaders = [item["name"] for item in material_editor_shader_entries]
    return {
        "guid": guid,
        "name": (_first_text(root, "name") or _first_attr(root, "name")).strip(),
        "version": (_first_text(root, "version") or _first_attr(root, "version")).strip(),
        "author": (_first_text(root, "author") or _first_text(root, "creator") or _first_attr(root, "author", "creator")).strip(),
        "description": (_first_text(root, "description", "desc") or _first_attr(root, "description", "desc")).strip(),
        "game": (_first_text(root, "game", "games") or _first_attr(root, "game", "games")).strip(),
        "schema_ver": (_first_attr(root, "schema-ver", "schemaver") or _first_text(root, "schema-ver", "schemaver")).strip(),
        "migration_guids": migration_guids,
        "migration_pairs": migration_pairs,
        "material_editor_shaders": material_editor_shaders,
        "material_editor_shader_entries": material_editor_shader_entries,
        "material_editor_shader_runtime_names": [],
    }



def _is_bundle_candidate_name(name: str) -> bool:
    lower = str(name).replace("\\", "/").lower()
    suffix = Path(name).suffix.lower()
    if suffix in ASSET_EXTS:
        return True
    if suffix in TEXTURE_EXTS or suffix in TEXT_EXTS or suffix in {".obj", ".fbx", ".dae", ".glb", ".gltf"}:
        return False
    if lower.endswith("/") or "." in Path(lower).name:
        return False
    return any(hint in lower for hint in BUNDLE_HINTS)

def _select_manifest_name(names: List[str]) -> str:
    manifest_names = [n for n in names if n.lower().endswith("manifest.xml")]
    if not manifest_names:
        return ""
    manifest_names.sort(key=lambda n: ("/" in n or "\\" in n, len(n)))
    return manifest_names[0]


def read_zipmod_manifest(path: Path) -> Optional[Dict[str, object]]:
    try:
        with zipfile.ZipFile(path, "r") as zf:
            names = zf.namelist()
            manifest_name = _select_manifest_name(names)
            if not manifest_name:
                return None
            data = parse_manifest_xml(zf.read(manifest_name))
            if not data:
                return None
            data["manifest_path"] = manifest_name
            runtime_shader_names = _collect_material_editor_runtime_shaders(
                zf,
                data.get("material_editor_shader_entries") or [],
                manifest_name=manifest_name,
            )
            data["material_editor_shader_runtime_names"] = runtime_shader_names
            data["material_editor_shaders"] = sorted(
                {
                    str(item).strip()
                    for item in [
                        *(data.get("material_editor_shaders") or []),
                        *runtime_shader_names,
                    ]
                    if str(item or "").strip()
                },
                key=str.casefold,
            )
            data.pop("material_editor_shader_entries", None)
            file_names = [n for n in names if not n.endswith("/")]
            data["assetbundle_count"] = sum(1 for n in file_names if Path(n).suffix.lower() in ASSET_EXTS)
            data["bundle_candidate_count"] = sum(1 for n in file_names if _is_bundle_candidate_name(n) and Path(n).suffix.lower() not in ASSET_EXTS)
            data["texture_file_count"] = sum(1 for n in file_names if Path(n).suffix.lower() in TEXTURE_EXTS)
            data["thumbnail_count"] = sum(1 for n in file_names if any(h in n.lower() for h in THUMBNAIL_HINTS) and Path(n).suffix.lower() in TEXTURE_EXTS)
            data["text_file_count"] = sum(1 for n in file_names if Path(n).suffix.lower() in TEXT_EXTS)
            data["list_file_count"] = sum(1 for n in file_names if any(h in n.replace("\\", "/").lower() for h in LIST_HINTS))
            data["total_entries"] = len(file_names)
            data["total_uncompressed_size"] = sum(zf.getinfo(n).file_size for n in file_names)
            content_flags, content_evidence = _collect_content_profile(
                file_names,
                data.get("material_editor_shaders") or [],
            )
            data["content_flags"] = content_flags
            data["content_evidence"] = content_evidence
            data["content_profile_version"] = ZIPMOD_METADATA_VERSION
            data["studio_csv_issues"] = _studio_csv_issues(zf, names)
            return data
    except Exception:
        return None


def iter_zipmod_files(root: Path) -> Iterable[Path]:
    root = Path(root)
    if not root.is_dir():
        return []
    def gen():
        for dirpath, _, filenames in os.walk(root):
            for filename in filenames:
                path = Path(dirpath) / filename
                suffix = path.suffix.lower()
                if suffix in ZIPMOD_SUFFIXES or filename.lower().endswith(".zi_mod"):
                    yield path
    return gen()


def _is_relative_to(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except Exception:
        return False


def scan_zipmods_result(root: Path, with_hash: bool = False) -> ZipmodScanResult:
    root = Path(root)
    result = ZipmodScanResult(root=str(root))
    if not root.is_dir():
        result.bad_files.append(tr("report.scan_zipmods_result_cached.text_38218ad819", value1=root))
        return result

    for path in iter_zipmod_files(root):
        rel = str(path.relative_to(root)) if _is_relative_to(path, root) else path.name
        manifest = read_zipmod_manifest(path)
        if not manifest or not manifest.get("guid"):
            result.bad_files.append(rel)
            continue
        guid = str(manifest.get("guid", "")).strip().lower()
        enabled = path.suffix.lower() in {".zipmod", ".zip"}
        item = ZipmodInfo(
            guid=guid,
            name=str(manifest.get("name") or path.stem),
            version=str(manifest.get("version") or ""),
            author=str(manifest.get("author") or ""),
            description=str(manifest.get("description") or ""),
            game=str(manifest.get("game") or ""),
            schema_ver=str(manifest.get("schema_ver") or ""),
            path=str(path),
            relative_path=rel,
            file_name=path.name,
            file_size=path.stat().st_size if path.exists() else 0,
            enabled=enabled,
            source_root=str(root),
            migration_guids=list(manifest.get("migration_guids") or []),
            migration_pairs=list(manifest.get("migration_pairs") or []),
            material_editor_shaders=list(manifest.get("material_editor_shaders") or []),
            material_editor_shader_runtime_names=list(
                manifest.get("material_editor_shader_runtime_names") or []
            ),
            content_flags=list(manifest.get("content_flags") or []),
            content_evidence=list(manifest.get("content_evidence") or []),
            content_profile_version=int(manifest.get("content_profile_version") or 0),
            studio_csv_issues=list(manifest.get("studio_csv_issues") or []),
            manifest_path=str(manifest.get("manifest_path") or ""),
            assetbundle_count=int(manifest.get("assetbundle_count") or 0),
            texture_file_count=int(manifest.get("texture_file_count") or 0),
            thumbnail_count=int(manifest.get("thumbnail_count") or 0),
            text_file_count=int(manifest.get("text_file_count") or 0),
            list_file_count=int(manifest.get("list_file_count") or 0),
            bundle_candidate_count=int(manifest.get("bundle_candidate_count") or 0),
            total_entries=int(manifest.get("total_entries") or 0),
            total_uncompressed_size=int(manifest.get("total_uncompressed_size") or 0),
            sha256=file_sha256(path) if with_hash else "",
        )
        if guid in result.index:
            result.duplicates.append(item)
        else:
            result.index[guid] = item
            # migration GUIDs can satisfy older cards. Do not override real GUIDs.
            for migrated in item.migration_guids:
                migrated = migrated.strip().lower()
                if migrated and migrated not in result.index:
                    result.index[migrated] = item
    return result


def scan_zipmods(root: Path) -> Tuple[Dict[str, ZipmodInfo], List[ZipmodInfo], List[str]]:
    result = scan_zipmods_result(Path(root))
    return result.index, result.duplicates, result.bad_files


def zipmod_index_to_jsonable(index: Dict[str, ZipmodInfo]) -> Dict[str, dict]:
    return {guid: info.to_dict() for guid, info in sorted(index.items())}


def save_zipmod_index(path: Path, index: Dict[str, ZipmodInfo]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(zipmod_index_to_jsonable(index), ensure_ascii=False, indent=2), encoding="utf-8")
