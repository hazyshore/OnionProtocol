from __future__ import annotations


from app.i18n import tr
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .base_asset_resolver import CharacterResourceResolveReport, ResolvedKoiResource
from .game_profiles import KoiGameProfile, get_game_profile
from .unity_asset_reader import _mesh_stats, _safe_obj_name, _safe_type_name, unitypy_status


@dataclass
class PreciseUnityObject:
    """One Unity object found while resolving a precise MainData target.

    This is a read-only summary.  It intentionally stores only metadata needed
    for preview/export routing, not the UnityPy object itself.
    """

    type_name: str
    name: str = ""
    path_id: str = ""
    match_kind: str = "candidate"
    vertex_count: int = 0
    triangle_count: int = 0
    width: int = 0
    height: int = 0
    material_count: int = 0
    readable: bool = True
    error: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class PreciseBundleTargetReport:
    """AssetBundle-level lookup result for one resolved ChaListData entry."""

    group: str
    slot_index: int
    slot_name: str
    item_id: int
    list_name: str = ""
    name: str = ""
    main_ab: str = ""
    main_data: str = ""
    bundle_path: str = ""
    bundle_exists: bool = False
    bundle_readable: bool = False
    status: str = "skipped"
    note: str = ""
    object_count: int = 0
    scanned_object_count: int = 0
    type_counts: Dict[str, int] = field(default_factory=dict)
    exact_objects: List[PreciseUnityObject] = field(default_factory=list)
    related_objects: List[PreciseUnityObject] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    @property
    def exact_count(self) -> int:
        return len(self.exact_objects)

    @property
    def related_count(self) -> int:
        return len(self.related_objects)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class PreciseBundleLocateReport:
    """Report for MainAB/MainData -> real AssetBundle object probing."""

    card_path: str
    game: str
    game_title: str
    game_root: str
    mapping_source: str = ""
    unitypy_available: bool = False
    unitypy_error: str = ""
    target_count: int = 0
    bundle_found_count: int = 0
    bundle_read_count: int = 0
    exact_match_count: int = 0
    related_object_count: int = 0
    targets: List[PreciseBundleTargetReport] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


_INTERESTING_TYPES = {
    "GameObject",
    "MonoBehaviour",
    "Transform",
    "Mesh",
    "SkinnedMeshRenderer",
    "MeshRenderer",
    "Renderer",
    "Material",
    "Texture2D",
    "Sprite",
    "Shader",
}


_EXACT_TYPES = {"GameObject", "MonoBehaviour", "Transform"}
_RELATED_TYPES = {"Mesh", "SkinnedMeshRenderer", "MeshRenderer", "Renderer", "Material", "Texture2D", "Sprite"}


