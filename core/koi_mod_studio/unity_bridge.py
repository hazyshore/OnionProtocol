from __future__ import annotations

import json
import queue
import re
import shutil
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .project import (
    AnalysisCacheRef,
    ModProject,
    RebuildTarget,
    ensure_within_workspace,
    save_mod_project,
    sha256_file,
)


UNITY_REQUIREMENTS = {"kk": "5.6.2f1", "kks": "2019.4.9f1"}
UNITY_EVENT_PREFIX = "ONION_EVENT "
IGNORED_TEMPLATE_DIRS = {"Library", "Temp", "Logs", "obj", ".git", ".vs"}
UNITY_COMMANDS = {
    "analyze",
    "build",
    "inspect_bundle",
    "extract_target",
    "export_gltf",
    "analyze_replacement",
    "rebuild_bundle",
    "verify_rebuild",
}


@dataclass
class UnityEnvironmentStatus:
    ok: bool
    expected_version: str
    detected_version: str = ""
    editor_path: str = ""
    template_path: str = ""
    license_status: str = "构建时由 Unity 验证"
    messages: list[str] = field(default_factory=list)


@dataclass
class UnityBuildResult:
    ok: bool
    exit_code: int = -1
    request_path: str = ""
    result_path: str = ""
    log_path: str = ""
    bundle_outputs: dict[str, str] = field(default_factory=dict)
    preview_paths: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    cancelled: bool = False
    command: str = "build"
    analysis: dict = field(default_factory=dict)
    rebuild: dict = field(default_factory=dict)
    export_paths: list[str] = field(default_factory=list)


def _version_from_path(path: Path) -> str:
    pattern = re.compile(r"\b(\d+\.\d+\.\d+[abfp]\d+)\b", re.IGNORECASE)
    for part in [path.name, *[parent.name for parent in path.parents[:5]]]:
        match = pattern.search(part)
        if match:
            return match.group(1)
    return ""


