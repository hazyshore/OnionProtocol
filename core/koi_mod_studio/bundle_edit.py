from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .project import (
    BundleDocumentRef,
    BundleEditTransaction,
    BundleVerificationReport,
    LowLevelArtifactState,
    LowLevelEditOperation,
    ModProject,
    ensure_within_workspace,
    normalize_relative_path,
    save_mod_project,
    sha256_file,
)


SUPPORTED_LOW_LEVEL_TYPES = {
    "GameObject",
    "Transform",
    "MeshRenderer",
    "SkinnedMeshRenderer",
    "MeshFilter",
    "Mesh",
    "Material",
    "Texture2D",
    "MonoBehaviour",
}

SUPPORTED_LOW_LEVEL_OPERATIONS = {
    "rename",
    "set_property",
    "set_reference",
    "set_material",
    "set_texture",
    "replace_texture",
}

BUNDLE_COMMANDS = {
    "inspect_bundle",
    "export_asset",
    "export_fbx",
    "export_gltf",
    "replace_asset",
    "replace_mesh",
    "replace_submesh",
    "add_renderer",
    "remove_renderer",
    "add_bone",
    "remove_bone",
    "set_bone",
    "set_material",
    "set_texture",
    "save_bundle",
    "verify_bundle",
}


@dataclass
class BundleDocument:
    bundle_path: str
    source_sha256: str
    unity_version: str = ""
    objects: list[BundleDocumentRef] = field(default_factory=list)
    type_counts: dict[str, int] = field(default_factory=dict)
    unresolved_references: list[str] = field(default_factory=list)


@dataclass
class BundleEditResult:
    ok: bool
    transaction_id: str = ""
    output_path: str = ""
    archive_name: str = ""
    report_path: str = ""
    verification: BundleVerificationReport = field(
        default_factory=BundleVerificationReport
    )
    applied: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _type_name(obj: Any) -> str:
    value = getattr(getattr(obj, "type", None), "name", None)
    return str(value or getattr(obj, "type_name", "") or "")


def _path_id(value: Any) -> int:
    for name in ("path_id", "m_PathID"):
        result = getattr(value, name, None)
        if result is not None:
            try:
                return int(result)
            except (TypeError, ValueError):
                return 0
    return 0


def _bundle_relative(project: ModProject, value: str | Path) -> str:
    raw = normalize_relative_path(value, allow_empty=False)
    direct = ensure_within_workspace(project.root, raw)
    if direct.is_file():
        return raw
    candidates = (
        f"Imported/{raw}",
        f"Imported/abdata/{raw.removeprefix('abdata/')}",
    )
    for candidate in candidates:
        if ensure_within_workspace(project.root, candidate).is_file():
            return candidate
    raise FileNotFoundError(f"Bundle 不存在于项目工作区：{raw}")


def _unity_version(environment: Any) -> str:
    versions: set[str] = set()
    for item in getattr(environment, "files", {}).values():
        value = str(
            getattr(item, "version_engine", "")
            or getattr(item, "unity_version", "")
            or ""
        )
        if value:
            versions.add(value)
    return sorted(versions)[0] if len(versions) == 1 else ", ".join(sorted(versions))


def _walk_references(value: Any, output: set[int], seen: set[int]) -> None:
    if value is None or isinstance(value, (str, bytes, bytearray, int, float, bool)):
        return
    identity = id(value)
    if identity in seen:
        return
    seen.add(identity)
    path_id = _path_id(value)
    if path_id:
        output.add(path_id)
        return
    if isinstance(value, dict):
        for item in value.values():
            _walk_references(item, output, seen)
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            _walk_references(item, output, seen)
        return
    values = getattr(value, "__dict__", None)
    if isinstance(values, dict):
        for key, item in values.items():
            if isinstance(key, str) and not key.startswith("__"):
                _walk_references(item, output, seen)


def _object_name(data: Any, type_name: str, path_id: int) -> str:
    return str(
        getattr(data, "m_Name", "")
        or getattr(getattr(data, "m_GameObject", None), "name", "")
        or f"{type_name}_{path_id}"
    )


