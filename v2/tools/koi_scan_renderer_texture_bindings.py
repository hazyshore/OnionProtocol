from __future__ import annotations

import argparse
import json
import sys
import time
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator, Sequence


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.koi_loader.asset_exporter import (  # noqa: E402
    _iter_saved_property_list,
    _kv_key_value,
    _path_id_of,
    _ptr_path_id,
    _safe_filename,
    _save_image_preview,
)
from core.koi_loader.unity_asset_reader import (  # noqa: E402
    _safe_obj_name,
    _safe_type_name,
    unitypy_status,
)


RENDERER_TYPES = {"SkinnedMeshRenderer", "MeshRenderer", "Renderer"}
INTERESTING_TYPES = RENDERER_TYPES | {"MeshFilter", "GameObject", "Material", "Texture2D", "Sprite", "Mesh"}
DEFAULT_TEXTURE_SLOTS = (
    "_MainTex",
    "_BaseMap",
    "_ColorMask",
    "_DetailMask",
    "_AlphaMask",
    "_LineMask",
    "_EmissionMap",
    "_BumpMap",
    "_OcclusionMap",
)
ASSET_EXTS = {".unity3d", ".bundle", ".assetbundle", ".assets", ".sharedassets"}
ZIP_EXTS = {".zipmod", ".zip"}


@dataclass
class TextureBinding:
    bundle_path: str
    renderer_type: str
    renderer_path_id: str
    renderer_name: str = ""
    game_object_path_id: str = ""
    game_object_name: str = ""
    mesh_filter_path_id: str = ""
    mesh_path_id: str = ""
    mesh_name: str = ""
    material_index: int = 0
    material_path_id: str = ""
    material_name: str = ""
    slot: str = ""
    slot_rank: int = 999
    texture_path_id: str = ""
    texture_file_id: str = ""
    texture_name: str = ""
    texture_type: str = ""
    width: int = 0
    height: int = 0
    exported_texture_path: str = ""
    status: str = "linked"
    error: str = ""


@dataclass
class BundleScanSummary:
    bundle_path: str
    status: str = "ok"
    object_count: int = 0
    renderer_count: int = 0
    binding_count: int = 0
    unresolved_count: int = 0
    exported_texture_count: int = 0
    elapsed_sec: float = 0.0
    error: str = ""


