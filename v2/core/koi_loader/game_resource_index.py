from __future__ import annotations

import json
import os
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Sequence, Tuple

from app.i18n import tr

from .asset_exporter import _save_mesh_obj, _safe_filename, _unique_path
from .unity_asset_reader import _load_unity_env_from_bytes, _mesh_stats, _safe_obj_name, _safe_type_name, unitypy_status

GAME_ASSET_EXTS = {
    ".unity3d",
    ".bundle",
    ".assetbundle",
    ".assets",
    ".resS",
    ".resource",
    ".sharedassets",
    ".png",
    ".jpg",
    ".jpeg",
    ".tga",
    ".tex",
}

BUNDLE_EXTS = {".unity3d", ".bundle", ".assetbundle", ".assets", ".sharedassets"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".tga", ".tex"}

CATEGORY_BODY = "body"
CATEGORY_HEAD_FACE = "head_face"
CATEGORY_EYES = "eyes"
CATEGORY_HAIR = "hair"
CATEGORY_CLOTHING = "clothing"
CATEGORY_FOOTWEAR = "footwear"
CATEGORY_ACCESSORY = "accessory"
CATEGORY_MATERIAL = "material"
CATEGORY_TEXTURE = "texture"
CATEGORY_UNKNOWN = "unknown"

CATEGORY_LABEL_KEYS = {
    CATEGORY_BODY: "report.game_category.body",
    CATEGORY_HEAD_FACE: "report.game_category.head_face",
    CATEGORY_EYES: "report.game_category.eyes",
    CATEGORY_HAIR: "report.game_category.hair",
    CATEGORY_CLOTHING: "report.game_category.clothing",
    CATEGORY_FOOTWEAR: "report.game_category.footwear",
    CATEGORY_ACCESSORY: "report.game_category.accessory",
    CATEGORY_MATERIAL: "report.game_category.material",
    CATEGORY_TEXTURE: "report.game_category.texture",
    CATEGORY_UNKNOWN: "report.game_category.unknown",
}

# i18n: exclude-start - legacy cache category values and canonical generated file names
_LEGACY_CATEGORY_IDS = {
    "身体": CATEGORY_BODY,
    "头部/脸": CATEGORY_HEAD_FACE,
    "眼睛": CATEGORY_EYES,
    "头发": CATEGORY_HAIR,
    "服装": CATEGORY_CLOTHING,
    "鞋袜": CATEGORY_FOOTWEAR,
    "饰品": CATEGORY_ACCESSORY,
    "材质": CATEGORY_MATERIAL,
    "贴图": CATEGORY_TEXTURE,
    "未知": CATEGORY_UNKNOWN,
}
_CATEGORY_FILE_NAMES = {code: name for name, code in _LEGACY_CATEGORY_IDS.items()}
# i18n: exclude-end


def normalize_game_category(value: object) -> str:
    text = str(value or CATEGORY_UNKNOWN)
    return _LEGACY_CATEGORY_IDS.get(text, text)


def game_category_label(value: object) -> str:
    code = normalize_game_category(value)
    key = CATEGORY_LABEL_KEYS.get(code)
    return tr(key) if key else code


# i18n: exclude-start - multilingual game asset path signatures used for classification
CATEGORY_HINTS: Dict[str, Sequence[str]] = {
    CATEGORY_BODY: ("body", "cf_body", "cm_body", "n_body", "skin", "torso", "bodytop", "bodybot", "身体", "胴"),
    CATEGORY_HEAD_FACE: ("head", "face", "cf_head", "cm_head", "kao", "faceline", "顔", "脸", "頭", "头"),
    CATEGORY_EYES: ("eye", "eyes", "hitomi", "pupil", "eyeline", "eyehi", "眼"),
    CATEGORY_HAIR: ("hair", "kami", "front", "backhair", "sidehair", "髪", "发"),
    CATEGORY_CLOTHING: ("cloth", "clothes", "tops", "top", "bottom", "skirt", "pants", "bra", "shorts", "dress", "costume", "服", "衣"),
    CATEGORY_FOOTWEAR: ("shoe", "shoes", "socks", "stocking", "boot", "legwear", "靴", "袜"),
    CATEGORY_ACCESSORY: ("accessory", "accessories", "acc", "acs", "ribbon", "hat", "glasses", "饰", "飾"),
    CATEGORY_MATERIAL: ("mat", "material", "shader", "mtoon", "材质"),
    CATEGORY_TEXTURE: ("tex", "texture", "diffuse", "albedo", "maintex", "normal", "mask", "贴图"),
}
# i18n: exclude-end