def locate_character_base_assets(
    mapping: CharacterResourceResolveReport,
    game_root: str | Path,
    *,
    game: str | None = None,
    max_objects_per_bundle: int = 2500,
    max_related_per_target: int = 80,
    include_zero_ids: bool = False,
) -> PreciseBundleLocateReport:
    """Open MainAB bundles from a character resource report and probe MainData.

    First version goals:
    - locate the real bundle path under the game root
    - find objects whose name exactly matches MainData
    - list nearby/candidate Mesh/Texture/Material objects by name heuristic

    It does not modify game files and does not try to rebuild the full Unity
    dependency graph yet.  Think of it as a precise flashlight, not the whole
    preview engine.
    """

    profile = get_game_profile(game or mapping.game)
    root = Path(game_root)
    available, status_text = unitypy_status()
    report = PreciseBundleLocateReport(
        card_path=mapping.card_path,
        game=profile.key,
        game_title=profile.title,
        game_root=str(root),
        mapping_source=mapping.list_source,
        unitypy_available=available,
        unitypy_error="" if available else status_text,
        warnings=list(mapping.warnings),
    )

    if not root.exists():
        report.warnings.append(tr("report.export_precise_character_assets.text_14ba17d417", value1=root))
        return report

    targets = _iter_resource_targets(mapping, include_zero_ids=include_zero_ids)
    report.target_count = len(targets)
    if not targets:
        report.warnings.append(tr("report.locate_character_base_assets.text_b824fbee82"))
        return report

    # Bundle cache avoids opening bo_hair_f_00.unity3d four times for hair slots.
    bundle_cache: Dict[str, Tuple[bool, str, List[object], Dict[str, int], int]] = {}

    for resource in targets:
        target = PreciseBundleTargetReport(
            group=resource.group,
            slot_index=resource.slot_index,
            slot_name=resource.slot_name,
            item_id=resource.item_id,
            list_name=resource.list_name,
            name=resource.name,
            main_ab=resource.main_ab,
            main_data=resource.main_data,
        )
        report.targets.append(target)

        if not resource.main_ab:
            target.status = "missing_main_ab"
            target.note = tr("report.export_precise_character_assets.text_ceb5c2c405")
            continue
        if not resource.main_data or resource.main_data.lower() == "p_dummy":
            target.status = "dummy" if resource.main_data.lower() == "p_dummy" else "missing_main_data"
            target.note = resource.note or tr("report.locate_character_base_assets.text_aed48be392")
            continue

        bundle_path = resolve_main_ab_path(root, resource.main_ab, profile)
        target.bundle_path = str(bundle_path) if bundle_path else ""
        target.bundle_exists = bool(bundle_path and bundle_path.is_file())
        if not target.bundle_exists:
            target.status = "bundle_missing"
            target.note = tr("report.export_precise_character_assets.text_1193bfddbd", value1=resource.main_ab)
            continue
        report.bundle_found_count += 1

        if not available:
            target.status = "unitypy_missing"
            target.note = status_text
            continue

        cache_key = str(Path(bundle_path).resolve()).lower()
        if cache_key not in bundle_cache:
            bundle_cache[cache_key] = _load_bundle_objects(bundle_path, max_objects=max_objects_per_bundle)
        ok, error, objects, type_counts, object_count = bundle_cache[cache_key]
        target.object_count = object_count
        target.type_counts = dict(type_counts)
        if not ok:
            target.status = "bundle_read_failed"
            target.note = error
            target.warnings.append(error)
            continue
        target.bundle_readable = True
        report.bundle_read_count += 1

        exact, related, scanned = _match_objects_for_main_data(
            objects,
            resource.main_data,
            max_related=max_related_per_target,
        )
        target.scanned_object_count = scanned
        target.exact_objects = exact
        target.related_objects = related
        if exact:
            target.status = "matched"
            target.note = tr("report.locate_character_base_assets.text_e604cb2ce8", value1=len(exact), value2=len(related))
        elif related:
            target.status = "related_only"
            target.note = tr("report.locate_character_base_assets.text_f0933961bb", value1=len(related))
        else:
            target.status = "object_missing"
            target.note = tr("report.locate_character_base_assets.text_8c9b65657f")
        report.exact_match_count += len(exact)
        report.related_object_count += len(related)

    return report


def resolve_main_ab_path(game_root: str | Path, main_ab: str, profile: KoiGameProfile | None = None) -> Optional[Path]:
    """Resolve a ChaListData MainAB value into a local AssetBundle path."""

    root = Path(game_root)
    original_raw = str(main_ab or "").replace("\\", "/").strip()
    raw_path = Path(original_raw)
    if raw_path.is_absolute():
        return raw_path
    raw = original_raw.lstrip("/")
    if not raw:
        return None
    profile = profile or get_game_profile("kk")
    candidates: List[Path] = []

    def add(path: Path) -> None:
        if path not in candidates:
            candidates.append(path)

    raw_path = Path(raw)
    add(root / raw_path)
    if not raw.lower().startswith("abdata/"):
        add(root / "abdata" / raw_path)
        # ChaListData often stores chara/foo.unity3d; profile.chara_root is abdata/chara.
        if not raw.lower().startswith("chara/") and "chara" not in raw.lower().split("/")[:1]:
            add(profile.chara_root_path(root) / raw_path)
    else:
        add(root / raw_path)

    # Some exports omit the extension; keep cautious fallbacks.
    expanded: List[Path] = []
    for path in candidates:
        expanded.append(path)
        if path.suffix == "":
            expanded.append(path.with_suffix(".unity3d"))
            expanded.append(path.with_suffix(".assetbundle"))
    for path in expanded:
        if path.is_file():
            return path
    return expanded[0] if expanded else None


def _iter_resource_targets(mapping: CharacterResourceResolveReport, *, include_zero_ids: bool) -> List[ResolvedKoiResource]:
    out: List[ResolvedKoiResource] = []
    seen: set[Tuple[str, int, str, str, str]] = set()
    for item in list(mapping.hair) + list(mapping.clothes):
        if not include_zero_ids and int(item.item_id) == 0:
            continue
        if item.status not in {"resolved", "dummy"}:
            continue
        if not item.main_ab:
            continue
        key = (item.group, item.slot_index, item.main_ab.lower(), item.main_data.lower(), item.list_name.lower())
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def _load_bundle_objects(bundle_path: Path, *, max_objects: int) -> Tuple[bool, str, List[object], Dict[str, int], int]:
    try:
        import UnityPy  # type: ignore
    except Exception as exc:  # pragma: no cover - guarded by unitypy_status
        return False, tr("report.unitypy_status.text_ab49a1b83e", value1=exc), [], {}, 0

    try:
        env = UnityPy.load(str(bundle_path))
        objects = list(getattr(env, "objects", []))
    except Exception as exc:
        return False, tr("report.load_bundle_objects.text_275cc0ee85", value1=exc), [], {}, 0

    type_counts: Dict[str, int] = {}
    for obj in objects:
        type_name = _safe_type_name(obj)
        type_counts[type_name] = type_counts.get(type_name, 0) + 1
    object_count = len(objects)
    if max_objects > 0 and len(objects) > max_objects:
        objects = objects[:max_objects]
    return True, "", objects, type_counts, object_count


