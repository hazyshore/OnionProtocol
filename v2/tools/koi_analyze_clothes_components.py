from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.koi_loader.clothes_component_analyzer import (  # noqa: E402
    analyze_clothes_component_directory,
    save_clothes_component_report,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze unpacked clothes MonoBehaviour component data.")
    parser.add_argument("directory", help="Unpacked clothes bundle directory, e.g. co_top_00.")
    parser.add_argument("-o", "--output", default="", help="Output .md or .json path.")
    parser.add_argument("--xml-index", default="", help="Optional assets.xml path for PathID cross-check.")
    parser.add_argument("--dump-dir", default="", help="Optional AssetStudio dump directory with Material/Renderer/GameObject text files.")
    args = parser.parse_args()

    directory = Path(args.directory)
    report = analyze_clothes_component_directory(directory, xml_index=args.xml_index or None, dump_dir=args.dump_dir or None)
    output = Path(args.output) if args.output else Path(f"{directory.name}_clothes_component_report.md")
    save_clothes_component_report(report, output)
    print(
        f"wrote {output} | clothes={report.cha_clothes_count} dynamic_bone={report.dynamic_bone_count} "
        f"normal_data={report.normal_data_count} other={report.other_mono_count}"
    )


if __name__ == "__main__":
    main()
