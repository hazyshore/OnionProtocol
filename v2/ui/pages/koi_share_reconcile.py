from __future__ import annotations

from app.paths import resource_root

import csv
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import uuid
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, Mapping

from PySide6.QtCore import QEvent, QObject, Qt, QUrl
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QPainter, QPixmap, QTransform
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)
try:
    from PySide6.QtSvg import QSvgRenderer
except Exception:
    QSvgRenderer = None

from core.koi_tools import load_global_zipmod_scan, load_global_zipmod_status
from core.koi_loader.zipmod_reader import iter_zipmod_files, read_zipmod_manifest
from app.i18n import tr
from ui.dialogs import configure_total_progress_dialog, fix_progress_dialog_width
from ui.rounded_tables import wrap_table
from ui.themes import theme_color


PEER_INDEX_SCHEMA_V2 = "onion.peer_index.v2"
RECONCILE_IDENTITY_CONFIG_KEY = "share_reconcile_identity"
LEGACY_RECONCILE_LIBRARY_NAME = "本机 Mod 持有记录"  # i18n: ignore - legacy persisted display value.
OPLEDGER_SCHEMA = "onion.mod_ledger.sqlite.v1"
OPLEDGER_EXT = ".opledger"
RECONCILE_STATUS_OWNED = "owned"
RECONCILE_STATUS_HAVE = "have"
RECONCILE_STATUS_MISSING = "missing"
RECONCILE_STATUS_LEDGER = "ledger"
RECONCILE_STATUS_LOCAL_ONLY = "local_only"


def _reconcile_status_label(status: object) -> str:
    value = str(status or "")
    value = {
        "已持有": RECONCILE_STATUS_OWNED,  # i18n: ignore - legacy persisted status value.
        "我有": RECONCILE_STATUS_HAVE,  # i18n: ignore - legacy persisted status value.
        "我缺": RECONCILE_STATUS_MISSING,  # i18n: ignore - legacy persisted status value.
        "账本记录": RECONCILE_STATUS_LEDGER,  # i18n: ignore - legacy persisted status value.
        "仅本机记录": RECONCILE_STATUS_LOCAL_ONLY,  # i18n: ignore - legacy persisted status value.
    }.get(value, value)
    key = {
        RECONCILE_STATUS_OWNED: "reconcile.status.owned",
        RECONCILE_STATUS_HAVE: "reconcile.status.have",
        RECONCILE_STATUS_MISSING: "reconcile.status.missing",
        RECONCILE_STATUS_LEDGER: "reconcile.status.ledger",
        RECONCILE_STATUS_LOCAL_ONLY: "reconcile.status.local_only",
    }.get(value)
    return tr(key) if key else value


def _reconcile_total_columns() -> list[str]:
    return [tr("reconcile.column.status"), tr("reconcile.column.guid"), tr("reconcile.column.name"), tr("reconcile.column.version"), tr("reconcile.column.author"), tr("reconcile.column.game"), tr("reconcile.column.owner"), tr("reconcile.column.file")]


def _reconcile_diff_tree_columns() -> list[str]:
    return [tr("reconcile.column.diff"), tr("reconcile.column.guid"), tr("reconcile.column.name"), tr("reconcile.column.version"), tr("reconcile.column.owner_source"), tr("reconcile.column.file")]


def _normalize_guid(value: object) -> str:
    return str(value or "").strip().lower()


def _new_reconcile_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def _is_safe_reconcile_id(value: object, prefix: str, *, allow_legacy: bool = False) -> bool:
    text = str(value or "").strip().lower()
    if re.fullmatch(rf"{re.escape(prefix)}_[0-9a-f]{{16}}", text):
        return True
    return allow_legacy and re.fullmatch(rf"{re.escape(prefix)}_legacy_[0-9a-f]{{12}}", text) is not None


def _safe_import_reconcile_id(value: object, prefix: str, seed: str) -> str:
    text = str(value or "").strip().lower()
    if _is_safe_reconcile_id(text, prefix, allow_legacy=True):
        return text
    digest = hashlib.sha1(f"{prefix}|{seed}|{value}".encode("utf-8", errors="ignore")).hexdigest()
    return f"{prefix}_legacy_{digest[:12]}"


def _string_list(value: object) -> list[str]:
    if isinstance(value, (list, tuple, set)):
        raw_items = value
    else:
        raw_items = [value]
    out: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        text = str(item or "").strip().lower()
        if not text or text in seen:
            continue
        seen.add(text)
        out.append(text)
    return out


def _remember_reconcile_alias(bucket: dict[str, object], key: str, value: object) -> bool:
    text = str(value or "").strip().lower()
    if not text:
        return False
    aliases = _string_list(bucket.get(key))
    if text in aliases:
        bucket[key] = aliases
        return False
    aliases.append(text)
    bucket[key] = aliases
    return True


def _identity_aliases(raw_aliases: object, raw_id: object, canonical_id: str) -> list[str]:
    aliases = _string_list(raw_aliases)
    raw_text = str(raw_id or "").strip().lower()
    if raw_text and raw_text != canonical_id:
        aliases.append(raw_text)
    out: list[str] = []
    seen = {canonical_id}
    for alias in aliases:
        if not alias or alias in seen:
            continue
        seen.add(alias)
        out.append(alias)
    return out


def _short_reconcile_id(value: object) -> str:
    text = str(value or "").strip()
    if "_" in text:
        text = text.rsplit("_", 1)[-1]
    return text[:8].upper() if text else "-"


def _default_holder_display_name() -> str:
    return (
        os.environ.get("USERNAME")
        or os.environ.get("USER")
        or tr("reconcile.identity.default_holder")
    )


def _default_library_display_name() -> str:
    return tr("reconcile.identity.default_library")


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _timestamp_value(value: object) -> float:
    text = str(value or "").strip()
    if not text:
        return 0.0
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed.timestamp()
    except Exception:
        return 0.0


def _identity_from_index(index: Mapping[str, object], fallback_path: str | Path = "") -> tuple[dict[str, str], dict[str, str], str]:
    holder_raw = index.get("holder") if isinstance(index.get("holder"), Mapping) else {}
    library_raw = index.get("library") if isinstance(index.get("library"), Mapping) else {}
    seed = f"{fallback_path}|{index.get('created_at') or ''}|{len(index.get('mods') or [])}"
    digest = hashlib.sha1(seed.encode("utf-8", errors="ignore")).hexdigest()
    raw_holder_id = holder_raw.get("holder_id") or index.get("holder_id") or f"hld_legacy_{digest[:12]}"
    raw_library_id = library_raw.get("library_id") or index.get("library_id") or f"lib_legacy_{digest[12:24]}"
    holder_id = _safe_import_reconcile_id(
        raw_holder_id,
        "hld",
        seed,
    )
    library_id = _safe_import_reconcile_id(
        raw_library_id,
        "lib",
        seed,
    )
    fallback_name = Path(str(fallback_path)).stem if fallback_path else tr("reconcile.owner.unknown")
    holder = {
        "holder_id": holder_id,
        "display_name": str(holder_raw.get("display_name") or index.get("display_name") or fallback_name),
        "legacy_holder_ids": _identity_aliases(holder_raw.get("legacy_holder_ids"), raw_holder_id, holder_id),
    }
    library = {
        "library_id": library_id,
        "display_name": str(library_raw.get("display_name") or _default_library_display_name()),
        "legacy_library_ids": _identity_aliases(library_raw.get("legacy_library_ids"), raw_library_id, library_id),
    }
    owner_key = f"{holder_id}|{library_id}"
    return holder, library, owner_key


def _mod_entry_from_manifest(path: Path, root: Path, manifest: Mapping[str, object]) -> dict[str, object]:
    guid = _normalize_guid(manifest.get("guid"))
    rel = str(path.relative_to(root)) if _is_relative_to(path, root) else path.name
    aliases = [_normalize_guid(item) for item in manifest.get("migration_guids") or [] if _normalize_guid(item)]
    return {
        "guid": guid,
        "aliases": aliases,
        "file_name": path.name,
        "name": str(manifest.get("name") or path.stem),
        "version": str(manifest.get("version") or ""),
        "author": str(manifest.get("author") or ""),
        "game": str(manifest.get("game") or ""),
        "path": str(path),
        "relative_path": rel,
        "source_root": str(root),
        "manifest_path": str(manifest.get("manifest_path") or ""),
    }


def _mod_entry_from_zipmod_info(info) -> dict[str, object]:
    guid = _normalize_guid(getattr(info, "guid", ""))
    aliases = [_normalize_guid(item) for item in getattr(info, "migration_guids", []) or [] if _normalize_guid(item)]
    return {
        "guid": guid,
        "aliases": aliases,
        "file_name": str(getattr(info, "file_name", "") or Path(str(getattr(info, "path", "") or guid)).name),
        "name": str(getattr(info, "name", "") or getattr(info, "file_name", "") or guid),
        "version": str(getattr(info, "version", "") or ""),
        "author": str(getattr(info, "author", "") or ""),
        "game": str(getattr(info, "game", "") or ""),
        "path": str(getattr(info, "path", "") or ""),
        "relative_path": str(getattr(info, "relative_path", "") or ""),
        "source_root": str(getattr(info, "source_root", "") or ""),
        "manifest_path": str(getattr(info, "manifest_path", "") or ""),
    }


