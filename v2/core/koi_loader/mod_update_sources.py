"""Source adapter contracts and safe source URL helpers for Mod upgrades.

The updater keeps discovery and transfer backends separate.  This module is a
small public seam for future adapters (FTP, HTTP, csb/S3, MEGA and archives)
without making the core plan objects depend on a concrete network library.
"""

from __future__ import annotations

from app.paths import resource_root

import urllib.parse
import ctypes
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol


class UpdateSourceAdapter(Protocol):
    """Minimal adapter interface consumed by discovery workers."""

    source_url: str
    kind: str

    def read_manifest(self, name: str, timeout: float = 30.0) -> bytes:
        ...

    def list_files(self, server_path: str, recursive: bool, timeout: float = 30.0, cancel: Callable[[], bool] | None = None) -> list[Any]:
        ...

    def download(self, remote: Any, destination: Any, timeout: float = 60.0, cancel: Callable[[], bool] | None = None) -> None:
        ...


@dataclass(frozen=True)
class SourceDescriptor:
    kind: str
    source_url: str
    source_ref: str
    display_url: str


def source_kind(value: str) -> str:
    parsed = urllib.parse.urlsplit(str(value or ""))
    scheme = parsed.scheme.casefold()
    if scheme == "csb":
        return "s3"
    if scheme == "file":
        return "archive"
    if scheme == "mega" or (scheme in {"http", "https"} and (parsed.hostname or "").casefold() in {"mega.nz", "www.mega.nz"}):
        return "mega"
    if scheme in {"ftp", "http", "https"}:
        return scheme
    return scheme or "unknown"


def source_ref(value: str) -> str:
    parsed = urllib.parse.urlsplit(str(value or ""))
    host = (parsed.hostname or "").casefold()
    port = f":{parsed.port}" if parsed.port else ""
    path = parsed.path.rstrip("/")
    return urllib.parse.urlunsplit((parsed.scheme.casefold(), host + port, path, "", ""))


def redact_source_url(value: str) -> str:
    parsed = urllib.parse.urlsplit(str(value or ""))
    if not parsed.scheme:
        return str(value or "")
    host = parsed.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    if parsed.port:
        host = f"{host}:{parsed.port}"
    # csb-object URLs carry the original source in a query parameter.
    query = urllib.parse.parse_qs(parsed.query)
    for key in list(query):
        if str(key).casefold() in {"password", "passwd", "secret", "secret_key", "access_key", "token", "session", "signature", "credential"}:
            query.pop(key, None)
    if parsed.scheme.casefold() == "csb-object" and query.get("source"):
        original_source = query["source"][0]
        query.pop("source", None)
        query["source_ref"] = [source_ref(original_source)]
    clean_query = urllib.parse.urlencode(query, doseq=True)
    return urllib.parse.urlunsplit((parsed.scheme, host, parsed.path, clean_query, ""))


def describe_source(value: str) -> SourceDescriptor:
    return SourceDescriptor(source_kind(value), str(value or ""), source_ref(value), redact_source_url(value))


def megacmd_root(config: dict[str, object] | None = None) -> Path | None:
    config = config or {}
    settings = config.get("mod_upgrade") if isinstance(config.get("mod_upgrade"), dict) else {}
    configured = str(settings.get("megacmd_path") or config.get("megacmd_path") or "").strip()
    bundled = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2])) / "tools" / "megacmd"
    candidates = [Path(configured)] if configured else []
    candidates += [bundled, resource_root() / "third_party" / "megacmd"]
    for candidate in candidates:
        root = candidate.parent if candidate.is_file() else candidate
        if (root / "MEGAcmdShell.exe").is_file() or (root / "mega-get.exe").is_file():
            return root
    return None


def _credential_target(account: str) -> str:
    digest = __import__("hashlib").sha256(str(account or "").casefold().encode("utf-8")).hexdigest()[:24]
    return f"OnionProtocol/ModUpgrade/MEGA/{digest}"