def _match_objects_for_main_data(
    objects: Sequence[object],
    main_data: str,
    *,
    max_related: int,
) -> Tuple[List[PreciseUnityObject], List[PreciseUnityObject], int]:
    exact: List[PreciseUnityObject] = []
    related: List[PreciseUnityObject] = []
    main_norm = _norm_name(main_data)
    tokens = _name_tokens(main_data)
    scanned = 0

    for obj in objects:
        type_name = _safe_type_name(obj)
        if type_name not in _INTERESTING_TYPES:
            continue
        scanned += 1
        summary = _summarize_precise_object(obj, match_kind="candidate")
        name_norm = _norm_name(summary.name)
        if main_norm and name_norm == main_norm:
            summary.match_kind = "exact"
            exact.append(summary)
            continue
        if len(related) < max_related and _looks_related(summary.name, type_name, main_norm, tokens):
            summary.match_kind = "related"
            related.append(summary)

    # If exact GameObject exists but no related objects were found, retain nearby
    # render-ish objects by type as a fallback so the report still shows what the
    # bundle contains for manual inspection.
    if exact and not related and max_related:
        for obj in objects:
            type_name = _safe_type_name(obj)
            if type_name in _RELATED_TYPES:
                related.append(_summarize_precise_object(obj, match_kind="same_bundle"))
                if len(related) >= max_related:
                    break
    return exact, related, scanned


def _summarize_precise_object(obj, *, match_kind: str) -> PreciseUnityObject:
    type_name = _safe_type_name(obj)
    path_id = ""
    try:
        path_id = str(obj.path_id)
    except Exception:
        pass
    item = PreciseUnityObject(type_name=type_name, path_id=path_id, match_kind=match_kind)
    try:
        data = obj.read()
        item.name = _safe_obj_name(data)
        if type_name == "Mesh":
            item.vertex_count, item.triangle_count = _mesh_stats(data)
        elif type_name in {"Texture2D", "Sprite"}:
            for w_attr, h_attr in (("m_Width", "m_Height"), ("width", "height")):
                try:
                    w = int(getattr(data, w_attr, 0) or 0)
                    h = int(getattr(data, h_attr, 0) or 0)
                    if w or h:
                        item.width, item.height = w, h
                        break
                except Exception:
                    pass
        elif type_name == "Material":
            try:
                saved = getattr(data, "m_SavedProperties", None)
                tex_envs = getattr(saved, "m_TexEnvs", None) if saved else None
                item.material_count = len(tex_envs or [])
            except Exception:
                pass
    except Exception as exc:
        item.readable = False
        item.error = str(exc)
    return item


def _norm_name(value: str) -> str:
    return re.sub(r"[^a-z0-9_]+", "", str(value or "").lower())


def _name_tokens(value: str) -> set[str]:
    text = str(value or "").lower()
    chunks = re.split(r"[^a-z0-9]+", text)
    tokens: set[str] = set()
    for chunk in chunks:
        if len(chunk) >= 2:
            tokens.add(chunk)
    # p_cf_hair_f_06 should also match cf_hair_f_06 and hair_f_06-ish names.
    norm = _norm_name(value)
    for prefix in ("p_", "o_", "cf_", "cm_"):
        if norm.startswith(prefix):
            tokens.add(norm[len(prefix):])
    if norm:
        tokens.add(norm)
    return tokens


def _looks_related(name: str, type_name: str, main_norm: str, tokens: set[str]) -> bool:
    if not name:
        return False
    if type_name not in _RELATED_TYPES and type_name not in _EXACT_TYPES:
        return False
    norm = _norm_name(name)
    if not norm:
        return False
    if main_norm and (norm in main_norm or main_norm in norm):
        return True
    for token in tokens:
        token_norm = _norm_name(token)
        if len(token_norm) >= 4 and token_norm in norm:
            return True
    return False


def precise_bundle_locate_report_to_json(report: PreciseBundleLocateReport) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2)