PREVIEW_CATEGORY_ORDER = (CATEGORY_BODY, CATEGORY_HEAD_FACE, CATEGORY_EYES, CATEGORY_HAIR, CATEGORY_CLOTHING, CATEGORY_FOOTWEAR, CATEGORY_ACCESSORY)


@dataclass
class GameBaseAssetObject:
    category: str
    object_type: str
    name: str = ""
    path_id: str = ""
    bundle_path: str = ""
    bundle_relative_path: str = ""
    score: int = 0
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
class GameBaseBundleCandidate:
    path: str
    relative_path: str = ""
    file_size: int = 0
    score: int = 0
    categories: List[str] = field(default_factory=list)
    reason: str = ""
    analyzed: bool = False
    skipped: bool = False
    skip_reason: str = ""
    object_count: int = 0
    type_counts: Dict[str, int] = field(default_factory=dict)
    objects: List[GameBaseAssetObject] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class GameBaseResourceLibrary:
    game: str
    root: str
    cache_path: str = ""
    created_at: float = 0.0
    unitypy_available: bool = False
    unitypy_status: str = ""
    deep_unity: bool = False
    scanned_files: int = 0
    candidate_bundle_count: int = 0
    analyzed_bundle_count: int = 0
    skipped_bundle_count: int = 0
    image_file_count: int = 0
    material_hint_count: int = 0
    mesh_object_count: int = 0
    texture_object_count: int = 0
    material_object_count: int = 0
    sprite_object_count: int = 0
    bundles: List[GameBaseBundleCandidate] = field(default_factory=list)
    image_candidates: List[str] = field(default_factory=list)
    category_counts: Dict[str, int] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)

    @property
    def candidate_count(self) -> int:
        return len(self.bundles) + len(self.image_candidates)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class GameBasePreviewExportItem:
    category: str
    object_type: str
    name: str
    path_id: str
    source_bundle: str
    output_path: str = ""
    vertex_count: int = 0
    triangle_count: int = 0
    ok: bool = True
    error: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class GameBasePreviewExportReport:
    game: str
    root: str
    output_dir: str
    unitypy_available: bool = False
    unitypy_status: str = ""
    exported_count: int = 0
    failed_count: int = 0
    skipped_count: int = 0
    items: List[GameBasePreviewExportItem] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def default_game_resource_cache_path(game: str = "kk") -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    if base:
        root = Path(base) / "OnionProtocol" / "cache"
    else:
        root = Path.home() / ".cache" / "OnionProtocol"
    root.mkdir(parents=True, exist_ok=True)
    safe_game = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(game or "kk").lower())
    return root / f"koi_game_base_resources_{safe_game}.json"


def _path_categories(text: str) -> Tuple[int, List[str], str]:
    lower = str(text or "").replace("\\", "/").lower()
    score = 0
    categories: list[str] = []
    hits: list[str] = []
    for category, hints in CATEGORY_HINTS.items():
        cat_score = 0
        for hint in hints:
            if hint.lower() in lower:
                cat_score += 10
                hits.append(hint)
        if cat_score:
            categories.append(category)
            score += cat_score
    if "abdata" in lower:
        score += 5
    if "chara" in lower or "custom" in lower or "character" in lower:
        score += 4
    if "list" in lower:
        score += 2
    return score, categories, ", ".join(sorted(set(hits)))


def _looks_like_bundle(path: Path) -> bool:
    suffix = path.suffix.lower()
    lower = path.as_posix().lower()
    if suffix in BUNDLE_EXTS:
        return True
    if suffix in IMAGE_EXTS:
        return False
    if suffix and suffix not in GAME_ASSET_EXTS:
        return False
    # KK/KKS resources often include extensionless Unity bundles under abdata.
    if not suffix and any(key in lower for key in ("abdata/", "chara/", "custom/", "studio/", "map/", "list/")):
        return True
    return False