def inspect_bundle_document(
    project: ModProject,
    bundle_path: str | Path,
    *,
    main_data: str = "",
) -> BundleDocument:
    """Index a Bundle from project-owned storage without modifying it."""

    relative = _bundle_relative(project, bundle_path)
    source = ensure_within_workspace(project.root, relative)
    import UnityPy  # type: ignore

    environment = UnityPy.load(source.read_bytes())
    records: list[BundleDocumentRef] = []
    inbound: dict[int, set[int]] = {}
    known_ids = {
        int(getattr(obj, "path_id", 0) or 0)
        for obj in getattr(environment, "objects", [])
    }
    unresolved: list[str] = []
    type_counts: dict[str, int] = {}
    for obj in getattr(environment, "objects", []):
        path_id = int(getattr(obj, "path_id", 0) or 0)
        type_name = _type_name(obj)
        type_counts[type_name] = type_counts.get(type_name, 0) + 1
        try:
            data = obj.read()
            refs: set[int] = set()
            _walk_references(data, refs, set())
            refs.discard(path_id)
            for reference in refs:
                inbound.setdefault(reference, set()).add(path_id)
                if reference not in known_ids:
                    unresolved.append(f"{path_id}->{reference}")
            name = _object_name(data, type_name, path_id)
        except Exception:
            refs = set()
            name = f"{type_name}_{path_id}"
        records.append(
            BundleDocumentRef(
                bundle_path=relative,
                type_name=type_name,
                name=name,
                path_id=path_id,
                main_data=main_data,
                references=sorted(refs),
            )
        )
    for record in records:
        record.referenced_by = sorted(inbound.get(record.path_id, set()))
    try:
        from .analysis import analyze_imported_bundle

        analysis_path = relative.removeprefix("Imported/")
        analysis = analyze_imported_bundle(project, analysis_path)
        details_by_id = {item.path_id: item for item in analysis.objects}
        for record in records:
            detail = details_by_id.get(record.path_id)
            if detail is not None:
                record.hierarchy_path = detail.hierarchy_path
                if detail.name:
                    record.name = detail.name
                record.references = sorted(
                    set(record.references) | set(detail.references)
                )
                record.referenced_by = sorted(
                    set(record.referenced_by) | set(detail.referenced_by)
                )
    except Exception:
        # The low-level index remains useful for Bundle files whose UnityPy
        # typetree cannot be fully interpreted by the fast hierarchy adapter.
        pass
    # Indexing is intentionally read-only.  Callers that want to cache the
    # document graph must explicitly assign it to the project and save it.
    save_mod_project(project)
    return BundleDocument(
        bundle_path=relative,
        source_sha256=sha256_file(source),
        unity_version=_unity_version(environment),
        objects=records,
        type_counts=type_counts,
        unresolved_references=sorted(set(unresolved)),
    )


def _fingerprint(
    source_sha256: str, operations: Iterable[LowLevelEditOperation]
) -> str:
    payload = [
        {
            "operation_id": item.operation_id,
            "operation_type": item.operation_type,
            "object_type": item.object_type,
            "object_name": item.object_name,
            "path_id": item.path_id,
            "typetree_path": item.typetree_path,
            "new_value": item.new_value,
            "replacement_path": item.replacement_path,
            "enabled": item.enabled,
        }
        for item in operations
    ]
    return hashlib.sha256(
        (
            source_sha256
            + "\0"
            + json.dumps(payload, sort_keys=True, ensure_ascii=False)
        ).encode("utf-8")
    ).hexdigest()


