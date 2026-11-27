from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.koi_loader.clothes_component_analyzer import analyze_clothes_component_directory, save_clothes_component_report
from core.koi_loader.preview_material_map import build_preview_material_map, save_preview_material_map
from tools.koi_batch_material_map_gui import discover_material_jobs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Batch build OnionProtocol preview material maps.")
    parser.add_argument("root", nargs="?", default=str(PROJECT_ROOT), help="Root directory containing unpacked chara folders.")
    parser.add_argument("-o", "--output-dir", default=str(PROJECT_ROOT), help="Output directory for reports and material maps.")
    parser.add_argument("--xml-index", default=str(PROJECT_ROOT / "chara.xml"), help="Optional chara.xml path.")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing outputs instead of skipping complete jobs.")
    parser.add_argument("--dry-run", action="store_true", help="Only list discovered jobs.")
    args = parser.parse_args(argv)

    root = Path(args.root)
    output_dir = Path(args.output_dir)
    xml_index = Path(args.xml_index) if args.xml_index else None
    if not root.is_dir():
        parser.error(f"Root directory does not exist: {root}")
    if xml_index and not xml_index.is_file():
        parser.error(f"XML index does not exist: {xml_index}")
    output_dir.mkdir(parents=True, exist_ok=True)

    jobs = discover_material_jobs(root, output_dir)
    print(f"discovered {len(jobs)} jobs")
    for job in jobs:
        print(f"- {job.source_dir} | dump={job.dump_dir or '-'} | out={job.map_output}")
    if args.dry_run:
        return 0

    ok = 0
    skipped = 0
    failed = 0
    for index, job in enumerate(jobs, start=1):
        if not args.overwrite and job.report_output.exists() and job.map_output.exists():
            skipped += 1
            print(f"[{index}/{len(jobs)}] skip existing: {job.map_output.name}")
            continue
        try:
            print(f"[{index}/{len(jobs)}] analyze {job.source_dir}")
            report = analyze_clothes_component_directory(job.source_dir, xml_index=xml_index, dump_dir=job.dump_dir)
            report_path = save_clothes_component_report(report, job.report_output)
            material_map = build_preview_material_map(report_path)
            map_path = save_preview_material_map(material_map, job.map_output)
            print(
                f"  wrote {map_path} | entries={material_map.entry_count} "
                f"high={material_map.high_confidence_count} medium={material_map.medium_confidence_count} "
                f"low={material_map.low_confidence_count}"
            )
            ok += 1
        except Exception as exc:
            failed += 1
            print(f"  failed: {exc}", file=sys.stderr)
    print(f"done: ok={ok}, skipped={skipped}, failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
