from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Tuple


_PATH_ID_SUFFIX_RE = re.compile(r"^(?P<name>.+?)\s+#(?P<path_id>-?\d+)$")
_TEXTURE_SUFFIXES = ("_t", "_n", "_md", "_mc", "_ml", "_line", "_m", "_s")


@dataclass
class CharaUpackAsset:
    asset_type: str
    name: str
    path: str
    path_id_hint: str = ""
    stem: str = ""
    extension: str = ""
    base_name: str = ""
    family_key: str = ""
    variant: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class CharaUpackFamily:
    family_key: str
    asset_count: int = 0
    type_counts: Dict[str, int] = field(default_factory=dict)
    variants: Dict[str, List[str]] = field(default_factory=dict)
    meshes: List[str] = field(default_factory=list)
    textures: List[str] = field(default_factory=list)
    mono_behaviours: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class CharaUpackIndex:
    schema: str = "onion-koi-chara-upack-index-v1"
    source_dir: str = ""
    generated_at: str = ""
    asset_count: int = 0
    type_counts: Dict[str, int] = field(default_factory=dict)
    path_id_hint_count: int = 0
    duplicate_base_name_count: int = 0
    family_count: int = 0
    assets: List[CharaUpackAsset] = field(default_factory=list)
    families: Dict[str, CharaUpackFamily] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "schema": self.schema,
            "source_dir": self.source_dir,
            "generated_at": self.generated_at,
            "asset_count": self.asset_count,
            "type_counts": dict(self.type_counts),
            "path_id_hint_count": self.path_id_hint_count,
            "duplicate_base_name_count": self.duplicate_base_name_count,
            "family_count": self.family_count,
            "assets": [asset.to_dict() for asset in self.assets],
            "families": {key: value.to_dict() for key, value in sorted(self.families.items())},
            "warnings": list(self.warnings),
        }


def build_chara_upack_index(path: str | Path) -> CharaUpackIndex:
    root = Path(path)
    report = CharaUpackIndex(
        source_dir=str(root),
        generated_at=datetime.now(timezone.utc).isoformat(),
    )
    if not root.exists():
        report.warnings.append(f"Directory does not exist: {root}")
        return report

    assets: List[CharaUpackAsset] = []
    for type_dir in sorted((item for item in root.iterdir() if item.is_dir()), key=lambda p: p.name.lower()):
        asset_type = type_dir.name
        for file_path in sorted(type_dir.rglob("*"), key=lambda p: str(p).lower()):
            if not file_path.is_file():
                continue
            assets.append(_asset_from_path(root, asset_type, file_path))

    report.assets = assets
    report.asset_count = len(assets)
    type_counts = Counter(asset.asset_type for asset in assets)
    report.type_counts = dict(sorted(type_counts.items()))
    report.path_id_hint_count = sum(1 for asset in assets if asset.path_id_hint)

    base_names = Counter((asset.asset_type, asset.base_name.lower()) for asset in assets if asset.base_name)
    report.duplicate_base_name_count = sum(1 for count in base_names.values() if count > 1)

    report.families = _build_families(assets)
    report.family_count = len(report.families)
    _attach_missing_bridge_warning(report)
    return report


def chara_upack_index_to_json(index: CharaUpackIndex) -> str:
    return json.dumps(index.to_dict(), ensure_ascii=False, indent=2)


def chara_upack_index_to_text(index: CharaUpackIndex) -> str:
    lines: List[str] = []
    lines.append("# Chara Upack Index")
    lines.append("")
    lines.append(f"Source: {index.source_dir}")
    lines.append(f"Assets: {index.asset_count}")
    lines.append("Types: " + ", ".join(f"{key}={value}" for key, value in sorted(index.type_counts.items())))
    lines.append(f"PathID filename hints: {index.path_id_hint_count}")
    lines.append(f"Duplicate base names: {index.duplicate_base_name_count}")
    lines.append(f"Texture/name families: {index.family_count}")
    if index.warnings:
        lines.append("")
        lines.append("Warnings:")
        for warning in index.warnings:
            lines.append(f"- {warning}")
    lines.append("")
    lines.append("## Preview Pipeline Notes")
    lines.append("- This index is built from exported Mesh/Texture2D/MonoBehaviour files.")
    lines.append("- It can provide local OBJ/PNG/JSON candidates and texture families.")
    lines.append("- It does not replace a Renderer/GameObject/Transform dump, because those objects are needed to bridge ChaClothesComponent renderer PathIDs to exact meshes.")
    lines.append("")
    lines.append("## Top Families")
    for family in _top_families(index.families.values(), limit=80):
        variant_text = ", ".join(f"{name}={len(paths)}" for name, paths in sorted(family.variants.items()))
        lines.append(
            f"- {family.family_key}: assets={family.asset_count}, "
            f"types={_format_counts(family.type_counts)}, variants={variant_text or '-'}"
        )
    return "\n".join(lines) + "\n"