def create_bundle_transaction(
    project: ModProject,
    bundle_path: str | Path,
    operations: Iterable[LowLevelEditOperation],
    *,
    target_id: str = "",
) -> BundleEditTransaction:
    relative = _bundle_relative(project, bundle_path)
    source = ensure_within_workspace(project.root, relative)
    target = (
        target_id.strip() or hashlib.sha256(relative.encode("utf-8")).hexdigest()[:12]
    )
    root = project.root / "Build" / "LowLevel" / target
    baseline = root / "Baseline" / source.name
    working = root / "Working" / source.name
    output = (
        root
        / "Generated"
        / (f"{source.stem}__onion_{target}{source.suffix or '.unity3d'}")
    )
    pending = root / f".{target}.pending"
    if pending.exists():
        shutil.rmtree(pending, ignore_errors=True)
    try:
        (pending / "Baseline").mkdir(parents=True)
        (pending / "Working").mkdir(parents=True)
        shutil.copy2(source, pending / "Baseline" / source.name)
        shutil.copy2(source, pending / "Working" / source.name)
        if sha256_file(source) != sha256_file(pending / "Baseline" / source.name):
            raise RuntimeError("Bundle 基线快照哈希不一致。")
        root.mkdir(parents=True, exist_ok=True)
        for directory in (root / "Baseline", root / "Working"):
            if directory.exists():
                shutil.rmtree(directory)
        os.replace(pending / "Baseline", root / "Baseline")
        os.replace(pending / "Working", root / "Working")
    finally:
        shutil.rmtree(pending, ignore_errors=True)
    values = [item for item in operations]
    transaction = BundleEditTransaction(
        target_id=target,
        bundle_path=relative,
        baseline_path=baseline.relative_to(project.root).as_posix(),
        working_path=working.relative_to(project.root).as_posix(),
        output_path=output.relative_to(project.root).as_posix(),
        source_sha256=sha256_file(source),
        input_fingerprint=_fingerprint(sha256_file(source), values),
        operations=values,
    )
    project.bundle_transactions = [
        item
        for item in project.bundle_transactions
        if item.transaction_id != transaction.transaction_id
        and item.target_id != target
    ] + [transaction]
    save_mod_project(project)
    return transaction


def _find_object(environment: Any, operation: LowLevelEditOperation) -> Any:
    candidates = []
    for obj in getattr(environment, "objects", []):
        if (
            operation.path_id
            and int(getattr(obj, "path_id", 0) or 0) != operation.path_id
        ):
            continue
        if operation.object_type and _type_name(obj) != operation.object_type:
            continue
        if operation.object_name:
            try:
                if (
                    _object_name(obj.read(), _type_name(obj), _path_id(obj))
                    != operation.object_name
                ):
                    continue
            except Exception:
                continue
        candidates.append(obj)
    if len(candidates) != 1:
        raise ValueError(
            f"低层操作目标必须唯一：{operation.object_type}/{operation.object_name}/PathID {operation.path_id}，匹配 {len(candidates)}"
        )
    return candidates[0]


def _path_tokens(value: str) -> list[str | int]:
    raw = value.strip().replace("[", ".").replace("]", "")
    result: list[str | int] = []
    for token in raw.split("."):
        if not token:
            continue
        result.append(int(token) if token.isdigit() else token)
    if not result:
        raise ValueError("Typetree 属性路径不能为空。")
    return result


def _child(container: Any, token: str | int | tuple[int, str]) -> Any:
    if isinstance(token, tuple):
        index, field_name = token
        value = container[index]
        if field_name in {"first", "key", "Key", "m_Key"}:
            return value[0]
        if field_name in {"second", "value", "Value", "m_Value"}:
            return value[1]
        raise KeyError(field_name)
    if isinstance(token, int):
        return container[token]
    if isinstance(container, dict):
        return container[token]
    return getattr(container, token)


def _set_child(container: Any, token: str | int | tuple[int, str], value: Any) -> None:
    if isinstance(token, tuple):
        index, field_name = token
        pair = container[index]
        if field_name in {"first", "key", "Key", "m_Key"}:
            container[index] = (value, pair[1])
            return
        if field_name in {"second", "value", "Value", "m_Value"}:
            container[index] = (pair[0], value)
            return
        raise KeyError(field_name)
    if isinstance(token, int):
        container[token] = value
    elif isinstance(container, dict):
        container[token] = value
    else:
        setattr(container, token, value)


def _resolve_parent(data: Any, path: str) -> tuple[Any, str | int | tuple[int, str]]:
    tokens = _path_tokens(path)
    current = data
    for index, token in enumerate(tokens[:-1]):
        if (
            isinstance(current, list)
            and isinstance(token, int)
            and index + 1 == len(tokens) - 1
            and isinstance(tokens[index + 1], str)
            and tokens[index + 1]
            in {"first", "second", "key", "value", "Key", "Value", "m_Key", "m_Value"}
        ):
            return current, (token, str(tokens[index + 1]))
        current = _child(current, token)
    return current, tokens[-1]


