from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.koi_loader.chara_upack_index import build_chara_upack_index, save_chara_upack_index


def main() -> None:
    parser = argparse.ArgumentParser(description="Build an index from an exported abdata/chara directory.")
    parser.add_argument("source", nargs="?", default="chara upack", help="Exported chara directory.")
    parser.add_argument("-o", "--output", default="chara_upack_index.json", help="Output JSON path.")
    args = parser.parse_args()

    index = build_chara_upack_index(args.source)
    output = save_chara_upack_index(index, args.output)
    print(
        f"wrote {output} | assets={index.asset_count} "
        f"families={index.family_count} types={len(index.type_counts)}"
    )
    if index.warnings:
        print("warnings:")
        for warning in index.warnings:
            print(f"- {warning}")


if __name__ == "__main__":
    main()
