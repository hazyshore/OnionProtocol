from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.koi_loader.precise_chara_index import (  # noqa: E402
    build_precise_card_asset_report,
    save_precise_card_asset_report,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build a precise card -> chara asset hit report.")
    parser.add_argument("card", help="KK/KKS character card PNG.")
    parser.add_argument(
        "--characustom-index",
        default="characustom_Upack/characustom_full_index.json",
        help="characustom_full_index.json path.",
    )
    parser.add_argument(
        "--chara-asset-index",
        default="chara_asset_index.json",
        help="chara_asset_index.json path.",
    )
    parser.add_argument("-o", "--output", default="", help="Output .md or .json path.")
    parser.add_argument("--game", default="auto", help="Game profile: auto, kk, or kks.")
    parser.add_argument("--coordinate", type=int, default=0, help="Coordinate set index.")
    args = parser.parse_args()

    report = build_precise_card_asset_report(
        args.card,
        args.characustom_index,
        args.chara_asset_index,
        game=args.game,
        coordinate_index=args.coordinate,
    )
    output = args.output or f"{Path(args.card).stem}_precise_asset_hits.md"
    save_precise_card_asset_report(report, output)
    print(
        f"wrote {output} | resolved={report.resolved_count} missing={report.missing_count} "
        f"assets={report.asset_count} meshes={report.mesh_count}"
    )


if __name__ == "__main__":
    main()