def detect_unity_version(editor_path: str | Path, *, timeout: float = 12.0) -> str:
    editor = Path(editor_path)
    if editor.is_dir():
        editor = (
            editor / "Editor" / "Unity.exe"
            if (editor / "Editor" / "Unity.exe").exists()
            else editor / "Unity.exe"
        )
    if not editor.is_file():
        return ""
    inferred = _version_from_path(editor)
    if inferred:
        return inferred
    try:
        result = subprocess.run(
            [str(editor), "-version"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        text = f"{result.stdout}\n{result.stderr}"
        match = re.search(r"\b(\d+\.\d+\.\d+[abfp]\d+)\b", text, re.IGNORECASE)
        if match:
            return match.group(1)
    except Exception:
        pass
    return inferred


def validate_unity_environment(project: ModProject) -> UnityEnvironmentStatus:
    expected = UNITY_REQUIREMENTS[project.target_game]
    editor = Path(project.unity_editor)
    if editor.is_dir():
        nested = editor / "Editor" / "Unity.exe"
        editor = nested if nested.exists() else editor / "Unity.exe"
    template = Path(project.unity_template)
    messages: list[str] = []
    if not editor.is_file():
        messages.append("Unity Editor 路径无效。")
    detected = detect_unity_version(editor) if editor.is_file() else ""
    if detected != expected:
        messages.append(
            f"Unity 版本必须为 {expected}，当前检测到 {detected or '未知'}。"
        )
    if not template.is_dir():
        messages.append("Mod 模板工程路径无效。")
    else:
        project_version = template / "ProjectSettings" / "ProjectVersion.txt"
        if not project_version.is_file():
            messages.append("模板工程缺少 ProjectSettings/ProjectVersion.txt。")
        else:
            text = project_version.read_text(encoding="utf-8", errors="replace")
            if expected not in text:
                messages.append(f"模板工程不是目标 Unity {expected}。")
        if not (template / "Assets").is_dir():
            messages.append("模板工程缺少 Assets 目录。")
    return UnityEnvironmentStatus(
        ok=not messages,
        expected_version=expected,
        detected_version=detected,
        editor_path=str(editor),
        template_path=str(template),
        license_status="构建时由 Unity 验证",
        messages=messages,
    )


def _copy_template(source: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    for child in source.iterdir():
        if child.name in IGNORED_TEMPLATE_DIRS:
            continue
        target = destination / child.name
        if child.is_dir():
            shutil.copytree(
                child,
                target,
                dirs_exist_ok=True,
                ignore=shutil.ignore_patterns(*IGNORED_TEMPLATE_DIRS),
            )
        elif child.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(child, target)


def _target_payload(project: ModProject, target: RebuildTarget) -> dict:
    from .rebuild import safe_split_bundle_path

    baseline = project.root / "Build" / "Rebuild" / target.target_id / "Baseline"
    bundle_clean = target.bundle_path.removeprefix("Imported/")
    return {
        "targetId": target.target_id,
        "bundlePath": target.bundle_path,
        "bundleSnapshotPath": str(baseline.joinpath(*Path(bundle_clean).parts)),
        "verificationBundlePath": str(
            ensure_within_workspace(project.root, target.artifact.output_bundle)
        )
        if target.artifact.output_bundle
        else "",
        "mainData": target.main_data,
        "outputStrategy": target.output_strategy,
        "outputBundleName": target.bundle_path
        if target.output_strategy == "replace_bundle"
        else safe_split_bundle_path(target.bundle_path, target.target_id),
        "dependencyPaths": [
            str(baseline.joinpath(*Path(path.removeprefix("Imported/")).parts))
            for path in target.dependency_paths
        ],
        "operations": [
            {
                "operationId": operation.operation_id,
                "operationType": operation.operation_type,
                "targetRendererPath": operation.target_renderer_path,
                "targetSubmesh": operation.target_submesh,
                "sourceAssetId": operation.source_asset_id,
                "sourceRendererPath": operation.source_renderer_path,
                "sourceSubmesh": operation.source_submesh,
                "targetParentPath": operation.target_parent_path,
                "normalStrategy": operation.transfer.normal_strategy,
                "boneStrategy": operation.transfer.bone_strategy,
                "blendShapePolicy": operation.transfer.blend_shape_policy,
                "nearestMaxDistance": operation.transfer.nearest_max_distance,
                "recalculateAngle": operation.transfer.recalculate_angle,
            }
            for operation in target.operations
            if operation.enabled
        ],
        "componentDecisions": [
            {
                "componentPath": item.component_path,
                "typeName": item.type_name,
                "action": item.action,
                "reason": item.reason,
            }
            for item in target.component_decisions
        ],
    }


def prepare_unity_project(
    project: ModProject,
    bridge_source: str | Path,
    *,
    command: str = "build",
    target_id: str = "",
) -> dict:
    if command not in UNITY_COMMANDS:
        raise ValueError(f"不支持的 Unity 命令：{command}")
    status = validate_unity_environment(project)
    if not status.ok:
        raise ValueError("；".join(status.messages))
    unity_project = project.root / "UnityProject"
    _copy_template(Path(project.unity_template), unity_project)
    bridge_target = unity_project / "Assets" / "Editor" / "OnionModBuilder.cs"
    bridge_target.parent.mkdir(parents=True, exist_ok=True)
    bridge_source_path = Path(bridge_source)
    for source_file in bridge_source_path.parent.glob("*.cs"):
        shutil.copy2(source_file, bridge_target.parent / source_file.name)

    generated_root = unity_project / "Assets" / "OnionGenerated" / project.project_id
    if generated_root.exists():
        shutil.rmtree(generated_root)
    generated_root.mkdir(parents=True, exist_ok=True)
    copied_paths: dict[str, str] = {}
    for index, asset in enumerate(project.assets):
        source = ensure_within_workspace(project.root, asset.source_path)
        target = generated_root / f"{index:03d}_{source.name}"
        shutil.copy2(source, target)
        copied_paths[asset.source_path] = target.relative_to(unity_project).as_posix()
    mapping_index = len(project.assets)
    for asset in project.assets:
        for texture_path in asset.material_slots.values():
            if texture_path in copied_paths:
                continue
            source = ensure_within_workspace(project.root, texture_path)
            target = generated_root / f"{mapping_index:03d}_{source.name}"
            mapping_index += 1
            shutil.copy2(source, target)
            copied_paths[texture_path] = target.relative_to(unity_project).as_posix()
    request_assets: list[dict] = []
    for index, asset in enumerate(project.assets):
        source = ensure_within_workspace(project.root, asset.source_path)
        asset_path = copied_paths[asset.source_path]
        bindings = []
        for binding in asset.material_bindings:
            textures = [
                {
                    "propertyName": property_name,
                    "textureAssetPath": copied_paths.get(texture_path, ""),
                }
                for property_name, texture_path in binding.texture_slots.items()
            ]
            bindings.append(
                {
                    "rendererPath": binding.renderer_path,
                    "slotIndex": binding.slot_index,
                    "materialName": binding.source_material,
                    "shader": binding.shader,
                    "textureAssetPath": next(
                        (
                            item["textureAssetPath"]
                            for item in textures
                            if item["propertyName"] == "_MainTex"
                        ),
                        "",
                    ),
                    "textures": textures,
                    "floatProperties": [
                        {"propertyName": key, "value": value}
                        for key, value in binding.float_properties.items()
                    ],
                    "colorProperties": [
                        {"propertyName": key, "value": value}
                        for key, value in binding.color_properties.items()
                    ],
                }
            )
        request_assets.append(
            {
                "kind": asset.kind,
                "resourceId": asset.resource_id,
                "assetPath": asset_path,
                "name": asset.name or source.stem,
                "bundleName": asset.bundle_name,
                "prefabName": asset.prefab_name or asset.name or source.stem,
                "shader": asset.shader,
                "attachmentPoint": asset.attachment_point,
                "prefab": {
                    "rootName": asset.prefab.root_name or asset.prefab_name,
                    "layer": asset.prefab.layer,
                    "attachmentPoint": asset.prefab.attachment_point,
                    "generationMode": asset.prefab.generation_mode
                    or ("accessory" if project.mod_type == "accessory" else "skinned"),
                    "position": asset.prefab.position,
                    "rotation": asset.prefab.rotation,
                    "scale": asset.prefab.scale,
                },
                "requiredBones": asset.required_bones,
                "materialSlots": bindings,
            }
        )
    if project.thumbnail_path:
        thumb = ensure_within_workspace(project.root, project.thumbnail_path)
        thumb_target = generated_root / f"thumbnail{thumb.suffix.lower()}"
        shutil.copy2(thumb, thumb_target)
        request_assets.append(
            {
                "kind": "thumbnail",
                "assetPath": thumb_target.relative_to(unity_project).as_posix(),
                "name": thumb.stem,
                "bundleName": str(
                    project.build_options.get("thumbnail_bundle")
                    or f"chara/onion/{project.project_id}/thumb.unity3d"
                ),
                "prefabName": "",
                "shader": "",
                "attachmentPoint": "",
                "requiredBones": [],
            }
        )
    build_output = project.root / "Build" / "Unity"
    if build_output.exists():
        shutil.rmtree(build_output)
    build_output.mkdir(parents=True, exist_ok=True)
    preview_output = (
        project.root / "Build" / "Rebuild"
        if command not in {"analyze", "build"}
        else project.root / "Build" / "Preview"
    )
    if command in {"analyze", "build"} and preview_output.exists():
        shutil.rmtree(preview_output)
    preview_output.mkdir(parents=True, exist_ok=True)
    result_path = project.root / "Build" / "unity_result.json"
    targets = project.rebuild_targets
    if target_id:
        targets = [item for item in targets if item.target_id == target_id]
        if not targets:
            raise ValueError(f"找不到重建目标：{target_id}")
    if command in UNITY_COMMANDS - {"analyze", "build"}:
        from .rebuild import snapshot_rebuild_inputs

        for target in targets:
            snapshot_rebuild_inputs(project, target)
    request = {
        # v3 is a strict superset of the existing analyze/build payload.  The
        # Editor bridge still accepts v2 requests for older projects, while all
        # new requests carry one protocol version consistently.
        "schemaVersion": 3,
        "command": command,
        "requestId": uuid.uuid4().hex,
        "projectId": project.project_id,
        "targetGame": project.target_game,
        "modType": project.mod_type,
        "unityProjectPath": str(unity_project),
        "outputPath": str(build_output),
        "previewPath": str(preview_output),
        "resultPath": str(result_path),
        "assets": request_assets,
        "rebuildTargets": [_target_payload(project, target) for target in targets],
    }
    request_path = project.root / "Build" / "unity_request.json"
    request_path.write_text(
        json.dumps(request, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return {
        "request": request,
        "request_path": request_path,
        "result_path": result_path,
        "build_output": build_output,
    }


def run_unity_build(
    project: ModProject,
    bridge_source: str | Path,
    *,
    status_callback: Callable[[str], None] | None = None,
    cancel_event: threading.Event | None = None,
    timeout: float = 1800.0,
    command: str = "build",
    target_id: str = "",
) -> UnityBuildResult:
    prepared = prepare_unity_project(
        project, bridge_source, command=command, target_id=target_id
    )
    request_path: Path = prepared["request_path"]
    result_path: Path = prepared["result_path"]
    build_output: Path = prepared["build_output"]
    result_path.unlink(missing_ok=True)
    log_path = project.root / "reports" / "unity_build.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    editor = Path(project.unity_editor)
    if editor.is_dir():
        editor = (
            editor / "Editor" / "Unity.exe"
            if (editor / "Editor" / "Unity.exe").exists()
            else editor / "Unity.exe"
        )
    process_command = [
        str(editor),
        "-batchmode",
        "-nographics",
        "-quit",
        "-projectPath",
        str(project.root / "UnityProject"),
        "-executeMethod",
        "OnionModBuilder.Run",
        "-onionRequest",
        str(request_path),
        "-logFile",
        "-",
    ]
    process = subprocess.Popen(
        process_command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        bufsize=1,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    started = time.monotonic()
    lines: list[str] = []
    output_queue: queue.Queue[str | None] = queue.Queue()

    def read_output() -> None:
        assert process.stdout is not None
        try:
            for output_line in process.stdout:
                output_queue.put(output_line)
        finally:
            output_queue.put(None)

    reader_thread = threading.Thread(
        target=read_output, name="OnionUnityLogReader", daemon=True
    )
    reader_thread.start()
    try:
        output_done = False
        while True:
            try:
                line = output_queue.get(timeout=0.1)
            except queue.Empty:
                line = ""
            if line is None:
                output_done = True
            elif line:
                lines.append(line)
                if UNITY_EVENT_PREFIX in line and status_callback:
                    event_payload = line.split(UNITY_EVENT_PREFIX, 1)[1].strip()
                    try:
                        event = json.loads(event_payload)
                        status_callback(str(event.get("message") or event_payload))
                    except Exception:
                        status_callback(event_payload)
            if cancel_event is not None and cancel_event.is_set():
                process.terminate()
                try:
                    process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    process.kill()
                reader_thread.join(timeout=2)
                return UnityBuildResult(
                    False,
                    process.returncode or -1,
                    str(request_path),
                    str(result_path),
                    str(log_path),
                    cancelled=True,
                    command=command,
                )
            if time.monotonic() - started > timeout:
                process.kill()
                reader_thread.join(timeout=2)
                return UnityBuildResult(
                    False,
                    -1,
                    str(request_path),
                    str(result_path),
                    str(log_path),
                    errors=["Unity 任务超时。"],
                    command=command,
                )
            if process.poll() is not None and output_done:
                break
    finally:
        reader_thread.join(timeout=2)
        log_path.write_text("".join(lines), encoding="utf-8", errors="replace")
    exit_code = int(process.returncode or 0)
    payload: dict = {}
    if result_path.is_file():
        try:
            payload = json.loads(result_path.read_text(encoding="utf-8"))
        except Exception as exc:
            payload = {"ok": False, "errors": [f"Unity 结果 JSON 无法解析：{exc}"]}
    else:
        payload = {"ok": False, "errors": ["Unity 未生成结果文件。"]}
    bundle_outputs: dict[str, str] = {}
    build_commands = {"build", "rebuild_bundle"}
    if command in build_commands and exit_code == 0 and payload.get("ok"):
        for bundle_name in payload.get("bundles", []) or []:
            relative = str(bundle_name).replace("\\", "/").strip("/")
            path = build_output.joinpath(*Path(relative).parts)
            if not path.is_file():
                payload.setdefault("errors", []).append(
                    f"Unity 声明的 Bundle 不存在：{relative}"
                )
                continue
            archive_name = f"abdata/{relative}"
            bundle_outputs[archive_name] = path.relative_to(project.root).as_posix()
        if not bundle_outputs:
            payload.setdefault("errors", []).append("Unity 报告成功但没有生成 Bundle。")
    ok = (
        exit_code == 0
        and bool(payload.get("ok"))
        and (bool(bundle_outputs) if command in build_commands else True)
    )
    preview_paths = [
        str(Path(item))
        for item in payload.get("previews", [])
        if Path(str(item)).is_file()
    ]
    if ok and command == "build":
        project.build_options["bundle_outputs"] = bundle_outputs
        project.build_options["last_unity_build"] = {
            "version": UNITY_REQUIREMENTS[project.target_game],
            "result_path": result_path.relative_to(project.root).as_posix(),
        }
        project.build_options["preview_paths"] = [
            Path(path).resolve().relative_to(project.root).as_posix()
            for path in preview_paths
        ]
        save_mod_project(project)
    if ok and command == "analyze":
        for asset in project.assets:
            if asset.kind != "model":
                continue
            try:
                source_hash = sha256_file(
                    ensure_within_workspace(project.root, asset.source_path)
                )
            except Exception:
                continue
            project.analysis_cache[asset.resource_id] = AnalysisCacheRef(
                source_sha256=source_hash,
                unity_version=UNITY_REQUIREMENTS[project.target_game],
                result_path=result_path.relative_to(project.root).as_posix(),
            )
        save_mod_project(project)
    return UnityBuildResult(
        ok=ok,
        exit_code=exit_code,
        request_path=str(request_path),
        result_path=str(result_path),
        log_path=str(log_path),
        bundle_outputs=bundle_outputs,
        preview_paths=preview_paths,
        errors=[str(item) for item in payload.get("errors", [])],
        warnings=[str(item) for item in payload.get("warnings", [])],
        command=command,
        analysis=dict(payload.get("analysis") or {}),
        rebuild=dict(payload.get("rebuild") or {}),
        export_paths=[str(item) for item in payload.get("exports", [])],
    )


def run_unity_rebuild_command(
    project: ModProject,
    bridge_source: str | Path,
    command: str,
    target_id: str,
    *,
    status_callback: Callable[[str], None] | None = None,
    cancel_event: threading.Event | None = None,
    timeout: float = 1800.0,
) -> UnityBuildResult:
    if command not in UNITY_COMMANDS - {"analyze", "build"}:
        raise ValueError(f"不是重建命令：{command}")
    return run_unity_build(
        project,
        bridge_source,
        status_callback=status_callback,
        cancel_event=cancel_event,
        timeout=timeout,
        command=command,
        target_id=target_id,
    )


def run_unity_analysis(
    project: ModProject,
    bridge_source: str | Path,
    *,
    status_callback: Callable[[str], None] | None = None,
    cancel_event: threading.Event | None = None,
    timeout: float = 900.0,
) -> UnityBuildResult:
    return run_unity_build(
        project,
        bridge_source,
        status_callback=status_callback,
        cancel_event=cancel_event,
        timeout=timeout,
        command="analyze",
    )
