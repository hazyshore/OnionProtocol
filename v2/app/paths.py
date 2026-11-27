"""Locate V2 source resources and the shared checkout resources."""
from pathlib import Path
import sys


SOURCE_ROOT = Path(__file__).resolve().parents[1]


def resource_root() -> Path:
    bundled = getattr(sys, "_MEIPASS", None)
    if bundled:
        return Path(bundled)
    parent = SOURCE_ROOT.parent
    if (parent / "go.mod").is_file() and (parent / "locales" / "locales.json").is_file():
        return parent
    return SOURCE_ROOT
