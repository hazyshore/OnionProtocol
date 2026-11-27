from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _resource_stem(path: Path) -> str:
    suffix = "_preview_material_map"
    if path.stem.endswith(suffix):
        return path.stem[: -len(suffix)]
    return path.stem


def _resource_group(name: str) -> str:
    parts = name.split("_")
    if len(parts) >= 2:
        return "_".join(parts[:2])
    return parts[0] if parts else ""


def _int_value(data: dict[str, Any], key: str) -> int:
    try:
        return int(data.get(key) or 0)
    except (TypeError, ValueError):
        return 0


def _summarize_map(path: Path) -> dict[str, Any]:
    name = _resource_stem(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {
            "resource": name,
            "group": _resource_group(name),
            "map_file": str(path),
            "status": "invalid",
            "error": str(exc),
            "entry_count": 0,
            "high_confidence_count": 0,
            "medium_confidence_count": 0,
            "low_confidence_count": 0,
            "material_candidate_count": 0,
            "texture_candidate_count": 0,
            "warning_count": 0,
            "source_dir": "",
            "dump_dir": "",
            "has_dump": False,
        }

    entries = data.get("entries") or []
    entry_count = len(entries) if isinstance(entries, list) else _int_value(data, "entry_count")
    dump_dir = str(data.get("dump_dir") or "")
    return {
        "resource": name,
        "group": _resource_group(name),
        "map_file": str(path),
        "status": "ok" if entry_count > 0 else "empty",
        "entry_count": entry_count,
        "high_confidence_count": _int_value(data, "high_confidence_count"),
        "medium_confidence_count": _int_value(data, "medium_confidence_count"),
        "low_confidence_count": _int_value(data, "low_confidence_count"),
        "material_candidate_count": _int_value(data, "material_candidate_count"),
        "texture_candidate_count": _int_value(data, "texture_candidate_count"),
        "warning_count": len(data.get("warnings") or []),
        "source_dir": str(data.get("source_dir") or ""),
        "dump_dir": dump_dir,
        "has_dump": bool(dump_dir),
    }


def build_coverage_summary(root: str | Path) -> dict[str, Any]:
    root_path = Path(root)
    maps = sorted(root_path.glob("*_preview_material_map.json"))
    reports = sorted(root_path.glob("*_clothes_component_report_with_dump.json"))
    resources = [_summarize_map(path) for path in maps]
    status_counts = Counter(item["status"] for item in resources)
    group_counts = Counter(item["group"] for item in resources)
    group_entries: Counter[str] = Counter()
    for item in resources:
        group_entries[item["group"]] += int(item["entry_count"])

    return {
        "schema": "onion.preview_material_map.coverage.v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "root": str(root_path),
        "map_count": len(maps),
        "report_count": len(reports),
        "non_empty_map_count": status_counts.get("ok", 0),
        "empty_map_count": status_counts.get("empty", 0),
        "invalid_map_count": status_counts.get("invalid", 0),
        "total_entry_count": sum(int(item["entry_count"]) for item in resources),
        "total_high_confidence_count": sum(int(item["high_confidence_count"]) for item in resources),
        "total_medium_confidence_count": sum(int(item["medium_confidence_count"]) for item in resources),
        "total_low_confidence_count": sum(int(item["low_confidence_count"]) for item in resources),
        "groups": [
            {
                "group": group,
                "map_count": group_counts[group],
                "entry_count": group_entries[group],
            }
            for group in sorted(group_counts)
        ],
        "top_entry_maps": sorted(
            [
                {
                    "resource": item["resource"],
                    "entry_count": item["entry_count"],
                    "high_confidence_count": item["high_confidence_count"],
                    "medium_confidence_count": item["medium_confidence_count"],
                    "low_confidence_count": item["low_confidence_count"],
                }
                for item in resources
                if item["status"] == "ok"
            ],
            key=lambda item: int(item["entry_count"]),
            reverse=True,
        )[:30],
        "empty_maps": [item["resource"] for item in resources if item["status"] == "empty"],
        "invalid_maps": [
            {
                "resource": item["resource"],
                "map_file": item["map_file"],
                "error": item.get("error", ""),
            }
            for item in resources
            if item["status"] == "invalid"
        ],
        "resources": resources,
    }


def save_coverage_summary(summary: dict[str, Any], output: str | Path) -> Path:
    output_path = Path(output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return output_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Summarize OnionProtocol preview material-map coverage.")
    parser.add_argument(
        "root",
        nargs="?",
        default=str(PROJECT_ROOT / "material_map_json"),
        help="Directory containing *_preview_material_map.json files.",
    )
    parser.add_argument("-o", "--output", default="", help="Output coverage_summary.json path.")
    args = parser.parse_args(argv)

    root = Path(args.root)
    if not root.is_dir():
        parser.error(f"Material map directory does not exist: {root}")
    output = Path(args.output) if args.output else root / "coverage_summary.json"
    summary = build_coverage_summary(root)
    save_coverage_summary(summary, output)
    print(
        f"wrote {output} | maps={summary['map_count']} non_empty={summary['non_empty_map_count']} "
        f"empty={summary['empty_map_count']} invalid={summary['invalid_map_count']} "
        f"entries={summary['total_entry_count']}"
    )
    return 1 if summary["invalid_map_count"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
