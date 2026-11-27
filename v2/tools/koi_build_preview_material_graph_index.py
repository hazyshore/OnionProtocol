from __future__ import annotations

import argparse
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.koi_preview_engine.material_graph import (  # noqa: E402
    build_preview_material_graph,
    load_preview_material_graph_index,
    save_preview_material_graph,
)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Build a self-contained preview material graph index. "
            "The generated JSON can be loaded later without reparsing Unity dump text files."
        )
    )
    parser.add_argument(
        "--dump-root",
        action="append",
        default=[],
        help="Unity dump root or parent directory. Can be passed more than once.",
    )
    parser.add_argument(
        "--chara-asset-index",
        action="append",
        default=[],
        help="chara_asset_index.json or chara.xml path. Can be passed more than once.",
    )
    parser.add_argument(
        "--shader-dump-root",
        action="append",
        default=[],
        help="Shader dump directory or parent directory. Can be passed more than once.",
    )
    parser.add_argument(
        "-o",
        "--output",
        default=str(PROJECT_ROOT / "material_map_json" / "preview_material_graph_index.json"),
        help="Output JSON or Markdown path.",
    )
    args = parser.parse_args()

    dump_roots = [Path(item) for item in args.dump_root] or [PROJECT_ROOT / "54 dump"]
    asset_indexes = [Path(item) for item in args.chara_asset_index] or [
        PROJECT_ROOT / "chara_asset_index.json",
        PROJECT_ROOT / "chara.xml",
    ]
    shader_roots = [Path(item) for item in args.shader_dump_root]

    graph = build_preview_material_graph(
        dump_roots,
        chara_asset_index_path=asset_indexes,
        shader_dump_root=shader_roots,
    )
    output = save_preview_material_graph(graph, args.output)
    index = load_preview_material_graph_index(output.with_suffix(".json"))
    print(
        f"wrote {output} | renderers={graph.renderer_count} "
        f"materials={graph.linked_material_count}/{graph.linked_material_count + graph.unresolved_material_count} "
        f"textures={graph.linked_texture_slot_count}/{graph.linked_texture_slot_count + graph.unresolved_texture_slot_count} "
        f"shaders={graph.shader_file_count} "
        f"index_renderers={len(index.renderers_by_path_id)} "
        f"index_meshes={len(index.renderers_by_mesh_path_id)} "
        f"index_materials={len(index.materials_by_path_id)}"
    )


if __name__ == "__main__":
    main()