def _bundle_candidate(path: Path, root: Path) -> GameBaseBundleCandidate:
    try:
        rel = str(path.relative_to(root))
    except Exception:
        rel = path.name
    try:
        size = path.stat().st_size
    except Exception:
        size = 0
    score, cats, reason = _path_categories(rel)
    return GameBaseBundleCandidate(path=str(path), relative_path=rel, file_size=size, score=score, categories=cats, reason=reason)


def _object_category(type_name: str, name: str, bundle_rel: str) -> tuple[str, int]:
    text = f"{bundle_rel}/{name}/{type_name}"
    score, categories, _ = _path_categories(text)
    if type_name in {"Texture2D", "Sprite"} and CATEGORY_TEXTURE not in categories:
        categories.append(CATEGORY_TEXTURE)
        score += 5
    if type_name == "Material" and CATEGORY_MATERIAL not in categories:
        categories.append(CATEGORY_MATERIAL)
        score += 5
    if type_name in {"Mesh", "SkinnedMeshRenderer", "MeshRenderer"} and not categories:
        categories.append(CATEGORY_UNKNOWN)
    if not categories:
        return CATEGORY_UNKNOWN, score
    # Prefer visual body-part categories over generic texture/material when possible.
    for category in PREVIEW_CATEGORY_ORDER:
        if category in categories:
            return category, score
    return categories[0], score


def _readable_object_summary(obj, bundle: GameBaseBundleCandidate) -> GameBaseAssetObject:
    type_name = _safe_type_name(obj)
    path_id = ""
    try:
        path_id = str(obj.path_id)
    except Exception:
        pass
    item = GameBaseAssetObject(
        category=CATEGORY_UNKNOWN,
        object_type=type_name,
        path_id=path_id,
        bundle_path=bundle.path,
        bundle_relative_path=bundle.relative_path,
    )
    try:
        data = obj.read()
        item.name = _safe_obj_name(data)
        item.category, item.score = _object_category(type_name, item.name, bundle.relative_path)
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
        item.category, item.score = _object_category(type_name, "", bundle.relative_path)
    return item


def _load_unity_env_from_path(path: Path):
    import UnityPy  # type: ignore
    try:
        return UnityPy.load(str(path))
    except Exception:
        raw = path.read_bytes()
        return _load_unity_env_from_bytes(raw)


def scan_game_resource_library(
    game_root: str | Path,
    *,
    game: str = "kk",
    deep_unity: bool = True,
    max_files: int = 30000,
    max_bundles: int = 120,
    max_bundle_size_mb: int = 256,
    max_objects_per_bundle: int = 220,
) -> GameBaseResourceLibrary:
    root = Path(game_root or "")
    available, status = unitypy_status()
    index = GameBaseResourceLibrary(
        game=str(game or "kk"),
        root=str(root),
        created_at=time.time(),
        unitypy_available=available,
        unitypy_status=status,
        deep_unity=bool(deep_unity),
    )
    if not root.exists() or not root.is_dir():
        index.warnings.append(tr("report.scan_game_base_resources.text_75693bafae", value1=root))
        return index

    bundle_candidates: list[GameBaseBundleCandidate] = []
    max_bytes = max_bundle_size_mb * 1024 * 1024
    try:
        for path in root.rglob("*"):
            if index.scanned_files >= max_files:
                index.warnings.append(tr("report.scan_game_base_resources.text_031ed58202", value1=max_files))
                break
            if not path.is_file():
                continue
            suffix = path.suffix.lower()
            index.scanned_files += 1
            if suffix in IMAGE_EXTS:
                score, cats, _ = _path_categories(path.as_posix())
                if score >= 6 or any(k in path.as_posix().lower() for k in ("tex", "body", "face", "eye", "skin")):
                    try:
                        rel = str(path.relative_to(root))
                    except Exception:
                        rel = path.name
                    index.image_candidates.append(rel)
                    index.image_file_count += 1
                continue
            if not _looks_like_bundle(path):
                continue
            cand = _bundle_candidate(path, root)
            # Keep broad bundle candidates, but prioritize chara/custom/list-ish paths.
            if cand.score <= 0 and "abdata" not in cand.relative_path.replace("\\", "/").lower():
                continue
            bundle_candidates.append(cand)
    except Exception as exc:
        index.warnings.append(tr("report.scan_game_resource_library.text_464f507708", value1=exc))

    bundle_candidates.sort(key=lambda c: (-c.score, c.file_size, c.relative_path))
    index.bundles = bundle_candidates[:max_bundles]
    index.candidate_bundle_count = len(bundle_candidates)
    if len(bundle_candidates) > max_bundles:
        index.warnings.append(tr("report.scan_game_resource_library.text_09a88216a1", value1=len(bundle_candidates), value2=max_bundles))

    if not deep_unity:
        _finalize_index_counts(index)
        return index
    if not available:
        index.warnings.append(status)
        _finalize_index_counts(index)
        return index

    for bundle in index.bundles:
        if bundle.file_size > max_bytes:
            bundle.skipped = True
            bundle.skip_reason = tr("report.inspect_zipmod_unity_assets.text_bf250798f7", value1=bundle.file_size / 1024 / 1024, value2=max_bundle_size_mb)
            index.skipped_bundle_count += 1
            continue
        try:
            env = _load_unity_env_from_path(Path(bundle.path))
            objects = list(getattr(env, "objects", []))
            bundle.object_count = len(objects)
            read_count = 0
            for obj in objects:
                type_name = _safe_type_name(obj)
                bundle.type_counts[type_name] = bundle.type_counts.get(type_name, 0) + 1
                if type_name not in {"Mesh", "SkinnedMeshRenderer", "MeshRenderer", "Texture2D", "Sprite", "Material", "GameObject"}:
                    continue
                if read_count >= max_objects_per_bundle:
                    continue
                item = _readable_object_summary(obj, bundle)
                bundle.objects.append(item)
                read_count += 1
                index.category_counts[item.category] = index.category_counts.get(item.category, 0) + 1
                if type_name == "Mesh":
                    index.mesh_object_count += 1
                elif type_name in {"Texture2D", "Sprite"}:
                    index.texture_object_count += 1
                    if type_name == "Sprite":
                        index.sprite_object_count += 1
                elif type_name == "Material":
                    index.material_object_count += 1
            bundle.analyzed = True
            index.analyzed_bundle_count += 1
        except Exception as exc:
            bundle.skipped = True
            bundle.skip_reason = tr("report.export_zipmod_unity_previews.text_e2ae8e4e14", value1=exc)
            index.skipped_bundle_count += 1
    _finalize_index_counts(index)
    return index