def _is_relative_to(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except Exception:
        return False


def _scan_mod_roots(
    roots: Iterable[str | Path],
    progress_callback: Callable[[str], bool] | None = None,
) -> tuple[list[dict[str, object]], list[str]]:
    mods: list[dict[str, object]] = []
    errors: list[str] = []
    seen_files: set[str] = set()
    for raw_root in roots:
        root = Path(str(raw_root or "")).expanduser()
        if not root.is_dir():
            continue
        if progress_callback is not None and progress_callback(tr("reconcile.scan.root", path=root)) is False:
            raise RuntimeError(tr("reconcile.scan.cancelled"))
        for path in iter_zipmod_files(root):
            key = str(path.resolve(strict=False)).lower()
            if key in seen_files:
                continue
            seen_files.add(key)
            manifest = read_zipmod_manifest(path)
            if not manifest or not manifest.get("guid"):
                errors.append(tr("reconcile.scan.manifest_unavailable", path=path))
                continue
            mods.append(_mod_entry_from_manifest(path, root, manifest))
            if progress_callback is not None and len(mods) % 25 == 0:
                if progress_callback(tr("reconcile.scan.manifest_count", count=len(mods))) is False:
                    raise RuntimeError(tr("reconcile.scan.cancelled"))
    return mods, errors


def _scan_mod_sources_from_global_index(
    sources: Iterable[Mapping[str, object]],
    progress_callback: Callable[[str], bool] | None = None,
) -> tuple[list[dict[str, object]], list[str]]:
    mods: list[dict[str, object]] = []
    errors: list[str] = []
    seen_files: set[str] = set()
    for source in sources or []:
        source_key = str(source.get("source_key") or "").strip()
        root = str(source.get("root") or "").strip()
        label = str(source.get("label") or source_key or root or tr("reconcile.scan.source"))
        if not source_key or not root:
            continue
        if progress_callback is not None and progress_callback(tr("reconcile.scan.global_index", label=label)) is False:
            raise RuntimeError(tr("reconcile.scan.cancelled"))
        scan = load_global_zipmod_scan(source_key, root)
        if scan is None:
            errors.append(tr("reconcile.scan.global_source_missing", label=label, root=root))
            continue
        for info in (getattr(scan, "index", {}) or {}).values():
            path_text = str(getattr(info, "path", "") or "")
            key = path_text.lower() or f"{source_key}:{_normalize_guid(getattr(info, 'guid', ''))}"
            if not key or key in seen_files:
                continue
            seen_files.add(key)
            entry = _mod_entry_from_zipmod_info(info)
            if entry.get("guid"):
                mods.append(entry)
        for warning in getattr(scan, "bad_files", []) or []:
            errors.append(f"{label} | {warning}")
    return mods, errors


def build_peer_index(
    *,
    mod_roots: Iterable[str | Path],
    mod_sources: Iterable[Mapping[str, object]] | None = None,
    holder: Mapping[str, object] | None = None,
    library: Mapping[str, object] | None = None,
    progress_callback: Callable[[str], bool] | None = None,
) -> dict[str, object]:
    if mod_sources is not None:
        mods, errors = _scan_mod_sources_from_global_index(mod_sources, progress_callback=progress_callback)
    else:
        mods, errors = _scan_mod_roots(mod_roots, progress_callback=progress_callback)
    holder_data = dict(holder or {})
    library_data = dict(library or {})
    holder_id = str(holder_data.get("holder_id") or "").strip().lower()
    holder_data["holder_id"] = holder_id if _is_safe_reconcile_id(holder_id, "hld") else _new_reconcile_id("hld")
    holder_data["legacy_holder_ids"] = _identity_aliases(holder_data.get("legacy_holder_ids"), holder_id, holder_data["holder_id"])
    holder_data.setdefault("display_name", _default_holder_display_name())
    library_id = str(library_data.get("library_id") or "").strip().lower()
    library_data["library_id"] = library_id if _is_safe_reconcile_id(library_id, "lib") else _new_reconcile_id("lib")
    library_data["legacy_library_ids"] = _identity_aliases(library_data.get("legacy_library_ids"), library_id, library_data["library_id"])
    library_data.setdefault("display_name", _default_library_display_name())
    return {
        "schema": PEER_INDEX_SCHEMA_V2,
        "snapshot_id": _new_reconcile_id("idx"),
        "created_at": _now_iso(),
        "holder": holder_data,
        "library": library_data,
        "mods": mods,
        "errors": errors,
    }


def _identity_id_set(identity: Mapping[str, object], id_key: str, aliases_key: str) -> set[str]:
    ids = set(_string_list(identity.get(id_key)))
    ids.update(_string_list(identity.get(aliases_key)))
    return {item for item in ids if item}


def _connect_opledger(path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    return conn


def _init_opledger(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        PRAGMA journal_mode=WAL;
        PRAGMA synchronous=NORMAL;
        CREATE TABLE IF NOT EXISTS meta(
            key TEXT PRIMARY KEY,
            value TEXT
        );
        CREATE TABLE IF NOT EXISTS holders(
            holder_id TEXT PRIMARY KEY,
            display_name TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS holder_aliases(
            holder_id TEXT NOT NULL,
            alias_id TEXT NOT NULL,
            PRIMARY KEY(holder_id, alias_id)
        );
        CREATE TABLE IF NOT EXISTS libraries(
            library_id TEXT PRIMARY KEY,
            holder_id TEXT NOT NULL,
            display_name TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS library_aliases(
            library_id TEXT NOT NULL,
            alias_id TEXT NOT NULL,
            PRIMARY KEY(library_id, alias_id)
        );
        CREATE TABLE IF NOT EXISTS mods(
            guid TEXT PRIMARY KEY,
            file_name TEXT,
            name TEXT,
            version TEXT,
            author TEXT,
            game TEXT
        );
        CREATE TABLE IF NOT EXISTS mod_aliases(
            guid TEXT NOT NULL,
            alias_guid TEXT NOT NULL,
            PRIMARY KEY(guid, alias_guid)
        );
        CREATE TABLE IF NOT EXISTS ownership(
            guid TEXT NOT NULL,
            holder_id TEXT NOT NULL,
            library_id TEXT NOT NULL,
            relative_path TEXT,
            file_name TEXT,
            PRIMARY KEY(guid, holder_id, library_id)
        );
        CREATE TABLE IF NOT EXISTS snapshots(
            snapshot_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            source_path TEXT,
            holder_id TEXT NOT NULL,
            library_id TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS errors(
            message TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_ownership_owner ON ownership(holder_id, library_id);
        CREATE INDEX IF NOT EXISTS idx_ownership_guid ON ownership(guid);
        CREATE INDEX IF NOT EXISTS idx_holder_alias ON holder_aliases(alias_id);
        CREATE INDEX IF NOT EXISTS idx_library_alias ON library_aliases(alias_id);
        CREATE INDEX IF NOT EXISTS idx_mod_alias ON mod_aliases(alias_guid);
        """
    )
    conn.execute(
        "INSERT INTO meta(key, value) VALUES('schema', ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (OPLEDGER_SCHEMA,),
    )
    now = _now_iso()
    conn.execute("INSERT OR IGNORE INTO meta(key, value) VALUES('created_at', ?)", (now,))
    conn.execute(
        "INSERT INTO meta(key, value) VALUES('updated_at', ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (now,),
    )
    conn.commit()


def _validate_opledger(path: str | Path) -> None:
    if not Path(path).is_file():
        raise ValueError(tr("reconcile.ledger.file_missing"))
    try:
        with _connect_opledger(path) as conn:
            row = conn.execute("SELECT value FROM meta WHERE key='schema'").fetchone()
    except sqlite3.DatabaseError as exc:
        raise ValueError(tr("reconcile.ledger.unreadable")) from exc
    if not row or str(row["value"] or "") != OPLEDGER_SCHEMA:
        raise ValueError(tr("reconcile.ledger.invalid_schema"))


def _new_temp_opledger_path() -> str:
    handle = tempfile.NamedTemporaryFile(prefix="onion_mod_ledger_", suffix=OPLEDGER_EXT, delete=False)
    path = handle.name
    handle.close()
    with _connect_opledger(path) as conn:
        _init_opledger(conn)
    return path


def _resolved_holder_ids(conn: sqlite3.Connection, holder_ids: set[str]) -> set[str]:
    out = set(holder_ids)
    if not holder_ids:
        return out
    values = sorted(holder_ids)
    placeholders = ",".join("?" for _ in values)
    for row in conn.execute(f"SELECT holder_id FROM holder_aliases WHERE alias_id IN ({placeholders})", values):
        out.add(str(row["holder_id"]))
    return out


def _resolved_library_ids(conn: sqlite3.Connection, library_ids: set[str]) -> set[str]:
    out = set(library_ids)
    if not library_ids:
        return out
    values = sorted(library_ids)
    placeholders = ",".join("?" for _ in values)
    for row in conn.execute(f"SELECT library_id FROM library_aliases WHERE alias_id IN ({placeholders})", values):
        out.add(str(row["library_id"]))
    return out


def _add_index_to_opledger(conn: sqlite3.Connection, index: Mapping[str, object], source_path: str | Path = "") -> None:
    _init_opledger(conn)
    holder, library, _owner_key = _identity_from_index(index, source_path)
    holder_id = str(holder["holder_id"])
    library_id = str(library["library_id"])
    holder_ids = _identity_id_set(holder, "holder_id", "legacy_holder_ids")
    library_ids = _identity_id_set(library, "library_id", "legacy_library_ids")
    resolved_holders = _resolved_holder_ids(conn, holder_ids)
    resolved_libraries = _resolved_library_ids(conn, library_ids)
    if holder_id:
        resolved_holders.add(holder_id)
    if library_id:
        resolved_libraries.add(library_id)
    snapshot_created_at = str(index.get("created_at") or _now_iso())
    snapshot_id = str(index.get("snapshot_id") or _new_reconcile_id("idx"))
    if resolved_holders and resolved_libraries:
        holder_values = sorted(resolved_holders)
        library_values = sorted(resolved_libraries)
        holder_placeholders = ",".join("?" for _ in holder_values)
        library_placeholders = ",".join("?" for _ in library_values)
        existing = conn.execute(
            f"SELECT created_at FROM snapshots WHERE holder_id IN ({holder_placeholders}) "
            f"AND library_id IN ({library_placeholders})",
            holder_values + library_values,
        ).fetchall()
        latest_existing = max((_timestamp_value(row["created_at"]) for row in existing), default=0.0)
        incoming_time = _timestamp_value(snapshot_created_at)
        if latest_existing and incoming_time < latest_existing:
            return
        conn.execute(
            f"DELETE FROM ownership WHERE holder_id IN ({holder_placeholders}) "
            f"AND library_id IN ({library_placeholders})",
            holder_values + library_values,
        )
        conn.execute(
            f"DELETE FROM snapshots WHERE holder_id IN ({holder_placeholders}) "
            f"AND library_id IN ({library_placeholders})",
            holder_values + library_values,
        )
    conn.execute(
        "INSERT INTO holders(holder_id, display_name) VALUES(?, ?) "
        "ON CONFLICT(holder_id) DO UPDATE SET display_name=excluded.display_name",
        (holder_id, str(holder.get("display_name") or holder_id)),
    )
    conn.execute(
        "INSERT INTO libraries(library_id, holder_id, display_name) VALUES(?, ?, ?) "
        "ON CONFLICT(library_id) DO UPDATE SET holder_id=excluded.holder_id, display_name=excluded.display_name",
        (library_id, holder_id, str(library.get("display_name") or _default_library_display_name())),
    )
    conn.execute("DELETE FROM holder_aliases WHERE holder_id=?", (holder_id,))
    for alias in _string_list(holder.get("legacy_holder_ids")):
        conn.execute("INSERT OR IGNORE INTO holder_aliases(holder_id, alias_id) VALUES(?, ?)", (holder_id, alias))
    conn.execute("DELETE FROM library_aliases WHERE library_id=?", (library_id,))
    for alias in _string_list(library.get("legacy_library_ids")):
        conn.execute("INSERT OR IGNORE INTO library_aliases(library_id, alias_id) VALUES(?, ?)", (library_id, alias))
    conn.execute(
        "INSERT OR REPLACE INTO snapshots(snapshot_id, created_at, source_path, holder_id, library_id) VALUES(?, ?, ?, ?, ?)",
        (snapshot_id, snapshot_created_at, str(source_path or ""), holder_id, library_id),
    )
    for item in index.get("mods") or []:
        if not isinstance(item, Mapping):
            continue
        guid = _normalize_guid(item.get("guid"))
        if not guid:
            continue
        file_name = str(item.get("file_name") or "")
        name = str(item.get("name") or file_name or guid)
        version = str(item.get("version") or "")
        author = str(item.get("author") or "")
        game = str(item.get("game") or "")
        conn.execute(
            """
            INSERT INTO mods(guid, file_name, name, version, author, game) VALUES(?, ?, ?, ?, ?, ?)
            ON CONFLICT(guid) DO UPDATE SET
                file_name=CASE WHEN excluded.file_name!='' THEN excluded.file_name ELSE mods.file_name END,
                name=CASE WHEN excluded.name!='' THEN excluded.name ELSE mods.name END,
                version=CASE WHEN excluded.version!='' THEN excluded.version ELSE mods.version END,
                author=CASE WHEN excluded.author!='' THEN excluded.author ELSE mods.author END,
                game=CASE WHEN excluded.game!='' THEN excluded.game ELSE mods.game END
            """,
            (guid, file_name, name, version, author, game),
        )
        for alias in _string_list(item.get("aliases")):
            if alias and alias != guid:
                conn.execute("INSERT OR IGNORE INTO mod_aliases(guid, alias_guid) VALUES(?, ?)", (guid, alias))
        conn.execute(
            "INSERT OR REPLACE INTO ownership(guid, holder_id, library_id, relative_path, file_name) VALUES(?, ?, ?, ?, ?)",
            (guid, holder_id, library_id, str(item.get("relative_path") or file_name), file_name),
        )
    conn.execute("DELETE FROM mods WHERE guid NOT IN (SELECT DISTINCT guid FROM ownership)")
    conn.execute("DELETE FROM libraries WHERE library_id NOT IN (SELECT DISTINCT library_id FROM ownership UNION SELECT DISTINCT library_id FROM snapshots)")
    conn.execute("DELETE FROM holders WHERE holder_id NOT IN (SELECT DISTINCT holder_id FROM libraries UNION SELECT DISTINCT holder_id FROM snapshots)")
    conn.execute(
        "INSERT INTO meta(key, value) VALUES('updated_at', ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (_now_iso(),),
    )
    conn.commit()


def _index_from_opledger_owner(conn: sqlite3.Connection, holder_id: str, library_id: str, created_at: str = "", snapshot_id: str = "") -> dict[str, object]:
    holder_row = conn.execute("SELECT holder_id, display_name FROM holders WHERE holder_id=?", (holder_id,)).fetchone()
    library_row = conn.execute("SELECT library_id, holder_id, display_name FROM libraries WHERE library_id=?", (library_id,)).fetchone()
    holder_aliases = [row["alias_id"] for row in conn.execute("SELECT alias_id FROM holder_aliases WHERE holder_id=?", (holder_id,))]
    library_aliases = [row["alias_id"] for row in conn.execute("SELECT alias_id FROM library_aliases WHERE library_id=?", (library_id,))]
    mods: list[dict[str, object]] = []
    for row in conn.execute(
        """
        SELECT m.guid, m.file_name AS mod_file_name, m.name, m.version, m.author, m.game,
               o.relative_path, o.file_name AS owner_file_name
        FROM ownership o
        JOIN mods m ON m.guid=o.guid
        WHERE o.holder_id=? AND o.library_id=?
        """,
        (holder_id, library_id),
    ):
        aliases = [alias["alias_guid"] for alias in conn.execute("SELECT alias_guid FROM mod_aliases WHERE guid=?", (row["guid"],))]
        mods.append({
            "guid": str(row["guid"] or ""),
            "aliases": aliases,
            "file_name": str(row["owner_file_name"] or row["mod_file_name"] or ""),
            "name": str(row["name"] or row["mod_file_name"] or row["guid"] or ""),
            "version": str(row["version"] or ""),
            "author": str(row["author"] or ""),
            "game": str(row["game"] or ""),
            "relative_path": str(row["relative_path"] or row["owner_file_name"] or ""),
        })
    return {
        "schema": PEER_INDEX_SCHEMA_V2,
        "snapshot_id": snapshot_id or _new_reconcile_id("idx"),
        "created_at": created_at or _now_iso(),
        "holder": {
            "holder_id": holder_id,
            "display_name": str(holder_row["display_name"] if holder_row else holder_id),
            "legacy_holder_ids": holder_aliases,
        },
        "library": {
            "library_id": library_id,
            "display_name": str(library_row["display_name"] if library_row else _default_library_display_name()),
            "legacy_library_ids": library_aliases,
        },
        "mods": mods,
        "errors": [],
    }


def merge_opledger_documents(paths: Iterable[str | Path]) -> str:
    target = _new_temp_opledger_path()
    with _connect_opledger(target) as dst:
        _init_opledger(dst)
        for path in paths:
            _validate_opledger(path)
            with _connect_opledger(path) as src:
                snapshots = src.execute(
                    "SELECT snapshot_id, created_at, source_path, holder_id, library_id FROM snapshots ORDER BY created_at"
                ).fetchall()
                if not snapshots:
                    snapshots = src.execute(
                        "SELECT '' AS snapshot_id, '' AS created_at, '' AS source_path, holder_id, library_id FROM ownership GROUP BY holder_id, library_id"
                    ).fetchall()
                for snapshot in snapshots:
                    index = _index_from_opledger_owner(
                        src,
                        str(snapshot["holder_id"] or ""),
                        str(snapshot["library_id"] or ""),
                        str(snapshot["created_at"] or ""),
                        str(snapshot["snapshot_id"] or ""),
                    )
                    _add_index_to_opledger(dst, index, snapshot["source_path"] or path)
                for row in src.execute("SELECT message FROM errors"):
                    dst.execute("INSERT INTO errors(message) VALUES(?)", (str(row["message"] or ""),))
                dst.commit()
    return target


def copy_opledger(source: str | Path, target: str | Path) -> None:
    target_path = Path(target)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    with _connect_opledger(source) as conn:
        conn.execute("PRAGMA wal_checkpoint(FULL)")
    shutil.copy2(source, target_path)


def _ledger_meta(conn: sqlite3.Connection, key: str) -> str:
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return str(row["value"] or "") if row else ""


def mod_ledger_summary(ledger: object) -> str:
    if not ledger:
        return tr("reconcile.ledger.not_imported")
    with _connect_opledger(str(ledger)) as conn:
        _validate_opledger(str(ledger))
        holder_count = int(conn.execute("SELECT COUNT(*) AS c FROM holders").fetchone()["c"])
        library_count = int(conn.execute("SELECT COUNT(*) AS c FROM libraries").fetchone()["c"])
        snapshot_count = int(conn.execute("SELECT COUNT(*) AS c FROM snapshots").fetchone()["c"])
        mod_count = int(conn.execute("SELECT COUNT(*) AS c FROM mods").fetchone()["c"])
        error_count = int(conn.execute("SELECT COUNT(*) AS c FROM errors").fetchone()["c"])
        holders = conn.execute("SELECT holder_id, display_name FROM holders ORDER BY display_name LIMIT 20").fetchall()
        created_at = _ledger_meta(conn, "created_at")
        updated_at = _ledger_meta(conn, "updated_at")
    lines = [
        tr("reconcile.ledger.title"),
        tr("reconcile.ledger.created", value=created_at or "-"),
        tr("reconcile.ledger.updated", value=updated_at or "-"),
        tr("reconcile.ledger.holder_count", count=holder_count),
        tr("reconcile.ledger.library_count", count=library_count),
        tr("reconcile.ledger.snapshot_count", count=snapshot_count),
        tr("reconcile.ledger.mod_count", count=mod_count),
        tr("reconcile.ledger.error_count", count=error_count),
    ]
    if holders:
        lines.append("")
        lines.append(tr("reconcile.ledger.holder_list"))
        for holder in holders:
            lines.append(f"- {holder['display_name'] or '-'}（{_short_reconcile_id(holder['holder_id'])}）")
    return "\n".join(lines)


def _peer_guid_map(index: Mapping[str, object]) -> dict[str, dict[str, object]]:
    out: dict[str, dict[str, object]] = {}
    for item in index.get("mods") or []:
        if not isinstance(item, Mapping):
            continue
        guid = _normalize_guid(item.get("guid"))
        if guid:
            out.setdefault(guid, dict(item))
        for alias in item.get("aliases") or []:
            alias_key = _normalize_guid(alias)
            if alias_key:
                    out.setdefault(alias_key, dict(item))
    return out


def _index_guid_set(index: Mapping[str, object]) -> set[str]:
    return {
        _normalize_guid(item.get("guid"))
        for item in index.get("mods") or []
        if isinstance(item, Mapping) and _normalize_guid(item.get("guid"))
    }


def _ledger_owner_label(owner: Mapping[str, object]) -> str:
    holder = str(owner.get("holder_name") or owner.get("holder_id") or tr("reconcile.owner.unknown"))
    library = str(owner.get("library_name") or "")
    short = _short_reconcile_id(owner.get("holder_id"))
    return f"{holder}/{library}({short})" if library else f"{holder}({short})"


def _ledger_holder_group_label(owner: Mapping[str, object]) -> str:
    return str(owner.get("holder_name") or owner.get("holder_id") or tr("reconcile.owner.unknown"))


def _ledger_owner_rows_for_guid(conn: sqlite3.Connection, guid: str) -> list[dict[str, object]]:
    owners: list[dict[str, object]] = []
    for owner_row in conn.execute(
        """
        SELECT o.holder_id, h.display_name AS holder_name,
               o.library_id, l.display_name AS library_name
        FROM ownership o
        LEFT JOIN holders h ON h.holder_id=o.holder_id
        LEFT JOIN libraries l ON l.library_id=o.library_id
        WHERE o.guid=?
        """,
        (guid,),
    ):
        owners.append(
            {
                "owner_key": f"{owner_row['holder_id']}|{owner_row['library_id']}",
                "holder_id": str(owner_row["holder_id"] or ""),
                "holder_name": str(owner_row["holder_name"] or owner_row["holder_id"] or tr("reconcile.owner.unknown")),
                "library_id": str(owner_row["library_id"] or ""),
                "library_name": str(owner_row["library_name"] or ""),
            }
        )
    return owners


def _format_ledger_owner_list(owners: Iterable[Mapping[str, object]], *, limit: int = 4) -> str:
    owner_list = list(owners or [])
    text = tr("reconcile.list_separator").join(_ledger_owner_label(owner) for owner in owner_list[:limit])
    if len(owner_list) > limit:
        text += tr("reconcile.owner.more", count=len(owner_list))
    return text


def ledger_owner_options(ledger: object | None) -> list[dict[str, object]]:
    if not ledger or not Path(str(ledger)).is_file():
        return []
    try:
        with _connect_opledger(str(ledger)) as conn:
            _validate_opledger(str(ledger))
            rows = conn.execute(
                """
                SELECT o.holder_id, h.display_name AS holder_name,
                       o.library_id, l.display_name AS library_name,
                       COUNT(*) AS mod_count
                FROM ownership o
                LEFT JOIN holders h ON h.holder_id=o.holder_id
                LEFT JOIN libraries l ON l.library_id=o.library_id
                GROUP BY o.holder_id, o.library_id
                """
            ).fetchall()
    except Exception:
        return []
    options: list[dict[str, object]] = []
    for row in rows:
        holder_id = str(row["holder_id"] or "")
        library_id = str(row["library_id"] or "")
        options.append({
            "owner_key": f"{holder_id}|{library_id}",
            "holder_id": holder_id,
            "holder_name": str(row["holder_name"] or holder_id or tr("reconcile.owner.unknown")),
            "library_id": library_id,
            "library_name": str(row["library_name"] or ""),
            "mod_count": int(row["mod_count"] or 0),
        })
    for option in options:
        label = _ledger_owner_label({
            "holder_id": option.get("holder_id"),
            "holder_name": option.get("holder_name"),
            "library_name": option.get("library_name"),
        })
        option["label"] = tr("reconcile.owner.mod_count", owner=label, count=int(option.get("mod_count") or 0))
    options.sort(key=lambda item: (str(item.get("holder_name") or "").lower(), str(item.get("library_name") or "").lower()))
    return options


def ledger_owned_guids_for_owner(ledger: object | None, owner_key: str) -> set[str]:
    owner_key = str(owner_key or "").strip()
    if not owner_key or "|" not in owner_key or not ledger or not Path(str(ledger)).is_file():
        return set()
    holder_id, library_id = owner_key.split("|", 1)
    try:
        with _connect_opledger(str(ledger)) as conn:
            _validate_opledger(str(ledger))
            guids = {
                _normalize_guid(row["guid"])
                for row in conn.execute(
                    "SELECT guid FROM ownership WHERE holder_id=? AND library_id=?",
                    (holder_id, library_id),
                )
                if _normalize_guid(row["guid"])
            }
            for row in conn.execute(
                """
                SELECT ma.alias_guid
                FROM mod_aliases ma
                JOIN ownership o ON o.guid=ma.guid
                WHERE o.holder_id=? AND o.library_id=?
                """,
                (holder_id, library_id),
            ):
                alias = _normalize_guid(row["alias_guid"])
                if alias:
                    guids.add(alias)
            return guids
    except Exception:
        return set()


def compare_mod_ledger_data(local_index: Mapping[str, object], ledger: object) -> dict[str, object]:
    local_guids = _index_guid_set(local_index)
    local_map = _peer_guid_map(local_index)
    holder, library, _owner_key = _identity_from_index(local_index)
    holder_ids = _identity_id_set(holder, "holder_id", "legacy_holder_ids")
    library_ids = _identity_id_set(library, "library_id", "legacy_library_ids")
    other_mod_guids: set[str] = set()
    owner_missing_counts: dict[str, int] = {}
    owner_labels: dict[str, str] = {}
    only_one_owner: list[tuple[str, dict[str, object]]] = []
    missing_for_me: list[tuple[str, dict[str, object], list[dict[str, object]]]] = []
    ledger_mod_count = 0
    created_at = ""
    updated_at = ""
    error_rows: list[str] = []
    ledger_rows: list[dict[str, object]] = []
    data: dict[str, object] = {
        "holder": holder,
        "library": library,
        "created_at": "",
        "updated_at": "",
        "local_guids": local_guids,
        "ledger_mod_count": 0,
        "ledger_rows": ledger_rows,
        "missing_for_me": missing_for_me,
        "local_extra": [],
        "only_one_owner": only_one_owner,
        "owner_missing_counts": owner_missing_counts,
        "owner_labels": owner_labels,
        "errors": error_rows,
        "message": "",
    }
    if not ledger or not Path(str(ledger)).is_file():
        data["message"] = tr("reconcile.ledger.import_first")
        return data
    with _connect_opledger(str(ledger)) as conn:
        _validate_opledger(str(ledger))
        created_at = _ledger_meta(conn, "created_at")
        updated_at = _ledger_meta(conn, "updated_at")
        ledger_mod_count = int(conn.execute("SELECT COUNT(*) AS c FROM mods").fetchone()["c"])
        error_rows = [str(row["message"] or "") for row in conn.execute("SELECT message FROM errors LIMIT 30")]
        for row in conn.execute("SELECT guid, file_name, name, version, author, game FROM mods ORDER BY name, file_name, guid"):
            guid = _normalize_guid(row["guid"])
            if not guid:
                continue
            owners = _ledger_owner_rows_for_guid(conn, guid)
            other_owners = [
                owner for owner in owners
                if not (
                    str(owner.get("holder_id") or "").lower() in holder_ids
                    and str(owner.get("library_id") or "").lower() in library_ids
                )
            ]
            if other_owners:
                other_mod_guids.add(guid)
            item = {
                "guid": guid,
                "file_name": str(row["file_name"] or ""),
                "name": str(row["name"] or row["file_name"] or guid),
                "version": str(row["version"] or ""),
                "author": str(row["author"] or ""),
                "game": str(row["game"] or ""),
            }
            if len(owners) == 1:
                only_one_owner.append((guid, item))
            if guid not in local_guids and other_owners:
                missing_for_me.append((guid, item, other_owners))
            for owner in other_owners:
                key = str(owner.get("owner_key") or "")
                if not key:
                    continue
                owner_labels.setdefault(key, _ledger_owner_label(owner))
                if guid not in local_guids:
                    owner_missing_counts[key] = owner_missing_counts.get(key, 0) + 1
            if guid in local_guids and other_owners:
                status = RECONCILE_STATUS_OWNED
            elif guid in local_guids:
                status = RECONCILE_STATUS_HAVE
            elif other_owners:
                status = RECONCILE_STATUS_MISSING
            else:
                status = RECONCILE_STATUS_LEDGER
            ledger_rows.append(
                {
                    **item,
                    "status": status,
                    "owners": owners,
                    "other_owners": other_owners,
                    "owner_text": _format_ledger_owner_list(owners, limit=5),
                }
            )
    local_extra = sorted(guid for guid in local_guids if guid not in other_mod_guids and guid)
    local_extra_rows: list[dict[str, object]] = []
    for guid in local_extra:
        item = local_map.get(guid, {})
        local_extra_rows.append(
            {
                "guid": guid,
                "name": str(item.get("name") or item.get("file_name") or guid),
                "version": str(item.get("version") or ""),
                "file_name": str(item.get("file_name") or ""),
                "source": str(item.get("source_label") or item.get("source_root") or tr("reconcile.owner.me")),
            }
        )
    data.update(
        {
            "created_at": created_at,
            "updated_at": updated_at,
            "ledger_mod_count": ledger_mod_count,
            "local_extra": local_extra_rows,
            "errors": error_rows,
        }
    )
    return data


def compare_mod_ledger_text(local_index: Mapping[str, object], ledger: object) -> str:
    data = compare_mod_ledger_data(local_index, ledger)
    holder = data.get("holder", {}) if isinstance(data.get("holder"), Mapping) else {}
    library = data.get("library", {}) if isinstance(data.get("library"), Mapping) else {}
    created_at = str(data.get("created_at") or "")
    updated_at = str(data.get("updated_at") or "")
    local_guids = set(data.get("local_guids") or [])
    ledger_mod_count = int(data.get("ledger_mod_count") or 0)
    missing_for_me = list(data.get("missing_for_me") or [])
    local_extra = list(data.get("local_extra") or [])
    only_one_owner = list(data.get("only_one_owner") or [])
    owner_missing_counts = dict(data.get("owner_missing_counts") or {})
    owner_labels = dict(data.get("owner_labels") or {})
    error_rows = list(data.get("errors") or [])
    message = str(data.get("message") or "")
    if message:
        return tr("reconcile.report.title") + "\n" + message
    lines = [
        tr("reconcile.report.title"),
        "=" * 42,
        tr("reconcile.report.identity", holder=holder.get("display_name") or "-", library=library.get("display_name") or "-", id=_short_reconcile_id(holder.get("holder_id"))),
        tr("reconcile.report.created", value=created_at or "-"),
        tr("reconcile.report.updated", value=updated_at or "-"),
        "",
        tr("reconcile.report.local_count", count=len(local_guids)),
        tr("reconcile.report.ledger_count", count=ledger_mod_count),
        tr("reconcile.report.missing_count", count=len(missing_for_me)),
        tr("reconcile.report.local_extra_count", count=len(local_extra)),
        tr("reconcile.report.single_owner_count", count=len(only_one_owner)),
    ]
    if owner_missing_counts:
        lines.extend(["", tr("reconcile.report.by_owner")])
        for key, count in sorted(owner_missing_counts.items(), key=lambda item: item[1], reverse=True)[:20]:
            lines.append(tr("reconcile.report.owner_count", owner=owner_labels.get(key, key), count=count))
    if missing_for_me:
        lines.extend(["", tr("reconcile.report.missing_section")])
        for guid, item, owners in missing_for_me[:120]:
            name = str(item.get("name") or item.get("file_name") or guid)
            version = str(item.get("version") or "")
            owner_text = _format_ledger_owner_list(owners)
            lines.append(f"- {guid} | {name}{(' | ' + version) if version else ''} | {owner_text}")
        if len(missing_for_me) > 120:
            lines.append(tr("reconcile.report.omitted", count=len(missing_for_me) - 120))
    if local_extra:
        lines.extend(["", tr("reconcile.report.local_extra_section")])
        for item in local_extra[:80]:
            guid = str(item.get("guid") or "")
            name = str(item.get("name") or item.get("file_name") or guid)
            version = str(item.get("version") or "")
            lines.append(f"- {guid} | {name}{(' | ' + version) if version else ''}")
        if len(local_extra) > 80:
            lines.append(tr("reconcile.report.omitted", count=len(local_extra) - 80))
    if error_rows:
        lines.extend(["", tr("reconcile.report.import_errors")])
        lines.extend(f"- {item}" for item in error_rows)
    return "\n".join(lines)


def _configured_index_mod_roots(self) -> list[str]:
    cfg = getattr(self, "koi_paths", {}) or {}
    roots: list[str] = []
    for key in ("kk_mods", "kks_mods", "mod_repository"):
        value = str(cfg.get(key, "") or "").strip()
        if value and value not in roots:
            roots.append(value)
    return roots


def _configured_index_mod_sources(self) -> list[dict[str, str]]:
    cfg = getattr(self, "koi_paths", {}) or {}
    sources = [
        {"source_key": "kk_mods", "label": "KK Mods", "root": str(cfg.get("kk_mods", "") or "").strip()},
        {"source_key": "kks_mods", "label": "KKS Mods", "root": str(cfg.get("kks_mods", "") or "").strip()},
        {"source_key": "mod_repository", "label": tr("reconcile.source.repository"), "root": str(cfg.get("mod_repository", "") or "").strip()},
    ]
    return [source for source in sources if source["root"]]


def _share_reconcile_global_index_missing(self, sources: Iterable[Mapping[str, object]]) -> list[str]:
    try:
        rows = load_global_zipmod_status()
    except Exception:
        rows = []
    by_key = {str(row.get("source_key") or ""): row for row in rows if str(row.get("source_key") or "")}
    missing: list[str] = []
    for source in sources or []:
        source_key = str(source.get("source_key") or "")
        root = str(source.get("root") or "").strip()
        label = str(source.get("label") or source_key or root)
        row = by_key.get(source_key)
        if not row:
            missing.append(tr("reconcile.index.not_built", label=label))
            continue
        cached_root = str(row.get("source_root") or "").strip()
        try:
            same_root = cached_root and Path(cached_root).resolve(strict=False) == Path(root).resolve(strict=False)
        except Exception:
            same_root = cached_root.lower() == root.lower()
        if not same_root:
            missing.append(tr("reconcile.index.path_mismatch", label=label))
    return missing


def _ensure_share_reconcile_global_index(self, sources: Iterable[Mapping[str, object]]) -> bool:
    sources = list(sources or [])
    if not sources:
        QMessageBox.information(self, tr("common.information"), tr("reconcile.index.configure_paths"))
        return False
    missing = _share_reconcile_global_index_missing(self, sources)
    if not missing:
        return True
    message = tr("reconcile.index.required", details="\n".join(f"- {item}" for item in missing[:8]))
    reply = QMessageBox.question(
        self,
        tr("reconcile.index.required_title"),
        message,
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.Yes,
    )
    if reply == QMessageBox.StandardButton.Yes and hasattr(self, "switch_page"):
        self.switch_page(6)
    return False


def _reconcile_identity_bucket(self) -> dict[str, object]:
    cfg = getattr(self, "koi_paths", {}) or {}
    changed = False
    if not isinstance(cfg, dict):
        cfg = {}
        self.koi_paths = cfg
        changed = True
    bucket = cfg.get(RECONCILE_IDENTITY_CONFIG_KEY)
    if not isinstance(bucket, dict):
        bucket = {}
        cfg[RECONCILE_IDENTITY_CONFIG_KEY] = bucket
        changed = True
    if not _is_safe_reconcile_id(bucket.get("holder_id"), "hld"):
        changed = _remember_reconcile_alias(bucket, "legacy_holder_ids", bucket.get("holder_id")) or changed
        bucket["holder_id"] = _new_reconcile_id("hld")
        changed = True
    else:
        holder_id = str(bucket.get("holder_id") or "").strip().lower()
        if bucket.get("holder_id") != holder_id:
            bucket["holder_id"] = holder_id
            changed = True
    if not _is_safe_reconcile_id(bucket.get("library_id"), "lib"):
        changed = _remember_reconcile_alias(bucket, "legacy_library_ids", bucket.get("library_id")) or changed
        bucket["library_id"] = _new_reconcile_id("lib")
        changed = True
    else:
        library_id = str(bucket.get("library_id") or "").strip().lower()
        if bucket.get("library_id") != library_id:
            bucket["library_id"] = library_id
            changed = True
    if not str(bucket.get("display_name") or "").strip():
        bucket["display_name"] = _default_holder_display_name()
        changed = True
    library_name = str(bucket.get("library_name") or "").strip()
    if not library_name or library_name in {"默认 Mod 仓库", LEGACY_RECONCILE_LIBRARY_NAME}:  # i18n: ignore - legacy persisted display values.
        bucket["library_name"] = _default_library_display_name()
        changed = True
    legacy_holder_ids = _identity_aliases(bucket.get("legacy_holder_ids"), None, str(bucket.get("holder_id") or ""))
    if bucket.get("legacy_holder_ids") != legacy_holder_ids:
        bucket["legacy_holder_ids"] = legacy_holder_ids
        changed = True
    legacy_library_ids = _identity_aliases(bucket.get("legacy_library_ids"), None, str(bucket.get("library_id") or ""))
    if bucket.get("legacy_library_ids") != legacy_library_ids:
        bucket["legacy_library_ids"] = legacy_library_ids
        changed = True
    if changed and hasattr(self, "save_config"):
        self.save_config()
    return bucket


def _save_reconcile_identity_from_ui(self) -> dict[str, object]:
    bucket = _reconcile_identity_bucket(self)
    display = getattr(self, "koi_reconcile_holder_name_line", None)
    if display is not None:
        text = display.text().strip()
        if text:
            bucket["display_name"] = text
    bucket["library_name"] = _default_library_display_name()
    if hasattr(self, "save_config"):
        self.save_config()
    refresh_share_reconcile_identity(self)
    return bucket


def refresh_share_reconcile_identity(self) -> None:
    bucket = _reconcile_identity_bucket(self)
    holder_line = getattr(self, "koi_reconcile_holder_name_line", None)
    identity_label = getattr(self, "koi_reconcile_identity_label", None)
    if holder_line is not None:
        holder_line.setText(str(bucket.get("display_name") or ""))
    if identity_label is not None:
        identity_label.setText(
            tr("reconcile.identity.code", id=_short_reconcile_id(bucket.get("holder_id")))
        )


def _has_share_reconcile_ledger(self) -> bool:
    ledger = getattr(self, "koi_reconcile_peer_ledger", None)
    if ledger and Path(str(ledger)).is_file():
        return True
    paths = getattr(self, "koi_reconcile_peer_index_paths", None) or []
    return any(Path(str(path)).is_file() for path in paths)


def refresh_share_reconcile_export_button(self) -> None:
    button = getattr(self, "koi_reconcile_export_button", None)
    if button is None:
        return
    if _has_share_reconcile_ledger(self):
        button.setText(tr("reconcile.action.export_ledger"))
        button.setToolTip(tr("reconcile.action.export_ledger_tip"))
    else:
        button.setText(tr("reconcile.action.generate_ledger"))
        button.setToolTip(tr("reconcile.action.generate_ledger_tip"))


def _reconcile_icon_path(file_name: str) -> str:
    return str(resource_root() / "icons" / file_name)


def _reconcile_branch_icon_path(*, direction: str, color: str = "#D9B9FF", size: int = 14) -> str:
    source_path = _reconcile_icon_path("zhankai.svg")
    if not Path(source_path).is_file():
        return ""
    cache_dir = Path(tempfile.gettempdir()) / "OnionProtocol"
    cache_dir.mkdir(parents=True, exist_ok=True)
    target = cache_dir / f"reconcile_zhankai_{direction}_{size}.png"
    if target.is_file():
        return str(target).replace("\\", "/")

    base = QPixmap(size, size)
    base.fill(Qt.GlobalColor.transparent)
    painter = QPainter(base)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if QSvgRenderer is not None:
            renderer = QSvgRenderer(source_path)
            renderer.render(painter)
        else:
            raw = QPixmap(source_path).scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            painter.drawPixmap((size - raw.width()) // 2, (size - raw.height()) // 2, raw)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        painter.fillRect(base.rect(), QColor(color))
    finally:
        painter.end()

    rotations = {
        "down": 0,
        "right": -90,
        "up": 180,
        "left": 90,
    }
    rotation = rotations.get(direction, 0)
    pixmap = base.transformed(QTransform().rotate(rotation), Qt.TransformationMode.SmoothTransformation)
    pixmap.save(str(target), "PNG")
    return str(target).replace("\\", "/")


def _refresh_reconcile_total_toggle_button(self) -> None:
    button = getattr(self, "koi_reconcile_total_toggle_button", None)
    if button is None:
        return
    collapsed = bool(getattr(self, "koi_reconcile_total_collapsed", False))
    button.setText(tr("reconcile.total.show") if collapsed else tr("reconcile.total.hide"))
    button.setToolTip(tr("reconcile.total.show_tip") if collapsed else tr("reconcile.total.hide_tip"))


def _reconcile_status_brush(status: str) -> tuple[QBrush, QBrush]:
    status = str(status or "")
    if status in {RECONCILE_STATUS_MISSING, "我缺"}:  # i18n: ignore - legacy persisted status value.
        return QBrush(QColor("#ff79c6")), QBrush(QColor(255, 121, 198, 28))
    if status in {RECONCILE_STATUS_HAVE, RECONCILE_STATUS_LOCAL_ONLY, "我有", "仅本机记录"}:  # i18n: ignore - legacy persisted status values.
        return QBrush(QColor("#a6e3a1")), QBrush(QColor(166, 227, 161, 24))
    if status in {RECONCILE_STATUS_OWNED, "已持有"}:  # i18n: ignore - legacy persisted status value.
        return QBrush(QColor("#8be9fd")), QBrush(QColor(139, 233, 253, 18))
    return QBrush(QColor("#cfd6f6")), QBrush(QColor(255, 255, 255, 0))


def _setup_reconcile_table(table: QTableWidget, columns: list[str]) -> None:
    table.setColumnCount(len(columns))
    table.setHorizontalHeaderLabels(columns)
    table.setAlternatingRowColors(True)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    table.verticalHeader().setVisible(False)
    table.verticalHeader().setDefaultSectionSize(28)
    header = table.horizontalHeader()
    header.setStretchLastSection(True)
    header.setMinimumSectionSize(72)
    for column in range(len(columns)):
        header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)


def _reconcile_table_item(value: object, *, status: str = "") -> QTableWidgetItem:
    text = str(value or "")
    item = QTableWidgetItem(text)
    item.setToolTip(text)
    if status:
        fg, bg = _reconcile_status_brush(status)
        item.setForeground(fg)
        item.setBackground(bg)
    return item


def _fill_reconcile_table(table: QTableWidget, rows: list[dict[str, object]], keys: list[str]) -> None:
    table.setSortingEnabled(False)
    table.setRowCount(len(rows))
    for row_index, row in enumerate(rows):
        status = str(row.get("status") or "")
        for column_index, key in enumerate(keys):
            value = _reconcile_status_label(row.get(key, "")) if key == "status" else row.get(key, "")
            item = _reconcile_table_item(value, status=status)
            if key in {"status", "version", "game"}:
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            table.setItem(row_index, column_index, item)
        table.setRowHeight(row_index, 28)
    table.setSortingEnabled(True)


def _setup_reconcile_diff_tree(tree: QTreeWidget) -> None:
    columns = _reconcile_diff_tree_columns()
    tree.setObjectName("KoiReconcileDiffTree")
    branch_open = _reconcile_branch_icon_path(direction="down")
    branch_closed = _reconcile_branch_icon_path(direction="right")
    branch_open_rule = f"image: url({branch_open});" if branch_open else ""
    branch_closed_rule = f"image: url({branch_closed});" if branch_closed else ""
    tree.setStyleSheet(
        """
        QTreeWidget#KoiReconcileDiffTree::branch:has-children:closed,
        QTreeWidget#KoiReconcileDiffTree::branch:closed:has-children:has-siblings,
        QTreeWidget#KoiReconcileDiffTree::branch:closed:has-children:!has-siblings {
            __BRANCH_CLOSED_RULE__
        }
        QTreeWidget#KoiReconcileDiffTree::branch:open:has-children,
        QTreeWidget#KoiReconcileDiffTree::branch:open:has-children:has-siblings,
        QTreeWidget#KoiReconcileDiffTree::branch:open:has-children:!has-siblings {
            __BRANCH_OPEN_RULE__
        }
        """
        .replace("__BRANCH_CLOSED_RULE__", branch_closed_rule)
        .replace("__BRANCH_OPEN_RULE__", branch_open_rule)
    )
    tree.setColumnCount(len(columns))
    tree.setHeaderLabels(columns)
    tree.setAlternatingRowColors(True)
    tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    tree.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    tree.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    tree.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    tree.setUniformRowHeights(True)
    header = tree.header()
    header.setStretchLastSection(True)
    header.setMinimumSectionSize(72)
    for column in range(len(columns)):
        header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)


def _diff_tree_item(values: list[object], *, status: str = "") -> QTreeWidgetItem:
    item = QTreeWidgetItem([str(value or "") for value in values])
    if status:
        fg, bg = _reconcile_status_brush(status)
        for column in range(len(values)):
            item.setForeground(column, fg)
            item.setBackground(column, bg)
    for column, value in enumerate(values):
        item.setToolTip(column, str(value or ""))
    return item


def _add_diff_group(
    tree: QTreeWidget,
    title: str,
    rows: list[dict[str, object]],
    *,
    status: str,
    expanded: bool = True,
) -> None:
    group = _diff_tree_item([f"{title} ({len(rows)})", "", "", "", "", ""], status=status)
    group.setFirstColumnSpanned(False)
    tree.addTopLevelItem(group)
    for row in rows:
        child = _diff_tree_item(
            [
                _reconcile_status_label(row.get("status", status)),
                row.get("guid", ""),
                row.get("name", ""),
                row.get("version", ""),
                row.get("owner_text", row.get("source", "")),
                row.get("file_name", ""),
            ],
            status=status,
        )
        group.addChild(child)
    group.setExpanded(expanded)


def _fill_reconcile_diff_tree(tree: QTreeWidget, missing_rows: list[dict[str, object]], local_rows: list[dict[str, object]]) -> None:
    tree.setSortingEnabled(False)
    tree.clear()
    missing_groups: dict[str, dict[str, object]] = {}
    for row in missing_rows:
        owners = list(row.get("owners") or [])
        if not owners:
            bucket = missing_groups.setdefault("unknown", {"label": tr("reconcile.owner.unknown"), "rows": []})
            bucket["rows"].append(row)
            continue
        for owner in owners:
            label = _ledger_holder_group_label(owner)
            key = str(owner.get("holder_id") or label).strip().lower() or label
            grouped_row = dict(row)
            grouped_row["owner_text"] = str(owner.get("library_name") or label)
            bucket = missing_groups.setdefault(key, {"label": label, "rows": []})
            bucket["rows"].append(grouped_row)
    for bucket in sorted(missing_groups.values(), key=lambda item: (-len(item["rows"]), str(item["label"]).lower())):
        _add_diff_group(tree, tr("reconcile.group.missing", owner=bucket["label"]), list(bucket["rows"]), status=RECONCILE_STATUS_MISSING, expanded=True)

    for row in local_rows:
        row["source"] = tr("reconcile.owner.me")
    if local_rows:
        _add_diff_group(tree, tr("reconcile.group.have"), local_rows, status=RECONCILE_STATUS_HAVE, expanded=not missing_groups)


def _safe_export_file_name(value: object, fallback: str = "mod") -> str:
    text = str(value or "").strip() or fallback
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", text)
    text = re.sub(r"\s+", " ", text).strip(" .")
    return text or fallback


def _format_file_size(size: int) -> str:
    value = float(max(int(size or 0), 0))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


def _open_missing_mod_export_location(path: str | Path) -> bool:
    """Open an export location, selecting a generated file on Windows."""
    target = Path(path).expanduser()
    if not target.exists():
        return False
    try:
        if sys.platform.startswith("win") and target.is_file():
            subprocess.Popen(["explorer.exe", "/select,", str(target.resolve())])
            return True
        location = target if target.is_dir() else target.parent
        return QDesktopServices.openUrl(QUrl.fromLocalFile(str(location.resolve())))
    except (OSError, RuntimeError):
        return False


def _local_identity_holder_ids(local_index: Mapping[str, object]) -> set[str]:
    holder_raw = local_index.get("holder") if isinstance(local_index.get("holder"), Mapping) else {}
    holder, _library, _owner_key = _identity_from_index(local_index)
    holder_ids = _identity_id_set(holder, "holder_id", "legacy_holder_ids")
    holder_ids.update(_string_list(holder_raw.get("holder_id")))
    holder_ids.update(_string_list(holder_raw.get("legacy_holder_ids")))
    return {item for item in holder_ids if item}


def _ledger_recipient_options(ledger: object, local_index: Mapping[str, object]) -> list[dict[str, object]]:
    if not ledger or not Path(str(ledger)).is_file():
        return []
    local_holder_ids = _local_identity_holder_ids(local_index)
    try:
        with _connect_opledger(str(ledger)) as conn:
            _validate_opledger(str(ledger))
            rows = conn.execute(
                """
                SELECT h.holder_id, h.display_name AS holder_name, COUNT(DISTINCT o.guid) AS mod_count
                FROM holders h
                LEFT JOIN ownership o ON o.holder_id=h.holder_id
                GROUP BY h.holder_id, h.display_name
                """
            ).fetchall()
            options: list[dict[str, object]] = []
            for row in rows:
                holder_id = str(row["holder_id"] or "")
                if not holder_id or holder_id.lower() in local_holder_ids:
                    continue
                libraries = conn.execute(
                    """
                    SELECT l.library_id, l.display_name AS library_name
                    FROM libraries l
                    WHERE l.holder_id=?
                    ORDER BY l.display_name, l.library_id
                    """,
                    (holder_id,),
                ).fetchall()
                owner_keys = [f"{holder_id}|{str(library['library_id'] or '')}" for library in libraries if str(library["library_id"] or "")]
                if not owner_keys:
                    continue
                holder_name = str(row["holder_name"] or holder_id or tr("reconcile.owner.unknown"))
                options.append(
                    {
                        "recipient_id": holder_id,
                        "holder_id": holder_id,
                        "label": f"{holder_name}（{_short_reconcile_id(holder_id)}）",
                        "holder_name": holder_name,
                        "owner_keys": owner_keys,
                        "mod_count": int(row["mod_count"] or 0),
                    }
                )
    except Exception:
        return []
    options.sort(key=lambda item: str(item.get("holder_name") or item.get("label") or "").lower())
    return options


def _unique_local_mod_items(local_index: Mapping[str, object]) -> list[dict[str, object]]:
    by_guid: dict[str, dict[str, object]] = {}
    for item in local_index.get("mods") or []:
        if not isinstance(item, Mapping):
            continue
        guid = _normalize_guid(item.get("guid"))
        if not guid:
            continue
        current = by_guid.get(guid)
        path = Path(str(item.get("path") or ""))
        current_path = Path(str(current.get("path") or "")) if current else Path("")
        if current is None or (path.is_file() and not current_path.is_file()):
            by_guid[guid] = dict(item)
    return list(by_guid.values())


def _build_missing_mod_export_candidates(
    local_index: Mapping[str, object],
    ledger: object,
    recipients: list[dict[str, object]],
) -> list[dict[str, object]]:
    local_items = _unique_local_mod_items(local_index)
    if not local_items or not recipients:
        return []
    recipient_owned: dict[str, set[str]] = {}
    for recipient in recipients:
        owned: set[str] = set()
        for owner_key in recipient.get("owner_keys") or []:
            owned.update(ledger_owned_guids_for_owner(ledger, str(owner_key or "")))
        recipient_owned[str(recipient.get("recipient_id") or "")] = owned

    candidates: dict[str, dict[str, object]] = {}
    for item in local_items:
        guid = _normalize_guid(item.get("guid"))
        aliases = {_normalize_guid(alias) for alias in item.get("aliases") or [] if _normalize_guid(alias)}
        identities = {guid, *aliases}
        path = Path(str(item.get("path") or ""))
        file_exists = path.is_file()
        size = path.stat().st_size if file_exists else 0
        missing_recipients: list[dict[str, object]] = []
        for recipient in recipients:
            recipient_id = str(recipient.get("recipient_id") or "")
            owned = recipient_owned.get(recipient_id, set())
            if not identities.intersection(owned):
                missing_recipients.append(recipient)
        if not missing_recipients:
            continue
        candidates[guid] = {
            "guid": guid,
            "name": str(item.get("name") or item.get("file_name") or guid),
            "version": str(item.get("version") or ""),
            "file_name": str(item.get("file_name") or path.name or guid),
            "path": str(path),
            "file_exists": file_exists,
            "size": size,
            "missing_recipients": missing_recipients,
            "missing_recipient_ids": {str(recipient.get("recipient_id") or "") for recipient in missing_recipients},
        }
    return sorted(candidates.values(), key=lambda item: (-len(item["missing_recipients"]), str(item.get("name") or "").lower()))


class MissingModExportDialog(QDialog):
    def __init__(
        self,
        recipients: list[dict[str, object]],
        candidates: list[dict[str, object]],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("MissingModExportDialog")
        self.setWindowTitle(tr("reconcile.missing_export.title"))
        self.resize(900, 620)
        spin_up_arrow = _reconcile_branch_icon_path(direction="up", size=9)
        spin_down_arrow = _reconcile_branch_icon_path(direction="down", size=9)
        theme = getattr(parent, "current_theme", None)
        dialog_bg = theme_color(theme, "dialog_bg")
        dialog_panel_bg = theme_color(theme, "dialog_panel_bg")
        dialog_text = theme_color(theme, "dialog_text")
        dialog_border = theme_color(theme, "dialog_border")
        button_bg = theme_color(theme, "button_bg")
        button_hover = theme_color(theme, "button_bg_hover")
        button_text = theme_color(theme, "button_text")
        button_border = theme_color(theme, "button_border")
        field_bg = theme_color(theme, "field_bg")
        field_hover_bg = theme_color(theme, "field_hover_bg")
        value_text = theme_color(theme, "text_value")
        accent = theme_color(theme, "accent")
        accent_hover = theme_color(theme, "accent_hover")
        selected_bg = theme_color(theme, "combo_selected_bg")
        selected_text = theme_color(theme, "combo_selected_text")
        self.setStyleSheet(
            f"""
            QDialog#MissingModExportDialog,
            QDialog#MissingModExportDialog QWidget {
                background-color: {dialog_bg};
                color: {dialog_text};
            }
            QScrollArea#MissingModPeopleScroll,
            QScrollArea#MissingModPeopleScroll QWidget#qt_scrollarea_viewport,
            QWidget#MissingModPeoplePanel {
                background-color: {dialog_panel_bg};
                color: {dialog_text};
            }
            QScrollArea#MissingModPeopleScroll {
                border: 1px solid {dialog_border};
                border-radius: 6px;
            }
            QCheckBox#MissingModPersonCheck {
                color: {dialog_text};
                background-color: transparent;
            }
            QPushButton#MissingModRangeButton {
                min-height: 32px;
                padding: 0 12px;
                border: 1px solid {button_border};
                border-radius: 8px;
                background-color: {button_bg};
                color: {button_text};
                text-align: center;
            }
            QPushButton#MissingModRangeButton:hover {
                border-color: {accent_hover};
                background-color: {button_hover};
            }
            QPushButton#MissingModRangeButton:checked {
                border-color: {accent};
                background-color: {selected_bg};
                color: {selected_text};
                font-weight: 700;
            }
            QSpinBox#MissingModCountSpin {
                min-width: 92px;
                min-height: 34px;
                padding: 0 28px 0 12px;
                border: 1px solid {dialog_border};
                border-radius: 8px;
                background-color: {field_bg};
                color: {value_text};
            }
            QSpinBox#MissingModCountSpin:hover,
            QSpinBox#MissingModCountSpin:focus {
                border-color: {accent};
            }
            QSpinBox#MissingModCountSpin::up-button {
                subcontrol-origin: border;
                subcontrol-position: top right;
                width: 22px;
                height: 15px;
                margin-top: 3px;
                margin-right: 4px;
                border: none;
                border-radius: 4px;
                background-color: transparent;
            }
            QSpinBox#MissingModCountSpin::down-button {
                subcontrol-origin: border;
                subcontrol-position: bottom right;
                width: 22px;
                height: 15px;
                margin-bottom: 3px;
                margin-right: 4px;
                border: none;
                border-radius: 4px;
                background-color: transparent;
            }
            QSpinBox#MissingModCountSpin::up-button:hover,
            QSpinBox#MissingModCountSpin::down-button:hover {
                background-color: {field_hover_bg};
            }
            QSpinBox#MissingModCountSpin::up-arrow {
                image: url(__SPIN_UP_ARROW__);
                width: 9px;
                height: 9px;
            }
            QSpinBox#MissingModCountSpin::down-arrow {
                image: url(__SPIN_DOWN_ARROW__);
                width: 9px;
                height: 9px;
            }
            """
            .replace("__SPIN_UP_ARROW__", spin_up_arrow)
            .replace("__SPIN_DOWN_ARROW__", spin_down_arrow)
        )
        self.recipients = recipients
        self.candidates = candidates
        self.recipient_checks: dict[str, QCheckBox] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        hint = QLabel(tr("reconcile.missing_export.hint"))
        hint.setObjectName("ToolHintLabel")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        people_row = QHBoxLayout()
        people_row.setSpacing(10)
        people_label = QLabel(tr("reconcile.missing_export.people"))
        people_label.setObjectName("ToolDetailLabel")
        people_row.addWidget(people_label)
        people_row.addStretch(1)
        btn_all = QPushButton(tr("reconcile.missing_export.select_all"))
        btn_none = QPushButton(tr("reconcile.missing_export.select_none"))
        people_row.addWidget(btn_all)
        people_row.addWidget(btn_none)
        layout.addLayout(people_row)

        people_scroll = QScrollArea()
        people_scroll.setObjectName("MissingModPeopleScroll")
        people_scroll.setWidgetResizable(True)
        people_scroll.setMaximumHeight(128)
        people_scroll.viewport().setStyleSheet(f"background-color: {dialog_panel_bg}; color: {dialog_text};")
        people_panel = QWidget()
        people_panel.setObjectName("MissingModPeoplePanel")
        people_layout = QVBoxLayout(people_panel)
        people_layout.setContentsMargins(0, 0, 0, 0)
        people_layout.setSpacing(4)
        missing_count_by_recipient: dict[str, int] = {}
        for candidate in candidates:
            for recipient in candidate.get("missing_recipients") or []:
                recipient_id = str(recipient.get("recipient_id") or "")
                missing_count_by_recipient[recipient_id] = missing_count_by_recipient.get(recipient_id, 0) + 1
        for recipient in recipients:
            recipient_id = str(recipient.get("recipient_id") or "")
            count = missing_count_by_recipient.get(recipient_id, 0)
            check = QCheckBox(tr("reconcile.missing_export.person_count", person=recipient.get("label"), count=count))
            check.setObjectName("MissingModPersonCheck")
            check.setChecked(count > 0)
            check.setEnabled(count > 0)
            check.stateChanged.connect(self._refresh_preview)
            self.recipient_checks[recipient_id] = check
            people_layout.addWidget(check)
        people_layout.addStretch(1)
        people_scroll.setWidget(people_panel)
        layout.addWidget(people_scroll)
        btn_all.clicked.connect(lambda: self._set_all_people(True))
        btn_none.clicked.connect(lambda: self._set_all_people(False))

        mode_row = QHBoxLayout()
        mode_row.setSpacing(10)
        mode_label = QLabel(tr("reconcile.missing_export.range"))
        mode_label.setObjectName("ToolDetailLabel")
        mode_row.addWidget(mode_label)
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.mode_all = QPushButton(tr("reconcile.missing_export.range_all"))
        self.mode_common = QPushButton(tr("reconcile.missing_export.range_common"))
        self.mode_threshold = QPushButton(tr("reconcile.missing_export.range_threshold"))
        self.threshold_spin = QSpinBox()
        self.threshold_spin.setObjectName("MissingModCountSpin")
        self.threshold_spin.setRange(1, max(len(recipients), 1))
        self.threshold_spin.setValue(2 if len(recipients) >= 2 else 1)
        self.mode_top = QPushButton(tr("reconcile.missing_export.range_top"))
        self.top_spin = QSpinBox()
        self.top_spin.setObjectName("MissingModCountSpin")
        self.top_spin.setRange(1, max(len(candidates), 1))
        self.top_spin.setValue(min(100, max(len(candidates), 1)))
        top_suffix = QLabel(tr("reconcile.missing_export.range_top_suffix"))
        for button in (self.mode_all, self.mode_common, self.mode_threshold, self.mode_top):
            button.setObjectName("MissingModRangeButton")
            button.setCheckable(True)
            self.mode_group.addButton(button)
            button.toggled.connect(self._refresh_preview)
            mode_row.addWidget(button)
        self.mode_all.setChecked(True)
        self.threshold_spin.valueChanged.connect(self._refresh_preview)
        self.top_spin.valueChanged.connect(self._refresh_preview)
        mode_row.insertWidget(4, self.threshold_spin)
        mode_row.addWidget(self.top_spin)
        mode_row.addWidget(top_suffix)
        mode_row.addStretch(1)
        layout.addLayout(mode_row)

        export_row = QHBoxLayout()
        export_row.setSpacing(8)
        export_row.addWidget(QLabel(tr("reconcile.missing_export.mode")))
        self.export_mode_combo = QComboBox()
        self.export_mode_combo.addItem(tr("reconcile.missing_export.mode_bundle"), "bundle")
        self.export_mode_combo.addItem(tr("reconcile.missing_export.mode_per_person"), "per_person")
        self.export_mode_combo.addItem(tr("reconcile.missing_export.mode_manifest"), "manifest")
        export_row.addWidget(self.export_mode_combo)
        export_row.addStretch(1)
        self.summary_label = QLabel("")
        self.summary_label.setObjectName("ToolHintLabel")
        export_row.addWidget(self.summary_label)
        layout.addLayout(export_row)

        self.preview_table = QTableWidget(0, 6)
        self.preview_table.setHorizontalHeaderLabels([
            "Mod",
            tr("reconcile.column.version"),
            tr("reconcile.missing_export.column.missing_count"),
            tr("reconcile.missing_export.column.people"),
            tr("reconcile.missing_export.column.size"),
            tr("reconcile.column.status"),
        ])
        self.preview_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.preview_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.preview_table.setAlternatingRowColors(True)
        self.preview_table.verticalHeader().setVisible(False)
        self.preview_table.horizontalHeader().setStretchLastSection(True)
        self.preview_table.setColumnWidth(0, 240)
        self.preview_table.setColumnWidth(1, 90)
        self.preview_table.setColumnWidth(2, 80)
        self.preview_table.setColumnWidth(3, 260)
        self.preview_table.setColumnWidth(4, 90)
        self.preview_table_frame = wrap_table(self.preview_table)
        layout.addWidget(self.preview_table_frame, 1)

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("reconcile.missing_export.continue"))
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("common.cancel"))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self._refresh_preview()

    def _set_all_people(self, checked: bool) -> None:
        for check in self.recipient_checks.values():
            if check.isEnabled():
                check.setChecked(checked)

    def selected_recipient_ids(self) -> set[str]:
        return {
            recipient_id
            for recipient_id, check in self.recipient_checks.items()
            if check.isEnabled() and check.isChecked()
        }

    def selected_export_mode(self) -> str:
        return str(self.export_mode_combo.currentData() or "bundle")

    def selected_candidates(self) -> list[dict[str, object]]:
        selected_ids = self.selected_recipient_ids()
        if not selected_ids:
            return []
        rows: list[dict[str, object]] = []
        selected_count = len(selected_ids)
        threshold = int(self.threshold_spin.value())
        for candidate in self.candidates:
            missing_ids = set(candidate.get("missing_recipient_ids") or set()).intersection(selected_ids)
            if not missing_ids:
                continue
            row = dict(candidate)
            row["selected_missing_ids"] = missing_ids
            row["selected_missing_recipients"] = [
                recipient
                for recipient in candidate.get("missing_recipients") or []
                if str(recipient.get("recipient_id") or "") in missing_ids
            ]
            missing_count = len(missing_ids)
            if self.mode_common.isChecked() and missing_count != selected_count:
                continue
            if self.mode_threshold.isChecked() and missing_count < threshold:
                continue
            rows.append(row)
        rows.sort(key=lambda item: (-len(item.get("selected_missing_ids") or []), str(item.get("name") or "").lower()))
        if self.mode_top.isChecked():
            rows = rows[: int(self.top_spin.value())]
        return rows

    def _refresh_preview(self) -> None:
        if not hasattr(self, "summary_label"):
            return
        rows = self.selected_candidates()
        exportable = [row for row in rows if row.get("file_exists")]
        total_size = sum(int(row.get("size") or 0) for row in exportable)
        self.summary_label.setText(tr(
            "reconcile.missing_export.summary",
            exportable=len(exportable),
            total=len(rows),
            size=_format_file_size(total_size),
        ))
        ok_button = self.buttons.button(QDialogButtonBox.StandardButton.Ok) if hasattr(self, "buttons") else None
        if ok_button is not None:
            ok_button.setEnabled(bool(rows))
        if not hasattr(self, "preview_table"):
            return
        self.preview_table.setSortingEnabled(False)
        self.preview_table.setRowCount(len(rows))
        for row_index, row in enumerate(rows):
            missing_people = tr("reconcile.list_separator").join(str(recipient.get("holder_name") or recipient.get("label") or "") for recipient in row.get("selected_missing_recipients") or [])
            values = [
                row.get("name") or row.get("file_name") or row.get("guid"),
                row.get("version") or "",
                f"{len(row.get('selected_missing_ids') or [])}/{len(self.selected_recipient_ids())}",
                missing_people,
                _format_file_size(int(row.get("size") or 0)) if row.get("file_exists") else "-",
                tr("reconcile.missing_export.exportable") if row.get("file_exists") else tr("reconcile.missing_export.local_missing"),
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value or ""))
                item.setToolTip(str(value or ""))
                if column in {1, 2, 4, 5}:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if not row.get("file_exists"):
                    item.setForeground(QBrush(QColor("#ffb4a8")))
                self.preview_table.setItem(row_index, column, item)
            self.preview_table.setRowHeight(row_index, 28)
        self.preview_table.setSortingEnabled(True)


def _missing_mod_csv_bytes(rows: list[dict[str, object]]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow([
        "GUID",
        tr("reconcile.column.name"),
        tr("reconcile.column.version"),
        tr("reconcile.column.file"),
        tr("reconcile.missing_export.column.missing_count"),
        tr("reconcile.missing_export.column.people"),
        tr("reconcile.missing_export.column.file_size"),
        tr("reconcile.column.status"),
        tr("reconcile.missing_export.column.archive_path"),
        tr("reconcile.missing_export.column.local_path"),
    ])
    for row in rows:
        missing_people = tr("reconcile.list_separator").join(str(recipient.get("holder_name") or recipient.get("label") or "") for recipient in row.get("selected_missing_recipients") or [])
        writer.writerow(
            [
                row.get("guid") or "",
                row.get("name") or "",
                row.get("version") or "",
                row.get("file_name") or "",
                len(row.get("selected_missing_ids") or []),
                missing_people,
                int(row.get("size") or 0),
                tr("reconcile.missing_export.exported") if row.get("archive_path") else (tr("reconcile.missing_export.local_missing") if not row.get("file_exists") else tr("reconcile.missing_export.not_written")),
                row.get("archive_path") or "",
                row.get("path") or "",
            ]
        )
    return ("\ufeff" + buffer.getvalue()).encode("utf-8")


def _missing_mod_json_bytes(rows: list[dict[str, object]], recipients: list[dict[str, object]]) -> bytes:
    by_person: dict[str, list[dict[str, object]]] = {
        str(recipient.get("holder_name") or recipient.get("label") or recipient.get("recipient_id") or ""): []
        for recipient in recipients
    }
    recipient_names = {
        str(recipient.get("recipient_id") or ""): str(recipient.get("holder_name") or recipient.get("label") or recipient.get("recipient_id") or "")
        for recipient in recipients
    }
    mods: list[dict[str, object]] = []
    for row in rows:
        missing_ids = set(row.get("selected_missing_ids") or [])
        mod_payload = {
            "guid": row.get("guid") or "",
            "name": row.get("name") or "",
            "version": row.get("version") or "",
            "file_name": row.get("file_name") or "",
            "size": int(row.get("size") or 0),
            "archive_path": row.get("archive_path") or "",
            "local_path": row.get("path") or "",
            "file_exists": bool(row.get("file_exists")),
            "missing_people": [recipient_names.get(recipient_id, recipient_id) for recipient_id in sorted(missing_ids)],
        }
        mods.append(mod_payload)
        for recipient_id in missing_ids:
            name = recipient_names.get(recipient_id, recipient_id)
            by_person.setdefault(name, []).append(
                {
                    "guid": mod_payload["guid"],
                    "name": mod_payload["name"],
                    "version": mod_payload["version"],
                    "file_name": mod_payload["file_name"],
                    "archive_path": mod_payload["archive_path"],
                    "file_exists": mod_payload["file_exists"],
                }
            )
    payload = {
        "schema": "onion.missing_mod_export.v1",
        "created_at": _now_iso(),
        "mod_count": len(rows),
        "file_count": sum(1 for row in rows if row.get("archive_path")),
        "people": [recipient_names.get(str(recipient.get("recipient_id") or ""), "") for recipient in recipients],
        "mods": mods,
        "by_person": by_person,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")


def _missing_mod_readme_bytes(rows: list[dict[str, object]], recipients: list[dict[str, object]]) -> bytes:
    file_count = sum(1 for row in rows if row.get("archive_path"))
    missing_file_count = sum(1 for row in rows if not row.get("file_exists"))
    people = tr("reconcile.list_separator").join(str(recipient.get("holder_name") or recipient.get("label") or "") for recipient in recipients)
    lines = [
        tr("reconcile.missing_export.readme_title"),
        tr("reconcile.missing_export.readme_created", value=_now_iso()),
        tr("reconcile.missing_export.readme_people", value=people or "-"),
        tr("reconcile.missing_export.readme_mod_count", count=len(rows)),
        tr("reconcile.missing_export.readme_file_count", count=file_count),
        tr("reconcile.missing_export.readme_missing_count", count=missing_file_count),
        "",
        tr("reconcile.missing_export.readme_notes"),
        tr("reconcile.missing_export.readme_note_files"),
        tr("reconcile.missing_export.readme_note_encoding"),
    ]
    return "\n".join(lines).encode("utf-8")


def _unique_archive_name(used: set[str], folder: str, file_name: object, guid: object) -> str:
    safe_name = _safe_export_file_name(file_name, fallback=f"{guid or 'mod'}.zipmod")
    path = Path(safe_name)
    stem = path.stem or "mod"
    suffix = path.suffix or ".zipmod"
    candidate = f"{folder}/{safe_name}"
    if candidate not in used:
        used.add(candidate)
        return candidate
    short = _short_reconcile_id(guid)
    index = 2
    while True:
        candidate = f"{folder}/{stem}_{short}_{index}{suffix}"
        if candidate not in used:
            used.add(candidate)
            return candidate
        index += 1


def _write_missing_mod_files_to_zip(zip_file: zipfile.ZipFile, rows: list[dict[str, object]], folder: str = "mods") -> None:
    used: set[str] = set()
    for row in rows:
        row["archive_path"] = ""
    for row in rows:
        path = Path(str(row.get("path") or ""))
        if not path.is_file():
            continue
        arcname = _unique_archive_name(used, folder, row.get("file_name") or path.name, row.get("guid"))
        zip_file.write(path, arcname)
        row["archive_path"] = arcname


def _write_missing_mod_manifests_to_zip(
    zip_file: zipfile.ZipFile,
    rows: list[dict[str, object]],
    recipients: list[dict[str, object]],
    *,
    prefix: str = "",
) -> None:
    prefix = prefix.strip("/")
    base = f"{prefix}/" if prefix else ""
    # i18n: ignore - canonical archive paths are kept stable for compatibility.
    zip_file.writestr(base + "缺失统计.csv", _missing_mod_csv_bytes(rows))
    # i18n: ignore - canonical archive paths are kept stable for compatibility.
    zip_file.writestr(base + "按人缺失清单.json", _missing_mod_json_bytes(rows, recipients))
    # i18n: ignore - canonical archive paths are kept stable for compatibility.
    zip_file.writestr(base + "导出说明.txt", _missing_mod_readme_bytes(rows, recipients))


def _ledger_total_rows_for_table(ledger: object) -> list[dict[str, object]]:
    if not ledger or not Path(str(ledger)).is_file():
        return []
    rows: list[dict[str, object]] = []
    try:
        with _connect_opledger(str(ledger)) as conn:
            _validate_opledger(str(ledger))
            for row in conn.execute("SELECT guid, file_name, name, version, author, game FROM mods ORDER BY name, file_name, guid"):
                guid = _normalize_guid(row["guid"])
                if not guid:
                    continue
                owners = _ledger_owner_rows_for_guid(conn, guid)
                rows.append(
                    {
                        "status": RECONCILE_STATUS_LEDGER,
                        "guid": guid,
                        "name": str(row["name"] or row["file_name"] or guid),
                        "version": str(row["version"] or ""),
                        "author": str(row["author"] or ""),
                        "game": str(row["game"] or ""),
                        "owner_text": _format_ledger_owner_list(owners, limit=5),
                        "file_name": str(row["file_name"] or ""),
                    }
                )
    except Exception:
        return []
    return rows


def _clear_reconcile_tables(self) -> None:
    table = getattr(self, "koi_reconcile_total_table", None)
    if table is not None:
        table.setRowCount(0)
    tree = getattr(self, "koi_reconcile_diff_tree", None)
    if tree is not None:
        tree.clear()


def _render_reconcile_message(self, message: str) -> None:
    self.koi_reconcile_diff_data = None
    self.koi_reconcile_local_index = None
    report = getattr(self, "koi_reconcile_report", None)
    if report is not None:
        report.setPlainText(str(message or ""))
    label = getattr(self, "koi_reconcile_summary_label", None)
    if label is not None:
        label.setText(str(message or ""))
    _clear_reconcile_tables(self)


def _render_reconcile_ledger_summary(self, ledger: object) -> None:
    self.koi_reconcile_diff_data = None
    self.koi_reconcile_local_index = None
    text = mod_ledger_summary(ledger)
    report = getattr(self, "koi_reconcile_report", None)
    if report is not None:
        report.setPlainText(text)
    rows = _ledger_total_rows_for_table(ledger)
    total_rows = [
        {
            "status": row.get("status", ""),
            "guid": row.get("guid", ""),
            "name": row.get("name", ""),
            "version": row.get("version", ""),
            "author": row.get("author", ""),
            "game": row.get("game", ""),
            "owner_text": row.get("owner_text", ""),
            "file_name": row.get("file_name", ""),
        }
        for row in rows
    ]
    table = getattr(self, "koi_reconcile_total_table", None)
    if table is not None:
        _fill_reconcile_table(table, total_rows, ["status", "guid", "name", "version", "author", "game", "owner_text", "file_name"])
    tree = getattr(self, "koi_reconcile_diff_tree", None)
    if tree is not None:
        tree.clear()
    label = getattr(self, "koi_reconcile_summary_label", None)
    if label is not None:
        label.setText(tr("reconcile.summary.not_analyzed", total=len(total_rows)))


def _render_reconcile_diff(self, data: Mapping[str, object], text: str) -> None:
    self.koi_reconcile_diff_data = dict(data)
    report = getattr(self, "koi_reconcile_report", None)
    if report is not None:
        report.setPlainText(text)
    ledger_rows = list(data.get("ledger_rows") or [])
    total_rows = [
        {
            "status": row.get("status", ""),
            "guid": row.get("guid", ""),
            "name": row.get("name", ""),
            "version": row.get("version", ""),
            "author": row.get("author", ""),
            "game": row.get("game", ""),
            "owner_text": row.get("owner_text", ""),
            "file_name": row.get("file_name", ""),
        }
        for row in ledger_rows
    ]
    missing_rows = []
    for guid, item, owners in list(data.get("missing_for_me") or []):
        missing_rows.append(
            {
                "status": RECONCILE_STATUS_MISSING,
                "guid": guid,
                "name": str(item.get("name") or item.get("file_name") or guid),
                "version": str(item.get("version") or ""),
                "owner_text": _format_ledger_owner_list(owners, limit=5),
                "owners": list(owners or []),
                "file_name": str(item.get("file_name") or ""),
            }
        )
    local_rows = []
    for item in list(data.get("local_extra") or []):
        local_rows.append(
            {
                "status": RECONCILE_STATUS_HAVE,
                "guid": str(item.get("guid") or ""),
                "name": str(item.get("name") or item.get("file_name") or item.get("guid") or ""),
                "version": str(item.get("version") or ""),
                "source": tr("reconcile.owner.me"),
                "file_name": str(item.get("file_name") or ""),
            }
        )
    total_table = getattr(self, "koi_reconcile_total_table", None)
    if total_table is not None:
        _fill_reconcile_table(total_table, total_rows, ["status", "guid", "name", "version", "author", "game", "owner_text", "file_name"])
    tree = getattr(self, "koi_reconcile_diff_tree", None)
    if tree is not None:
        _fill_reconcile_diff_tree(tree, missing_rows, local_rows)
    label = getattr(self, "koi_reconcile_summary_label", None)
    if label is not None:
        local_guids = set(data.get("local_guids") or [])
        label.setText(tr(
            "reconcile.summary.analyzed",
            total=len(total_rows),
            local=len(local_guids),
            missing=len(missing_rows),
            have=len(local_rows),
        ))


def _toggle_reconcile_total_panel(self) -> None:
    panel = getattr(self, "koi_reconcile_total_panel", None)
    splitter = getattr(self, "koi_reconcile_splitter", None)
    if panel is None or splitter is None:
        return
    collapsed = bool(getattr(self, "koi_reconcile_total_collapsed", False))
    if not collapsed:
        sizes = splitter.sizes()
        if sizes:
            self.koi_reconcile_total_splitter_sizes = list(sizes)
        self.koi_reconcile_total_collapsed = True
        panel.setVisible(False)
        splitter.setSizes([0, max(sum(sizes) if sizes else 1, 1)])
        _refresh_reconcile_total_toggle_button(self)
    else:
        self.koi_reconcile_total_collapsed = False
        panel.setVisible(True)
        sizes = getattr(self, "koi_reconcile_total_splitter_sizes", None) or [760, 720]
        splitter.setSizes(list(sizes))
        _refresh_reconcile_total_toggle_button(self)


class _ShareImportPackageDropFilter(QObject):
    def __init__(self, owner, set_package_callback):
        super().__init__(owner)
        self.owner = owner
        self.set_package_callback = set_package_callback

    def _zip_paths_from_event(self, event) -> list[str]:
        mime = event.mimeData() if event is not None else None
        if mime is None or not mime.hasUrls():
            return []
        paths: list[str] = []
        for url in mime.urls():
            if not url.isLocalFile():
                continue
            path = Path(url.toLocalFile())
            if path.is_file() and path.suffix.lower() == ".zip":
                paths.append(str(path))
        return paths

    def eventFilter(self, source, event) -> bool:
        event_type = event.type()
        if event_type in (QEvent.Type.DragEnter, QEvent.Type.DragMove):
            if self._zip_paths_from_event(event):
                event.acceptProposedAction()
                return True
            event.ignore()
            return True
        if event_type == QEvent.Type.Drop:
            paths = self._zip_paths_from_event(event)
            if paths:
                self.set_package_callback(self.owner, paths[0])
                event.acceptProposedAction()
                return True
            event.ignore()
            return True
        return False


def setup_share_import_tab(
    self,
    tab: QWidget,
    choose_file_callback,
    choose_folder_callback,
    choose_target_folder_callback,
    set_package_callback,
    preview_widget_factory,
    preview_callback,
    import_callback,
    open_callback,
) -> None:
    layout = QVBoxLayout(tab)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)

    group, group_layout = self.create_card(tr("share.import.preview_title"), "KoiSharePanel")
    group.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    group_layout.setContentsMargins(18, 14, 18, 14)
    group_layout.setSpacing(7)
    hint = QLabel(tr("share.import.preview_hint"))
    hint.setObjectName("ToolHintLabel")
    hint.setWordWrap(True)
    group_layout.addWidget(hint)

    package_row = QHBoxLayout()
    self.koi_share_import_package_line = QLineEdit()
    self.koi_share_import_package_line.setObjectName("PathLineEdit")
    self.koi_share_import_package_line.setReadOnly(True)
    self.koi_share_import_package_line.setPlaceholderText(tr("share.import.package_placeholder"))
    btn_choose_file = QPushButton(tr("share.import.choose_package"))
    btn_choose_file.clicked.connect(lambda: choose_file_callback(self))
    btn_choose_folder = QPushButton(tr("share.import.choose_folder"))
    btn_choose_folder.clicked.connect(lambda: choose_folder_callback(self))
    package_row.addWidget(self.koi_share_import_package_line, 1)
    package_row.addWidget(btn_choose_file)
    package_row.addWidget(btn_choose_folder)
    group_layout.addLayout(package_row)

    self.koi_share_import_card_preview = preview_widget_factory(tab)
    self.koi_share_import_card_preview.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    group_layout.addWidget(self.koi_share_import_card_preview, 1)

    info_group, info_layout = self.create_card(tr("share.import.info_title"), "KoiSharePanel")
    info_layout.setContentsMargins(18, 14, 18, 14)
    info_layout.setSpacing(7)
    self.koi_share_import_preview_report = QTextEdit()
    self.koi_share_import_preview_report.setReadOnly(True)
    self.koi_share_import_preview_report.setObjectName("LogText")
    self.koi_share_import_preview_report.setPlaceholderText(tr("share.import.info_placeholder"))
    self.koi_share_import_preview_report.setMaximumHeight(150)
    info_layout.addWidget(self.koi_share_import_preview_report)

    target_group, target_layout = self.create_card(tr("share.import.target_title"), "KoiSharePanel")
    target_layout.setContentsMargins(18, 14, 18, 14)
    target_layout.setSpacing(7)
    target_hint = QLabel(tr("share.import.target_hint"))
    target_hint.setObjectName("ToolHintLabel")
    target_hint.setWordWrap(True)
    target_layout.addWidget(target_hint)

    target_row = QHBoxLayout()
    target_row.addWidget(QLabel(tr("share.import.target")))
    self.koi_share_import_target_combo = QComboBox()
    self.koi_share_import_target_combo.addItem(tr("share.import.target_folder"), "folder")
    self.koi_share_import_target_combo.addItem(tr("share.import.target_game"), "game")
    target_row.addWidget(self.koi_share_import_target_combo)
    self.koi_share_import_target_folder_line = QLineEdit()
    self.koi_share_import_target_folder_line.setObjectName("PathLineEdit")
    self.koi_share_import_target_folder_line.setReadOnly(True)
    self.koi_share_import_target_folder_line.setPlaceholderText(tr("share.import.target_folder_placeholder"))
    btn_target_folder = QPushButton(tr("share.import.choose_target_folder"))
    btn_target_folder.clicked.connect(lambda: choose_target_folder_callback(self))
    target_row.addWidget(self.koi_share_import_target_folder_line, 1)
    target_row.addWidget(btn_target_folder)
    target_layout.addLayout(target_row)

    def refresh_target_state():
        folder_mode = self.koi_share_import_target_combo.currentData() == "folder"
        self.koi_share_import_target_folder_line.setEnabled(folder_mode)
        btn_target_folder.setEnabled(folder_mode)
        preview_callback(self)

    self.koi_share_import_target_combo.currentIndexChanged.connect(lambda *_: refresh_target_state())

    opts = QHBoxLayout()
    self.koi_share_import_cards_check = QCheckBox(tr("share.import.cards"))
    self.koi_share_import_cards_check.setChecked(True)
    self.koi_share_import_mods_check = QCheckBox(tr("share.import.mods"))
    self.koi_share_import_mods_check.setChecked(True)
    self.koi_share_import_cards_check.toggled.connect(lambda *_: preview_callback(self))
    self.koi_share_import_mods_check.toggled.connect(lambda *_: preview_callback(self))
    opts.addWidget(self.koi_share_import_cards_check)
    opts.addWidget(self.koi_share_import_mods_check)
    opts.addStretch(1)
    target_layout.addLayout(opts)

    row = QHBoxLayout()
    btn_import = QPushButton(tr("share.import.run"))
    btn_import.setObjectName("PrimaryActionButton")
    btn_import.clicked.connect(lambda: import_callback(self))
    btn_open = QPushButton(tr("share.import.open_output"))
    btn_open.clicked.connect(lambda: open_callback(self))
    for button in (btn_import, btn_open):
        button.setFixedHeight(30)
        row.addWidget(button)
    row.addStretch(1)
    target_layout.addLayout(row)

    layout.addWidget(group)
    layout.addWidget(info_group)
    layout.addWidget(target_group)
    layout.addStretch(1)

    drop_filter = _ShareImportPackageDropFilter(self, set_package_callback)
    self.koi_share_import_package_drop_filter = drop_filter
    preview_viewport = (
        self.koi_share_import_card_preview.viewport()
        if hasattr(self.koi_share_import_card_preview, "viewport")
        else None
    )
    for widget in (
        tab,
        group,
        self.koi_share_import_package_line,
        self.koi_share_import_card_preview,
        preview_viewport,
        info_group,
        self.koi_share_import_preview_report,
        target_group,
    ):
        if widget is None:
            continue
        widget.setAcceptDrops(True)
        widget.installEventFilter(drop_filter)


def setup_share_reconcile_tab(self, tab: QWidget, queue_paths_callback) -> None:
    self.koi_share_reconcile_result = None
    self.koi_reconcile_diff_data = None
    self.koi_reconcile_local_index = None
    self.refresh_share_reconcile_identity = lambda: refresh_share_reconcile_identity(self)
    layout = QVBoxLayout(tab)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)

    group, group_layout = self.create_card(tr("reconcile.ui.title"), "KoiSharePanel")
    group_layout.setContentsMargins(18, 14, 18, 14)
    group_layout.setSpacing(7)
    hint = QLabel(tr("reconcile.ui.hint"))
    hint.setObjectName("ToolHintLabel")
    hint.setWordWrap(True)
    group_layout.addWidget(hint)

    identity_row = QHBoxLayout()
    identity_row.addWidget(QLabel(tr("reconcile.identity.my_identity")))
    self.koi_reconcile_holder_name_line = QLineEdit()
    self.koi_reconcile_holder_name_line.setPlaceholderText(tr("reconcile.identity.nickname"))
    self.koi_reconcile_holder_name_line.editingFinished.connect(lambda: _save_reconcile_identity_from_ui(self))
    identity_row.addWidget(self.koi_reconcile_holder_name_line)
    self.koi_reconcile_identity_label = QLabel("")
    self.koi_reconcile_identity_label.setObjectName("ToolHintLabel")
    identity_row.addWidget(self.koi_reconcile_identity_label)
    identity_row.addStretch(1)
    group_layout.addLayout(identity_row)
    refresh_share_reconcile_identity(self)

    index_row = QHBoxLayout()
    self.koi_reconcile_peer_index_line = QLineEdit()
    self.koi_reconcile_peer_index_line.setObjectName("PathLineEdit")
    self.koi_reconcile_peer_index_line.setReadOnly(True)
    self.koi_reconcile_peer_index_line.setPlaceholderText(tr("reconcile.ui.ledger_placeholder"))
    btn_choose = QPushButton(tr("reconcile.action.import_ledger"))
    btn_choose.clicked.connect(lambda: choose_peer_index(self))
    index_row.addWidget(self.koi_reconcile_peer_index_line, 1)
    index_row.addWidget(btn_choose)
    group_layout.addLayout(index_row)

    actions = QHBoxLayout()
    btn_analyze = QPushButton(tr("reconcile.action.analyze"))
    btn_analyze.setObjectName("PrimaryActionButton")
    btn_analyze.clicked.connect(lambda: run_reconcile_analysis(self))
    btn_export = QPushButton(tr("reconcile.action.export_ledger"))
    self.koi_reconcile_export_button = btn_export
    btn_export.clicked.connect(lambda: export_current_mod_ledger(self))
    btn_report = QPushButton(tr("reconcile.action.export_report"))
    btn_report.clicked.connect(lambda: export_reconcile_report(self))
    for button in (btn_analyze, btn_export, btn_report):
        button.setFixedHeight(30)
        actions.addWidget(button)
    actions.addStretch(1)
    group_layout.addLayout(actions)
    refresh_share_reconcile_export_button(self)
    layout.addWidget(group)

    result_group, result_layout = self.create_card("", "KoiShareQueuePanel")
    result_layout.setContentsMargins(18, 14, 18, 16)
    result_layout.setSpacing(8)
    result_group.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    title_row = QHBoxLayout()
    title_row.setContentsMargins(0, 0, 0, 0)
    title_row.setSpacing(8)
    title = QLabel(tr("reconcile.ui.results"))
    title.setObjectName("CardTitle")
    title_row.addWidget(title)
    self.koi_reconcile_summary_label = QLabel(tr("reconcile.ui.results_hint"))
    self.koi_reconcile_summary_label.setObjectName("ToolHintLabel")
    self.koi_reconcile_summary_label.setWordWrap(False)
    title_row.addWidget(self.koi_reconcile_summary_label, 1)
    title_row.addStretch(1)
    self.koi_reconcile_missing_export_button = QPushButton(tr("reconcile.missing_export.title"))
    self.koi_reconcile_missing_export_button.setFixedHeight(28)
    self.koi_reconcile_missing_export_button.clicked.connect(lambda: export_missing_mods(self))
    title_row.addWidget(self.koi_reconcile_missing_export_button)
    result_layout.addLayout(title_row)

    toggle_row = QHBoxLayout()
    toggle_row.setContentsMargins(0, 0, 0, 0)
    toggle_row.setSpacing(8)
    self.koi_reconcile_total_toggle_button = QPushButton("")
    self.koi_reconcile_total_toggle_button.setFixedHeight(26)
    self.koi_reconcile_total_toggle_button.clicked.connect(lambda: _toggle_reconcile_total_panel(self))
    _refresh_reconcile_total_toggle_button(self)
    toggle_row.addWidget(self.koi_reconcile_total_toggle_button)
    toggle_row.addStretch(1)
    result_layout.addLayout(toggle_row)

    self.koi_reconcile_report = QTextEdit(tab)
    self.koi_reconcile_report.setReadOnly(True)
    self.koi_reconcile_report.hide()

    splitter = QSplitter(Qt.Orientation.Horizontal)
    splitter.setObjectName("KoiReconcileSplitter")
    self.koi_reconcile_splitter = splitter

    total_panel = QWidget()
    self.koi_reconcile_total_panel = total_panel
    self.koi_reconcile_total_collapsed = False
    total_layout = QVBoxLayout(total_panel)
    total_layout.setContentsMargins(0, 0, 0, 0)
    total_layout.setSpacing(6)
    total_title = QLabel(tr("reconcile.ui.total"))
    total_title.setObjectName("ToolDetailLabel")
    total_layout.addWidget(total_title)
    total_columns = _reconcile_total_columns()
    self.koi_reconcile_total_table = QTableWidget(0, len(total_columns))
    self.koi_reconcile_total_table.setObjectName("KoiReconcileTotalTable")
    _setup_reconcile_table(self.koi_reconcile_total_table, total_columns)
    self.koi_reconcile_total_table.setColumnWidth(0, 88)
    self.koi_reconcile_total_table.setColumnWidth(1, 190)
    self.koi_reconcile_total_table.setColumnWidth(2, 220)
    self.koi_reconcile_total_table.setColumnWidth(3, 86)
    self.koi_reconcile_total_table.setColumnWidth(4, 130)
    self.koi_reconcile_total_table.setColumnWidth(5, 76)
    self.koi_reconcile_total_table.setColumnWidth(6, 260)
    self.koi_reconcile_total_table.setColumnWidth(7, 260)
    self.koi_reconcile_total_table_frame = wrap_table(
        self.koi_reconcile_total_table
    )
    total_layout.addWidget(self.koi_reconcile_total_table_frame, 1)
    splitter.addWidget(total_panel)

    diff_panel = QWidget()
    diff_layout = QVBoxLayout(diff_panel)
    diff_layout.setContentsMargins(0, 0, 0, 0)
    diff_layout.setSpacing(6)
    diff_title = QLabel(tr("reconcile.ui.diff"))
    diff_title.setObjectName("ToolDetailLabel")
    diff_layout.addWidget(diff_title)
    self.koi_reconcile_diff_tree = QTreeWidget()
    _setup_reconcile_diff_tree(self.koi_reconcile_diff_tree)
    self.koi_reconcile_diff_tree.setColumnWidth(0, 210)
    self.koi_reconcile_diff_tree.setColumnWidth(1, 190)
    self.koi_reconcile_diff_tree.setColumnWidth(2, 230)
    self.koi_reconcile_diff_tree.setColumnWidth(3, 86)
    self.koi_reconcile_diff_tree.setColumnWidth(4, 240)
    self.koi_reconcile_diff_tree.setColumnWidth(5, 230)
    diff_layout.addWidget(self.koi_reconcile_diff_tree, 1)
    splitter.addWidget(diff_panel)
    splitter.setSizes([760, 720])
    result_layout.addWidget(splitter, 1)
    layout.addWidget(result_group, 1)


def choose_peer_index(self) -> None:
    paths, _ = QFileDialog.getOpenFileNames(
        self, tr("reconcile.file.import_title"), "", tr("reconcile.file.ledger_filter")
    )
    if not paths:
        return
    try:
        ledger = merge_opledger_documents(paths)
    except Exception as exc:
        QMessageBox.warning(self, tr("reconcile.ledger.unavailable_title"), str(exc))
        return
    self.koi_reconcile_peer_index_paths = list(paths)
    self.koi_reconcile_peer_ledger = ledger
    self.koi_reconcile_peer_index_line.setText(
        tr("reconcile.path_separator").join(paths) if len(paths) <= 2 else tr("reconcile.ledger.imported_count", count=len(paths))
    )
    _render_reconcile_ledger_summary(self, ledger)
    refresh_share_reconcile_export_button(self)
    refresh_package_combo = getattr(self, "refresh_share_package_reconcile_owner_combo", None)
    if callable(refresh_package_combo):
        refresh_package_combo()


def export_current_mod_ledger(self) -> None:
    has_existing_ledger = _has_share_reconcile_ledger(self)
    action_label = tr("common.export") if has_existing_ledger else tr("reconcile.action.generate")
    # i18n: ignore - canonical generated file name is kept stable for compatibility.
    default = Path.cwd() / f"OnionProtocol_Mod账本_{datetime.now().strftime('%Y%m%d_%H%M%S')}.opledger"
    target, _ = QFileDialog.getSaveFileName(
        self, tr("reconcile.file.action_title", action=action_label), str(default), tr("reconcile.file.ledger_filter")
    )
    if not target:
        return
    if Path(target).suffix.lower() != OPLEDGER_EXT:
        target = str(Path(target).with_suffix(OPLEDGER_EXT))
    progress = QProgressDialog(tr("reconcile.progress.check_paths"), tr("common.cancel"), 0, 0, self)
    progress.setWindowTitle(tr("reconcile.file.action_title", action=action_label))
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    progress.setAutoClose(False)
    progress.setAutoReset(False)
    fix_progress_dialog_width(progress)
    configure_total_progress_dialog(progress)
    progress.show()
    QApplication.processEvents()

    def stop_with_message(title: str, message: str) -> None:
        progress.close()
        _render_reconcile_message(self, message)
        QMessageBox.information(self, title, message)

    roots = _configured_index_mod_roots(self)
    sources = _configured_index_mod_sources(self)
    if not roots:
        stop_with_message(tr("common.information"), tr("reconcile.index.no_local_paths"))
        return
    progress.setLabelText(tr("reconcile.progress.check_cache"))
    QApplication.processEvents()
    missing = _share_reconcile_global_index_missing(self, sources)
    if missing:
        progress.close()
        message = tr("reconcile.index.generate_required", details="\n".join(f"- {item}" for item in missing[:8]))
        _render_reconcile_message(self, message)
        reply = QMessageBox.question(
            self,
            tr("reconcile.index.required_title"),
            message,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if reply == QMessageBox.StandardButton.Yes and hasattr(self, "switch_page"):
            self.switch_page(6)
        return
    identity = _save_reconcile_identity_from_ui(self)
    holder = {
        "holder_id": identity.get("holder_id"),
        "display_name": identity.get("display_name"),
        "legacy_holder_ids": identity.get("legacy_holder_ids") or [],
    }
    library = {
        "library_id": identity.get("library_id"),
        "display_name": identity.get("library_name"),
        "legacy_library_ids": identity.get("legacy_library_ids") or [],
    }
    progress.setLabelText(tr("reconcile.progress.refresh_local"))
    QApplication.processEvents()

    def callback(message: str) -> bool:
        progress.setLabelText(message)
        QApplication.processEvents()
        return not progress.wasCanceled()

    try:
        ledger = getattr(self, "koi_reconcile_peer_ledger", None)
        if not ledger or not Path(str(ledger)).is_file():
            paths = getattr(self, "koi_reconcile_peer_index_paths", None) or []
            if paths:
                ledger = merge_opledger_documents(paths)
            else:
                ledger = _new_temp_opledger_path()
        local_index = build_peer_index(
            mod_roots=roots,
            mod_sources=sources,
            holder=holder,
            library=library,
            progress_callback=callback,
        )
        progress.setLabelText(tr("reconcile.progress.write_ledger"))
        QApplication.processEvents()
        with _connect_opledger(str(ledger)) as conn:
            _add_index_to_opledger(conn, local_index, tr("reconcile.source.local_global_index"))
        self.koi_reconcile_peer_ledger = ledger
        refresh_share_reconcile_export_button(self)
        refresh_package_combo = getattr(self, "refresh_share_package_reconcile_owner_combo", None)
        if callable(refresh_package_combo):
            refresh_package_combo()
        copy_opledger(str(ledger), target)
        _render_reconcile_ledger_summary(self, ledger)
        self.koi_reconcile_report.setPlainText(tr("reconcile.ledger.refreshed_action", action=action_label) + "\n\n" + mod_ledger_summary(ledger))
        QMessageBox.information(self, tr("common.completed"), tr("reconcile.ledger.action_completed", action=action_label, path=target))
    except Exception as exc:
        QMessageBox.warning(self, tr("reconcile.export.failed_title"), str(exc))
    finally:
        progress.close()


def export_missing_mods(self) -> None:
    ledger = getattr(self, "koi_reconcile_peer_ledger", None)
    local_index = getattr(self, "koi_reconcile_local_index", None)
    if not ledger or not Path(str(ledger)).is_file() or not isinstance(local_index, Mapping):
        QMessageBox.information(self, tr("common.information"), tr("reconcile.missing_export.analyze_first"))
        return
    recipients = _ledger_recipient_options(ledger, local_index)
    if not recipients:
        QMessageBox.information(self, tr("common.information"), tr("reconcile.missing_export.no_recipients"))
        return
    candidates = _build_missing_mod_export_candidates(local_index, ledger, recipients)
    if not candidates:
        QMessageBox.information(self, tr("common.information"), tr("reconcile.missing_export.no_candidates"))
        return
    dialog = MissingModExportDialog(recipients, candidates, self)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return
    selected_ids = dialog.selected_recipient_ids()
    selected_recipients = [recipient for recipient in recipients if str(recipient.get("recipient_id") or "") in selected_ids]
    rows = dialog.selected_candidates()
    if not selected_recipients or not rows:
        QMessageBox.information(self, tr("common.information"), tr("reconcile.missing_export.no_selection"))
        return
    export_mode = dialog.selected_export_mode()
    missing_file_count = sum(1 for row in rows if not row.get("file_exists"))
    if missing_file_count and export_mode != "manifest":
        reply = QMessageBox.question(
            self,
            tr("reconcile.missing_export.files_missing_title"),
            tr("reconcile.missing_export.files_missing_confirm", count=missing_file_count),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target_root: Path | None = None
    target = ""
    if export_mode == "per_person":
        target_dir = QFileDialog.getExistingDirectory(self, tr("reconcile.missing_export.choose_person_folder"), str(Path.cwd()))
        if not target_dir:
            return
        target_root = Path(target_dir)
    else:
        title = tr("reconcile.missing_export.manifest_title") if export_mode == "manifest" else tr("reconcile.missing_export.bundle_title")
        # i18n: ignore - canonical generated file names are kept stable for compatibility.
        default_name = "OnionProtocol_缺失Mod清单" if export_mode == "manifest" else "OnionProtocol_缺失Mod合集"
        default = Path.cwd() / f"{default_name}_{timestamp}.zip"
        target, _ = QFileDialog.getSaveFileName(self, title, str(default), tr("reconcile.file.zip_filter"))
        if not target:
            return
        if Path(target).suffix.lower() != ".zip":
            target = str(Path(target).with_suffix(".zip"))

    progress = QProgressDialog(tr("reconcile.progress.export_missing"), tr("common.cancel"), 0, 0, self)
    progress.setWindowTitle(tr("reconcile.missing_export.title"))
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    progress.setAutoClose(False)
    progress.setAutoReset(False)
    fix_progress_dialog_width(progress)
    configure_total_progress_dialog(progress)
    progress.show()
    QApplication.processEvents()
    try:
        if export_mode == "per_person":
            created: list[Path] = []
            total_people = max(len(selected_recipients), 1)
            progress.setRange(0, total_people)
            for index, recipient in enumerate(selected_recipients, 1):
                if progress.wasCanceled():
                    raise RuntimeError(tr("reconcile.export.cancelled"))
                recipient_id = str(recipient.get("recipient_id") or "")
                recipient_rows: list[dict[str, object]] = []
                for row in rows:
                    if recipient_id not in set(row.get("selected_missing_ids") or []):
                        continue
                    item = dict(row)
                    item["selected_missing_ids"] = {recipient_id}
                    item["selected_missing_recipients"] = [recipient]
                    recipient_rows.append(item)
                if not recipient_rows:
                    progress.setValue(index)
                    continue
                safe_name = _safe_export_file_name(recipient.get("holder_name") or recipient.get("label") or recipient_id, tr("reconcile.owner.unknown"))
                # i18n: ignore - canonical generated file name is kept stable for compatibility.
                target = target_root / f"缺失Mod_{safe_name}_{timestamp}.zip"
                progress.setValue(index - 1)
                progress.setLabelText(tr("reconcile.progress.pack_person", current=index, total=len(selected_recipients), name=safe_name))
                QApplication.processEvents()
                with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as zip_file:
                    _write_missing_mod_files_to_zip(zip_file, recipient_rows)
                    _write_missing_mod_manifests_to_zip(zip_file, recipient_rows, [recipient])
                created.append(target)
                progress.setValue(index)
            progress.close()
            if created:
                QMessageBox.information(self, tr("common.completed"), tr("reconcile.missing_export.person_completed", count=len(created), path=target_root))
                _open_missing_mod_export_location(target_root)
            else:
                QMessageBox.information(self, tr("common.information"), tr("reconcile.missing_export.none_created"))
            return

        progress.setRange(0, 2)
        progress.setValue(0)
        progress.setLabelText(tr("reconcile.progress.write_bundle") if export_mode != "manifest" else tr("reconcile.progress.write_manifest"))
        QApplication.processEvents()
        export_rows = [dict(row) for row in rows]
        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as zip_file:
            if export_mode != "manifest":
                _write_missing_mod_files_to_zip(zip_file, export_rows)
                progress.setValue(1)
            _write_missing_mod_manifests_to_zip(zip_file, export_rows, selected_recipients)
        progress.setValue(2)
        progress.close()
        file_count = sum(1 for row in export_rows if row.get("archive_path"))
        QMessageBox.information(self, tr("common.completed"), tr("reconcile.missing_export.completed", count=file_count, total=len(export_rows), path=target))
        _open_missing_mod_export_location(target)
    except Exception as exc:
        progress.close()
        QMessageBox.warning(self, tr("reconcile.export.failed_title"), str(exc))


def run_reconcile_analysis(self) -> None:
    paths = list(getattr(self, "koi_reconcile_peer_index_paths", None) or [])
    path_text = self.koi_reconcile_peer_index_line.text().strip()
    if not paths and path_text and Path(path_text).is_file():
        paths = [path_text]
    current_ledger = getattr(self, "koi_reconcile_peer_ledger", None)
    if not paths and (not current_ledger or not Path(str(current_ledger)).is_file()):
        QMessageBox.information(self, tr("common.information"), tr("reconcile.ledger.import_peer_first"))
        return
    roots = _configured_index_mod_roots(self)
    sources = _configured_index_mod_sources(self)
    if not roots:
        QMessageBox.information(self, tr("common.information"), tr("reconcile.index.no_local_paths"))
        return
    if not _ensure_share_reconcile_global_index(self, sources):
        return
    identity = _save_reconcile_identity_from_ui(self)
    holder = {
        "holder_id": identity.get("holder_id"),
        "display_name": identity.get("display_name"),
        "legacy_holder_ids": identity.get("legacy_holder_ids") or [],
    }
    library = {
        "library_id": identity.get("library_id"),
        "display_name": identity.get("library_name"),
        "legacy_library_ids": identity.get("legacy_library_ids") or [],
    }
    progress = QProgressDialog(tr("reconcile.progress.analyze"), tr("common.cancel"), 0, 0, self)
    progress.setWindowTitle(tr("reconcile.ledger.title"))
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    progress.setAutoClose(False)
    progress.setAutoReset(False)
    fix_progress_dialog_width(progress)
    configure_total_progress_dialog(progress)
    progress.show()

    def scan_callback(message: str) -> bool:
        progress.setLabelText(message)
        QApplication.processEvents()
        return not progress.wasCanceled()

    try:
        peer_path = paths[0] if paths else path_text
        ledger = getattr(self, "koi_reconcile_peer_ledger", None)
        if not ledger or not Path(str(ledger)).is_file():
            ledger = merge_opledger_documents(paths or [peer_path])
            self.koi_reconcile_peer_ledger = ledger
        local_index = build_peer_index(
            mod_roots=roots,
            mod_sources=sources,
            holder=holder,
            library=library,
            progress_callback=scan_callback,
        )
        progress.setLabelText(tr("reconcile.progress.refresh_my_ownership"))
        QApplication.processEvents()
        with _connect_opledger(str(ledger)) as conn:
            _add_index_to_opledger(conn, local_index, tr("reconcile.source.local_global_index"))
        self.koi_reconcile_peer_ledger = ledger
        refresh_share_reconcile_export_button(self)
        refresh_package_combo = getattr(self, "refresh_share_package_reconcile_owner_combo", None)
        if callable(refresh_package_combo):
            refresh_package_combo()
        data = compare_mod_ledger_data(local_index, ledger)
        text = compare_mod_ledger_text(local_index, ledger)
        text = tr("reconcile.report.snapshot_refreshed") + "\n\n" + text
        self.koi_share_reconcile_result = None
        self.koi_reconcile_local_index = local_index
        _render_reconcile_diff(self, data, text)
        if hasattr(self, "log"):
            self.log(tr("share.log.organize_import", message=text))
    except Exception as exc:
        QMessageBox.warning(self, tr("reconcile.analysis.failed_title"), str(exc))
    finally:
        progress.close()


def export_reconcile_report(self) -> None:
    text = self.koi_reconcile_report.toPlainText()
    if not text.strip():
        QMessageBox.information(self, tr("common.information"), tr("reconcile.report.none"))
        return
    # i18n: ignore - canonical generated file name is kept stable for compatibility.
    default = Path.cwd() / f"OnionProtocol_对账报告_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
    target, _ = QFileDialog.getSaveFileName(self, tr("reconcile.action.export_report"), str(default), tr("reconcile.file.text_filter"))
    if not target:
        return
    Path(target).write_text(text, encoding="utf-8")
    QMessageBox.information(self, tr("common.completed"), tr("reconcile.report.exported", path=target))