def _json_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    path_id = _path_id(value)
    if path_id:
        return {
            "m_PathID": path_id,
            "m_FileID": int(getattr(value, "m_FileID", 0) or 0),
        }
    return str(value)


def _apply_operation(
    project: ModProject,
    environment: Any,
    operation: LowLevelEditOperation,
    *,
    experimental: bool,
) -> str:
    if operation.operation_type not in SUPPORTED_LOW_LEVEL_OPERATIONS:
        raise ValueError(f"尚不支持的低层操作：{operation.operation_type}")
    if operation.object_type not in SUPPORTED_LOW_LEVEL_TYPES and not experimental:
        raise ValueError(f"对象类型默认只读：{operation.object_type}")
    obj = _find_object(environment, operation)
    data = obj.read()
    if operation.operation_type == "rename":
        parent, token = data, "m_Name"
    else:
        parent, token = _resolve_parent(data, operation.typetree_path)
    old_value = _child(parent, token)
    operation.old_value = _json_value(old_value)
    if operation.operation_type == "set_reference":
        if not hasattr(old_value, "m_PathID"):
            raise ValueError("目标属性不是 PPtr 引用。")
        old_value.m_PathID = int(operation.new_value or 0)
    elif operation.operation_type in {"set_texture", "replace_texture"}:
        if operation.object_type == "Texture2D" and operation.replacement_path:
            image = ensure_within_workspace(project.root, operation.replacement_path)
            if not image.is_file():
                raise FileNotFoundError(f"替换贴图不存在：{operation.replacement_path}")
            setattr(data, "image", str(image))
        elif hasattr(old_value, "m_PathID"):
            old_value.m_PathID = int(operation.new_value or 0)
        else:
            raise ValueError("贴图操作目标必须是 Texture2D 或 PPtr 属性。")
    else:
        _set_child(parent, token, operation.new_value)
    data.save()
    operation.applied = True
    operation.status = "applied"
    operation.error = ""
    return f"{operation.operation_type} {operation.object_type}/{operation.path_id} {operation.typetree_path}"


def _save_environment(environment: Any, path: Path) -> None:
    files = list(getattr(environment, "files", {}).values())
    if len(files) != 1 or not hasattr(files[0], "save"):
        raise ValueError("低层写回仅支持单顶层 Unity Bundle。")
    try:
        raw = files[0].save(packer="original")
    except TypeError:
        raw = files[0].save()
    if not isinstance(raw, (bytes, bytearray)):
        raise ValueError("UnityPy 未返回可写入的 Bundle 字节。")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(raw))


def _inventory(environment: Any) -> dict[int, str]:
    return {
        int(getattr(obj, "path_id", 0) or 0): _type_name(obj)
        for obj in getattr(environment, "objects", [])
    }


def verify_bundle_output(
    baseline: Path,
    output: Path,
    *,
    expected_version: str = "",
) -> BundleVerificationReport:
    import UnityPy  # type: ignore

    report = BundleVerificationReport(bundle_path=str(output))
    if not baseline.is_file() or not output.is_file():
        report.errors.append("Bundle 基线或输出不存在。")
        return report
    try:
        before_env = UnityPy.load(baseline.read_bytes())
        after_env = UnityPy.load(output.read_bytes())
        before = _inventory(before_env)
        after = _inventory(after_env)
        report.path_ids_before = sorted(before)
        report.path_ids_after = sorted(after)
        report.object_count = len(after)
        report.unity_version = _unity_version(after_env)
        if before != after:
            missing = sorted(set(before) - set(after))
            added = sorted(set(after) - set(before))
            changed = sorted(
                path_id
                for path_id in set(before) & set(after)
                if before[path_id] != after[path_id]
            )
            report.errors.append(
                f"对象表或 PathID 发生变化：删除 {missing}，新增 {added}，类型变化 {changed}"
            )
        if (
            expected_version
            and report.unity_version
            and expected_version not in report.unity_version
        ):
            report.errors.append(
                f"Bundle Unity 版本 {report.unity_version} 不符合 {expected_version}。"
            )
        report.ok = not report.errors
    except Exception as exc:
        report.errors.append(f"Bundle 回读失败：{exc}")
    return report


