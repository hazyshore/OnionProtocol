from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import msgpack  # type: ignore

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.koi_loader.chalist_parser import parse_chalist_file


def _jsonable(value: Any) -> Any:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, dict):
        return {str(_jsonable(k)): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _source_container(path: Path) -> str:
    stem = path.stem
    if "_" not in stem:
        return ""
    suffix = stem.rsplit("_", 1)[-1]
    return f"{suffix}.unity3d" if suffix.isdigit() else ""


def _load_root(path: Path) -> dict[str, Any]:
    obj = msgpack.unpackb(path.read_bytes(), raw=False, strict_map_key=False)
    return obj if isinstance(obj, dict) else {}


def build_index(source_dir: Path) -> dict[str, Any]:
    files = sorted(source_dir.glob("*.bytes"))
    lists: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    container_counts: Counter[str] = Counter()
    category_counts: Counter[str] = Counter()
    total_entries = 0
    entries_with_main_ab = 0
    entries_with_main_data = 0
    entries_with_thumb = 0

    for path in files:
        try:
            root = _load_root(path)
            parsed = parse_chalist_file(path)
            container = _source_container(path)
            container_counts[container or "unknown"] += 1
            category_counts[str(parsed.category_no)] += 1
            total_entries += len(parsed.entries)
            entries_with_main_ab += sum(1 for item in parsed.entries if item.main_ab)
            entries_with_main_data += sum(1 for item in parsed.entries if item.main_data)
            entries_with_thumb += sum(1 for item in parsed.entries if item.thumb_ab or item.thumb_tex)
            lists.append(
                {
                    "list_name": parsed.list_name,
                    "source_file": path.name,
                    "source_container": container,
                    "category_no": parsed.category_no,
                    "distribution_no": root.get("distributionNo", ""),
                    "file_path": root.get("filePath", ""),
                    "mark": root.get("mark", ""),
                    "lst_key": list(parsed.lst_key),
                    "entry_count": len(parsed.entries),
                    "warnings": list(parsed.warnings),
                    "entries": [item.to_dict() for item in parsed.entries],
                }
            )
        except Exception as exc:
            errors.append({"file": path.name, "error": str(exc)})

    return {
        "schema": "onion-koi-characustom-index-v1",
        "source_dir": str(source_dir.resolve()),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "file_count": len(files),
        "parsed_file_count": len(lists),
        "failed_file_count": len(errors),
        "entry_count": total_entries,
        "entries_with_main_ab": entries_with_main_ab,
        "entries_with_main_data": entries_with_main_data,
        "entries_with_thumb": entries_with_thumb,
        "container_counts": dict(sorted(container_counts.items())),
        "category_counts": dict(sorted(category_counts.items(), key=lambda item: int(item[0]) if item[0].isdigit() else 999999)),
        "errors": errors,
        "lists": lists,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Export unpacked KK/KKS characustom ChaListData to JSON.")
    parser.add_argument("source", nargs="?", default="characustom_Upack", help="Directory containing unpacked .bytes files.")
    parser.add_argument(
        "-o",
        "--output",
        default="characustom_Upack/characustom_full_index.json",
        help="Output JSON path.",
    )
    args = parser.parse_args()

    source = Path(args.source)
    output = Path(args.output)
    data = build_index(source)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(_jsonable(data), ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"wrote {output} | files={data['parsed_file_count']}/{data['file_count']} "
        f"entries={data['entry_count']} main_ab={data['entries_with_main_ab']} main_data={data['entries_with_main_data']}"
    )


if __name__ == "__main__":
    main()
