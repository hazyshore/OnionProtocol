from __future__ import annotations

import json
import queue
import re
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .project import ModProject, ensure_within_workspace


BLENDER_EVENT_PREFIX = "ONION_BLENDER_EVENT "


@dataclass
class BlenderEnvironmentStatus:
    ok: bool
    path: str = ""
    version: str = ""
    messages: list[str] = field(default_factory=list)


@dataclass
class BlenderConversionResult:
    ok: bool
    output_path: str = ""
    sidecar_path: str = ""
    request_path: str = ""
    result_path: str = ""
    log_path: str = ""
    exit_code: int = -1
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    cancelled: bool = False


def detect_blender_version(path: str | Path, *, timeout: float = 12.0) -> str:
    executable = Path(path)
    if executable.is_dir():
        executable = executable / "blender.exe"
    if not executable.is_file():
        return ""
    try:
        result = subprocess.run(
            [str(executable), "--version"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        match = re.search(
            r"Blender\s+(\d+\.\d+(?:\.\d+)?)", f"{result.stdout}\n{result.stderr}"
        )
        return match.group(1) if match else ""
    except Exception:
        return ""


def validate_blender_environment(path: str | Path) -> BlenderEnvironmentStatus:
    executable = Path(path)
    if executable.is_dir():
        executable = executable / "blender.exe"
    messages: list[str] = []
    if not executable.is_file():
        messages.append("Blender 可执行文件路径无效。")
    version = detect_blender_version(executable) if executable.is_file() else ""
    if version:
        major, minor, *_ = [int(item) for item in version.split(".")]
        if (major, minor) < (3, 6):
            messages.append(f"Blender 必须为 3.6 或更高版本，当前为 {version}。")
    elif executable.is_file():
        messages.append("无法检测 Blender 版本。")
    return BlenderEnvironmentStatus(not messages, str(executable), version, messages)


def run_blender_conversion(
    project: ModProject,
    input_glb: str | Path,
    output_fbx: str | Path,
    script_path: str | Path,
    *,
    status_callback: Callable[[str], None] | None = None,
    cancel_event: threading.Event | None = None,
    timeout: float = 900.0,
    direction: str = "gltf_to_fbx",
) -> BlenderConversionResult:
    environment = validate_blender_environment(project.blender_path)
    if not environment.ok:
        return BlenderConversionResult(False, errors=environment.messages)
    source = ensure_within_workspace(project.root, input_glb)
    target = ensure_within_workspace(project.root, output_fbx)
    if direction not in {"gltf_to_fbx", "fbx_to_glb"}:
        return BlenderConversionResult(False, errors=["不支持的 Blender 转换方向。"])
    source_suffixes = {".glb", ".gltf"} if direction == "gltf_to_fbx" else {".fbx"}
    target_suffixes = {".fbx"} if direction == "gltf_to_fbx" else {".glb"}
    if not source.is_file() or source.suffix.casefold() not in source_suffixes:
        return BlenderConversionResult(
            False,
            errors=[
                "Blender 转换输入格式无效。"
                if direction == "gltf_to_fbx"
                else "FBX 导入输入必须是工作区内的 .fbx 文件。"
            ],
        )
    if target.suffix.casefold() not in target_suffixes:
        return BlenderConversionResult(
            False,
            errors=[
                "Blender 转换输出必须是工作区内的 FBX。"
                if direction == "gltf_to_fbx"
                else "FBX 导入中间产物必须是工作区内的 GLB。"
            ],
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    build_dir = project.root / "Build" / "Blender"
    build_dir.mkdir(parents=True, exist_ok=True)
    request_id = uuid.uuid4().hex
    request_path = build_dir / f"request-{request_id}.json"
    result_path = build_dir / f"result-{request_id}.json"
    sidecar_path = target.with_suffix(
        ".roundtrip.json" if direction == "gltf_to_fbx" else ".import.json"
    )
    source_sidecar = source.with_suffix(".onion.json")
    log_path = project.root / "reports" / "blender_conversion.log"
    request = {
        "schema_version": 1,
        "command": direction,
        "request_id": request_id,
        "input_path": str(source),
        "output_path": str(target),
        "sidecar_path": str(sidecar_path),
        "source_sidecar_path": str(source_sidecar) if source_sidecar.is_file() else "",
        "result_path": str(result_path),
        "axis_forward": "-Z",
        "axis_up": "Y",
    }
    request_path.write_text(
        json.dumps(request, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    command = [
        environment.path,
        "--background",
        "--factory-startup",
        "--python",
        str(Path(script_path).resolve()),
        "--",
        "--request",
        str(request_path),
    ]
    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        bufsize=1,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    messages: queue.Queue[str | None] = queue.Queue()
    lines: list[str] = []

    def reader() -> None:
        assert process.stdout is not None
        try:
            for line in process.stdout:
                messages.put(line)
        finally:
            messages.put(None)

    thread = threading.Thread(target=reader, name="OnionBlenderLogReader", daemon=True)
    thread.start()
    started = time.monotonic()
    done = False
    try:
        while True:
            try:
                line = messages.get(timeout=0.1)
            except queue.Empty:
                line = ""
            if line is None:
                done = True
            elif line:
                lines.append(line)
                if BLENDER_EVENT_PREFIX in line and status_callback:
                    raw = line.split(BLENDER_EVENT_PREFIX, 1)[1].strip()
                    try:
                        status_callback(str(json.loads(raw).get("message") or raw))
                    except Exception:
                        status_callback(raw)
            if cancel_event is not None and cancel_event.is_set():
                process.terminate()
                try:
                    process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    process.kill()
                return BlenderConversionResult(
                    False,
                    request_path=str(request_path),
                    result_path=str(result_path),
                    log_path=str(log_path),
                    cancelled=True,
                )
            if time.monotonic() - started > timeout:
                process.kill()
                return BlenderConversionResult(
                    False,
                    request_path=str(request_path),
                    result_path=str(result_path),
                    log_path=str(log_path),
                    errors=["Blender 转换超时。"],
                )
            if process.poll() is not None and done:
                break
    finally:
        thread.join(timeout=2)
        log_path.write_text("".join(lines), encoding="utf-8", errors="replace")
    payload = (
        json.loads(result_path.read_text(encoding="utf-8"))
        if result_path.is_file()
        else {}
    )
    ok = (
        process.returncode == 0
        and bool(payload.get("ok"))
        and target.is_file()
        and sidecar_path.is_file()
    )
    return BlenderConversionResult(
        ok,
        str(target) if ok else "",
        str(sidecar_path) if ok else "",
        str(request_path),
        str(result_path),
        str(log_path),
        int(process.returncode or 0),
        [str(item) for item in payload.get("errors", [])]
        or ([] if ok else ["Blender 未生成有效结果。"]),
        [str(item) for item in payload.get("warnings", [])],
    )


def run_blender_fbx_import(
    project: ModProject,
    input_fbx: str | Path,
    output_glb: str | Path,
    script_path: str | Path,
    *,
    status_callback: Callable[[str], None] | None = None,
    cancel_event: threading.Event | None = None,
    timeout: float = 900.0,
) -> BlenderConversionResult:
    return run_blender_conversion(
        project,
        input_fbx,
        output_glb,
        script_path,
        status_callback=status_callback,
        cancel_event=cancel_event,
        timeout=timeout,
        direction="fbx_to_glb",
    )
