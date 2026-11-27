from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.koi_loader.precise_mapping_verifier import (  # noqa: E402
    precise_mapping_verification_to_json,
    precise_mapping_verification_to_text,
    save_precise_mapping_verification_report,
    verify_precise_mapping,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="OnionKoi 修正版：只验证角色卡真实 ID → ChaListData → MainAB/MainData 链路"
    )
    parser.add_argument("--card", required=True, help="KK/KKS 角色卡 PNG 路径")
    parser.add_argument("--textasset", "--list-source", dest="list_source", required=True, help="TextAsset.zip、ChaListData .bytes 单文件或 characustom 目录")
    parser.add_argument("--game", default="auto", choices=["auto", "kk", "kks"], help="游戏类型，默认自动识别")
    parser.add_argument("--coordinate", type=int, default=0, help="用于映射报告的 Coordinate 序号，默认 0")
    parser.add_argument("--max-files", type=int, default=0, help="最多解析多少个 ChaListData 文件，0 表示不限制")
    parser.add_argument("--json", action="store_true", help="打印 JSON")
    parser.add_argument("--out", help="保存报告路径，.json 为 JSON，其它为 Markdown")
    args = parser.parse_args(argv)

    card = Path(args.card)
    source = Path(args.list_source)
    if not card.is_file():
        parser.error(f"角色卡不存在：{card}")
    if not source.exists():
        parser.error(f"ChaListData 来源不存在：{source}")

    report = verify_precise_mapping(
        card,
        source,
        game=args.game,
        coordinate_index=args.coordinate,
        max_files=args.max_files,
    )
    if args.out:
        save_precise_mapping_verification_report(report, args.out)
    print(precise_mapping_verification_to_json(report) if args.json else precise_mapping_verification_to_text(report))
    return 0 if report.ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