def precise_bundle_locate_report_to_text(report: PreciseBundleLocateReport) -> str:
    lines: List[str] = []
    lines.append(tr("report.precise_bundle_locate_report_to_text.text_d4e8f7581a"))
    lines.append("")
    lines.append(tr("report.character_preview_assembly_report_to_text.text_4a814c192b", value1=report.card_path))
    lines.append(tr("report.character_preview_assembly_report_to_text.text_3b2a54b6b3", value1=report.game_title, value2=report.game))
    lines.append(tr("report.precise_asset_export_report_to_text.text_56fb267e7c", value1=report.game_root))
    lines.append(tr("report.precise_bundle_locate_report_to_text.text_af546c7be8", value1=report.mapping_source or tr("report.precise_bundle_locate_report_to_text.text_f1b46a8c5d")))
    lines.append(f"UnityPy：{tr("report.material_preview_report_to_text.text_e91365cf9e") if report.unitypy_available else tr("report.material_preview_report_to_text.text_beff4a1cd1")}")
    if report.unitypy_error:
        lines.append(tr("report.precise_asset_export_report_to_text.text_c37212de60", value1=report.unitypy_error))
    lines.append(
        tr("report.precise_bundle_locate_report_to_text.text_661b6286f3", value1=report.target_count, value2=report.bundle_found_count, value3=report.bundle_read_count, value4=report.exact_match_count, value5=report.related_object_count)
    )
    lines.append("")

    for target in report.targets:
        lines.append(f"## {target.slot_name} / ID {target.item_id}")
        lines.append(tr("report.precise_asset_export_report_to_text.text_b1f0a703e1", value1=target.status))
        if target.list_name:
            lines.append(f"- List：{target.list_name}")
        if target.name:
            lines.append(f"- Name：{target.name}")
        lines.append(f"- MainAB：{target.main_ab or tr("report.precise_asset_export_report_to_text.text_72077749f7")}")
        lines.append(f"- MainData：{target.main_data or tr("report.precise_asset_export_report_to_text.text_72077749f7")}")
        if target.bundle_path:
            lines.append(f"- Bundle：{target.bundle_path}")
        lines.append(tr("report.precise_bundle_locate_report_to_text.text_8d9caf5713", value1=tr("report.scene_info_to_text.text_30160a21b9") if target.bundle_exists else tr("report.scene_info_to_text.text_8bf5c10ad9")))
        if target.object_count:
            lines.append(tr("report.precise_bundle_locate_report_to_text.text_59bfe49bbe", value1=target.object_count, value2=target.scanned_object_count))
        if target.note:
            lines.append(tr("report.character_preview_assembly_report_to_text.text_3833cc1e5e", value1=target.note))
        if target.exact_objects:
            lines.append(tr("report.precise_bundle_locate_report_to_text.text_ef2aa643aa"))
            for obj in target.exact_objects[:20]:
                lines.append("  " + _object_text_line(obj))
        if target.related_objects:
            lines.append(tr("report.precise_bundle_locate_report_to_text.text_f86aa51b29"))
            for obj in target.related_objects[:30]:
                lines.append("  " + _object_text_line(obj))
        if target.warnings:
            for warning in target.warnings[:10]:
                lines.append(tr("report.precise_asset_export_report_to_text.text_546cdaa73e", value1=warning))
        lines.append("")

    if report.warnings:
        lines.append(tr("report.precise_asset_export_report_to_text.text_de1eeaef92"))
        for warning in report.warnings[:80]:
            lines.append(f"- {warning}")
    return "\n".join(lines)


def _object_text_line(obj: PreciseUnityObject) -> str:
    extra: List[str] = []
    if obj.path_id:
        extra.append(f"path_id={obj.path_id}")
    if obj.vertex_count:
        extra.append(f"vertices={obj.vertex_count}")
    if obj.triangle_count:
        extra.append(f"triangles={obj.triangle_count}")
    if obj.width or obj.height:
        extra.append(f"{obj.width}×{obj.height}")
    if obj.material_count:
        extra.append(f"materials={obj.material_count}")
    if not obj.readable and obj.error:
        extra.append(f"error={obj.error}")
    suffix = f" ({', '.join(extra)})" if extra else ""
    return f"- {obj.type_name}: {obj.name or '<unnamed>'}{suffix}"


def save_precise_bundle_locate_report(report: PreciseBundleLocateReport, target: str | Path) -> None:
    path = Path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix.lower() == ".json":
        path.write_text(precise_bundle_locate_report_to_json(report), encoding="utf-8")
    else:
        path.write_text(precise_bundle_locate_report_to_text(report), encoding="utf-8")
