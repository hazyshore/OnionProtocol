from __future__ import annotations

import json
import os
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Sequence, Tuple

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

CATEGORY_HINTS: Dict[str, Sequence[str]] = {
    "身体": ("body", "cf_body", "cm_body", "n_body", "skin", "torso", "bodytop", "bodybot", "身体", "胴"),
    "头部/脸": ("head", "face", "cf_head", "cm_head", "kao", "faceline", "顔", "脸", "頭", "头"),
    "眼睛": ("eye", "eyes", "hitomi", "pupil", "eyeline", "eyehi", "眼"),
    "头发": ("hair", "kami", "front", "backhair", "sidehair", "髪", "发"),
    "服装": ("cloth", "clothes", "tops", "top", "bottom", "skirt", "pants", "bra", "shorts", "dress", "costume", "服", "衣"),
    "鞋袜": ("shoe", "shoes", "socks", "stocking", "boot", "legwear", "靴", "袜"),
    "饰品": ("accessory", "accessories", "acc", "acs", "ribbon", "hat", "glasses", "饰", "飾"),
    "材质": ("mat", "material", "shader", "mtoon", "材质"),
    "贴图": ("tex", "texture", "diffuse", "albedo", "maintex", "normal", "mask", "贴图"),
}

PREVIEW_CATEGORY_ORDER = ("身体", "头部/脸", "眼睛", "头发", "服装", "鞋袜", "饰品")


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
    if type_name in {"Texture2D", "Sprite"} and "贴图" not in categories:
        categories.append("贴图")
        score += 5
    if type_name == "Material" and "材质" not in categories:
        categories.append("材质")
        score += 5
    if type_name in {"Mesh", "SkinnedMeshRenderer", "MeshRenderer"} and not categories:
        categories.append("未知")
    if not categories:
        return "未知", score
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
        category="未知",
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
        index.warnings.append(f"游戏根目录不存在或未配置：{root}")
        return index

    bundle_candidates: list[GameBaseBundleCandidate] = []
    max_bytes = max_bundle_size_mb * 1024 * 1024
    try:
        for path in root.rglob("*"):
            if index.scanned_files >= max_files:
                index.warnings.append(f"扫描达到上限 {max_files}，已停止。")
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
        index.warnings.append(f"扫描游戏资源路径失败：{exc}")

    bundle_candidates.sort(key=lambda c: (-c.score, c.file_size, c.relative_path))
    index.bundles = bundle_candidates[:max_bundles]
    index.candidate_bundle_count = len(bundle_candidates)
    if len(bundle_candidates) > max_bundles:
        index.warnings.append(f"候选资源包 {len(bundle_candidates)} 个，已优先分析前 {max_bundles} 个。")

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
            bundle.skip_reason = f"资源包过大，已跳过：{bundle.file_size / 1024 / 1024:.2f} MB > {max_bundle_size_mb} MB"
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
            bundle.skip_reason = f"Unity 资源读取失败：{exc}"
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
        index.warnings.append("没有找到明显的游戏本体资源候选。请确认已选择 KK/KKS 游戏根目录。")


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
        objects = [GameBaseAssetObject(**o) for o in b.get("objects") or []]
        b = dict(b)
        b["objects"] = objects
        bundles.append(GameBaseBundleCandidate(**b))
    data = dict(data)
    data["bundles"] = bundles
    return GameBaseResourceLibrary(**data)


