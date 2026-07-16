from __future__ import annotations

import ctypes
import hashlib
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .fbx_worker import PROGRESS_PREFIX, PROTOCOL_VERSION, UFBX_PYTHON_VERSION
from .project import ModProject, ensure_within_workspace


UFBX_NATIVE_SHA256_WIN_CP312_X64 = (
    "1438fa84b7ed4d679cfac4b4433c6b2cee4475eeaa509279baaa628d9665492e"
)
UFBX_PYPI_SOURCE_SHA256 = (
    "00fd5e06f008e053c47211aca3304cdbcdea629778b4bfbf13951f1656897181"
)


@dataclass
class NativeFbxStatus:
    ok: bool
    engine: str = "ufbx-python"
    version: str = UFBX_PYTHON_VERSION
    native_path: str = ""
    native_sha256: str = ""
    messages: list[str] = field(default_factory=list)


@dataclass
class NativeFbxResult:
    ok: bool
    command: str = ""
    scene_path: str = ""
    output_path: str = ""
    request_path: str = ""
    result_path: str = ""
    log_path: str = ""
    summary: dict[str, Any] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    cancelled: bool = False
    timed_out: bool = False
    exit_code: int = -1


def native_fbx_status() -> NativeFbxStatus:
    try:
        import ufbx  # type: ignore

        native = Path(ufbx.__file__).resolve().parent / (
            "_native.cp312-win_amd64.pyd"
            if sys.version_info[:2] == (3, 12)
            else ""
        )
        if not native.is_file():
            candidates = list(Path(ufbx.__file__).resolve().parent.glob("_native*.pyd"))
            native = candidates[0] if candidates else Path(ufbx.__file__).resolve()
        digest = hashlib.sha256(native.read_bytes()).hexdigest() if native.is_file() else ""
        expected_hash = (
            UFBX_NATIVE_SHA256_WIN_CP312_X64
            if os.name == "nt" and sys.version_info[:2] == (3, 12)
            else ""
        )
        hash_ok = not expected_hash or digest.casefold() == expected_hash
        messages = []
        if not digest:
            messages.append("ufbx 原生模块缺少可验证文件。")
        elif not hash_ok:
            messages.append(
                "ufbx 原生模块构建哈希不匹配；请安装锁定的 0.0.5 Windows x64 wheel。"
            )
        return NativeFbxStatus(
            bool(ufbx.is_thread_safe()) and hash_ok,
            native_path=str(native),
            native_sha256=digest,
            messages=messages,
        )
    except Exception as exc:
        return NativeFbxStatus(False, messages=[f"内置 FBX 引擎不可用：{exc}"])


class _JobHandle:
    def __init__(self, process: subprocess.Popen[str], memory_limit: int):
        self.handle = None
        if os.name != "nt":
            return
        try:
            from ctypes import wintypes

            class BasicLimit(ctypes.Structure):
                _fields_ = [
                    ("PerProcessUserTimeLimit", ctypes.c_longlong),
                    ("PerJobUserTimeLimit", ctypes.c_longlong),
                    ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD),
                ]

            class IoCounters(ctypes.Structure):
                _fields_ = [
                    ("ReadOperationCount", ctypes.c_ulonglong),
                    ("WriteOperationCount", ctypes.c_ulonglong),
                    ("OtherOperationCount", ctypes.c_ulonglong),
                    ("ReadTransferCount", ctypes.c_ulonglong),
                    ("WriteTransferCount", ctypes.c_ulonglong),
                    ("OtherTransferCount", ctypes.c_ulonglong),
                ]

            class ExtendedLimit(ctypes.Structure):
                _fields_ = [
                    ("BasicLimitInformation", BasicLimit),
                    ("IoInfo", IoCounters),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t),
                ]

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CreateJobObjectW.restype = wintypes.HANDLE
            kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
            kernel32.SetInformationJobObject.argtypes = [
                wintypes.HANDLE,
                ctypes.c_int,
                ctypes.c_void_p,
                wintypes.DWORD,
            ]
            kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
            handle = kernel32.CreateJobObjectW(None, None)
            if not handle:
                return
            limits = ExtendedLimit()
            limits.BasicLimitInformation.LimitFlags = 0x2000 | 0x100
            limits.ProcessMemoryLimit = int(memory_limit)
            if not kernel32.SetInformationJobObject(
                handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)
            ):
                kernel32.CloseHandle(handle)
                return
            process_handle = wintypes.HANDLE(int(getattr(process, "_handle", 0)))
            if not kernel32.AssignProcessToJobObject(handle, process_handle):
                kernel32.CloseHandle(handle)
                return
            self.handle = handle
            self._kernel32 = kernel32
        except Exception:
            self.handle = None

    def close(self) -> None:
        if self.handle is not None:
            self._kernel32.CloseHandle(self.handle)
            self.handle = None


def _worker_command(request_path: Path) -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--onion-fbx-worker", str(request_path)]
    return [
        sys.executable,
        "-m",
        "core.koi_mod_studio.fbx_worker",
        str(request_path),
    ]


