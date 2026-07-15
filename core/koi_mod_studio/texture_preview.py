from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import threading
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, Callable

from .analysis import analyze_imported_bundle
from .project import ModProject, ensure_within_workspace, sha256_file


TEXTURE_FILE_SUFFIXES = {".png", ".jpg", ".jpeg", ".tga", ".bmp", ".webp", ".psd"}
MAX_TEXTURE_DIMENSION = 16_384
MAX_DECODED_PIXELS = 134_217_728
THUMBNAIL_SIZE = 160


class TextureOrigin(StrEnum):
    PROJECT_FILE = "project_file"
    TEMPLATE_BUNDLE = "template_bundle"
    IMPORTED_BUNDLE = "imported_bundle"
    UNITY_PREVIEW = "unity_preview"
    BUILD_OUTPUT = "build_output"


@dataclass
class MaterialTextureLink:
    renderer_path: str = ""
    material_path_id: int = 0
    material_name: str = ""
    material_slot: int = -1
    shader: str = ""
    property_name: str = ""
    texture_path_id: int = 0


@dataclass
class TextureAssetRef:
    resource_id: str
    origin: str
    name: str
    source_path: str
    bundle_path: str = ""
    path_id: int = 0
    width: int = 0
    height: int = 0
    texture_format: str = ""
    mip_count: int = 0
    has_alpha: bool | None = None
    file_size: int = 0
    source_sha256: str = ""
    links: list[MaterialTextureLink] = field(default_factory=list)
    read_only: bool = False

    @property
    def dimensions(self) -> str:
        return f"{self.width} × {self.height}" if self.width and self.height else "未知"