def game_resource_library_to_text(index: GameBaseResourceLibrary) -> str:
    lines = [
        "游戏本体资源索引",
        f"游戏：{index.game.upper()}",
        f"根目录：{index.root}",
        f"UnityPy：{'可用' if index.unitypy_available else '不可用'} | {index.unitypy_status}",
        f"扫描文件：{index.scanned_files}",
        f"候选资源包：{index.candidate_bundle_count}",
        f"已分析资源包：{index.analyzed_bundle_count}",
        f"已跳过资源包：{index.skipped_bundle_count}",
        f"图片/贴图路径候选：{index.image_file_count}",
        "",
        "对象统计：",
        f"- Mesh：{index.mesh_object_count}",
        f"- Texture/Sprite：{index.texture_object_count}",
        f"- Material：{index.material_object_count}",
        "",
        "类别统计：",
    ]
    if index.category_counts:
        for key, value in sorted(index.category_counts.items(), key=lambda item: (-item[1], item[0])):
            lines.append(f"- {key}: {value}")
    else:
        lines.append("- 暂无类别统计")
    lines.append("")
    if index.bundles:
        lines.append("资源包候选：")
        for b in index.bundles[:40]:
            state = "已分析" if b.analyzed else ("跳过" if b.skipped else "路径候选")
            cats = ",".join(b.categories) if b.categories else "-"
            lines.append(f"- {b.relative_path} | {state} | {b.file_size / 1024 / 1024:.2f} MB | 类别={cats} | score={b.score}")
            if b.skip_reason:
                lines.append(f"  跳过原因：{b.skip_reason}")
            for obj in b.objects[:8]:
                extra = []
                if obj.vertex_count:
                    extra.append(f"v={obj.vertex_count}")
                if obj.triangle_count:
                    extra.append(f"t={obj.triangle_count}")
                if obj.width or obj.height:
                    extra.append(f"{obj.width}×{obj.height}")
                extra_text = " | " + " | ".join(extra) if extra else ""
                lines.append(f"  - {obj.category} / {obj.object_type} / {obj.name or obj.path_id}{extra_text}")
            if len(b.objects) > 8:
                lines.append(f"  ... 还有 {len(b.objects)-8} 个对象")
        if len(index.bundles) > 40:
            lines.append(f"... 还有 {len(index.bundles)-40} 个资源包未显示")
        lines.append("")
    if index.image_candidates:
        lines.append("贴图路径候选：")
        for path in index.image_candidates[:40]:
            lines.append(f"- {path}")
        if len(index.image_candidates) > 40:
            lines.append(f"... 还有 {len(index.image_candidates)-40} 个贴图候选")
        lines.append("")
    if index.warnings:
        lines.append("提示：")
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
            report.warnings.append(f"本体 Mesh 导出达到上限：{max_meshes}")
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
                raise ValueError("资源对象 path_id 未找到")
            data = matched.read()
            name = _safe_filename(f"{obj_info.category}_{obj_info.name or obj_info.path_id}", "base_mesh")
            target = _unique_path(out / "game_base_meshes" / _safe_filename(obj_info.category, "category"), name, ".obj")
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
        report.warnings.append("没有可导出的本体 Mesh 候选。可先重建索引，并确认 UnityPy 可用。")
    return report


def game_base_preview_export_report_to_json(report: GameBasePreviewExportReport) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2)


def game_base_preview_export_report_to_text(report: GameBasePreviewExportReport) -> str:
    lines = [
        "游戏本体 Mesh 预览导出报告",
        f"游戏：{report.game.upper()}",
        f"根目录：{report.root}",
        f"输出目录：{report.output_dir}",
        f"UnityPy：{'可用' if report.unitypy_available else '不可用'} | {report.unitypy_status}",
        f"导出成功：{report.exported_count}",
        f"导出失败：{report.failed_count}",
        "",
    ]
    if report.items:
        lines.append("导出条目：")
        for item in report.items[:80]:
            state = "OK" if item.ok else f"失败：{item.error}"
            lines.append(f"- {item.category} / {item.name} | {state} | {item.output_path or item.source_bundle}")
        if len(report.items) > 80:
            lines.append(f"... 还有 {len(report.items)-80} 项")
        lines.append("")
    if report.warnings:
        lines.append("提示：")
        for w in report.warnings:
            lines.append(f"- {w}")
    return "\n".join(lines)


def save_game_base_preview_export_report(path: str | Path, report: GameBasePreviewExportReport) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(game_base_preview_export_report_to_json(report), encoding="utf-8")