@dataclass
class ScanReport:
    schema: str = "onion-koi-renderer-texture-binding-v1"
    source_root: str = ""
    started_at: str = ""
    finished_at: str = ""
    unitypy_available: bool = False
    unitypy_error: str = ""
    scanned_bundle_count: int = 0
    failed_bundle_count: int = 0
    renderer_count: int = 0
    binding_count: int = 0
    unresolved_count: int = 0
    exported_texture_count: int = 0
    output_jsonl: str = ""
    output_summary: str = ""
    bundles: list[BundleScanSummary] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class JsonlWriter:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = self.path.open("w", encoding="utf-8")

    def write(self, binding: TextureBinding) -> None:
        self._fh.write(json.dumps(asdict(binding), ensure_ascii=False, separators=(",", ":")) + "\n")

    def close(self) -> None:
        self._fh.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Scan Koikatsu AssetBundles for Renderer -> Material -> Texture2D bindings."
    )
    parser.add_argument("--game-root", default=r"D:\Koikatu", help="Koikatsu game root.")
    parser.add_argument(
        "--scan-root",
        action="append",
        default=[],
        help="Directory/file to scan. Defaults to <game-root>/abdata. Can be passed multiple times.",
    )
    parser.add_argument(
        "--include-zipmods",
        action="store_true",
        help="Also scan zip/zipmod files under <game-root>/mods. This can be slow.",
    )
    parser.add_argument("--max-bundles", type=int, default=0, help="Stop after this many bundles; 0 means no limit.")
    parser.add_argument("--max-bundle-size-mb", type=int, default=512, help="Skip bundles larger than this.")
    parser.add_argument(
        "--slot",
        action="append",
        default=[],
        help="Texture slot to include. Defaults to common preview slots; pass --all-slots to keep every slot.",
    )
    parser.add_argument("--all-slots", action="store_true", help="Keep every material texture slot.")
    parser.add_argument("--include-unresolved", action="store_true", help="Write slots that do not resolve to Texture2D.")
    parser.add_argument("--export-textures", action="store_true", help="Export resolved Texture2D images to PNG.")
    parser.add_argument("--max-export-textures", type=int, default=2000, help="Limit exported PNG count.")
    parser.add_argument(
        "--output-dir",
        default=str(PROJECT_ROOT / "material_map_json" / "renderer_texture_bindings"),
        help="Output directory.",
    )
    args = parser.parse_args()

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    jsonl_path = output_dir / f"renderer_texture_bindings_{stamp}.jsonl"
    summary_path = output_dir / f"renderer_texture_bindings_{stamp}.summary.json"

    available, status_text = unitypy_status()
    report = ScanReport(
        source_root=str(Path(args.game_root)),
        started_at=time.strftime("%Y-%m-%d %H:%M:%S"),
        unitypy_available=available,
        unitypy_error="" if available else status_text,
        output_jsonl=str(jsonl_path),
        output_summary=str(summary_path),
    )
    if not available:
        report.warnings.append(status_text)
        summary_path.write_text(json.dumps(asdict(report), ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"UnityPy unavailable: {status_text}")
        return

    import UnityPy  # type: ignore

    scan_roots = [Path(item) for item in args.scan_root] or [Path(args.game_root) / "abdata"]
    if args.include_zipmods:
        scan_roots.append(Path(args.game_root) / "mods")

    slots = tuple(args.slot) if args.slot else DEFAULT_TEXTURE_SLOTS
    writer = JsonlWriter(jsonl_path)
    start_all = time.time()
    try:
        for bundle in iter_bundle_sources(scan_roots, include_zipmods=args.include_zipmods):
            if args.max_bundles and report.scanned_bundle_count >= args.max_bundles:
                report.warnings.append(f"Stopped at --max-bundles={args.max_bundles}.")
                break
            if bundle.size > int(args.max_bundle_size_mb) * 1024 * 1024:
                report.bundles.append(BundleScanSummary(bundle_path=bundle.display_path, status="skipped_size"))
                continue
            summary = scan_bundle(
                UnityPy,
                bundle,
                writer,
                output_dir=output_dir,
                slots=slots,
                all_slots=args.all_slots,
                include_unresolved=args.include_unresolved,
                export_textures=args.export_textures,
                max_export_textures=args.max_export_textures,
                exported_so_far=report.exported_texture_count,
            )
            report.bundles.append(summary)
            report.scanned_bundle_count += 1
            report.renderer_count += summary.renderer_count
            report.binding_count += summary.binding_count
            report.unresolved_count += summary.unresolved_count
            report.exported_texture_count += summary.exported_texture_count
            if summary.status != "ok":
                report.failed_bundle_count += 1
            if report.scanned_bundle_count % 25 == 0:
                print(
                    f"scanned={report.scanned_bundle_count} renderers={report.renderer_count} "
                    f"bindings={report.binding_count} failed={report.failed_bundle_count}"
                )
    finally:
        writer.close()

    report.finished_at = time.strftime("%Y-%m-%d %H:%M:%S")
    summary_path.write_text(json.dumps(asdict(report), ensure_ascii=False, indent=2), encoding="utf-8")
    elapsed = time.time() - start_all
    print(
        f"done in {elapsed:.1f}s | bundles={report.scanned_bundle_count} "
        f"renderers={report.renderer_count} bindings={report.binding_count} "
        f"unresolved={report.unresolved_count} failed={report.failed_bundle_count}"
    )
    print(f"jsonl={jsonl_path}")
    print(f"summary={summary_path}")


@dataclass
class BundleSource:
    kind: str
    path: Path
    display_path: str
    size: int = 0
    zip_entry: str = ""


def iter_bundle_sources(roots: Sequence[Path], *, include_zipmods: bool) -> Iterator[BundleSource]:
    seen: set[str] = set()
    for root in roots:
        if not root.exists():
            continue
        if root.is_file():
            candidates = [root]
        else:
            candidates = sorted((item for item in root.rglob("*") if item.is_file()), key=lambda item: str(item).lower())
        for path in candidates:
            suffix = path.suffix.lower()
            key = str(path.resolve()).lower()
            if key in seen:
                continue
            seen.add(key)
            if suffix in ASSET_EXTS or (not suffix and "\\abdata\\" in str(path).lower()):
                yield BundleSource(kind="file", path=path, display_path=str(path), size=_file_size(path))
            elif include_zipmods and suffix in ZIP_EXTS:
                yield from iter_zip_bundle_sources(path)


def iter_zip_bundle_sources(path: Path) -> Iterator[BundleSource]:
    try:
        with zipfile.ZipFile(path, "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                name = info.filename.replace("\\", "/")
                suffix = Path(name).suffix.lower()
                if suffix in ASSET_EXTS or (not suffix and any(part in name.lower() for part in ("abdata/", "chara/", "studio/"))):
                    yield BundleSource(
                        kind="zip",
                        path=path,
                        display_path=f"{path}!{info.filename}",
                        size=int(info.file_size),
                        zip_entry=info.filename,
                    )
    except Exception:
        return


def scan_bundle(
    UnityPy: Any,
    bundle: BundleSource,
    writer: JsonlWriter,
    *,
    output_dir: Path,
    slots: Sequence[str],
    all_slots: bool,
    include_unresolved: bool,
    export_textures: bool,
    max_export_textures: int,
    exported_so_far: int,
) -> BundleScanSummary:
    started = time.time()
    summary = BundleScanSummary(bundle_path=bundle.display_path)
    try:
        env = load_env(UnityPy, bundle)
        objects = list(getattr(env, "objects", []))
        summary.object_count = len(objects)
        object_by_pid = {_path_id_of(obj): obj for obj in objects}
        data_cache: dict[str, Any] = {}

        def read_pid(pid: str) -> Any:
            if not pid:
                return None
            if pid in data_cache:
                return data_cache[pid]
            obj = object_by_pid.get(pid)
            if obj is None:
                return None
            data = obj.read()
            data_cache[pid] = data
            return data

        gameobject_names: dict[str, str] = {}
        mesh_filters_by_gameobject: dict[str, tuple[str, Any]] = {}
        for obj in objects:
            type_name = _safe_type_name(obj)
            if type_name not in {"GameObject", "MeshFilter"}:
                continue
            pid = _path_id_of(obj)
            data = read_pid(pid)
            if data is None:
                continue
            if type_name == "GameObject":
                gameobject_names[pid] = _safe_obj_name(data)
            else:
                go_pid = _ptr_path_id(getattr(data, "m_GameObject", None))
                if go_pid:
                    mesh_filters_by_gameobject[go_pid] = (pid, getattr(data, "m_Mesh", None))

        slot_set = {item.lower() for item in slots}
        for obj in objects:
            type_name = _safe_type_name(obj)
            if type_name not in RENDERER_TYPES:
                continue
            renderer_pid = _path_id_of(obj)
            renderer_data = read_pid(renderer_pid)
            if renderer_data is None:
                continue
            summary.renderer_count += 1
            go_ptr = getattr(renderer_data, "m_GameObject", None)
            go_pid = _ptr_path_id(go_ptr)
            go_name = gameobject_names.get(go_pid, "")
            mesh_filter_pid = ""
            mesh_ptr = getattr(renderer_data, "m_Mesh", None)
            if mesh_ptr is None and go_pid in mesh_filters_by_gameobject:
                mesh_filter_pid, mesh_ptr = mesh_filters_by_gameobject[go_pid]
            mesh_pid = _ptr_path_id(mesh_ptr)
            mesh_name = _read_ptr_name(mesh_ptr, read_pid)
            materials = _as_list(getattr(renderer_data, "m_Materials", None))
            for material_index, material_ptr in enumerate(materials):
                material_pid = _ptr_path_id(material_ptr)
                material_data = _read_ptr_data(material_ptr, read_pid)
                material_name = _safe_obj_name(material_data) if material_data is not None else ""
                tex_envs = _iter_saved_property_list(getattr(material_data, "m_SavedProperties", None), "m_TexEnvs")
                for slot_name, tex_env in (_kv_key_value(item) for item in tex_envs):
                    if not slot_name:
                        slot_name = "Texture"
                    if not all_slots and slot_name.lower() not in slot_set:
                        continue
                    texture_ptr = getattr(tex_env, "m_Texture", None)
                    binding = make_binding(
                        bundle=bundle,
                        renderer_type=type_name,
                        renderer_pid=renderer_pid,
                        renderer_data=renderer_data,
                        go_pid=go_pid,
                        go_name=go_name,
                        mesh_filter_pid=mesh_filter_pid,
                        mesh_pid=mesh_pid,
                        mesh_name=mesh_name,
                        material_index=material_index,
                        material_pid=material_pid,
                        material_name=material_name,
                        slot_name=slot_name,
                        texture_ptr=texture_ptr,
                        read_pid=read_pid,
                    )
                    if binding.status != "linked":
                        summary.unresolved_count += 1
                        if not include_unresolved:
                            continue
                    if binding.status == "linked" and export_textures and exported_so_far + summary.exported_texture_count < max_export_textures:
                        exported = export_texture(binding, texture_ptr, read_pid, output_dir)
                        if exported:
                            binding.exported_texture_path = str(exported)
                            summary.exported_texture_count += 1
                    writer.write(binding)
                    summary.binding_count += 1
    except Exception as exc:
        summary.status = "failed"
        summary.error = f"{type(exc).__name__}: {exc}"
    summary.elapsed_sec = round(time.time() - started, 3)
    return summary


def load_env(UnityPy: Any, bundle: BundleSource) -> Any:
    if bundle.kind == "zip":
        with zipfile.ZipFile(bundle.path, "r") as zf:
            raw = zf.read(bundle.zip_entry)
        return UnityPy.load(raw)
    return UnityPy.load(str(bundle.path))


def make_binding(
    *,
    bundle: BundleSource,
    renderer_type: str,
    renderer_pid: str,
    renderer_data: Any,
    go_pid: str,
    go_name: str,
    mesh_filter_pid: str,
    mesh_pid: str,
    mesh_name: str,
    material_index: int,
    material_pid: str,
    material_name: str,
    slot_name: str,
    texture_ptr: Any,
    read_pid: Any,
) -> TextureBinding:
    binding = TextureBinding(
        bundle_path=bundle.display_path,
        renderer_type=renderer_type,
        renderer_path_id=renderer_pid,
        renderer_name=_safe_obj_name(renderer_data),
        game_object_path_id=go_pid,
        game_object_name=go_name,
        mesh_filter_path_id=mesh_filter_pid,
        mesh_path_id=mesh_pid,
        mesh_name=mesh_name,
        material_index=material_index,
        material_path_id=material_pid,
        material_name=material_name,
        slot=slot_name,
        slot_rank=slot_rank(slot_name),
        texture_path_id=_ptr_path_id(texture_ptr),
        texture_file_id=ptr_file_id(texture_ptr),
    )
    if not binding.texture_path_id:
        binding.status = "empty_texture_ptr"
        return binding
    texture_data = _read_ptr_data(texture_ptr, read_pid)
    if texture_data is None:
        binding.status = "unresolved_texture_ptr"
        return binding
    binding.texture_name = _safe_obj_name(texture_data)
    binding.texture_type = type(texture_data).__name__
    for w_attr, h_attr in (("m_Width", "m_Height"), ("width", "height")):
        try:
            binding.width = int(getattr(texture_data, w_attr, 0) or 0)
            binding.height = int(getattr(texture_data, h_attr, 0) or 0)
            if binding.width or binding.height:
                break
        except Exception:
            pass
    return binding


def export_texture(binding: TextureBinding, texture_ptr: Any, read_pid: Any, output_dir: Path) -> Path | None:
    data = _read_ptr_data(texture_ptr, read_pid)
    if data is None:
        return None
    bundle_name = _safe_filename(Path(binding.bundle_path.split("!", 1)[0]).stem, "bundle")
    tex_name = _safe_filename(binding.texture_name or binding.texture_path_id or "Texture2D", "Texture2D")
    slot = _safe_filename(binding.slot or "slot", "slot")
    out = output_dir / "textures" / bundle_name / f"{tex_name}_{binding.texture_path_id}_{slot}.png"
    try:
        if out.exists():
            return out
        _save_image_preview(data, out)
        return out
    except Exception as exc:
        binding.error = f"export_failed: {exc}"
        return None


def _read_ptr_data(ptr: Any, read_pid: Any) -> Any:
    pid = _ptr_path_id(ptr)
    data = read_pid(pid) if pid else None
    if data is not None:
        return data
    for method in ("read", "resolve"):
        try:
            fn = getattr(ptr, method, None)
            if callable(fn):
                data = fn()
                if data is not None:
                    return data
        except Exception:
            pass
    return None


def _read_ptr_name(ptr: Any, read_pid: Any) -> str:
    data = _read_ptr_data(ptr, read_pid)
    return _safe_obj_name(data) if data is not None else ""


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    try:
        return list(value)
    except Exception:
        return []


def ptr_file_id(ptr: Any) -> str:
    if ptr is None:
        return ""
    for attr in ("file_id", "m_FileID", "fileID"):
        try:
            value = getattr(ptr, attr, None)
            if value not in (None, ""):
                return str(value)
        except Exception:
            pass
    return ""


def slot_rank(slot_name: str) -> int:
    lower = slot_name.lower()
    for idx, slot in enumerate(DEFAULT_TEXTURE_SLOTS):
        if slot.lower() == lower:
            return idx
    if "main" in lower or "base" in lower or "diffuse" in lower or "albedo" in lower:
        return 20
    if "color" in lower or "mask" in lower or "alpha" in lower or "line" in lower:
        return 40
    if "bump" in lower or "normal" in lower:
        return 80
    return 999


def _file_size(path: Path) -> int:
    try:
        return int(path.stat().st_size)
    except Exception:
        return 0


if __name__ == "__main__":
    main()
