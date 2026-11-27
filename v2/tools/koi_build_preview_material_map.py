from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.koi_loader.preview_material_map import build_preview_material_map, save_preview_material_map


def main() -> None:
    parser = argparse.ArgumentParser(description="Build a preview material candidate map from a clothes dump analysis report.")
    parser.add_argument("report", help="Input clothes component report JSON.")
    parser.add_argument("-o", "--output", default="preview_material_map.json", help="Output JSON or Markdown path.")
    args = parser.parse_args()

    material_map = build_preview_material_map(args.report)
    output = save_preview_material_map(material_map, args.output)
    print(
        f"wrote {output} | entries={material_map.entry_count} "
        f"high={material_map.high_confidence_count} medium={material_map.medium_confidence_count} "
        f"low={material_map.low_confidence_count}"
    )


if __name__ == "__main__":
    main()
