from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.koi_loader.base_asset_resolver import (  # noqa: E402
    character_resource_report_to_json,
    character_resource_report_to_text,
    resolve_character_card_resources,
    save_character_resource_report,
)
from core.koi_loader.base_bundle_locator import (  # noqa: E402
    locate_character_base_assets,
    precise_bundle_locate_report_to_json,
    precise_bundle_locate_report_to_text,
    save_precise_bundle_locate_report,
)
from core.koi_loader.custom_coordinate_parser import parse_character_card_ids  # noqa: E402
from core.koi_loader.precise_asset_exporter import (  # noqa: E402
    export_precise_character_assets,
    precise_asset_export_report_to_json,
    precise_asset_export_report_to_text,
    save_precise_asset_export_report,
)
from core.koi_loader.character_preview_builder import (  # noqa: E402
    build_character_preview_from_precise_export,
    character_preview_report_to_json,
    character_preview_report_to_text,
    save_character_preview_report,
)
from core.koi_loader.character_preview_assembler import (  # noqa: E402
    assemble_character_preview_scene,
    character_preview_assembly_report_to_json,
    character_preview_assembly_report_to_text,
    save_character_preview_assembly_report,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="OnionKoi 角色卡真实 ID / ChaListData 资源映射探针")
    parser.add_argument("--card", required=True, help="KK/KKS 角色卡 PNG 路径")
    parser.add_argument("--textasset", "--list-source", dest="textasset", help="ChaListData .bytes 目录、单文件或 TextAsset.zip")
    parser.add_argument("--game", default="auto", choices=["auto", "kk", "kks"], help="游戏类型，默认从角色卡 header 自动判断")
    parser.add_argument("--coordinate", type=int, default=0, help="解析第几套 Coordinate，默认 0")
    parser.add_argument("--out", help="保存报告路径，.json 输出 JSON，其它后缀输出 Markdown 文本")
    parser.add_argument("--json", action="store_true", help="打印 JSON 而不是 Markdown 文本")
    parser.add_argument("--ids-only", action="store_true", help="只解析角色卡 Custom/Coordinate ID，不读取 ChaListData")
    parser.add_argument("--max-files", type=int, default=0, help="调试用：最多解析多少个 ChaListData 文件，0 表示不限制")
    parser.add_argument("--game-root", help="KK/KKS 游戏根目录。配合 --locate-assets 可按 MainAB/MainData 定位真实 AssetBundle 对象")
    parser.add_argument("--locate-assets", action="store_true", help="在生成精准映射后继续打开本体 AssetBundle，定位 MainData 同名对象与候选 Mesh/Texture")
    parser.add_argument("--max-objects", type=int, default=2500, help="每个 AssetBundle 最多扫描多少个 Unity 对象，默认 2500")
    parser.add_argument("--max-related", type=int, default=80, help="每个资源条目最多输出多少个候选关联对象，默认 80")
    parser.add_argument("--export-assets", action="store_true", help="在精准映射后继续从本体 AssetBundle 导出候选 OBJ/PNG/MTL 预览包")
    parser.add_argument("--export-dir", help="--export-assets 的输出目录，默认在角色卡旁生成 *_precise_base_preview")
    parser.add_argument("--max-meshes-per-target", type=int, default=8, help="每个资源条目最多导出多少个候选 Mesh，默认 8")
    parser.add_argument("--max-textures-per-target", type=int, default=12, help="每个资源条目最多导出多少个候选 Texture，默认 12")
    parser.add_argument("--preview-material-map", action="append", default=[], help="Preview material map JSON. Can be repeated.")
    parser.add_argument("--texture-root", action="append", default=[], help="Unpacked texture root, for example: chara upack. Can be repeated.")
    parser.add_argument("--build-preview", action="store_true", help="在 --export-assets 后继续生成一键角色预览清单")
    parser.add_argument("--preview-dir", help="--build-preview 的清单输出目录，默认在导出目录下生成 one_click_preview")
    parser.add_argument("--max-preview-meshes", type=int, default=32, help="一键预览最多加载多少个 OBJ，默认 32")
    parser.add_argument("--per-target-preview-limit", type=int, default=2, help="每个角色卡资源条目最多保留多少个 OBJ，默认 2")
    parser.add_argument("--min-preview-vertices", type=int, default=3, help="预览清单过滤低于该顶点数的 OBJ，默认 3")
    parser.add_argument("--min-preview-triangles", type=int, default=1, help="预览清单过滤低于该面数的 OBJ，默认 1")
    parser.add_argument("--copy-preview-objs", action="store_true", help="将入选 OBJ/MTL 复制到预览目录，便于打包检查")
    parser.add_argument("--include-fallback-preview", action="store_true", help="一键预览中包含低置信度 same_bundle_fallback Mesh")
    parser.add_argument("--assemble-preview", action="store_true", help="在 --build-preview 后继续生成归一化装配场景 OBJ")
    parser.add_argument("--assembly-dir", help="--assemble-preview 的输出目录，默认在预览目录下生成 assembled_scene")
    parser.add_argument("--preview-target-height", type=float, default=1.75, help="装配归一后的目标高度，默认 1.75")
    parser.add_argument("--no-preview-normalize", action="store_true", help="装配时不改写 OBJ 坐标，仅生成装配清单")
    parser.add_argument("--show-unknown-parts", action="store_true", help="装配清单中默认显示未识别部件")
    args = parser.parse_args(argv)

    card = Path(args.card)
    if not card.is_file():
        parser.error(f"角色卡不存在：{card}")

    if args.ids_only or not args.textasset:
        parsed = parse_character_card_ids(card, game=args.game)
        text = json.dumps(parsed.to_dict(), ensure_ascii=False, indent=2)
        if args.out:
            Path(args.out).write_text(text, encoding="utf-8")
        print(text)
        return 0

    report = resolve_character_card_resources(
        card,
        args.textasset,
        game=args.game,
        coordinate_index=args.coordinate,
        max_files=args.max_files,
    )
    if args.export_assets:
        if not args.game_root:
            parser.error("--export-assets 需要同时提供 --game-root")
        export_dir = Path(args.export_dir) if args.export_dir else card.parent / f"{card.stem}_precise_base_preview"
        locate_report = None
        if args.locate_assets:
            locate_report = locate_character_base_assets(
                report,
                args.game_root,
                game=args.game if args.game != "auto" else report.game,
                max_objects_per_bundle=args.max_objects,
                max_related_per_target=args.max_related,
            )
        export_report = export_precise_character_assets(
            report,
            args.game_root,
            export_dir,
            game=args.game if args.game != "auto" else report.game,
            locate_report=locate_report,
            max_meshes_per_target=args.max_meshes_per_target,
            max_textures_per_target=args.max_textures_per_target,
            preview_material_maps=args.preview_material_map,
            preview_texture_roots=args.texture_root,
        )
        if args.build_preview or args.assemble_preview:
            preview_report = build_character_preview_from_precise_export(
                export_report,
                args.preview_dir,
                max_meshes=args.max_preview_meshes,
                per_target_limit=args.per_target_preview_limit,
                include_fallback=args.include_fallback_preview,
                copy_selected_objs=args.copy_preview_objs,
                min_vertices=args.min_preview_vertices,
                min_triangles=args.min_preview_triangles,
            )
            if args.assemble_preview:
                assembly_report = assemble_character_preview_scene(
                    preview_report,
                    args.assembly_dir,
                    normalize=not args.no_preview_normalize,
                    target_height=args.preview_target_height,
                    hide_unknown=not args.show_unknown_parts,
                    max_meshes=args.max_preview_meshes,
                )
                if args.out:
                    save_character_preview_assembly_report(assembly_report, args.out)
                print(
                    character_preview_assembly_report_to_json(assembly_report)
                    if args.json
                    else character_preview_assembly_report_to_text(assembly_report)
                )
                return 0
            if args.out:
                save_character_preview_report(preview_report, args.out)
            print(character_preview_report_to_json(preview_report) if args.json else character_preview_report_to_text(preview_report))
            return 0
        if args.out:
            save_precise_asset_export_report(export_report, args.out)
        print(precise_asset_export_report_to_json(export_report) if args.json else precise_asset_export_report_to_text(export_report))
        return 0

    if args.locate_assets or args.game_root:
        if not args.game_root:
            parser.error("--locate-assets 需要同时提供 --game-root")
        locate_report = locate_character_base_assets(
            report,
            args.game_root,
            game=args.game if args.game != "auto" else report.game,
            max_objects_per_bundle=args.max_objects,
            max_related_per_target=args.max_related,
        )
        if args.out:
            save_precise_bundle_locate_report(locate_report, args.out)
        print(precise_bundle_locate_report_to_json(locate_report) if args.json else precise_bundle_locate_report_to_text(locate_report))
        return 0

    if args.out:
        save_character_resource_report(report, args.out)
    print(character_resource_report_to_json(report) if args.json else character_resource_report_to_text(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
