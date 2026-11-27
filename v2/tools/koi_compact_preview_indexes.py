from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Compact generated preview material maps and renderer reports into "
            "single offline indexes. This does not parse Unity dump files."
        )
    )
    parser.add_argument(
        "root",
        nargs="?",
        default="material_map_json",
        help="Directory containing generated preview material maps.",
    )
    parser.add_argument(
        "--material-output",
        default="combined_preview_material_map.json",
        help="Combined material-map filename. Must keep the *_preview_material_map.json suffix.",
    )
    parser.add_argument(
        "--renderer-output",
        default="combined_clothes_component_report_with_dump.json",
        help="Combined renderer-report filename. Must keep the *_clothes_component_report_with_dump.json suffix.",
    )
    parser.add_argument(
        "--manifest-output",
        default="preview_offline_index_manifest.json",
        help="Cleanup manifest filename.",
    )
    args = parser.parse_args()

    root = Path(args.root)
    root.mkdir(parents=True, exist_ok=True)
    material_output = root / args.material_output
    renderer_output = root / args.renderer_output
    manifest_output = root / args.manifest_output

    material_index = _compact_material_maps(root, material_output)
    renderer_index = _compact_renderer_reports(root, renderer_output)
    manifest = {
        "schema": "onion-koi-preview-offline-index-manifest-v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "root": str(root),
        "material_index": str(material_output),
        "material_source_count": len(material_index["sources"]),
        "material_entry_count": len(material_index["entries"]),
        "renderer_index": str(renderer_output),
        "renderer_source_count": len(renderer_index["sources"]),
        "renderer_entry_count": len(renderer_index["dump_skinned_renderers"]),
        "delete_candidates_after_verification": [
            *material_index["sources"],
            *renderer_index["sources"],
        ],
        "keep": [
            str(material_output),
            str(renderer_output),
            str(manifest_output),
        ],
    }

    material_output.write_text(json.dumps(material_index, ensure_ascii=False, indent=2), encoding="utf-8")
    renderer_output.write_text(json.dumps(renderer_index, ensure_ascii=False, indent=2), encoding="utf-8")
    manifest_output.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"wrote {material_output} entries={len(material_index['entries'])} sources={len(material_index['sources'])}"
    )
    print(
        f"wrote {renderer_output} renderers={len(renderer_index['dump_skinned_renderers'])} "
        f"sources={len(renderer_index['sources'])}"
    )
    print(f"wrote {manifest_output}")


def _compact_material_maps(root: Path, output: Path) -> dict[str, Any]:
    entries: list[dict[str, Any]] = []
    sources: list[str] = []
    seen_entries: set[str] = set()
    for path in sorted(root.glob("*_preview_material_map.json"), key=lambda item: item.name.lower()):
        if path.resolve() == output.resolve():
            continue
        data = _read_json(path)
        raw_entries = data.get("entries") if isinstance(data, dict) else None
        if not isinstance(raw_entries, list) or not raw_entries:
            continue
        sources.append(str(path))
        for entry in raw_entries:
            if not isinstance(entry, dict):
                continue
            key = json.dumps(entry, sort_keys=True, ensure_ascii=False)
            if key in seen_entries:
                continue
            seen_entries.add(key)
            out = dict(entry)
            out.setdefault("source_index_file", str(path))
            entries.append(out)
    return {
        "schema": "onion-koi-combined-preview-material-map-v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "sources": sources,
        "entry_count": len(entries),
        "entries": entries,
    }


def _compact_renderer_reports(root: Path, output: Path) -> dict[str, Any]:
    renderers: list[dict[str, Any]] = []
    sources: list[str] = []
    seen_renderers: set[str] = set()
    for path in sorted(root.glob("*_clothes_component_report_with_dump.json"), key=lambda item: item.name.lower()):
        if path.resolve() == output.resolve():
            continue
        data = _read_json(path)
        raw_renderers = data.get("dump_skinned_renderers") if isinstance(data, dict) else None
        if not isinstance(raw_renderers, list) or not raw_renderers:
            continue
        sources.append(str(path))
        for renderer in raw_renderers:
            if not isinstance(renderer, dict):
                continue
            key = json.dumps(renderer, sort_keys=True, ensure_ascii=False)
            if key in seen_renderers:
                continue
            seen_renderers.add(key)
            out = dict(renderer)
            out.setdefault("source_index_file", str(path))
            renderers.append(out)
    return {
        "schema": "onion-koi-combined-renderer-report-v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "sources": sources,
        "dump_skinned_renderers": renderers,
    }


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


if __name__ == "__main__":
    main()