def _finalize_index_counts(index: GameBaseResourceLibrary) -> None:
    if not index.category_counts:
        counts: dict[str, int] = {}
        for bundle in index.bundles:
            for cat in bundle.categories:
                counts[cat] = counts.get(cat, 0) + 1
        index.category_counts = counts
    # Keep output size tame.
    del index.image_candidates[220:]
    for bundle in index.bundles:
        bundle.objects.sort(key=lambda o: (-o.score, o.category, o.object_type, o.name or o.path_id))
        del bundle.objects[160:]
    if not index.bundles and not index.image_candidates:
        index.warnings.append(tr("report.finalize_index_counts.text_00ed3c6fff"))


def save_game_resource_library(path: str | Path, index: GameBaseResourceLibrary) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    data = index.to_dict()
    data["cache_path"] = str(target)
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def load_game_resource_library(path: str | Path) -> GameBaseResourceLibrary:
    target = Path(path)
    data = json.loads(target.read_text(encoding="utf-8"))
    bundles = []
    for b in data.get("bundles") or []:
        objects = []
        for raw_object in b.get("objects") or []:
            raw_object = dict(raw_object)
            raw_object["category"] = normalize_game_category(raw_object.get("category"))
            objects.append(GameBaseAssetObject(**raw_object))
        b = dict(b)
        b["categories"] = [normalize_game_category(value) for value in b.get("categories") or []]
        b["objects"] = objects
        bundles.append(GameBaseBundleCandidate(**b))
    data = dict(data)
    data["bundles"] = bundles
    data["category_counts"] = {
        normalize_game_category(key): int(value)
        for key, value in dict(data.get("category_counts") or {}).items()
    }
    return GameBaseResourceLibrary(**data)