def save_chara_upack_index(index: CharaUpackIndex, output: str | Path) -> Path:
    target = Path(output)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(chara_upack_index_to_json(index), encoding="utf-8")
    text_target = target.with_suffix(".md")
    text_target.write_text(chara_upack_index_to_text(index), encoding="utf-8")
    return target


def _asset_from_path(root: Path, asset_type: str, file_path: Path) -> CharaUpackAsset:
    stem, path_id_hint = _split_path_id_hint(file_path.stem)
    base_name, variant = _derive_base_and_variant(stem, asset_type)
    family_key = _derive_family_key(base_name, asset_type)
    return CharaUpackAsset(
        asset_type=asset_type,
        name=file_path.name,
        path=str(file_path.relative_to(root)),
        path_id_hint=path_id_hint,
        stem=stem,
        extension=file_path.suffix.lower(),
        base_name=base_name,
        family_key=family_key,
        variant=variant,
    )


def _split_path_id_hint(stem: str) -> Tuple[str, str]:
    match = _PATH_ID_SUFFIX_RE.match(stem)
    if not match:
        return stem, ""
    return match.group("name").strip(), match.group("path_id")


def _derive_base_and_variant(stem: str, asset_type: str) -> Tuple[str, str]:
    if asset_type.lower() != "texture2d":
        return stem, ""
    lower = stem.lower()
    for suffix in sorted(_TEXTURE_SUFFIXES, key=len, reverse=True):
        if lower.endswith(suffix):
            return stem[: -len(suffix)], suffix[1:]
    return stem, "base"


def _derive_family_key(base_name: str, asset_type: str) -> str:
    key = base_name.strip().lower()
    if key:
        return key
    return f"{asset_type.lower()}:unknown"


def _build_families(assets: Iterable[CharaUpackAsset]) -> Dict[str, CharaUpackFamily]:
    families: Dict[str, CharaUpackFamily] = {}
    for asset in assets:
        key = asset.family_key or asset.base_name.lower() or asset.stem.lower()
        family = families.setdefault(key, CharaUpackFamily(family_key=key))
        family.asset_count += 1
        family.type_counts[asset.asset_type] = family.type_counts.get(asset.asset_type, 0) + 1
        if asset.variant:
            family.variants.setdefault(asset.variant, []).append(asset.path)
        if asset.asset_type.lower() == "mesh":
            family.meshes.append(asset.path)
        elif asset.asset_type.lower() == "texture2d":
            family.textures.append(asset.path)
        elif asset.asset_type.lower() == "monobehaviour":
            family.mono_behaviours.append(asset.path)
    return families


def _attach_missing_bridge_warning(index: CharaUpackIndex) -> None:
    lower_types = {key.lower() for key in index.type_counts}
    missing = [name for name in ("gameobject", "transform", "skinnedmeshrenderer", "meshrenderer") if name not in lower_types]
    if missing:
        index.warnings.append(
            "Renderer bridge objects are not present in this export: "
            + ", ".join(missing)
            + ". Export them separately to map ChaClothesComponent PathIDs to exact Mesh/Material objects."
        )


def _top_families(families: Iterable[CharaUpackFamily], *, limit: int) -> List[CharaUpackFamily]:
    return sorted(
        families,
        key=lambda item: (
            -(item.type_counts.get("Mesh", 0) + item.type_counts.get("Texture2D", 0)),
            -item.asset_count,
            item.family_key,
        ),
    )[:limit]


def _format_counts(counts: Dict[str, int]) -> str:
    return ", ".join(f"{key}={value}" for key, value in sorted(counts.items())) or "-"