@dataclass
class TexturePreviewResult:
    resource_id: str
    ok: bool
    image_path: str = ""
    thumbnail_path: str = ""
    width: int = 0
    height: int = 0
    mode: str = ""
    has_alpha: bool = False
    source_signature: str = ""
    cached: bool = False
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _check_cancel(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("纹理任务已取消。")


def _resource_id(origin: str, source: str, path_id: int = 0) -> str:
    normalized = source.replace("\\", "/").casefold()
    digest = hashlib.sha256(
        f"{origin}\0{normalized}\0{path_id}".encode("utf-8")
    ).hexdigest()
    return f"tex_{digest[:24]}"


def _image_metadata(path: Path) -> tuple[int, int, str, bool | None]:
    try:
        from PIL import Image

        with Image.open(path) as image:
            width, height = image.size
            mode = str(image.mode or "")
            has_alpha = "A" in image.getbands() or "transparency" in image.info
            return int(width), int(height), mode, bool(has_alpha)
    except Exception:
        return 0, 0, "", None


def index_project_textures(project: ModProject) -> list[TextureAssetRef]:
    assets: list[TextureAssetRef] = []
    seen: set[str] = set()
    roots = (
        ("Textures", TextureOrigin.PROJECT_FILE),
        ("Thumbnail", TextureOrigin.PROJECT_FILE),
        ("Build/TemplateRetarget", TextureOrigin.UNITY_PREVIEW),
    )
    for relative_root, origin in roots:
        root = ensure_within_workspace(project.root, relative_root)
        if not root.is_dir():
            continue
        for path in sorted(
            root.rglob("*"), key=lambda value: value.as_posix().casefold()
        ):
            if (
                path.is_symlink()
                or not path.is_file()
                or path.suffix.casefold() not in TEXTURE_FILE_SUFFIXES
            ):
                continue
            relative = path.relative_to(project.root).as_posix()
            if relative.casefold() in seen:
                continue
            seen.add(relative.casefold())
            width, height, mode, alpha = _image_metadata(path)
            stat_result = path.stat()
            assets.append(
                TextureAssetRef(
                    resource_id=_resource_id(str(origin), relative),
                    origin=str(origin),
                    name=path.stem,
                    source_path=relative,
                    width=width,
                    height=height,
                    texture_format=mode or path.suffix.lstrip(".").upper(),
                    mip_count=1,
                    has_alpha=alpha,
                    file_size=stat_result.st_size,
                    source_sha256=sha256_file(path),
                    read_only=origin == TextureOrigin.UNITY_PREVIEW,
                )
            )
    return assets


def _type_name(obj: Any) -> str:
    return str(getattr(getattr(obj, "type", None), "name", "") or "")


def _path_id(pointer: Any) -> int:
    value = getattr(pointer, "component", pointer)
    try:
        return int(getattr(value, "path_id", 0) or 0)
    except (TypeError, ValueError):
        return 0


def _pair(item: Any) -> tuple[str, Any]:
    if isinstance(item, (tuple, list)) and len(item) >= 2:
        return str(item[0] or ""), item[1]
    if isinstance(item, dict):
        if len(item) == 1:
            key, value = next(iter(item.items()))
            return str(key or ""), value
        return str(item.get("first") or item.get("key") or ""), item.get(
            "second", item.get("value")
        )
    key = getattr(item, "first", None)
    if key is None:
        key = getattr(item, "key", "")
    value = getattr(item, "second", None)
    if value is None:
        value = getattr(item, "value", None)
    return str(key or ""), value


def _material_texture_ids(data: Any) -> list[tuple[str, int]]:
    saved = getattr(data, "m_SavedProperties", None)
    result: list[tuple[str, int]] = []
    for item in getattr(saved, "m_TexEnvs", []) or []:
        name, environment = _pair(item)
        texture_id = _path_id(getattr(environment, "m_Texture", None))
        if texture_id:
            result.append((name, texture_id))
    return result


def _shader_name(data: Any) -> str:
    shader = getattr(data, "m_Shader", None)
    try:
        resolved = shader.read()
        return str(getattr(resolved, "m_Name", "") or "")
    except Exception:
        return ""


def index_bundle_textures(
    project: ModProject,
    bundle_relative_path: str | Path,
    *,
    origin: TextureOrigin | str | None = None,
    cancel_event: threading.Event | None = None,
) -> list[TextureAssetRef]:
    relative = str(bundle_relative_path).replace("\\", "/")
    source = ensure_within_workspace(project.root, relative)
    if not source.is_file():
        raise FileNotFoundError(f"Bundle 不存在：{relative}")
    if origin is None:
        origin = (
            TextureOrigin.TEMPLATE_BUNDLE
            if "/templatesource/" in f"/{relative.casefold()}"
            else TextureOrigin.IMPORTED_BUNDLE
            if relative.casefold().startswith("imported/")
            else TextureOrigin.BUILD_OUTPUT
        )
    _check_cancel(cancel_event)
    import UnityPy  # type: ignore

    source_bytes = source.read_bytes()
    source_hash = hashlib.sha256(source_bytes).hexdigest()
    environment = UnityPy.load(source_bytes)
    objects = list(getattr(environment, "objects", []) or [])
    texture_objects = {
        int(getattr(item, "path_id", 0) or 0): item
        for item in objects
        if _type_name(item) == "Texture2D"
    }
    material_data: dict[int, tuple[str, str, list[tuple[str, int]]]] = {}
    for obj in objects:
        _check_cancel(cancel_event)
        if _type_name(obj) != "Material":
            continue
        try:
            data = obj.read()
            material_data[int(getattr(obj, "path_id", 0) or 0)] = (
                str(getattr(data, "m_Name", "") or ""),
                _shader_name(data),
                _material_texture_ids(data),
            )
        except Exception:
            continue
    renderer_materials: dict[int, list[tuple[str, int]]] = {}
    try:
        analysis_relative = relative.removeprefix("Imported/")
        analysis = analyze_imported_bundle(project, analysis_relative)
        type_by_id = {item.path_id: item.type_name for item in analysis.objects}
        for record in analysis.objects:
            if record.type_name not in {"SkinnedMeshRenderer", "MeshRenderer"}:
                continue
            materials = [
                reference
                for reference in record.references
                if type_by_id.get(reference) == "Material"
            ]
            for slot, material_id in enumerate(materials):
                renderer_materials.setdefault(material_id, []).append(
                    (record.hierarchy_path, slot)
                )
    except Exception:
        pass
    links_by_texture: dict[int, list[MaterialTextureLink]] = {}
    for material_id, (material_name, shader, slots) in material_data.items():
        renderers = renderer_materials.get(material_id) or [("", -1)]
        for property_name, texture_id in slots:
            for renderer_path, material_slot in renderers:
                links_by_texture.setdefault(texture_id, []).append(
                    MaterialTextureLink(
                        renderer_path=renderer_path,
                        material_path_id=material_id,
                        material_name=material_name,
                        material_slot=material_slot,
                        shader=shader,
                        property_name=property_name,
                        texture_path_id=texture_id,
                    )
                )
    result: list[TextureAssetRef] = []
    for path_id, obj in sorted(texture_objects.items()):
        _check_cancel(cancel_event)
        try:
            data = obj.read()
            width = int(getattr(data, "m_Width", 0) or 0)
            height = int(getattr(data, "m_Height", 0) or 0)
            result.append(
                TextureAssetRef(
                    resource_id=_resource_id(str(origin), relative, path_id),
                    origin=str(origin),
                    name=str(getattr(data, "m_Name", "") or f"Texture2D_{path_id}"),
                    source_path=relative,
                    bundle_path=relative,
                    path_id=path_id,
                    width=width,
                    height=height,
                    texture_format=str(getattr(data, "m_TextureFormat", "") or ""),
                    mip_count=int(getattr(data, "m_MipCount", 0) or 0),
                    file_size=source.stat().st_size,
                    source_sha256=source_hash,
                    links=links_by_texture.get(path_id, []),
                    read_only=True,
                )
            )
        except Exception:
            continue
    return result


def index_all_project_textures(
    project: ModProject,
    *,
    cancel_event: threading.Event | None = None,
    status: Callable[[str], None] | None = None,
) -> list[TextureAssetRef]:
    emit = status or (lambda _message: None)
    emit("正在索引项目贴图...")
    result = index_project_textures(project)
    bundle_paths: list[str] = []
    if project.template_source.bundle_path:
        bundle_paths.append(project.template_source.bundle_path)
    for entry in project.list_entries:
        relative = entry.main_ab.replace("\\", "/").lstrip("/")
        if not relative:
            continue
        without_abdata = relative.removeprefix("abdata/")
        candidates = (
            f"Imported/{relative}",
            f"Imported/abdata/{without_abdata}",
            f"Imported/{without_abdata}",
        )
        existing = next(
            (
                value
                for value in candidates
                if ensure_within_workspace(project.root, value).is_file()
            ),
            "",
        )
        if existing:
            bundle_paths.append(existing)
    for target in project.rebuild_targets:
        value = target.bundle_path
        if not value.startswith("Imported/"):
            value = f"Imported/{value}"
        bundle_paths.append(value)
    bundle_paths = list({value.casefold(): value for value in bundle_paths}.values())
    seen = {item.casefold() for item in bundle_paths}
    for local in (project.build_options.get("bundle_outputs") or {}).values():
        value = str(local).replace("\\", "/")
        if value.casefold() not in seen:
            bundle_paths.append(value)
            seen.add(value.casefold())
    for index, bundle_path in enumerate(bundle_paths, start=1):
        _check_cancel(cancel_event)
        emit(
            f"正在索引 Bundle 贴图 {index}/{len(bundle_paths)}：{Path(bundle_path).name}"
        )
        try:
            result.extend(
                index_bundle_textures(project, bundle_path, cancel_event=cancel_event)
            )
        except Exception as exc:
            emit(f"Bundle 贴图索引跳过：{bundle_path}（{exc}）")
    unique: dict[str, TextureAssetRef] = {}
    for item in result:
        unique[item.resource_id] = item
    return sorted(
        unique.values(),
        key=lambda item: (item.origin, item.name.casefold(), item.path_id),
    )


def _source_signature(project: ModProject, texture: TextureAssetRef) -> str:
    source = ensure_within_workspace(project.root, texture.source_path)
    if texture.bundle_path:
        signature = sha256_file(source)
        return hashlib.sha256(
            f"{signature}\0{texture.path_id}".encode("ascii")
        ).hexdigest()
    return sha256_file(source)


def _read_source_image(
    project: ModProject,
    texture: TextureAssetRef,
    cancel_event: threading.Event | None,
):
    from PIL import Image

    source = ensure_within_workspace(project.root, texture.source_path)
    if not texture.bundle_path:
        image = Image.open(source)
        image.load()
        return image
    _check_cancel(cancel_event)
    import UnityPy  # type: ignore

    environment = UnityPy.load(source.read_bytes())
    target = next(
        (
            obj
            for obj in environment.objects
            if _type_name(obj) == "Texture2D"
            and int(getattr(obj, "path_id", 0) or 0) == texture.path_id
        ),
        None,
    )
    if target is None:
        raise ValueError(f"Texture2D PathID 不存在：{texture.path_id}")
    data = target.read()
    image = getattr(data, "image", None)
    if callable(image):
        image = image()
    if image is None:
        raise ValueError("Texture2D 没有可解码 image。")
    image.load()
    return image


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name, suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def decode_texture_preview(
    project: ModProject,
    texture: TextureAssetRef,
    *,
    cancel_event: threading.Event | None = None,
) -> TexturePreviewResult:
    try:
        signature = _source_signature(project, texture)
    except Exception as exc:
        return TexturePreviewResult(texture.resource_id, False, errors=[str(exc)])
    cache_dir = ensure_within_workspace(
        project.root,
        f"Build/TextureCache/{signature[:24]}/{texture.path_id or texture.resource_id}",
    )
    image_path = cache_dir / "preview.png"
    thumbnail_path = cache_dir / "thumbnail.png"
    report_path = cache_dir / "preview.json"
    if report_path.is_file() and image_path.is_file() and thumbnail_path.is_file():
        try:
            payload = json.loads(report_path.read_text(encoding="utf-8"))
            result = TexturePreviewResult(**payload)
            result.cached = True
            return result
        except Exception:
            pass
    result = TexturePreviewResult(
        texture.resource_id, False, source_signature=signature
    )
    try:
        _check_cancel(cancel_event)
        image = _read_source_image(project, texture, cancel_event)
        width, height = image.size
        if width <= 0 or height <= 0:
            raise ValueError("纹理尺寸无效。")
        if width > MAX_TEXTURE_DIMENSION or height > MAX_TEXTURE_DIMENSION:
            raise ValueError(
                f"纹理尺寸超过预览上限 {MAX_TEXTURE_DIMENSION}：{width} × {height}"
            )
        if width * height > MAX_DECODED_PIXELS:
            raise ValueError("纹理解码内存超过 512 MiB 安全上限。")
        _check_cancel(cancel_event)
        rgba = image.convert("RGBA")
        alpha = rgba.getchannel("A")
        extrema = alpha.getextrema()
        has_alpha = bool(extrema and extrema[0] < 255)
        cache_dir.mkdir(parents=True, exist_ok=True)
        image_fd, pending_image = tempfile.mkstemp(
            prefix="preview-", suffix=".pending.png", dir=cache_dir
        )
        thumb_fd, pending_thumb = tempfile.mkstemp(
            prefix="thumbnail-", suffix=".pending.png", dir=cache_dir
        )
        os.close(image_fd)
        os.close(thumb_fd)
        try:
            rgba.save(pending_image, format="PNG")
            thumbnail = rgba.copy()
            thumbnail.thumbnail((THUMBNAIL_SIZE, THUMBNAIL_SIZE))
            thumbnail.save(pending_thumb, format="PNG")
            os.replace(pending_image, image_path)
            os.replace(pending_thumb, thumbnail_path)
        finally:
            Path(pending_image).unlink(missing_ok=True)
            Path(pending_thumb).unlink(missing_ok=True)
        result.ok = True
        result.image_path = str(image_path)
        result.thumbnail_path = str(thumbnail_path)
        result.width = int(width)
        result.height = int(height)
        result.mode = "RGBA"
        result.has_alpha = has_alpha
        _atomic_json(report_path, result.to_dict())
        return result
    except Exception as exc:
        result.errors.append(str(exc))
        return result


def extract_bundle_texture_copy(
    project: ModProject,
    texture: TextureAssetRef,
    *,
    cancel_event: threading.Event | None = None,
) -> str:
    if not texture.bundle_path:
        return texture.source_path
    preview = decode_texture_preview(project, texture, cancel_event=cancel_event)
    if not preview.ok:
        raise ValueError("；".join(preview.errors))
    source = Path(preview.image_path)
    safe_name = (
        "".join(
            character if character.isalnum() or character in "_-" else "_"
            for character in texture.name
        ).strip("_")
        or f"Texture2D_{texture.path_id}"
    )
    target = project.root / "Textures" / f"{safe_name}.png"
    index = 2
    while target.exists() and sha256_file(target) != sha256_file(source):
        target = project.root / "Textures" / f"{safe_name}_{index}.png"
        index += 1
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    return target.relative_to(project.root).as_posix()


def prune_texture_cache(
    project: ModProject,
    *,
    max_bytes: int = 1024 * 1024 * 1024,
    max_entries: int = 500,
) -> int:
    root = ensure_within_workspace(project.root, "Build/TextureCache")
    if not root.is_dir():
        return 0
    entries = [
        path for path in root.glob("*/*") if path.is_dir() and not path.is_symlink()
    ]
    records = []
    for path in entries:
        files = [item for item in path.rglob("*") if item.is_file()]
        size = sum(item.stat().st_size for item in files)
        modified = max((item.stat().st_mtime_ns for item in files), default=0)
        records.append((modified, size, path))
    records.sort(reverse=True)
    kept_size = 0
    removed = 0
    for index, (_modified, size, path) in enumerate(records):
        if index < max_entries and kept_size + size <= max_bytes:
            kept_size += size
            continue
        shutil.rmtree(path, ignore_errors=True)
        removed += 1
    return removed