def game_resource_library_to_text(index: GameBaseResourceLibrary) -> str:
    lines = [
        tr("report.game_resource_library_to_text.text_a6038756d3"),
        tr("report.character_smart_preview_report_to_text.text_7500f8aa9d", value1=index.game.upper()),
        tr("report.base_resource_index_to_text.text_a91318cc33", value1=index.root),
        f"UnityPy：{tr("report.material_preview_report_to_text.text_e91365cf9e") if index.unitypy_available else tr("report.material_preview_report_to_text.text_beff4a1cd1")} | {index.unitypy_status}",
        tr("report.game_resource_library_to_text.text_27dae3ff92", value1=index.scanned_files),
        tr("report.game_resource_library_to_text.text_0a75040832", value1=index.candidate_bundle_count),
        tr("report.game_resource_library_to_text.text_6952b19d42", value1=index.analyzed_bundle_count),
        tr("report.game_resource_library_to_text.text_de7a2919be", value1=index.skipped_bundle_count),
        tr("report.game_resource_library_to_text.text_1b42ae6e2a", value1=index.image_file_count),
        "",
        tr("report.game_resource_library_to_text.text_18e41cd346"),
        f"- Mesh：{index.mesh_object_count}",
        f"- Texture/Sprite：{index.texture_object_count}",
        f"- Material：{index.material_object_count}",
        "",
        tr("report.game_resource_library_to_text.text_071a74fba0"),
    ]
    if index.category_counts:
        for key, value in sorted(index.category_counts.items(), key=lambda item: (-item[1], item[0])):
            lines.append(f"- {game_category_label(key)}: {value}")
    else:
        lines.append(tr("report.game_resource_library_to_text.text_17a7627cfc"))
    lines.append("")
    if index.bundles:
        lines.append(tr("report.game_resource_library_to_text.text_e4a9ad82e7"))
        for b in index.bundles[:40]:
            state = tr("report.unity_asset_report_to_text.text_38d69c8d20") if b.analyzed else (tr("report.unity_asset_report_to_text.text_31a98593f1") if b.skipped else tr("report.game_resource_library_to_text.text_06c31e8d06"))
            cats = ",".join(game_category_label(value) for value in b.categories) if b.categories else "-"
            lines.append(tr("report.game_resource_library_to_text.text_0bf5d24d33", value1=b.relative_path, value2=state, value3=b.file_size / 1024 / 1024, value4=cats, value5=b.score))
            if b.skip_reason:
                lines.append(tr("report.game_resource_library_to_text.text_7c5e31de5f", value1=b.skip_reason))
            for obj in b.objects[:8]:
                extra = []
                if obj.vertex_count:
                    extra.append(f"v={obj.vertex_count}")
                if obj.triangle_count:
                    extra.append(f"t={obj.triangle_count}")
                if obj.width or obj.height:
                    extra.append(f"{obj.width}×{obj.height}")
                extra_text = " | " + " | ".join(extra) if extra else ""
                lines.append(f"  - {game_category_label(obj.category)} / {obj.object_type} / {obj.name or obj.path_id}{extra_text}")
            if len(b.objects) > 8:
                lines.append(tr("report.game_resource_library_to_text.text_eb68015917", value1=len(b.objects) - 8))
        if len(index.bundles) > 40:
            lines.append(tr("report.unity_asset_report_to_text.text_6fb60da31d", value1=len(index.bundles) - 40))
        lines.append("")
    if index.image_candidates:
        lines.append(tr("report.game_resource_library_to_text.text_9f64f9bedd"))
        for path in index.image_candidates[:40]:
            lines.append(f"- {path}")
        if len(index.image_candidates) > 40:
            lines.append(tr("report.game_resource_library_to_text.text_50d7ef03c5", value1=len(index.image_candidates) - 40))
        lines.append("")
    if index.warnings:
        lines.append(tr("report.character_smart_preview_report_to_text.text_3857afe0ca"))
        for warning in index.warnings[:80]:
            lines.append(f"- {warning}")
    return "\n".join(lines)


def _iter_mesh_candidates(index: GameBaseResourceLibrary, categories: Sequence[str] | None = None):
    wanted = set(categories or PREVIEW_CATEGORY_ORDER)
    for category in PREVIEW_CATEGORY_ORDER:
        if category not in wanted:
            continue
        for bundle in index.bundles:
            for obj in bundle.objects:
                if obj.object_type == "Mesh" and obj.category == category and obj.readable:
                    yield bundle, obj
    # Then any other mesh candidates.
    for bundle in index.bundles:
        for obj in bundle.objects:
            if obj.object_type == "Mesh" and obj.readable and obj.category not in wanted:
                yield bundle, obj


