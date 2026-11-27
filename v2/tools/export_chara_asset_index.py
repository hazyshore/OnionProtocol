from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

_DIST_RE = re.compile(r"^\d+$")


def _as_int(value: str | None, default: int = 0) -> int:
    try:
        return int(str(value or "").strip())
    except Exception:
        return default


def _container_parts(container: str) -> list[str]:
    return [part for part in str(container or "").replace("\\", "/").split("/") if part]


def _derive_package(parts: list[str]) -> tuple[str, str, str]:
    """Return ``(package_name, main_data_hint, prefab_name)`` from AssetStudio Container.

    Common shapes:
    - .../accessory/00/ao_arm_00/p_acs_foo.prefab
    - .../hair/00/bo_hair_b_00/p_cf_hair_b_01/p_cf_hair_b_01.prefab
    - .../base/p_cf_body_bone.prefab
    """

    prefab_name = ""
    if parts and parts[-1].lower().endswith(".prefab"):
        prefab_name = parts[-1][:-7]

    package = ""
    for index, part in enumerate(parts):
        if _DIST_RE.match(part) and index + 1 < len(parts):
            package = parts[index + 1]
    if not package and "chara" in [part.lower() for part in parts]:
        try:
            chara_index = [part.lower() for part in parts].index("chara")
            if chara_index + 2 < len(parts):
                package = parts[chara_index + 2]
        except Exception:
            pass
    if not package and prefab_name:
        package = prefab_name

    main_data_hint = prefab_name
    if package:
        for index, part in enumerate(parts):
            if part == package and index + 1 < len(parts):
                next_part = parts[index + 1]
                if not next_part.lower().endswith(".prefab"):
                    main_data_hint = next_part
                break

    return package, main_data_hint, prefab_name


def _asset_to_dict(asset: ET.Element) -> dict[str, Any]:
    type_node = asset.find("Type")
    type_name = (type_node.text or "").strip() if type_node is not None else ""
    type_id = type_node.get("id", "") if type_node is not None else ""
    container = asset.findtext("Container") or ""
    parts = _container_parts(container)
    package, main_data_hint, prefab_name = _derive_package(parts)
    return {
        "name": asset.findtext("Name") or "",
        "container": container,
        "package_name": package,
        "main_data_hint": main_data_hint,
        "prefab_name": prefab_name,
        "type": type_name,
        "type_id": type_id,
        "path_id": asset.findtext("PathID") or "",
        "source": asset.findtext("Source") or "",
        "size": _as_int(asset.findtext("Size")),
    }


def build_index(xml_path: Path) -> dict[str, Any]:
    root = ET.parse(xml_path).getroot()
    assets = [_asset_to_dict(asset) for asset in root.iter("Asset")]

    type_counts: Counter[str] = Counter()
    package_counts: Counter[str] = Counter()
    package_type_counts: dict[str, Counter[str]] = defaultdict(Counter)
    source_counts: Counter[str] = Counter()
    packages: dict[str, dict[str, Any]] = {}

    for asset in assets:
        package = asset["package_name"] or "unknown"
        type_name = asset["type"] or "Unknown"
        type_counts[type_name] += 1
        package_counts[package] += 1
        package_type_counts[package][type_name] += 1
        source_counts[asset["source"]] += 1
        package_item = packages.setdefault(
            package,
            {
                "package_name": package,
                "asset_count": 0,
                "type_counts": {},
                "prefabs": {},
                "assets": [],
            },
        )
        package_item["asset_count"] += 1
        prefab_key = asset["main_data_hint"] or asset["prefab_name"] or "unknown"
        prefab_item = package_item["prefabs"].setdefault(
            prefab_key,
            {
                "main_data_hint": prefab_key,
                "asset_count": 0,
                "type_counts": {},
                "assets": [],
            },
        )
        prefab_item["asset_count"] += 1
        prefab_item["assets"].append(asset)
        package_item["assets"].append(asset)

    for package, item in packages.items():
        item["type_counts"] = dict(sorted(package_type_counts[package].items()))
        for prefab in item["prefabs"].values():
            counts = Counter(asset["type"] or "Unknown" for asset in prefab["assets"])
            prefab["type_counts"] = dict(sorted(counts.items()))

    return {
        "schema": "onion-koi-chara-asset-index-v1",
        "source_xml": str(xml_path.resolve()),
        "assetstudio_filename": root.get("filename", ""),
        "assetstudio_created_at": root.get("createdAt", ""),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "asset_count": len(assets),
        "package_count": len(packages),
        "type_counts": dict(sorted(type_counts.items())),
        "source_counts": dict(source_counts.most_common()),
        "package_counts": dict(package_counts.most_common()),
        "packages": dict(sorted(packages.items())),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Convert AssetStudio chara assets.xml to a JSON index.")
    parser.add_argument("source", nargs="?", default="assets.xml", help="AssetStudio XML export path.")
    parser.add_argument("-o", "--output", default="chara_asset_index.json", help="Output JSON path.")
    args = parser.parse_args()

    source = Path(args.source)
    output = Path(args.output)
    data = build_index(source)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"wrote {output} | assets={data['asset_count']} "
        f"packages={data['package_count']} types={len(data['type_counts'])}"
    )


if __name__ == "__main__":
    main()