def apply_bundle_transaction(
    project: ModProject,
    transaction: BundleEditTransaction,
    *,
    experimental: bool = False,
) -> BundleEditResult:
    result = BundleEditResult(False, transaction_id=transaction.transaction_id)
    source = ensure_within_workspace(project.root, transaction.bundle_path)
    baseline = ensure_within_workspace(project.root, transaction.baseline_path)
    working = ensure_within_workspace(project.root, transaction.working_path)
    output = ensure_within_workspace(project.root, transaction.output_path)
    pending_fd = -1
    pending_name = ""
    try:
        if sha256_file(source) != transaction.source_sha256:
            raise RuntimeError("来源 Bundle 在事务执行前发生变化。")
        if sha256_file(baseline) != transaction.source_sha256:
            raise RuntimeError("事务 Baseline 与来源哈希不一致。")
        import UnityPy  # type: ignore

        environment = UnityPy.load(working.read_bytes())
        for operation in transaction.operations:
            if not operation.enabled:
                continue
            try:
                result.applied.append(
                    _apply_operation(
                        project, environment, operation, experimental=experimental
                    )
                )
            except Exception as exc:
                operation.status = "failed"
                operation.error = str(exc)
                raise
        output.parent.mkdir(parents=True, exist_ok=True)
        pending_fd, pending_name = tempfile.mkstemp(
            prefix=output.name + ".", suffix=".pending", dir=str(output.parent)
        )
        os.close(pending_fd)
        pending_fd = -1
        pending = Path(pending_name)
        _save_environment(environment, pending)
        verification = verify_bundle_output(
            baseline,
            pending,
            expected_version="5.6.2f1" if project.target_game == "kk" else "2019.4.9f1",
        )
        result.verification = verification
        if not verification.ok:
            raise RuntimeError("；".join(verification.errors))
        os.replace(pending, output)
        if sha256_file(source) != transaction.source_sha256:
            output.unlink(missing_ok=True)
            raise RuntimeError("来源 Bundle 在事务执行期间发生变化。")
        report_dir = output.parent.parent / "Reports"
        report_dir.mkdir(parents=True, exist_ok=True)
        report_path = report_dir / "bundle_edit.json"
        report_path.write_text(
            json.dumps(
                {
                    "transaction": asdict(transaction),
                    "verification": asdict(verification),
                    "applied": result.applied,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        transaction.status = "verified"
        transaction.report_path = report_path.relative_to(project.root).as_posix()
        archive_name = "abdata/" + transaction.bundle_path.removeprefix(
            "Imported/"
        ).removeprefix("abdata/")
        outputs = dict(project.build_options.get("bundle_outputs") or {})
        outputs[archive_name] = output.relative_to(project.root).as_posix()
        project.build_options["bundle_outputs"] = outputs
        project.bundle_verification[transaction.target_id] = verification
        project.low_level_artifacts[transaction.target_id] = LowLevelArtifactState(
            input_fingerprint=transaction.input_fingerprint,
            baseline_sha256=transaction.source_sha256,
            build_report=transaction.report_path,
            output_bundle=output.relative_to(project.root).as_posix(),
            verified=True,
        )
        save_mod_project(project)
        result.ok = True
        result.output_path = str(output)
        result.archive_name = archive_name
        result.report_path = str(report_path)
        return result
    except Exception as exc:
        transaction.status = "failed"
        result.errors.append(str(exc))
        output.unlink(missing_ok=True)
        save_mod_project(project)
        return result
    finally:
        if pending_fd >= 0:
            os.close(pending_fd)
        if pending_name:
            Path(pending_name).unlink(missing_ok=True)


def export_bundle_asset(
    project: ModProject,
    bundle_path: str | Path,
    path_id: int,
    destination: str | Path,
) -> Path:
    relative = _bundle_relative(project, bundle_path)
    source = ensure_within_workspace(project.root, relative)
    target = Path(destination).resolve()
    import UnityPy  # type: ignore

    environment = UnityPy.load(source.read_bytes())
    obj = next(
        (
            value
            for value in getattr(environment, "objects", [])
            if int(getattr(value, "path_id", 0) or 0) == int(path_id)
        ),
        None,
    )
    if obj is None:
        raise ValueError(f"Bundle 对象不存在：PathID {path_id}")
    type_name = _type_name(obj)
    target.parent.mkdir(parents=True, exist_ok=True)
    if type_name == "Shader":
        target.write_bytes(bytes(obj.get_raw_data()))
        return target
    data = obj.read()
    if type_name in {"Texture2D", "Cubemap"}:
        image = getattr(data, "image", None)
        if image is None:
            raise ValueError(f"{type_name} 无法解码。")
        image.save(target)
    elif type_name == "AudioClip":
        samples = getattr(data, "samples", None)
        if not isinstance(samples, dict) or len(samples) != 1:
            raise ValueError("AudioClip 必须包含唯一可导出的音频样本。")
        sample_name, raw = next(iter(samples.items()))
        if not target.suffix:
            target = target.with_suffix(Path(sample_name).suffix or ".wav")
        target.write_bytes(bytes(raw))
    elif type_name == "TextAsset":
        raw = getattr(data, "m_Script", b"")
        target.write_bytes(raw.encode("utf-8") if isinstance(raw, str) else bytes(raw))
    elif type_name == "MonoBehaviour" and target.suffix.casefold() == ".bin":
        target.write_bytes(bytes(obj.get_raw_data()))
    else:
        try:
            serialized = obj.read_typetree()
        except Exception:
            serialized = getattr(data, "__dict__", {})
        payload = {
            "type": type_name,
            "path_id": int(path_id),
            "name": _object_name(data, type_name, int(path_id)),
            "data": _json_value(serialized),
        }
        target.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    return target


def run_bundle_command(
    project: ModProject,
    command: str,
    *,
    bundle_path: str | Path = "",
    path_id: int = 0,
    destination: str | Path = "",
    transaction: BundleEditTransaction | None = None,
    experimental: bool = False,
) -> Any:
    """Dispatch the public SB3-style Bundle command set.

    Commands which require Unity's importer (FBX export and Mesh surgery)
    deliberately return a clear capability error here; the Unity Bridge owns
    those commands so the Python low-level editor never guesses at import
    semantics.
    """

    if command not in BUNDLE_COMMANDS:
        raise ValueError(f"不支持的 Bundle 命令：{command}")
    if command == "inspect_bundle":
        return inspect_bundle_document(project, bundle_path)
    if command == "export_asset":
        if not destination:
            raise ValueError("导出 Bundle 对象需要 destination。")
        return export_bundle_asset(project, bundle_path, path_id, destination)
    if command == "export_fbx":
        if not destination:
            raise ValueError("导出 FBX 需要 destination。")
        from .bundle_patch import export_bundle_renderer_fbx

        return export_bundle_renderer_fbx(
            project, bundle_path, path_id, destination
        )
    if command == "export_gltf":
        if not destination:
            raise ValueError("导出 GLB 需要 destination。")
        from .bundle_patch import export_bundle_renderer_glb

        return export_bundle_renderer_glb(
            project, bundle_path, path_id, destination
        )
    if command == "save_bundle":
        if transaction is None:
            raise ValueError("保存 Bundle 需要 BundleEditTransaction。")
        return apply_bundle_transaction(project, transaction, experimental=experimental)
    if command == "verify_bundle":
        if transaction is None:
            raise ValueError("验证 Bundle 需要包含 Baseline 和输出路径的事务。")
        return verify_bundle_output(
            ensure_within_workspace(project.root, transaction.baseline_path),
            ensure_within_workspace(project.root, transaction.output_path),
            expected_version="5.6.2f1" if project.target_game == "kk" else "2019.4.9f1",
        )
    raise ValueError(
        f"Bundle 命令 {command} 必须通过 Renderer/Frame/Bone 编辑事务执行。"
    )
