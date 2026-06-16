from __future__ import annotations

import hashlib
import os
import platform
import uuid
from pathlib import Path


APP_REGISTRY_PATH = r"Software\OnionProtocol"
APP_DEVICE_ID_NAME = "DeviceId"
DEVICE_HASH_VERSION = "onion-device-v1"


def _read_registry_value(root, path: str, name: str) -> str:
    try:
        import winreg

        with winreg.OpenKey(root, path) as key:
            value, _kind = winreg.QueryValueEx(key, name)
        return str(value or "").strip()
    except Exception:
        return ""


def _write_registry_value(root, path: str, name: str, value: str) -> None:
    try:
        import winreg

        with winreg.CreateKey(root, path) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
    except Exception:
        pass


def _windows_machine_guid() -> str:
    if os.name != "nt":
        return ""
    try:
        import winreg

        return _read_registry_value(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", "MachineGuid")
    except Exception:
        return ""


def _app_device_id_file() -> Path:
    base = os.environ.get("APPDATA") or os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "OnionProtocol" / "device_id"


def _read_or_create_app_device_id() -> str:
    if os.name == "nt":
        try:
            import winreg

            device_id = _read_registry_value(winreg.HKEY_CURRENT_USER, APP_REGISTRY_PATH, APP_DEVICE_ID_NAME)
            if device_id:
                return device_id
            device_id = uuid.uuid4().hex
            _write_registry_value(winreg.HKEY_CURRENT_USER, APP_REGISTRY_PATH, APP_DEVICE_ID_NAME, device_id)
            return device_id
        except Exception:
            pass

    path = _app_device_id_file()
    try:
        if path.is_file():
            value = path.read_text(encoding="utf-8").strip()
            if value:
                return value
        path.parent.mkdir(parents=True, exist_ok=True)
        value = uuid.uuid4().hex
        path.write_text(value, encoding="utf-8")
        return value
    except Exception:
        return uuid.getnode().to_bytes(6, "big", signed=False).hex()


def stable_device_hash() -> str:
    """Return a stable, privacy-preserving device hash for cloud membership binding."""
    parts = [
        DEVICE_HASH_VERSION,
        _read_or_create_app_device_id(),
        _windows_machine_guid(),
        platform.system(),
        platform.machine(),
    ]
    raw = "|".join(str(part or "").strip().lower() for part in parts)
    return hashlib.sha256(raw.encode("utf-8", "replace")).hexdigest()