def run_native_fbx(
    command: str,
    *,
    input_path: str | Path = "",
    scene_path: str | Path = "",
    output_path: str | Path = "",
    binary: bool = True,
    morph_only: bool = False,
    work_dir: str | Path | None = None,
    status_callback: Callable[[str], None] | None = None,
    cancel_event: threading.Event | None = None,
    timeout: float = 600.0,
    memory_limit: int = 2 * 1024 * 1024 * 1024,
) -> NativeFbxResult:
    allowed = {
        "inspect_fbx",
        "import_fbx",
        "validate_fbx",
        "export_fbx",
        "export_morph_fbx",
    }
    if command not in allowed:
        return NativeFbxResult(False, command=command, errors=["不支持的内置 FBX 命令。"])
    status = native_fbx_status()
    if not status.ok:
        return NativeFbxResult(False, command=command, errors=status.messages)
    root = Path(work_dir).resolve() if work_dir else Path(tempfile.gettempdir()) / "OnionNativeFbx"
    root.mkdir(parents=True, exist_ok=True)
    request_id = uuid.uuid4().hex
    request_path = root / f"request-{request_id}.json"
    result_path = root / f"result-{request_id}.json"
    log_path = root / f"worker-{request_id}.log"
    request = {
        "protocol_version": PROTOCOL_VERSION,
        "request_id": request_id,
        "command": command,
        "input_path": str(Path(input_path).resolve()) if input_path else "",
        "scene_path": str(Path(scene_path).resolve()) if scene_path else "",
        "output_path": str(Path(output_path).resolve()) if output_path else "",
        "binary": bool(binary),
        "morph_only": bool(morph_only),
        "result_path": str(result_path),
    }
    request_path.write_text(
        json.dumps(request, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    process = subprocess.Popen(
        _worker_command(request_path),
        cwd=str(Path(__file__).resolve().parents[2]),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        bufsize=1,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    job = _JobHandle(process, memory_limit)
    messages: queue.Queue[str | None] = queue.Queue()
    lines: list[str] = []

    def read_output() -> None:
        assert process.stdout is not None
        try:
            for line in process.stdout:
                messages.put(line)
        finally:
            messages.put(None)

    reader = threading.Thread(target=read_output, name="OnionFbxWorkerLog", daemon=True)
    reader.start()
    started = time.monotonic()
    stream_done = False
    cancelled = False
    timed_out = False
    try:
        while True:
            try:
                line = messages.get(timeout=0.1)
            except queue.Empty:
                line = ""
            if line is None:
                stream_done = True
            elif line:
                lines.append(line)
                if line.startswith(PROGRESS_PREFIX) and status_callback:
                    try:
                        event = json.loads(line[len(PROGRESS_PREFIX) :])
                        status_callback(str(event.get("message") or event.get("stage") or ""))
                    except Exception:
                        status_callback(line.strip())
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                process.terminate()
            if time.monotonic() - started > timeout:
                timed_out = True
                process.terminate()
            if cancelled or timed_out:
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                break
            if process.poll() is not None and stream_done:
                break
    finally:
        reader.join(timeout=2)
        log_path.write_text("".join(lines), encoding="utf-8", errors="replace")
        job.close()
    payload = (
        json.loads(result_path.read_text(encoding="utf-8"))
        if result_path.is_file()
        else {}
    )
    errors = [str(item) for item in payload.get("errors", [])]
    if cancelled:
        errors = ["FBX 任务已取消。"]
    elif timed_out:
        errors = ["FBX 任务执行超时。"]
    elif process.returncode != 0 and not errors:
        errors = ["内置 FBX 工作进程异常退出，请查看任务日志。"]
    ok = process.returncode == 0 and bool(payload.get("ok")) and not cancelled and not timed_out
    return NativeFbxResult(
        ok,
        command=command,
        scene_path=str(payload.get("scene_path") or ""),
        output_path=str(payload.get("output_path") or ""),
        request_path=str(request_path),
        result_path=str(result_path),
        log_path=str(log_path),
        summary=dict(payload.get("summary") or {}),
        errors=errors,
        warnings=[str(item) for item in payload.get("warnings", [])],
        cancelled=cancelled,
        timed_out=timed_out,
        exit_code=int(process.returncode or 0),
    )


def run_project_native_fbx(
    project: ModProject,
    command: str,
    *,
    input_path: str | Path = "",
    scene_path: str | Path = "",
    output_path: str | Path = "",
    **kwargs: Any,
) -> NativeFbxResult:
    resolved_input = ensure_within_workspace(project.root, input_path) if input_path else ""
    resolved_scene = ensure_within_workspace(project.root, scene_path) if scene_path else ""
    resolved_output = ensure_within_workspace(project.root, output_path) if output_path else ""
    return run_native_fbx(
        command,
        input_path=resolved_input,
        scene_path=resolved_scene,
        output_path=resolved_output,
        work_dir=project.root / "Build" / "NativeFbx" / "Tasks",
        **kwargs,
    )


def export_project_fbx(
    project: ModProject,
    destination: str | Path,
    *,
    scene_id: str = "",
    binary: bool = True,
    morph_only: bool = False,
    status_callback: Callable[[str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> NativeFbxResult:
    candidates = [
        item
        for item in project.imported_scenes
        if not scene_id or item.resource_id == scene_id
    ]
    if len(candidates) != 1:
        return NativeFbxResult(False, errors=["FBX 导出要求唯一的来源场景。"])
    scene = candidates[0]
    cache = ensure_within_workspace(project.root, scene.scene_cache_path)
    if scene.scene_cache_sha256:
        digest = hashlib.sha256(cache.read_bytes()).hexdigest()
        if digest != scene.scene_cache_sha256:
            return NativeFbxResult(False, errors=["场景缓存哈希变化，请重新导入。"])
    target = Path(destination).resolve()
    return run_native_fbx(
        "export_morph_fbx" if morph_only else "export_fbx",
        scene_path=cache,
        output_path=target,
        binary=binary,
        morph_only=morph_only,
        work_dir=project.root / "Build" / "NativeFbx" / "Tasks",
        status_callback=status_callback,
        cancel_event=cancel_event,
    )