def read_mega_credential(account: str) -> str:
    """Read a MEGA password from Windows Credential Manager."""
    if os.name != "nt" or not account:
        return ""

    class CREDENTIALW(ctypes.Structure):
        _fields_ = [
            ("Flags", ctypes.c_uint32), ("Type", ctypes.c_uint32),
            ("TargetName", ctypes.c_wchar_p), ("Comment", ctypes.c_wchar_p),
            ("LastWritten", ctypes.c_byte * 8), ("CredentialBlobSize", ctypes.c_uint32),
            ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)), ("Persist", ctypes.c_uint32),
            ("AttributeCount", ctypes.c_uint32), ("Attributes", ctypes.c_void_p),
            ("TargetAlias", ctypes.c_wchar_p), ("UserName", ctypes.c_wchar_p),
        ]

    pointer = ctypes.POINTER(CREDENTIALW)()
    advapi = ctypes.WinDLL("Advapi32.dll")
    if not advapi.CredReadW(_credential_target(account), 1, 0, ctypes.byref(pointer)):
        return ""
    try:
        size = int(pointer.contents.CredentialBlobSize or 0)
        raw = ctypes.string_at(pointer.contents.CredentialBlob, size) if size else b""
        return raw.decode("utf-16-le", errors="strict")
    finally:
        advapi.CredFree(pointer)


def write_mega_credential(account: str, password: str) -> None:
    """Store a MEGA password as a generic Windows credential."""
    if os.name != "nt":
        raise OSError("Windows Credential Manager is unavailable")
    blob = str(password or "").encode("utf-16-le")

    class CREDENTIALW(ctypes.Structure):
        _fields_ = [
            ("Flags", ctypes.c_uint32), ("Type", ctypes.c_uint32),
            ("TargetName", ctypes.c_wchar_p), ("Comment", ctypes.c_wchar_p),
            ("LastWritten", ctypes.c_byte * 8), ("CredentialBlobSize", ctypes.c_uint32),
            ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)), ("Persist", ctypes.c_uint32),
            ("AttributeCount", ctypes.c_uint32), ("Attributes", ctypes.c_void_p),
            ("TargetAlias", ctypes.c_wchar_p), ("UserName", ctypes.c_wchar_p),
        ]

    buffer = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
    value = CREDENTIALW()
    value.Type = 1
    value.TargetName = _credential_target(account)
    value.Comment = "OnionProtocol Mod Upgrade MEGA account"
    value.CredentialBlobSize = len(blob)
    value.CredentialBlob = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))
    value.Persist = 2
    value.UserName = str(account)
    advapi = ctypes.WinDLL("Advapi32.dll")
    if not advapi.CredWriteW(ctypes.byref(value), 0):
        raise ctypes.WinError()


class MegacmdAdapter:
    """MEGAcmd source adapter. Secrets are sent only through stdin."""

    kind = "mega"

    def __init__(self, source_url: str, config: dict[str, object] | None = None, *, two_factor_code: str = "") -> None:
        self.source_url = str(source_url or "")
        self.config = dict(config or {})
        self.two_factor_code = str(two_factor_code or "")
        self.root = megacmd_root(self.config)
        if self.root is None:
            raise FileNotFoundError("MEGAcmd is not bundled or configured")

    @staticmethod
    def _quote(value: object) -> str:
        return '"' + str(value or "").replace('"', '\\"').replace("\r", "").replace("\n", "") + '"'

    def _account_and_path(self) -> tuple[str, str]:
        parsed = urllib.parse.urlsplit(self.source_url)
        if parsed.scheme.casefold() != "mega":
            return "", self.source_url
        return urllib.parse.unquote(parsed.netloc), urllib.parse.unquote(parsed.path or "/")

    def _run_shell(self, commands: list[str], timeout: float) -> str:
        shell = self.root / "MEGAcmdShell.exe"
        if not shell.is_file():
            raise FileNotFoundError(shell)
        account, _remote = self._account_and_path()
        lines: list[str] = []
        if account:
            password = read_mega_credential(account)
            if not password:
                raise PermissionError("MEGA authentication required")
            lines.extend([f"login {self._quote(account)}", password])
            if self.two_factor_code:
                lines.append(self.two_factor_code)
        lines.extend(commands)
        lines.append("quit")
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        process = subprocess.run(
            [str(shell)],
            input="\n".join(lines) + "\n",
            capture_output=True,
            text=True,
            timeout=max(1.0, float(timeout)),
            creationflags=creationflags,
            check=False,
        )
        # Never include stdin or credentials in raised errors/logs.
        output = str(process.stdout or "")
        if process.returncode != 0:
            raise IOError(str(process.stderr or output or "MEGAcmd failed").strip())
        return output

    def read_manifest(self, name: str, timeout: float = 30.0) -> bytes:
        with tempfile.TemporaryDirectory(prefix="onion_mega_manifest_") as raw:
            target_dir = Path(raw)
            _account, remote = self._account_and_path()
            remote_file = remote.rstrip("/") + "/" + str(name).lstrip("/")
            self._run_shell([f"get {self._quote(remote_file)} {self._quote(target_dir)}"], timeout)
            candidates = list(target_dir.rglob(Path(name).name))
            if not candidates:
                raise FileNotFoundError(name)
            return candidates[0].read_bytes()

    def list_files(self, server_path: str, recursive: bool, timeout: float = 30.0, cancel: Callable[[], bool] | None = None) -> list[Any]:
        _account, remote = self._account_and_path()
        root = remote.rstrip("/") + "/" + str(server_path or "").strip("/")
        output = self._run_shell([f"find {self._quote(root)}"], timeout)
        values: list[dict[str, object]] = []
        for line in output.splitlines():
            value = line.strip()
            if not value or value.startswith(("[", ">")):
                continue
            relative = value[len(root):].lstrip("/") if value.casefold().startswith(root.casefold()) else value.rsplit("/", 1)[-1]
            if relative and (recursive or "/" not in relative):
                values.append({"relative_path": relative, "remote_path": value})
        return values

    def download(self, remote: Any, destination: Any, timeout: float = 60.0, cancel: Callable[[], bool] | None = None) -> None:
        if cancel and cancel():
            raise InterruptedError("cancelled")
        target = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        remote_path = str(remote.get("remote_path") if isinstance(remote, dict) else remote)
        self._run_shell([f"get {self._quote(remote_path)} {self._quote(target.parent)}"], timeout)
        downloaded = target.parent / Path(remote_path).name
        if downloaded != target and downloaded.is_file():
            os.replace(downloaded, target)


