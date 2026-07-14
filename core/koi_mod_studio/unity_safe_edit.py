from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .project import ModProject, ensure_within_workspace, save_mod_project, sha256_file


@dataclass
class MaterialValueEdit:
    object_name: str
    property_name: str
    value: tuple[float, ...] | float
    path_id: int = 0


@dataclass
class TextureReplacement:
    object_name: str
    image_path: str
    path_id: int = 0


@dataclass
class UnitySafeEditResult:
    ok: bool
    output_path: str = ""
    applied: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _pair_key(pair: Any) -> str:
    for name in ("first", "key", "Key", "m_Key"):
        value = getattr(pair, name, None)
        if value is not None:
            return str(value)
    if isinstance(pair, (tuple, list)) and pair:
        return str(pair[0])
    return ""


def _pair_value(pair: Any) -> Any:
    for name in ("second", "value", "Value", "m_Value"):
        if hasattr(pair, name):
            return getattr(pair, name)
    if isinstance(pair, (tuple, list)) and len(pair) > 1:
        return pair[1]
    return None


def _set_color(value: Any, values: tuple[float, ...]) -> bool:
    channels = ("r", "g", "b", "a")
    changed = False
    for index, channel in enumerate(channels):
        if index < len(values) and hasattr(value, channel):
            setattr(value, channel, float(values[index]))
            changed = True
    return changed


def _find_object(
    env: Any, type_name: str, object_name: str, path_id: int = 0
) -> Any | None:
    for obj in env.objects:
        if str(getattr(getattr(obj, "type", None), "name", "")) != type_name:
            continue
        if path_id and int(getattr(obj, "path_id", 0)) != int(path_id):
            continue
        try:
            data = obj.read()
            if not object_name or str(getattr(data, "m_Name", "")) == object_name:
                return obj, data
        except Exception:
            continue
    return None


def _inventory(env: Any) -> set[tuple[str, int]]:
    return {
        (
            str(getattr(getattr(obj, "type", None), "name", "")),
            int(getattr(obj, "path_id", 0)),
        )
        for obj in env.objects
    }


def _close_environment_readers(env: Any) -> None:
    if env is None:
        return
    pending = list(getattr(env, "files", {}).values())
    seen: set[int] = set()
    while pending:
        item = pending.pop()
        if id(item) in seen:
            continue
        seen.add(id(item))
        children = getattr(item, "files", None)
        if isinstance(children, dict):
            pending.extend(children.values())
        reader = getattr(item, "reader", None)
        stream = getattr(reader, "stream", None)
        if stream is not None and hasattr(stream, "close"):
            try:
                stream.close()
            except Exception:
                pass


def _save_environment(env: Any, target: Path) -> None:
    top_files = list(env.files.values())
    if len(top_files) != 1:
        raise ValueError("安全写回仅支持包含一个顶层 Unity 文件的 Bundle。")
    top = top_files[0]
    if not hasattr(top, "save"):
        raise ValueError("当前 Unity 文件类型不支持保存。")
    try:
        data = top.save(packer="original")
    except TypeError:
        data = top.save()
    if not isinstance(data, (bytes, bytearray)):
        raise ValueError("UnityPy 未返回可写入的 Bundle 数据。")
    target.write_bytes(bytes(data))


def apply_safe_unity_edits(
    project: ModProject,
    bundle_relative_path: str,
    *,
    material_edits: list[MaterialValueEdit] | None = None,
    texture_replacements: list[TextureReplacement] | None = None,
    archive_name: str = "",
) -> UnitySafeEditResult:
    """Apply the deliberately narrow, non-structural UnityPy edit set.

    Meshes, shaders, object tables and PathIDs are never modified here.
    The Imported copy also stays untouched; output is written under Build/Edited.
    """

    result = UnitySafeEditResult(ok=False)
    env = None
    verify_env = None
    imported_rel = f"Imported/{bundle_relative_path.replace('\\', '/')}"
    try:
        source = ensure_within_workspace(project.root, imported_rel)
        if not source.is_file():
            raise FileNotFoundError(f"Imported Bundle 不存在：{bundle_relative_path}")
        import UnityPy  # type: ignore

        source_hash = sha256_file(source)
        # Loading bytes avoids UnityPy keeping a Windows file handle alive for
        # the lifetime of Environment, which would block atomic replacement.
        env = UnityPy.load(source.read_bytes())
        before = _inventory(env)
        for edit in material_edits or []:
            found = _find_object(env, "Material", edit.object_name, edit.path_id)
            if found is None:
                result.errors.append(f"Material 未找到：{edit.object_name}")
                continue
            _, data = found
            saved = getattr(data, "m_SavedProperties", None)
            changed = False
            if saved is not None and isinstance(edit.value, tuple):
                for pair in getattr(saved, "m_Colors", []) or []:
                    if _pair_key(pair) == edit.property_name:
                        changed = _set_color(_pair_value(pair), edit.value)
                        break
            elif saved is not None:
                for collection_name in ("m_Floats", "m_Ints"):
                    for pair in getattr(saved, collection_name, []) or []:
                        if _pair_key(pair) == edit.property_name:
                            value = _pair_value(pair)
                            if hasattr(pair, "second"):
                                pair.second = float(edit.value)
                                changed = True
                            elif hasattr(value, "value"):
                                value.value = float(edit.value)
                                changed = True
                            break
            if not changed:
                result.errors.append(
                    f"仅允许修改已存在的材质属性：{edit.object_name}/{edit.property_name}"
                )
                continue
            data.save()
            result.applied.append(f"Material {edit.object_name}/{edit.property_name}")

        for replacement in texture_replacements or []:
            found = _find_object(
                env, "Texture2D", replacement.object_name, replacement.path_id
            )
            if found is None:
                result.errors.append(f"Texture2D 未找到：{replacement.object_name}")
                continue
            _, data = found
            image_path = ensure_within_workspace(project.root, replacement.image_path)
            if not image_path.is_file():
                result.errors.append(f"替换图片不存在：{replacement.image_path}")
                continue
            original_format = getattr(data, "m_TextureFormat", None)
            data.image = str(image_path)
            if (
                original_format is not None
                and getattr(data, "m_TextureFormat", None) != original_format
            ):
                result.errors.append(
                    f"Texture2D 编码格式发生变化，已拒绝：{replacement.object_name}"
                )
                continue
            data.save()
            result.applied.append(f"Texture2D {replacement.object_name}")

        if result.errors:
            return result
        output = (
            project.root / "Build" / "Edited" / Path(*Path(bundle_relative_path).parts)
        )
        output.parent.mkdir(parents=True, exist_ok=True)
        _save_environment(env, output)
        verify_env = UnityPy.load(output.read_bytes())
        after = _inventory(verify_env)
        if before != after:
            output.unlink(missing_ok=True)
            result.errors.append("回读发现对象类型或 PathID 集合发生变化，已拒绝写回。")
            return result
        if sha256_file(source) != source_hash:
            output.unlink(missing_ok=True)
            result.errors.append("Imported 来源副本发生变化，已拒绝结果。")
            return result
        archive = (
            archive_name
            or f"abdata/{bundle_relative_path.replace('\\', '/').removeprefix('abdata/')}"
        )
        outputs = dict(project.build_options.get("bundle_outputs") or {})
        outputs[archive] = output.relative_to(project.root).as_posix()
        project.build_options["bundle_outputs"] = outputs
        save_mod_project(project)
        result.output_path = str(output)
        result.ok = True
        return result
    except Exception as exc:
        result.errors.append(str(exc))
        return result
    finally:
        _close_environment_readers(verify_env)
        _close_environment_readers(env)