def export_game_base_preview_meshes(
    index: GameBaseResourceLibrary,
    output_dir: str | Path,
    *,
    max_meshes: int = 12,
    categories: Sequence[str] | None = None,
) -> GameBasePreviewExportReport:
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    available, status = unitypy_status()
    report = GameBasePreviewExportReport(
        game=index.game,
        root=index.root,
        output_dir=str(out),
        unitypy_available=available,
        unitypy_status=status,
    )
    if not available:
        report.warnings.append(status)
        return report
    emitted = 0
    seen: set[tuple[str, str]] = set()
    for bundle, obj_info in _iter_mesh_candidates(index, categories):
        if emitted >= max_meshes:
            report.warnings.append(tr("report.export_game_base_preview_meshes.text_c73d68f1d9", value1=max_meshes))
            break
        key = (bundle.path, obj_info.path_id)
        if key in seen:
            continue
        seen.add(key)
        item = GameBasePreviewExportItem(
            category=obj_info.category,
            object_type=obj_info.object_type,
            name=obj_info.name or obj_info.path_id or "Mesh",
            path_id=obj_info.path_id,
            source_bundle=bundle.path,
        )
        try:
            env = _load_unity_env_from_path(Path(bundle.path))
            matched = None
            for obj in getattr(env, "objects", []):
                try:
                    if str(obj.path_id) == str(obj_info.path_id):
                        matched = obj
                        break
                except Exception:
                    pass
            if matched is None:
                raise ValueError(tr("report.export_game_base_preview_meshes.text_c9c42b809a"))
            data = matched.read()
            category_file_name = _CATEGORY_FILE_NAMES.get(obj_info.category, obj_info.category)
            name = _safe_filename(f"{category_file_name}_{obj_info.name or obj_info.path_id}", "base_mesh")
            target = _unique_path(out / "game_base_meshes" / _safe_filename(category_file_name, "category"), name, ".obj")
            verts, tris = _save_mesh_obj(data, target)
            item.output_path = str(target)
            item.vertex_count = verts
            item.triangle_count = tris
            report.exported_count += 1
            emitted += 1
        except Exception as exc:
            item.ok = False
            item.error = str(exc)
            report.failed_count += 1
        report.items.append(item)
    if report.exported_count == 0 and not report.items:
        report.warnings.append(tr("report.export_game_base_preview_meshes.text_ef71ab2c1d"))
    return report


def game_base_preview_export_report_to_json(report: GameBasePreviewExportReport) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2)


def game_base_preview_export_report_to_text(report: GameBasePreviewExportReport) -> str:
    lines = [
        tr("report.game_base_preview_export_report_to_text.text_aa8af1e3aa"),
        tr("report.character_smart_preview_report_to_text.text_7500f8aa9d", value1=report.game.upper()),
        tr("report.base_resource_index_to_text.text_a91318cc33", value1=report.root),
        tr("report.character_auto_preview_report_to_text.text_4f432b2f12", value1=report.output_dir),
        f"UnityPy：{tr("report.material_preview_report_to_text.text_e91365cf9e") if report.unitypy_available else tr("report.material_preview_report_to_text.text_beff4a1cd1")} | {report.unitypy_status}",
        tr("report.game_base_preview_export_report_to_text.text_fb3e32ff04", value1=report.exported_count),
        tr("report.game_base_preview_export_report_to_text.text_2b8a32f100", value1=report.failed_count),
        "",
    ]
    if report.items:
        lines.append(tr("report.game_base_preview_export_report_to_text.text_7186ab7192"))
        for item in report.items[:80]:
            state = "OK" if item.ok else tr("report.assembly_report_to_text.text_c8b00ba32c", value1=item.error)
            lines.append(f"- {game_category_label(item.category)} / {item.name} | {state} | {item.output_path or item.source_bundle}")
        if len(report.items) > 80:
            lines.append(tr("report.character_smart_preview_report_to_text.text_d018e8db19", value1=len(report.items) - 80))
        lines.append("")
    if report.warnings:
        lines.append(tr("report.character_smart_preview_report_to_text.text_3857afe0ca"))
        for w in report.warnings:
            lines.append(f"- {w}")
    return "\n".join(lines)


def save_game_base_preview_export_report(path: str | Path, report: GameBasePreviewExportReport) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(game_base_preview_export_report_to_json(report), encoding="utf-8")