class _UpdaterAdapter:
    """Lazy bridge to the core updater, avoiding an import cycle at startup."""

    def __init__(self, source_url: str, config: dict[str, object] | None = None) -> None:
        self.source_url = str(source_url or "")
        self.config = dict(config or {})

    def read_manifest(self, name: str, timeout: float = 30.0) -> bytes:
        from . import mod_updater
        if source_kind(self.source_url) == "archive":
            return mod_updater._archive_read_member(mod_updater._file_url_path(self.source_url), name)
        if source_kind(self.source_url) == "s3":
            _host, _access, _secret, _bucket, prefix = mod_updater._s3_parts(self.source_url)
            key = "/".join(part for part in (prefix.strip("/"), name) if part)
            return mod_updater._s3_signed_request(self.source_url, query={}, object_key=key, timeout=timeout)
        return mod_updater._http_read(mod_updater._join_remote_url(self.source_url, name), timeout)

    def list_files(self, server_path: str, recursive: bool, timeout: float = 30.0, cancel: Callable[[], bool] | None = None) -> list[Any]:
        from . import mod_updater
        manifest = mod_updater.ModUpdateManifest(self.source_url, "adapter", "adapter", "", server_path=server_path, recursive=recursive)
        return mod_updater.list_remote_files(manifest, timeout=timeout, cancel=cancel, config=self.config)

    def download(self, remote: Any, destination: Any, timeout: float = 60.0, cancel: Callable[[], bool] | None = None) -> None:
        from . import mod_updater
        url = str(getattr(remote, "remote_url", "") or (remote.get("remote_url") if isinstance(remote, dict) else remote) or "")
        mod_updater._download_file(url, Path(destination), timeout, cancel=cancel, config=self.config)


class HttpFtpSourceAdapter(_UpdaterAdapter):
    kind = "http-ftp"


class CsbS3SourceAdapter(_UpdaterAdapter):
    kind = "s3"


class ArchiveSourceAdapter(_UpdaterAdapter):
    kind = "archive"


def create_source_adapter(value: str, config: dict[str, object] | None = None) -> UpdateSourceAdapter:
    """Return the concrete adapter for a KKManager source URI."""
    kind = source_kind(value)
    if kind == "mega":
        return MegacmdAdapter(value, config)
    if kind == "s3":
        return CsbS3SourceAdapter(value, config)
    if kind == "archive":
        return ArchiveSourceAdapter(value, config)
    if kind in {"ftp", "http", "https"}:
        return HttpFtpSourceAdapter(value, config)
    raise ValueError(f"unsupported update source: {value}")


__all__ = [
    "ArchiveSourceAdapter", "CsbS3SourceAdapter", "HttpFtpSourceAdapter", "MegacmdAdapter",
    "SourceDescriptor", "UpdateSourceAdapter", "create_source_adapter", "describe_source",
    "megacmd_root", "read_mega_credential", "redact_source_url", "source_kind",
    "source_ref", "write_mega_credential",
]
