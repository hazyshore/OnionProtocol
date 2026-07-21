from __future__ import annotations


from app.i18n import tr

import json
import os
import re
import sqlite3
import time
from dataclasses import dataclass
from hashlib import sha1
from pathlib import Path

from .card_item_filter import item_should_show_in_card_browser


LOCAL_RESOURCE_CACHE_DIR = ".onion_resource_cache"
RESOURCE_BROWSER_SNAPSHOT_VERSION = 2
RESOURCE_SCAN_REPORT_VERSION = 2
RESOURCE_INDEX_VERSION = 2
_RESOURCE_BROWSER_CACHE_BASE: Path | None = None


SCHEMA = """
CREATE TABLE IF NOT EXISTS resource_index_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS resource_file_cache (
    path TEXT PRIMARY KEY,
    file_size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    width INTEGER NOT NULL DEFAULT 0,
    height INTEGER NOT NULL DEFAULT 0,
    image_size TEXT NOT NULL DEFAULT '',
    palette_json TEXT NOT NULL DEFAULT '[]',
    resource_type TEXT NOT NULL DEFAULT '',
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS resource_thumbnail_cache (
    path TEXT NOT NULL,
    file_size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    thumb_width INTEGER NOT NULL,
    thumb_height INTEGER NOT NULL,
    thumbnail_path TEXT NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY(path, thumb_width, thumb_height)
);

CREATE TABLE IF NOT EXISTS resource_browser_snapshot (
    folder_key TEXT NOT NULL,
    signature TEXT NOT NULL,
    version INTEGER NOT NULL,
    entries_json TEXT NOT NULL,
    category_counts_json TEXT NOT NULL,
    folder_paths_json TEXT NOT NULL,
    folder_counts_json TEXT NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY(folder_key, signature, version)
);

CREATE TABLE IF NOT EXISTS resource_scan_report_cache (
    folder_key TEXT NOT NULL,
    options_key TEXT NOT NULL,
    signature TEXT NOT NULL,
    version INTEGER NOT NULL,
    report_json TEXT NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY(folder_key, options_key, signature, version)
);

CREATE TABLE IF NOT EXISTS resource_scan_item_cache (
    folder_key TEXT NOT NULL,
    options_key TEXT NOT NULL,
    dependency_signature TEXT NOT NULL,
    path_key TEXT NOT NULL,
    file_size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    item_json TEXT NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY(folder_key, options_key, dependency_signature, path_key)
);

CREATE TABLE IF NOT EXISTS resource_index_roots (
    root_key TEXT PRIMARY KEY,
    root_path TEXT NOT NULL,
    recursive INTEGER NOT NULL DEFAULT 1,
    version INTEGER NOT NULL DEFAULT 1,
    entry_count INTEGER NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS resource_index_entries (
    path_key TEXT PRIMARY KEY,
    root_key TEXT NOT NULL,
    root_path TEXT NOT NULL,
    rel_path TEXT NOT NULL DEFAULT '',
    folder_key TEXT NOT NULL DEFAULT '',
    path TEXT NOT NULL,
    file_name TEXT NOT NULL DEFAULT '',
    file_size INTEGER NOT NULL DEFAULT 0,
    mtime_ns INTEGER NOT NULL DEFAULT 0,
    game TEXT NOT NULL DEFAULT '',
    file_type TEXT NOT NULL DEFAULT '',
    label TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL DEFAULT '',
    nickname TEXT NOT NULL DEFAULT '',
    personality TEXT NOT NULL DEFAULT '',
    personality_id INTEGER,
    personality_name TEXT NOT NULL DEFAULT '',
    width INTEGER NOT NULL DEFAULT 0,
    height INTEGER NOT NULL DEFAULT 0,
    image_size TEXT NOT NULL DEFAULT '',
    palette_json TEXT NOT NULL DEFAULT '[]',
    resource_type TEXT NOT NULL DEFAULT '',
    required_count INTEGER NOT NULL DEFAULT 0,
    missing_count INTEGER NOT NULL DEFAULT 0,
    available_count INTEGER NOT NULL DEFAULT 0,
    not_found_count INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT '',
    auto_tags_json TEXT NOT NULL DEFAULT '[]',
    tags_json TEXT NOT NULL DEFAULT '[]',
    item_json TEXT NOT NULL DEFAULT '{}',
    search_text TEXT NOT NULL DEFAULT '',
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS resource_index_entry_tags (
    path_key TEXT NOT NULL,
    tag TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'manual',
    PRIMARY KEY(path_key, tag, source)
);

CREATE TABLE IF NOT EXISTS resource_index_skipped_png (
    path_key TEXT PRIMARY KEY,
    root_key TEXT NOT NULL,
    root_path TEXT NOT NULL,
    folder_key TEXT NOT NULL DEFAULT '',
    path TEXT NOT NULL,
    file_size INTEGER NOT NULL DEFAULT 0,
    mtime_ns INTEGER NOT NULL DEFAULT 0,
    reason TEXT NOT NULL DEFAULT '',
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS resource_user_tags (
    path_key TEXT NOT NULL,
    path TEXT NOT NULL DEFAULT '',
    tag TEXT NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY(path_key, tag)
);

CREATE INDEX IF NOT EXISTS idx_resource_index_root ON resource_index_entries(root_key);
CREATE INDEX IF NOT EXISTS idx_resource_index_type ON resource_index_entries(file_type);
CREATE INDEX IF NOT EXISTS idx_resource_index_game ON resource_index_entries(game);
CREATE INDEX IF NOT EXISTS idx_resource_index_folder ON resource_index_entries(folder_key);
CREATE INDEX IF NOT EXISTS idx_resource_index_updated ON resource_index_entries(updated_at);
CREATE INDEX IF NOT EXISTS idx_resource_index_tags_tag ON resource_index_entry_tags(tag);
CREATE INDEX IF NOT EXISTS idx_resource_index_tags_path ON resource_index_entry_tags(path_key);
CREATE INDEX IF NOT EXISTS idx_resource_index_skipped_root ON resource_index_skipped_png(root_key);
CREATE INDEX IF NOT EXISTS idx_resource_index_skipped_folder ON resource_index_skipped_png(folder_key);
CREATE INDEX IF NOT EXISTS idx_resource_user_tags_tag ON resource_user_tags(tag);
CREATE INDEX IF NOT EXISTS idx_resource_user_tags_path ON resource_user_tags(path_key);
CREATE INDEX IF NOT EXISTS idx_resource_index_root_name_path
ON resource_index_entries(root_key, file_name COLLATE NOCASE, path COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_resource_index_folder_name_path
ON resource_index_entries(folder_key, file_name COLLATE NOCASE, path COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_resource_index_root_type_name_path
ON resource_index_entries(root_key, file_type, file_name COLLATE NOCASE, path COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_resource_index_root_game_name_path
ON resource_index_entries(root_key, game, file_name COLLATE NOCASE, path COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_resource_index_root_type_mtime_name_path
ON resource_index_entries(root_key, file_type, mtime_ns, file_name COLLATE NOCASE, path COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_resource_index_root_type_size_name_path
ON resource_index_entries(root_key, file_type, file_size, file_name COLLATE NOCASE, path COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_resource_index_tags_tag_path ON resource_index_entry_tags(tag, path_key);
CREATE INDEX IF NOT EXISTS idx_resource_user_tags_tag_path ON resource_user_tags(tag, path_key);
"""


@dataclass(frozen=True)
class ResourceFileCacheRecord:
    path: str
    file_size: int
    mtime_ns: int
    width: int = 0
    height: int = 0
    image_size: str = ""
    palette: list[str] | None = None
    resource_type: str = ""


@dataclass(frozen=True)
class ResourceBrowserCacheContext:
    conn: sqlite3.Connection
    cache_root: Path
    cache_path: Path
    thumbnail_dir: Path
    is_folder_local: bool = False


def default_cache_root() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    candidates: list[Path] = []
    if base:
        candidates.append(Path(base) / "OnionProtocol" / "cache")
    candidates.append(Path.home() / ".cache" / "OnionProtocol")
    candidates.append(Path.cwd() / ".onion_cache")
    for root in candidates:
        try:
            root.mkdir(parents=True, exist_ok=True)
            return root
        except Exception:
            continue
    return Path.cwd()


def default_resource_cache_path() -> Path:
    return default_cache_root() / "resource_browser_cache.sqlite3"


def default_thumbnail_dir() -> Path:
    candidates = [
        default_cache_root() / "resource_thumbnails",
        Path.home() / ".cache" / "OnionProtocol" / "resource_thumbnails",
        Path.cwd() / ".onion_cache" / "resource_thumbnails",
    ]
    for path in candidates:
        try:
            path.mkdir(parents=True, exist_ok=True)
            return path
        except Exception:
            continue
    return Path.cwd()


def configure_resource_browser_cache_dir(path: str | Path | None = None) -> None:
    global _RESOURCE_BROWSER_CACHE_BASE
    text = str(path or "").strip()
    if not text:
        _RESOURCE_BROWSER_CACHE_BASE = None
        return
    try:
        _RESOURCE_BROWSER_CACHE_BASE = Path(text).expanduser().resolve(strict=False)
    except Exception:
        _RESOURCE_BROWSER_CACHE_BASE = Path(text)


def configured_resource_browser_cache_dir() -> Path | None:
    return _RESOURCE_BROWSER_CACHE_BASE


def _folder_cache_root_from_base(folder: str | Path, base: str | Path, *, create: bool = True) -> Path | None:
    if not folder or not base:
        return None
    try:
        folder_path = Path(folder).resolve(strict=False)
    except Exception:
        folder_path = Path(folder)
    if not folder_path.is_dir():
        return None
    try:
        base_path = Path(base).expanduser().resolve(strict=False)
    except Exception:
        base_path = Path(base)
    raw = str(folder_path).encode("utf-8", errors="ignore")
    folder_key = sha1(raw).hexdigest()[:16]
    safe_name = re.sub(r"[^0-9A-Za-z._-]+", "_", folder_path.name).strip("._-") or "folder"
    root = base_path / "resource_browser_folders" / f"{safe_name}_{folder_key}"
    try:
        if create:
            root.mkdir(parents=True, exist_ok=True)
            (root / "thumbnails").mkdir(parents=True, exist_ok=True)
        return root
    except Exception:
        return None


def folder_cache_root(folder: str | Path, *, create: bool = True, cache_base: str | Path | None = None) -> Path | None:
    if not folder:
        return None
    configured_base = cache_base if cache_base is not None else _RESOURCE_BROWSER_CACHE_BASE
    if configured_base:
        root = _folder_cache_root_from_base(folder, configured_base, create=create)
        if root is not None:
            return root
        return None
    base = Path(folder)
    if not base.is_dir():
        return None
    root = base / LOCAL_RESOURCE_CACHE_DIR
    try:
        if create:
            root.mkdir(parents=True, exist_ok=True)
            (root / "thumbnails").mkdir(parents=True, exist_ok=True)
        return root
    except Exception:
        return None


def folder_resource_cache_path(folder: str | Path, *, cache_base: str | Path | None = None) -> Path | None:
    root = folder_cache_root(folder, cache_base=cache_base)
    if root is None:
        return None
    return root / "resource_browser_cache.sqlite3"


def folder_thumbnail_dir(folder: str | Path, *, cache_base: str | Path | None = None) -> Path | None:
    root = folder_cache_root(folder, cache_base=cache_base)
    if root is None:
        return None
    path = root / "thumbnails"
    try:
        path.mkdir(parents=True, exist_ok=True)
        return path
    except Exception:
        return None


def scan_manifest_path(folder: str | Path) -> Path | None:
    root = folder_cache_root(folder)
    if root is None:
        return None
    return root / "scan_manifest.json"


def thumbnail_prewarm_manifest_path(folder: str | Path, *, cache_base: str | Path | None = None) -> Path | None:
    root = folder_cache_root(folder, cache_base=cache_base)
    if root is None:
        return None
    return root / "thumbnail_prewarm_manifest.json"


def file_signature(path: str | Path) -> tuple[int, int]:
    stat = Path(path).stat()
    return int(stat.st_size), int(stat.st_mtime_ns)


def connect(cache_path: str | Path | None = None, *, allow_fallback: bool = True):
    paths = [Path(cache_path)] if cache_path else [default_resource_cache_path()]
    fallback = Path.cwd() / ".onion_cache" / "resource_browser_cache.sqlite3"
    if allow_fallback and fallback not in paths:
        paths.append(fallback)
    last_error: Exception | None = None
    conn = None
    for path in paths:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(path), timeout=5)
            break
        except Exception as exc:
            last_error = exc
            continue
    if conn is None:
        raise last_error or RuntimeError("Unable to open resource browser cache")
    conn.execute("PRAGMA busy_timeout=5000")
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
    except Exception:
        pass
    conn.executescript(SCHEMA)
    _ensure_resource_index_schema(conn)
    return conn


def _ensure_resource_index_schema(conn) -> None:
    """Keep the long-lived index schema self-healing across local cache DBs."""
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS resource_index_skipped_png (
                path_key TEXT PRIMARY KEY,
                root_key TEXT NOT NULL,
                root_path TEXT NOT NULL,
                folder_key TEXT NOT NULL DEFAULT '',
                path TEXT NOT NULL,
                file_size INTEGER NOT NULL DEFAULT 0,
                mtime_ns INTEGER NOT NULL DEFAULT 0,
                reason TEXT NOT NULL DEFAULT '',
                updated_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_resource_index_skipped_root ON resource_index_skipped_png(root_key);
            CREATE INDEX IF NOT EXISTS idx_resource_index_skipped_folder ON resource_index_skipped_png(folder_key);
            CREATE TABLE IF NOT EXISTS resource_user_tags (
                path_key TEXT NOT NULL,
                path TEXT NOT NULL DEFAULT '',
                tag TEXT NOT NULL,
                updated_at REAL NOT NULL,
                PRIMARY KEY(path_key, tag)
            );
            CREATE INDEX IF NOT EXISTS idx_resource_user_tags_tag ON resource_user_tags(tag);
            CREATE INDEX IF NOT EXISTS idx_resource_user_tags_path ON resource_user_tags(path_key);
            CREATE INDEX IF NOT EXISTS idx_resource_index_root_type_name_path
            ON resource_index_entries(root_key, file_type, file_name COLLATE NOCASE, path COLLATE NOCASE);
            CREATE INDEX IF NOT EXISTS idx_resource_index_root_game_name_path
            ON resource_index_entries(root_key, game, file_name COLLATE NOCASE, path COLLATE NOCASE);
            CREATE INDEX IF NOT EXISTS idx_resource_index_root_type_mtime_name_path
            ON resource_index_entries(root_key, file_type, mtime_ns, file_name COLLATE NOCASE, path COLLATE NOCASE);
            CREATE INDEX IF NOT EXISTS idx_resource_index_root_type_size_name_path
            ON resource_index_entries(root_key, file_type, file_size, file_name COLLATE NOCASE, path COLLATE NOCASE);
            """
        )
        _migrate_legacy_manual_tags(conn)
        conn.execute(
            """
            INSERT OR REPLACE INTO resource_index_meta(key, value)
            VALUES ('schema_version', ?)
            """,
            (str(RESOURCE_INDEX_VERSION),),
        )
        conn.commit()
    except Exception:
        pass


def _migrate_legacy_manual_tags(conn) -> None:
    """Move old scan-index manual tags into the user tag table once."""
    row = conn.execute(
        "SELECT value FROM resource_index_meta WHERE key='user_tags_migrated_v1'"
    ).fetchone()
    if row and str(row[0] or "") == "1":
        return
    now = time.time()
    conn.execute(
        """
        INSERT OR IGNORE INTO resource_user_tags(path_key, path, tag, updated_at)
        SELECT DISTINCT t.path_key, COALESCE(e.path, ''), t.tag, ?
        FROM resource_index_entry_tags t
        LEFT JOIN resource_index_entries e ON e.path_key=t.path_key
        WHERE t.source='manual' AND TRIM(t.tag)<>''
        """,
        (now,),
    )
    rows = conn.execute(
        """
        SELECT path_key, path, tags_json
        FROM resource_index_entries
        WHERE tags_json IS NOT NULL AND tags_json<>'' AND tags_json<>'[]'
        """
    ).fetchall()
    tag_rows: list[tuple[str, str, str, float]] = []
    for path_key, path_text, tags_json in rows:
        try:
            tags = json.loads(tags_json or "[]")
        except Exception:
            continue
        for value in list(tags or []):
            tag = str(value or "").strip()
            if tag:
                tag_rows.append((str(path_key or ""), str(path_text or ""), tag, now))
    if tag_rows:
        conn.executemany(
            """
            INSERT OR IGNORE INTO resource_user_tags(path_key, path, tag, updated_at)
            VALUES (?, ?, ?, ?)
            """,
            tag_rows,
        )
    cleanup_rows = conn.execute(
        """
        SELECT path_key, item_json, auto_tags_json
        FROM resource_index_entries
        """
    ).fetchall()
    updated_rows: list[tuple[str, str, str]] = []
    for path_key, item_json, auto_tags_json in cleanup_rows:
        try:
            item = json.loads(item_json or "{}")
        except Exception:
            item = {}
        if not isinstance(item, dict):
            item = {}
        item.pop("tags", None)
        try:
            auto_tags = [
                str(tag or "").strip()
                for tag in list(json.loads(auto_tags_json or "[]") or [])
                if str(tag or "").strip()
            ]
        except Exception:
            auto_tags = []
        updated_rows.append((
            json.dumps(item, ensure_ascii=False, separators=(",", ":")),
            _resource_index_search_text(item, auto_tags, []),
            str(path_key or ""),
        ))
    if updated_rows:
        conn.executemany(
            """
            UPDATE resource_index_entries
            SET item_json=?, search_text=?, tags_json='[]'
            WHERE path_key=?
            """,
            updated_rows,
        )
    conn.execute("DELETE FROM resource_index_entry_tags WHERE source='manual'")
    conn.execute(
        """
        INSERT OR REPLACE INTO resource_index_meta(key, value)
        VALUES ('user_tags_migrated_v1', '1')
        """
    )


def connect_resource_index() -> ResourceBrowserCacheContext:
    """Open the global resource index database.

    Per-folder caches are still useful for thumbnails and compatibility
    snapshots.  The 100k-card library index is intentionally global so future
    multi-root views can query all roots from one SQLite database.
    """

    conn = connect(default_resource_cache_path(), allow_fallback=True)
    cache_path = default_resource_cache_path()
    thumb_dir = default_thumbnail_dir()
    return ResourceBrowserCacheContext(
        conn=conn,
        cache_root=cache_path.parent,
        cache_path=cache_path,
        thumbnail_dir=thumb_dir,
        is_folder_local=False,
    )


def connect_for_folder(folder: str | Path = "", *, cache_base: str | Path | None = None) -> ResourceBrowserCacheContext:
    cache_path = folder_resource_cache_path(folder, cache_base=cache_base)
    thumb_dir = folder_thumbnail_dir(folder, cache_base=cache_base)
    if cache_path is not None and thumb_dir is not None:
        try:
            conn = connect(cache_path, allow_fallback=False)
            return ResourceBrowserCacheContext(
                conn=conn,
                cache_root=cache_path.parent,
                cache_path=cache_path,
                thumbnail_dir=thumb_dir,
                is_folder_local=True,
            )
        except Exception:
            pass
    conn = connect()
    cache_path = default_resource_cache_path()
    thumb_dir = default_thumbnail_dir()
    return ResourceBrowserCacheContext(
        conn=conn,
        cache_root=cache_path.parent,
        cache_path=cache_path,
        thumbnail_dir=thumb_dir,
        is_folder_local=False,
    )


def get_file_record(conn, path: str | Path) -> ResourceFileCacheRecord | None:
    file_path = str(Path(path).resolve(strict=False))
    try:
        file_size, mtime_ns = file_signature(file_path)
    except Exception:
        return None
    row = conn.execute(
        """
        SELECT file_size, mtime_ns, width, height, image_size, palette_json, resource_type
        FROM resource_file_cache
        WHERE path=?
        """,
        (file_path,),
    ).fetchone()
    if not row:
        return None
    cached_size, cached_mtime, width, height, image_size, palette_json, resource_type = row
    if int(cached_size) != file_size or int(cached_mtime) != mtime_ns:
        return None
    try:
        palette = json.loads(palette_json or "[]")
    except Exception:
        palette = []
    return ResourceFileCacheRecord(
        path=file_path,
        file_size=file_size,
        mtime_ns=mtime_ns,
        width=int(width or 0),
        height=int(height or 0),
        image_size=str(image_size or ""),
        palette=[str(color) for color in palette if color],
        resource_type=str(resource_type or ""),
    )


def put_file_record(
    conn,
    path: str | Path,
    *,
    width: int = 0,
    height: int = 0,
    image_size: str = "",
    palette: list[str] | None = None,
    resource_type: str = "",
) -> None:
    file_path = str(Path(path).resolve(strict=False))
    try:
        file_size, mtime_ns = file_signature(file_path)
    except Exception:
        return
    conn.execute(
        """
        INSERT OR REPLACE INTO resource_file_cache
        (path, file_size, mtime_ns, width, height, image_size, palette_json, resource_type, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            file_path,
            file_size,
            mtime_ns,
            int(width or 0),
            int(height or 0),
            str(image_size or ""),
            json.dumps(palette or [], ensure_ascii=False),
            str(resource_type or ""),
            time.time(),
        ),
    )
    conn.commit()


def content_signature_parts(
    path: str | Path,
    *,
    png_size: int | None = None,
    extra_size: int | None = None,
) -> tuple[int, int]:
    """Lightweight content identity for thumbnail caching.

    Returns ``(file_size, content_sig)`` where ``content_sig`` is derived from
    the card's PNG/extra split (already parsed for free during index sync) and
    is INDEPENDENT of mtime, so moving/copying a card or a file manager touching
    its mtime does not invalidate the thumbnail.

    When png_size/extra_size are unknown, ``content_sig`` degrades to 0 and the
    cache is keyed/validated by ``file_size`` alone — still strictly better than
    the old (file_size, mtime_ns) key because mtime jitter no longer invalidates.
    """
    try:
        file_size, _mtime_ns = file_signature(path)
    except Exception:
        file_size = 0
    if png_size is None and extra_size is None:
        return int(file_size or 0), 0
    png = int(png_size or 0)
    extra = int(extra_size or 0)
    # pack the two offsets into one positive integer that fits SQLite's i64
    content_sig = (png & 0x7FFFFFFF) | ((extra & 0x7FFFFFFF) << 31)
    return int(file_size or 0), int(content_sig)


def _thumbnail_key(path: str | Path, file_size: int, content_sig: int, width: int, height: int) -> str:
    raw = f"{Path(path).resolve(strict=False)}|{file_size}|{content_sig}|{width}x{height}"
    return sha1(raw.encode("utf-8", errors="ignore")).hexdigest()


def get_thumbnail_path(
    conn,
    path: str | Path,
    width: int,
    height: int,
    *,
    png_size: int | None = None,
    extra_size: int | None = None,
) -> str:
    file_path = str(Path(path).resolve(strict=False))
    file_size, content_sig = content_signature_parts(file_path, png_size=png_size, extra_size=extra_size)
    if file_size <= 0:
        return ""
    row = conn.execute(
        """
        SELECT file_size, mtime_ns, thumbnail_path
        FROM resource_thumbnail_cache
        WHERE path=? AND thumb_width=? AND thumb_height=?
        """,
        (file_path, int(width), int(height)),
    ).fetchone()
    if not row:
        return ""
    cached_size, cached_sig, thumb_path = row
    if int(cached_size) != file_size or int(cached_sig) != content_sig:
        return ""
    if not thumb_path or not Path(str(thumb_path)).is_file():
        return ""
    return str(thumb_path)


def new_thumbnail_path(
    path: str | Path,
    width: int,
    height: int,
    thumbnail_dir: str | Path | None = None,
    *,
    png_size: int | None = None,
    extra_size: int | None = None,
) -> str:
    file_size, content_sig = content_signature_parts(path, png_size=png_size, extra_size=extra_size)
    name = _thumbnail_key(path, file_size, content_sig, int(width), int(height)) + ".png"
    root = Path(thumbnail_dir) if thumbnail_dir else default_thumbnail_dir()
    try:
        root.mkdir(parents=True, exist_ok=True)
    except Exception:
        root = default_thumbnail_dir()
    return str(root / name)


def put_thumbnail_path(
    conn,
    path: str | Path,
    width: int,
    height: int,
    thumbnail_path: str | Path,
    *,
    png_size: int | None = None,
    extra_size: int | None = None,
) -> None:
    file_path = str(Path(path).resolve(strict=False))
    file_size, content_sig = content_signature_parts(file_path, png_size=png_size, extra_size=extra_size)
    if file_size <= 0:
        return
    # NOTE: the mtime_ns column now stores the mtime-independent content_sig.
    conn.execute(
        """
        INSERT OR REPLACE INTO resource_thumbnail_cache
        (path, file_size, mtime_ns, thumb_width, thumb_height, thumbnail_path, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (file_path, file_size, content_sig, int(width), int(height), str(thumbnail_path), time.time()),
    )
    conn.commit()


def delete_thumbnail_path(conn, path: str | Path, width: int, height: int) -> None:
    file_path = str(Path(path).resolve(strict=False))
    conn.execute(
        """
        DELETE FROM resource_thumbnail_cache
        WHERE path=? AND thumb_width=? AND thumb_height=?
        """,
        (file_path, int(width), int(height)),
    )
    conn.commit()


def cleanup_thumbnail_cache(
    conn,
    *,
    thumbnail_dir: str | Path | None = None,
    keep_heights: set[int] | list[int] | tuple[int, ...] | None = None,
) -> dict[str, int]:
    rows = conn.execute(
        """
        SELECT path, file_size, mtime_ns, thumb_width, thumb_height, thumbnail_path
        FROM resource_thumbnail_cache
        """
    ).fetchall()
    keep_height_values = {int(value) for value in list(keep_heights or []) if int(value or 0) > 0}
    stale_records: list[tuple[str, int, int]] = []
    referenced_files: set[str] = set()
    removed_files = 0
    for path_text, file_size, _content_sig, width, height, thumb_path in rows:
        thumb_file = Path(str(thumb_path or ""))
        remove_record = False
        if keep_height_values and int(height or 0) not in keep_height_values:
            remove_record = True
        elif not thumb_file.is_file():
            remove_record = True
        else:
            # The mtime_ns column now holds a mtime-independent content_sig, so we
            # no longer compare mtime here (it would wipe every record). A source
            # file that vanished or changed size is the cheap staleness signal;
            # genuine content reuse is handled by the per-entry content_sig at
            # lookup time.
            try:
                current_size, _current_mtime = file_signature(path_text)
                if int(current_size) != int(file_size or 0):
                    remove_record = True
            except Exception:
                remove_record = True
        if remove_record:
            stale_records.append((str(path_text or ""), int(width or 0), int(height or 0)))
            if thumb_file.is_file():
                try:
                    thumb_file.unlink()
                    removed_files += 1
                except Exception:
                    pass
        elif str(thumb_file):
            try:
                referenced_files.add(str(thumb_file.resolve(strict=False)))
            except Exception:
                referenced_files.add(str(thumb_file))
    for path_text, width, height in stale_records:
        conn.execute(
            """
            DELETE FROM resource_thumbnail_cache
            WHERE path=? AND thumb_width=? AND thumb_height=?
            """,
            (path_text, int(width), int(height)),
        )
    orphan_files = 0
    root = Path(thumbnail_dir) if thumbnail_dir else None
    if root is not None and root.is_dir():
        for file_path in root.glob("*.png"):
            try:
                file_key = str(file_path.resolve(strict=False))
            except Exception:
                file_key = str(file_path)
            if file_key in referenced_files:
                continue
            try:
                file_path.unlink()
                orphan_files += 1
            except Exception:
                pass
    conn.commit()
    return {
        "removed_records": len(stale_records),
        "removed_files": removed_files + orphan_files,
        "orphan_files": orphan_files,
    }


def rename_cached_resource_path(conn, old_path: str | Path, new_path: str | Path, *, folder: str | Path = "") -> None:
    old_file = str(Path(old_path).resolve(strict=False))
    new_file = str(Path(new_path).resolve(strict=False))
    if not old_file or not new_file or old_file == new_file:
        return

    try:
        file_size, mtime_ns = file_signature(new_file)
    except Exception:
        file_size, mtime_ns = 0, 0

    try:
        conn.execute("DELETE FROM resource_file_cache WHERE path=?", (new_file,))
        conn.execute(
            """
            UPDATE resource_file_cache
            SET path=?, file_size=?, mtime_ns=?, updated_at=?
            WHERE path=?
            """,
            (new_file, int(file_size), int(mtime_ns), time.time(), old_file),
        )

        conn.execute("DELETE FROM resource_thumbnail_cache WHERE path=?", (new_file,))
        # mtime_ns column holds the mtime-independent content_sig; a move does not
        # change the card content, so preserve file_size/content_sig and only
        # repoint the path. This is what keeps the thumbnail valid after a move.
        conn.execute(
            """
            UPDATE resource_thumbnail_cache
            SET path=?, updated_at=?
            WHERE path=?
            """,
            (new_file, time.time(), old_file),
        )

        folder_key = _folder_key(folder)
        old_key = _scan_item_path_key(folder, old_file)
        new_key = _scan_item_path_key(folder, new_file)
        rows = conn.execute(
            """
            SELECT options_key, dependency_signature, item_json
            FROM resource_scan_item_cache
            WHERE folder_key=? AND path_key=?
            """,
            (folder_key, old_key),
        ).fetchall()
        for options_key, dependency_signature, item_json in rows:
            try:
                item = json.loads(item_json or "{}")
            except Exception:
                item = {}
            if isinstance(item, dict):
                item["path"] = new_file
                item["file_name"] = Path(new_file).name
            conn.execute(
                """
                DELETE FROM resource_scan_item_cache
                WHERE folder_key=? AND options_key=? AND dependency_signature=? AND path_key=?
                """,
                (folder_key, str(options_key), str(dependency_signature), new_key),
            )
            conn.execute(
                """
                UPDATE resource_scan_item_cache
                SET path_key=?, file_size=?, mtime_ns=?, item_json=?, updated_at=?
                WHERE folder_key=? AND options_key=? AND dependency_signature=? AND path_key=?
                """,
                (
                    new_key,
                    int(file_size),
                    int(mtime_ns),
                    json.dumps(item, ensure_ascii=False, separators=(",", ":")),
                    time.time(),
                    folder_key,
                    str(options_key),
                    str(dependency_signature),
                    old_key,
                ),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def _renamed_child_path(path: str | Path, old_folder: Path, new_folder: Path) -> Path | None:
    current = Path(path)
    try:
        rel = current.resolve(strict=False).relative_to(old_folder.resolve(strict=False))
    except Exception:
        current_key = str(current.resolve(strict=False)).replace("\\", "/").rstrip("/").lower()
        old_key = str(old_folder.resolve(strict=False)).replace("\\", "/").rstrip("/").lower()
        if current_key != old_key and not current_key.startswith(old_key + "/"):
            return None
        rel_text = current_key[len(old_key):].lstrip("/")
        rel = Path(*rel_text.split("/")) if rel_text else Path()
    return new_folder / rel


def rename_cached_resource_folder(conn, old_folder: str | Path, new_folder: str | Path, *, folder: str | Path = "") -> None:
    old_dir = Path(old_folder).resolve(strict=False)
    new_dir = Path(new_folder).resolve(strict=False)
    old_dir_text = str(old_dir)
    new_dir_text = str(new_dir)
    if not old_dir_text or not new_dir_text or old_dir_text == new_dir_text:
        return

    try:
        file_rows = conn.execute("SELECT path FROM resource_file_cache").fetchall()
        for (path_text,) in file_rows:
            moved = _renamed_child_path(path_text, old_dir, new_dir)
            if moved is None:
                continue
            new_file = str(moved.resolve(strict=False))
            conn.execute("DELETE FROM resource_file_cache WHERE path=?", (new_file,))
            conn.execute(
                """
                UPDATE resource_file_cache
                SET path=?, updated_at=?
                WHERE path=?
                """,
                (new_file, time.time(), str(path_text)),
            )

        thumb_rows = conn.execute("SELECT path FROM resource_thumbnail_cache").fetchall()
        for (path_text,) in thumb_rows:
            moved = _renamed_child_path(path_text, old_dir, new_dir)
            if moved is None:
                continue
            new_file = str(moved.resolve(strict=False))
            conn.execute("DELETE FROM resource_thumbnail_cache WHERE path=?", (new_file,))
            conn.execute(
                """
                UPDATE resource_thumbnail_cache
                SET path=?, updated_at=?
                WHERE path=?
                """,
                (new_file, time.time(), str(path_text)),
            )

        folder_key = _folder_key(folder)
        rows = conn.execute(
            """
            SELECT options_key, dependency_signature, path_key, item_json
            FROM resource_scan_item_cache
            WHERE folder_key=?
            """,
            (folder_key,),
        ).fetchall()
        for options_key, dependency_signature, path_key, item_json in rows:
            old_file = Path(folder) / str(path_key).replace("/", "\\") if folder else Path(str(path_key))
            moved = _renamed_child_path(old_file, old_dir, new_dir)
            if moved is None:
                continue
            new_file = str(moved.resolve(strict=False))
            new_key = _scan_item_path_key(folder, new_file)
            try:
                item = json.loads(item_json or "{}")
            except Exception:
                item = {}
            if isinstance(item, dict):
                item["path"] = new_file
                item["file_name"] = Path(new_file).name
            conn.execute(
                """
                DELETE FROM resource_scan_item_cache
                WHERE folder_key=? AND options_key=? AND dependency_signature=? AND path_key=?
                """,
                (folder_key, str(options_key), str(dependency_signature), new_key),
            )
            conn.execute(
                """
                UPDATE resource_scan_item_cache
                SET path_key=?, item_json=?, updated_at=?
                WHERE folder_key=? AND options_key=? AND dependency_signature=? AND path_key=?
                """,
                (
                    new_key,
                    json.dumps(item, ensure_ascii=False, separators=(",", ":")),
                    time.time(),
                    folder_key,
                    str(options_key),
                    str(dependency_signature),
                    str(path_key),
                ),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def _folder_key(folder: str | Path) -> str:
    if not folder:
        return ""
    try:
        return str(Path(folder).resolve(strict=False)).replace("\\", "/").rstrip("/").lower()
    except Exception:
        return str(folder or "").replace("\\", "/").rstrip("/").lower()


def _normalized_path_text(path: str | Path | None) -> str:
    if not path:
        return ""
    try:
        return str(Path(path).resolve(strict=False)).replace("\\", "/").rstrip("/").lower()
    except Exception:
        return str(path or "").replace("\\", "/").rstrip("/").lower()


def _item_signature_row(item, root: Path | None) -> str:
    path_text = str(getattr(item, "path", "") or "")
    try:
        path = Path(path_text)
        stat = path.stat()
        size = int(stat.st_size)
        mtime_ns = int(stat.st_mtime_ns)
        if root is not None:
            try:
                path_key = str(path.resolve(strict=False).relative_to(root)).replace("\\", "/").lower()
            except Exception:
                path_key = str(path.resolve(strict=False)).replace("\\", "/").lower()
        else:
            path_key = str(path.resolve(strict=False)).replace("\\", "/").lower()
    except Exception:
        size = int(getattr(item, "file_size", 0) or 0)
        mtime_ns = 0
        path_key = path_text.replace("\\", "/").lower()
    fields = [
        path_key,
        str(size),
        str(mtime_ns),
        str(getattr(item, "game", "") or "").strip().lower(),
        str(getattr(item, "file_type", "") or ""),
        str(getattr(item, "missing_count", 0) or 0),
        str(getattr(item, "available_count", 0) or 0),
        str(getattr(item, "not_found_count", 0) or 0),
        str(len(getattr(item, "available_mod_paths", []) or [])),
    ]
    return "\t".join(fields)


def _file_signature_rows(root: str | Path, pattern: str, *, recursive: bool) -> list[str]:
    folder = Path(root)
    if not folder.is_dir():
        return []
    try:
        files = folder.rglob(pattern) if recursive else folder.glob(pattern)
        rows = []
        for path in files:
            try:
                if not path.is_file():
                    continue
                if any(part.lower() == LOCAL_RESOURCE_CACHE_DIR for part in path.parts):
                    continue
                stat = path.stat()
                try:
                    rel = str(path.resolve(strict=False).relative_to(folder.resolve(strict=False))).replace("\\", "/").lower()
                except Exception:
                    rel = str(path.resolve(strict=False)).replace("\\", "/").lower()
                rows.append(f"{rel}\t{int(stat.st_size)}\t{int(stat.st_mtime_ns)}")
            except Exception:
                continue
        rows.sort()
        return rows
    except Exception:
        return []


def _zipmod_signature_rows(root: str | Path | None, label: str) -> list[str]:
    if not root:
        return [f"{label}\t"]
    path = Path(root)
    if not path.is_dir():
        return [f"{label}\t{_normalized_path_text(root)}\tmissing"]
    rows = _file_signature_rows(path, "*.zipmod", recursive=True)
    return [f"{label}\t{row}" for row in rows]


def _scan_item_path_key(folder: str | Path, path: str | Path) -> str:
    file_path = Path(path)
    try:
        root = Path(folder).resolve(strict=False)
        return str(file_path.resolve(strict=False).relative_to(root)).replace("\\", "/").rstrip("/").lower()
    except Exception:
        return _normalized_path_text(path)


def scan_options_key(
    *,
    folder: str | Path,
    recursive: bool,
    game: str,
    game_mods_path: str | Path | None = "",
    repository_path: str | Path | None = "",
    check_dependencies: bool,
    mods_by_game: dict[str, str | Path | None] | None = None,
) -> str:
    payload = {
        "version": RESOURCE_SCAN_REPORT_VERSION,
        "folder": _folder_key(folder),
        "recursive": bool(recursive),
        "game": str(game or "kk").strip().lower(),
        "game_mods_path": _normalized_path_text(game_mods_path),
        "repository_path": _normalized_path_text(repository_path),
        "check_dependencies": bool(check_dependencies),
        "mods_by_game": {
            str(key).strip().lower(): _normalized_path_text(value)
            for key, value in sorted((mods_by_game or {}).items())
            if str(value or "").strip()
        },
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha1(raw.encode("utf-8", errors="ignore")).hexdigest()


def scan_dependency_signature(
    *,
    game: str,
    game_mods_path: str | Path | None = "",
    repository_path: str | Path | None = "",
    check_dependencies: bool,
    mods_by_game: dict[str, str | Path | None] | None = None,
) -> str:
    rows = [
        f"version={RESOURCE_SCAN_REPORT_VERSION}",
        f"game={str(game or 'kk').strip().lower()}",
        f"check_dependencies={bool(check_dependencies)}",
    ]
    if check_dependencies:
        normalized_mods = dict(mods_by_game or {})
        if game_mods_path:
            normalized_mods[str(game or "kk").strip().lower()] = game_mods_path
        rows.append("mods:")
        for mod_game, mod_path in sorted(normalized_mods.items()):
            rows.extend(_zipmod_signature_rows(mod_path, f"mods:{str(mod_game).strip().lower()}"))
        rows.append("repo:")
        rows.extend(_zipmod_signature_rows(repository_path, "repo"))
    raw = "\n".join(rows)
    return sha1(raw.encode("utf-8", errors="ignore")).hexdigest()


def scan_report_signature(
    *,
    folder: str | Path,
    recursive: bool,
    game: str,
    game_mods_path: str | Path | None = "",
    repository_path: str | Path | None = "",
    check_dependencies: bool,
    mods_by_game: dict[str, str | Path | None] | None = None,
) -> str:
    rows = [
        f"version={RESOURCE_SCAN_REPORT_VERSION}",
        f"folder={_folder_key(folder)}",
        f"recursive={bool(recursive)}",
        f"game={str(game or 'kk').strip().lower()}",
        "cards:",
        *_file_signature_rows(folder, "*.png", recursive=bool(recursive)),
    ]
    if check_dependencies:
        normalized_mods = dict(mods_by_game or {})
        if game_mods_path:
            normalized_mods[str(game or "kk").strip().lower()] = game_mods_path
        rows.append("mods:")
        for mod_game, mod_path in sorted(normalized_mods.items()):
            rows.extend(_zipmod_signature_rows(mod_path, f"mods:{str(mod_game).strip().lower()}"))
        rows.append("repo:")
        rows.extend(_zipmod_signature_rows(repository_path, "repo"))
    raw = "\n".join(rows)
    return sha1(raw.encode("utf-8", errors="ignore")).hexdigest()


def resource_index_signature(folder: str | Path, *, recursive: bool = True) -> str:
    rows = [
        f"version={RESOURCE_INDEX_VERSION}",
        f"folder={_folder_key(folder)}",
        f"recursive={bool(recursive)}",
        "cards:",
        *_file_signature_rows(folder, "*.png", recursive=bool(recursive)),
    ]
    raw = "\n".join(rows)
    return sha1(raw.encode("utf-8", errors="ignore")).hexdigest()


def get_scan_report(conn, *, folder: str | Path, options_key: str, signature: str) -> dict | None:
    row = conn.execute(
        """
        SELECT report_json
        FROM resource_scan_report_cache
        WHERE folder_key=? AND options_key=? AND signature=? AND version=?
        """,
        (_folder_key(folder), str(options_key), str(signature), RESOURCE_SCAN_REPORT_VERSION),
    ).fetchone()
    if not row:
        return None
    try:
        return json.loads(row[0] or "{}")
    except Exception:
        return None


def put_scan_report(
    conn,
    *,
    folder: str | Path,
    options_key: str,
    signature: str,
    report: dict,
) -> None:
    conn.execute(
        """
        INSERT OR REPLACE INTO resource_scan_report_cache
        (folder_key, options_key, signature, version, report_json, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            _folder_key(folder),
            str(options_key),
            str(signature),
            RESOURCE_SCAN_REPORT_VERSION,
            json.dumps(report, ensure_ascii=False, separators=(",", ":")),
            time.time(),
        ),
    )
    conn.commit()


def get_scan_item_cache(
    conn,
    *,
    folder: str | Path,
    options_key: str,
    dependency_signature: str,
) -> dict[str, dict]:
    rows = conn.execute(
        """
        SELECT path_key, file_size, mtime_ns, item_json
        FROM resource_scan_item_cache
        WHERE folder_key=? AND options_key=? AND dependency_signature=?
        """,
        (_folder_key(folder), str(options_key), str(dependency_signature)),
    ).fetchall()
    out: dict[str, dict] = {}
    for path_key, file_size, mtime_ns, item_json in rows:
        try:
            out[str(path_key)] = {
                "file_size": int(file_size),
                "mtime_ns": int(mtime_ns),
                "item": json.loads(item_json or "{}"),
            }
        except Exception:
            continue
    return out


def put_scan_item_cache(
    conn,
    *,
    folder: str | Path,
    options_key: str,
    dependency_signature: str,
    items: list[dict],
) -> None:
    folder_key = _folder_key(folder)
    live_keys: set[str] = set()
    rows = []
    for item in items:
        path_text = str(item.get("path", "") or "")
        if not path_text:
            continue
        try:
            size, mtime_ns = file_signature(path_text)
        except Exception:
            continue
        path_key = _scan_item_path_key(folder, path_text)
        live_keys.add(path_key)
        rows.append((
            folder_key,
            str(options_key),
            str(dependency_signature),
            path_key,
            int(size),
            int(mtime_ns),
            json.dumps(item, ensure_ascii=False, separators=(",", ":")),
            time.time(),
        ))
    if rows:
        conn.executemany(
            """
            INSERT OR REPLACE INTO resource_scan_item_cache
            (
                folder_key,
                options_key,
                dependency_signature,
                path_key,
                file_size,
                mtime_ns,
                item_json,
                updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
    if live_keys:
        placeholders = ",".join("?" for _ in live_keys)
        conn.execute(
            f"""
            DELETE FROM resource_scan_item_cache
            WHERE folder_key=? AND options_key=? AND dependency_signature=?
            AND path_key NOT IN ({placeholders})
            """,
            (folder_key, str(options_key), str(dependency_signature), *sorted(live_keys)),
        )
    conn.commit()


def _item_value(item: object, key: str, default=None):
    if isinstance(item, dict):
        return item.get(key, default)
    return getattr(item, key, default)


def _item_to_dict(item: object) -> dict:
    if isinstance(item, dict):
        return dict(item)
    method = getattr(item, "to_dict", None)
    if callable(method):
        try:
            data = method()
            if isinstance(data, dict):
                return dict(data)
        except Exception:
            pass
    data: dict[str, object] = {}
    for key in (
        "path",
        "file_name",
        "game",
        "game_mods_path",
        "file_type",
        "label",
        "marker",
        "is_card",
        "is_png",
        "file_size",
        "png_size",
        "extra_size",
        "sha256",
        "name",
        "nickname",
        "personality",
        "personality_id",
        "personality_name",
        "version",
        "product_no",
        "has_kkex",
        "has_about",
        "required_count",
        "installed_count",
        "missing_count",
        "available_count",
        "not_found_count",
        "status",
        "warnings",
        "error",
    ):
        value = getattr(item, key, None)
        if value not in (None, "", [], {}):
            data[key] = value
    return data


def _clean_index_text(value: object) -> str:
    return str(value or "").strip()


def _clean_index_personality(value: object) -> str:
    text = _clean_index_text(value)
    if not text:
        return ""
    text = re.sub(r"^\s*\d+\s*[-:：]\s*", "", text).strip()
    if "-" in text:
        head, tail = text.split("-", 1)
        if head.strip().isdigit():
            text = tail.strip()
    if text in {"Unknown", "Invalid", "-"}:
        return ""
    if not re.search(r"[\u4e00-\u9fff]", text):
        return ""
    return text


def _resource_index_auto_tags(item: object) -> list[str]:
    tags: list[str] = []
    game = _clean_index_text(_item_value(item, "game", "")).lower()
    file_type = _clean_index_text(_item_value(item, "file_type", "")).lower()
    type_tag = {
        "character": tr("report.organized_card_subdir.text_5faece5e08"),
        "coordinate": tr("report.organized_card_subdir.text_65bef0dc74"),
        "scene": tr("report.resource_index_auto_tags.text_f02fb4430f"),
    }.get(file_type, "")
    if type_tag:
        if game in {"kk", "kks"}:
            tags.append(game.upper())
        tags.append(type_tag)
    if file_type == "character":
        personality = _clean_index_personality(
            _item_value(item, "personality_name", "") or _item_value(item, "personality", "")
        )
        if personality:
            tags.append(personality)
    clean: list[str] = []
    for tag in tags:
        if tag and tag not in clean:
            clean.append(tag)
    return clean


def _resource_index_search_text(item: object, auto_tags: list[str], manual_tags: list[str]) -> str:
    parts = [
        _item_value(item, "file_name", ""),
        _item_value(item, "path", ""),
        _item_value(item, "game", ""),
        _item_value(item, "file_type", ""),
        _item_value(item, "label", ""),
        _item_value(item, "name", ""),
        _item_value(item, "nickname", ""),
        _item_value(item, "personality", ""),
        _item_value(item, "personality_name", ""),
        _item_value(item, "status", ""),
        " ".join(auto_tags),
        " ".join(manual_tags),
    ]
    return " ".join(_clean_index_text(part) for part in parts if _clean_index_text(part)).casefold()


def _resource_index_missing_personality_where(
    *,
    roots: list[str | Path] | None = None,
    root: str | Path | None = None,
) -> tuple[str, list[object]]:
    root_values = list(roots or [])
    if root:
        root_values.append(root)
    root_keys = sorted({_folder_key(value) for value in root_values if str(value or "").strip()})
    clauses = [
        "e.file_type='character'",
        """
        (
            TRIM(COALESCE(e.personality, ''))=''
            AND TRIM(COALESCE(e.personality_name, ''))=''
        )
        """,
    ]
    args: list[object] = []
    if root_keys:
        clauses.append("e.root_key IN (" + ",".join("?" for _ in root_keys) + ")")
        args.extend(root_keys)
    return "WHERE " + " AND ".join(clauses), args


def resource_index_missing_personality_count(
    conn,
    *,
    roots: list[str | Path] | None = None,
    root: str | Path | None = None,
) -> int:
    where, args = _resource_index_missing_personality_where(roots=roots, root=root)
    row = conn.execute(
        f"SELECT COUNT(*) FROM resource_index_entries e {where}",
        tuple(args),
    ).fetchone()
    return int(row[0] or 0) if row else 0


def backfill_resource_index_personality(
    conn,
    *,
    roots: list[str | Path] | None = None,
    root: str | Path | None = None,
    progress_callback=None,
    cancel_callback=None,
) -> dict[str, int | bool]:
    from .character_data import load_character_edit_info_fast

    where, args = _resource_index_missing_personality_where(roots=roots, root=root)
    rows = conn.execute(
        f"""
        SELECT path_key, path, file_name, game, file_type, label, name, nickname, item_json
        FROM resource_index_entries e
        {where}
        ORDER BY e.file_name COLLATE NOCASE, e.path COLLATE NOCASE
        """,
        tuple(args),
    ).fetchall()
    total = len(rows)
    processed = 0
    updated = 0
    skipped = 0
    failed = 0
    update_rows: list[tuple[str, str, str, object, str, str, str, str, float, str]] = []
    tag_rows: list[tuple[str, str, str]] = []
    updated_keys: list[str] = []

    def flush() -> None:
        nonlocal updated
        if not update_rows:
            return
        keys = list(updated_keys)
        conn.executemany(
            """
            UPDATE resource_index_entries
            SET name=?, nickname=?, personality=?, personality_id=?, personality_name=?,
                auto_tags_json=?, item_json=?, search_text=?, updated_at=?
            WHERE path_key=?
            """,
            update_rows,
        )
        placeholders = ",".join("?" for _ in keys)
        conn.execute(
            f"DELETE FROM resource_index_entry_tags WHERE source='auto' AND path_key IN ({placeholders})",
            tuple(keys),
        )
        if tag_rows:
            conn.executemany(
                """
                INSERT OR REPLACE INTO resource_index_entry_tags(path_key, tag, source)
                VALUES (?, ?, ?)
                """,
                tag_rows,
            )
        conn.commit()
        updated += len(update_rows)
        update_rows.clear()
        tag_rows.clear()
        updated_keys.clear()

    for path_key, path_text, file_name, game, file_type, label, name, nickname, item_json in rows:
        if cancel_callback is not None:
            try:
                if cancel_callback():
                    break
            except Exception:
                pass
        processed += 1
        path = Path(str(path_text or ""))
        if not path.is_file():
            skipped += 1
            continue
        try:
            edit = load_character_edit_info_fast(path)
        except Exception:
            failed += 1
            continue
        personality = edit.personality_name or edit.personality
        if not personality and edit.personality_id is None:
            skipped += 1
            continue
        try:
            item = json.loads(item_json or "{}")
        except Exception:
            item = {}
        if not isinstance(item, dict):
            item = {}
        item["path"] = str(path.resolve(strict=False))
        item["file_name"] = _clean_index_text(item.get("file_name", "")) or _clean_index_text(file_name) or path.name
        item["game"] = _clean_index_text(item.get("game", "")) or _clean_index_text(game)
        item["file_type"] = "character"
        item["label"] = _clean_index_text(item.get("label", "")) or _clean_index_text(label)
        if not _clean_index_text(item.get("name", "")):
            item["name"] = edit.display_name or _clean_index_text(name)
        if not _clean_index_text(item.get("nickname", "")):
            item["nickname"] = edit.nickname or _clean_index_text(nickname)
        if personality:
            item["personality"] = personality
        if edit.personality_id is not None:
            item["personality_id"] = edit.personality_id
        if edit.personality_name:
            item["personality_name"] = edit.personality_name
        auto_tags = _resource_index_auto_tags(item)
        for tag in auto_tags:
            tag_rows.append((str(path_key or ""), tag, "auto"))
        update_rows.append((
            _clean_index_text(item.get("name", "")),
            _clean_index_text(item.get("nickname", "")),
            _clean_index_text(item.get("personality", "")),
            item.get("personality_id", None),
            _clean_index_text(item.get("personality_name", "")),
            json.dumps(auto_tags, ensure_ascii=False, separators=(",", ":")),
            json.dumps(item, ensure_ascii=False, separators=(",", ":")),
            _resource_index_search_text(item, auto_tags, []),
            time.time(),
            str(path_key or ""),
        ))
        updated_keys.append(str(path_key or ""))
        if len(update_rows) >= 200:
            flush()
        if progress_callback is not None and (processed == 1 or processed % 25 == 0 or processed == total):
            try:
                progress_callback(processed, max(total, 1), str(path_text or ""))
            except Exception:
                pass
    flush()
    return {
        "total": total,
        "processed": processed,
        "updated": updated,
        "skipped": skipped,
        "failed": failed,
        "cancelled": processed < total,
    }


def _resource_index_rel_path(root: str | Path, path: str | Path) -> str:
    try:
        return str(Path(path).resolve(strict=False).relative_to(Path(root).resolve(strict=False))).replace("\\", "/")
    except Exception:
        return str(path or "").replace("\\", "/")


def put_resource_index_items(
    conn,
    *,
    root: str | Path,
    recursive: bool,
    items: list[object],
    replace_root: bool = True,
) -> int:
    """Persist scan items into the long-lived resource index.

    The existing scan-report cache stores one complete scan result.  This index
    stores one row per card so future 100k-card views can query slices instead
    of materializing every item into Python first.
    """

    root_path = str(Path(root).resolve(strict=False)) if root else ""
    root_key = _folder_key(root_path)
    now = time.time()
    live_keys: set[str] = set()
    rows = []
    tag_rows = []
    for item in list(items or []):
        if not item_should_show_in_card_browser(item):
            continue
        path_text = _clean_index_text(_item_value(item, "path", ""))
        if not path_text:
            continue
        path = Path(path_text)
        try:
            file_size, mtime_ns = file_signature(path)
        except Exception:
            file_size = int(_item_value(item, "file_size", 0) or 0)
            mtime_ns = 0
        path_abs = str(path.resolve(strict=False))
        path_key = _normalized_path_text(path_abs)
        live_keys.add(path_key)
        file_type = _clean_index_text(_item_value(item, "file_type", "")).lower()
        game = _clean_index_text(_item_value(item, "game", "")).lower()
        file_name = _clean_index_text(_item_value(item, "file_name", "")) or Path(path_abs).name
        folder_key = _normalized_path_text(Path(path_abs).parent)
        auto_tags = _resource_index_auto_tags(item)
        manual_tags: list[str] = []
        for tag in auto_tags:
            tag_rows.append((path_key, tag, "auto"))
        item_dict = _item_to_dict(item)
        item_dict["path"] = path_abs
        item_dict["file_name"] = file_name
        item_dict.pop("tags", None)
        rows.append((
            path_key,
            root_key,
            root_path,
            _resource_index_rel_path(root_path, path_abs),
            folder_key,
            path_abs,
            file_name,
            int(file_size or 0),
            int(mtime_ns or 0),
            game,
            file_type,
            _clean_index_text(_item_value(item, "label", "")),
            _clean_index_text(_item_value(item, "name", "")),
            _clean_index_text(_item_value(item, "nickname", "")),
            _clean_index_text(_item_value(item, "personality", "")),
            _item_value(item, "personality_id", None),
            _clean_index_text(_item_value(item, "personality_name", "")),
            0,
            0,
            "",
            "[]",
            "",
            int(_item_value(item, "required_count", 0) or 0),
            int(_item_value(item, "missing_count", 0) or 0),
            int(_item_value(item, "available_count", 0) or 0),
            int(_item_value(item, "not_found_count", 0) or 0),
            _clean_index_text(_item_value(item, "status", "")),
            json.dumps(auto_tags, ensure_ascii=False, separators=(",", ":")),
            json.dumps(manual_tags, ensure_ascii=False, separators=(",", ":")),
            json.dumps(item_dict, ensure_ascii=False, separators=(",", ":")),
            _resource_index_search_text(item, auto_tags, manual_tags),
            now,
        ))
    if replace_root:
        conn.execute(
            """
            INSERT OR REPLACE INTO resource_index_roots
            (root_key, root_path, recursive, version, entry_count, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (root_key, root_path, 1 if recursive else 0, RESOURCE_INDEX_VERSION, len(rows), now),
        )
    else:
        conn.execute(
            """
            INSERT OR IGNORE INTO resource_index_roots
            (root_key, root_path, recursive, version, entry_count, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (root_key, root_path, 1 if recursive else 0, RESOURCE_INDEX_VERSION, 0, now),
        )
        conn.execute(
            """
            UPDATE resource_index_roots
            SET root_path=?, recursive=?, version=?, updated_at=?
            WHERE root_key=?
            """,
            (root_path, 1 if recursive else 0, RESOURCE_INDEX_VERSION, now, root_key),
        )
    if rows:
        conn.executemany(
            """
            INSERT OR REPLACE INTO resource_index_entries
            (
                path_key, root_key, root_path, rel_path, folder_key, path, file_name,
                file_size, mtime_ns, game, file_type, label, name, nickname,
                personality, personality_id, personality_name, width, height,
                image_size, palette_json, resource_type, required_count, missing_count,
                available_count, not_found_count, status, auto_tags_json, tags_json,
                item_json, search_text, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
    if live_keys:
        placeholders = ",".join("?" for _ in live_keys)
        conn.execute(
            f"DELETE FROM resource_index_skipped_png WHERE path_key IN ({placeholders})",
            tuple(sorted(live_keys)),
        )
        conn.execute(
            f"DELETE FROM resource_index_entry_tags WHERE path_key IN ({placeholders})",
            tuple(sorted(live_keys)),
        )
    if tag_rows:
        conn.executemany(
            """
            INSERT OR REPLACE INTO resource_index_entry_tags(path_key, tag, source)
            VALUES (?, ?, ?)
            """,
            tag_rows,
        )
    if replace_root:
        conn.execute("CREATE TEMP TABLE IF NOT EXISTS _resource_index_live(path_key TEXT PRIMARY KEY)")
        conn.execute("DELETE FROM _resource_index_live")
        if live_keys:
            conn.executemany(
                "INSERT OR IGNORE INTO _resource_index_live(path_key) VALUES (?)",
                ((key,) for key in live_keys),
            )
            conn.execute(
                """
                DELETE FROM resource_index_entries
                WHERE root_key=? AND path_key NOT IN (SELECT path_key FROM _resource_index_live)
                """,
                (root_key,),
            )
        else:
            conn.execute("DELETE FROM resource_index_entries WHERE root_key=?", (root_key,))
        conn.execute(
            """
            DELETE FROM resource_index_entry_tags
            WHERE path_key NOT IN (SELECT path_key FROM resource_index_entries)
            """
        )
        conn.execute("DROP TABLE IF EXISTS _resource_index_live")
    conn.commit()
    return len(rows)


def put_resource_index_skipped_png(
    conn,
    *,
    root: str | Path,
    states: list[object],
    reason: str = "not-card",
) -> int:
    root_path = str(Path(root).resolve(strict=False)) if root else ""
    root_key = _folder_key(root_path)
    if not root_key:
        return 0
    now = time.time()
    rows = []
    for state in list(states or []):
        path = Path(getattr(state, "path", "") or "")
        path_text = str(path.resolve(strict=False)) if str(path or "").strip() else ""
        path_key = _normalized_path_text(path_text)
        if not path_key:
            continue
        rows.append((
            path_key,
            root_key,
            root_path,
            _normalized_path_text(Path(path_text).parent),
            path_text,
            int(getattr(state, "file_size", 0) or 0),
            int(getattr(state, "mtime_ns", 0) or 0),
            str(reason or "not-card"),
            now,
        ))
    if not rows:
        return 0
    conn.executemany(
        """
        INSERT OR REPLACE INTO resource_index_skipped_png
        (path_key, root_key, root_path, folder_key, path, file_size, mtime_ns, reason, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    conn.commit()
    return len(rows)


def resource_index_skipped_png_snapshot(
    conn,
    *,
    root: str | Path,
    folder: str | Path | None = None,
    recursive: bool = True,
) -> dict[str, tuple[int, int]]:
    root_key = _folder_key(root)
    if not root_key:
        return {}
    clauses = ["root_key=?"]
    args: list[object] = [root_key]
    if folder is not None:
        folder_key = _folder_key(folder)
        if folder_key:
            if recursive:
                clauses.append("(folder_key=? OR folder_key LIKE ?)")
                args.extend([folder_key, folder_key + "/%"])
            else:
                clauses.append("folder_key=?")
                args.append(folder_key)
    where = " AND ".join(clauses)
    rows = conn.execute(
        f"""
        SELECT path_key, file_size, mtime_ns
        FROM resource_index_skipped_png
        WHERE {where}
        """,
        tuple(args),
    ).fetchall()
    return {
        str(path_key or ""): (int(file_size or 0), int(mtime_ns or 0))
        for path_key, file_size, mtime_ns in rows
        if str(path_key or "")
    }


def resource_index_stats(conn, *, root: str | Path | None = None) -> dict[str, int]:
    where = ""
    args: tuple = ()
    if root:
        where = "WHERE root_key=?"
        args = (_folder_key(root),)
    row = conn.execute(
        f"""
        SELECT
            COUNT(*),
            SUM(CASE WHEN file_type='character' THEN 1 ELSE 0 END),
            SUM(CASE WHEN file_type='coordinate' THEN 1 ELSE 0 END),
            SUM(CASE WHEN file_type='scene' THEN 1 ELSE 0 END)
        FROM resource_index_entries
        {where}
        """,
        args,
    ).fetchone()
    total, character, coordinate, scene = row or (0, 0, 0, 0)
    return {
        "total": int(total or 0),
        "character": int(character or 0),
        "coordinate": int(coordinate or 0),
        "scene": int(scene or 0),
    }


def resource_index_category_counts(conn, *, root: str | Path | None = None) -> dict[str, int]:
    where = ""
    args: tuple = ()
    if root:
        where = "WHERE root_key=?"
        args = (_folder_key(root),)
    rows = conn.execute(
        f"""
        SELECT game, file_type, missing_count, available_count, not_found_count
        FROM resource_index_entries
        {where}
        """,
        args,
    ).fetchall()
    counts = {
        "all": 0,
        "kk": 0,
        "kks": 0,
        "character": 0,
        "coordinate": 0,
        "scene": 0,
        "missing": 0,
        "available": 0,
        "not_found": 0,
    }
    for game, file_type, missing_count, available_count, not_found_count in rows:
        counts["all"] += 1
        game_key = str(game or "").strip().lower()
        if game_key in {"kk", "kks"}:
            counts[game_key] += 1
        type_key = str(file_type or "").strip().lower()
        if type_key in {"character", "coordinate", "scene"}:
            counts[type_key] += 1
        if int(missing_count or 0) > 0:
            counts["missing"] += 1
        if int(available_count or 0) > 0:
            counts["available"] += 1
        if int(not_found_count or 0) > 0:
            counts["not_found"] += 1
    return counts


def resource_index_folder_counts(conn, *, root: str | Path) -> tuple[dict[str, str], dict[str, int]]:
    root_path = Path(root).resolve(strict=False)
    root_key = _folder_key(root_path)
    rows = conn.execute(
        """
        SELECT folder_key, COUNT(*)
        FROM resource_index_entries
        WHERE root_key=?
        GROUP BY folder_key
        """,
        (root_key,),
    ).fetchall()
    folder_paths: dict[str, str] = {"": str(root_path)}
    folder_counts: dict[str, int] = {"": 0}
    for folder_key, direct_count in rows:
        key = str(folder_key or "").replace("\\", "/").rstrip("/")
        if not key:
            continue
        direct_key = "" if key == root_key else key
        folder_counts[direct_key] = folder_counts.get(direct_key, 0) + int(direct_count or 0)
        folder = key
        while True:
            if folder != root_key and not folder.startswith(root_key + "/"):
                break
            item_key = "" if folder == root_key else folder
            folder_paths[item_key] = str(root_path) if item_key == "" else folder
            folder_counts.setdefault(item_key, 0)
            if folder == root_key:
                break
            parent = folder.rsplit("/", 1)[0] if "/" in folder else ""
            if parent == folder:
                break
            folder = parent
    return folder_paths, folder_counts


def list_resource_index_folders(conn, *, root: str | Path) -> list[str]:
    root_path = Path(root).resolve(strict=False)
    root_key = _folder_key(root_path)
    rows = conn.execute(
        """
        SELECT DISTINCT folder_key
        FROM resource_index_entries
        WHERE root_key=?
        ORDER BY folder_key COLLATE NOCASE
        """,
        (root_key,),
    ).fetchall()
    folders: list[str] = []
    for row in rows:
        key = str(row[0] or "").replace("\\", "/").rstrip("/")
        if not key or key == root_key:
            continue
        folders.append(key)
    return folders


def prune_missing_resource_index_folders(conn, *, root: str | Path) -> dict[str, object]:
    """Remove indexed child-folder entries when the root still exists.

    If the root itself is missing, keep its index intact. That protects
    removable drives and network shares from being wiped just because they are
    temporarily offline.
    """

    root_path = Path(root).resolve(strict=False)
    if not root_path.is_dir():
        return {
            "root": str(root_path),
            "root_exists": False,
            "missing_folders": [],
            "deleted": 0,
        }
    missing: list[str] = []
    for folder in list_resource_index_folders(conn, root=root_path):
        if not Path(folder).is_dir():
            missing.append(folder)
    deleted = 0
    for folder in sorted(set(missing), key=lambda value: (value.count("/"), len(value))):
        deleted += delete_resource_index_folder(conn, folder)
    if deleted:
        refresh_resource_index_root_count(conn, root=root_path)
    return {
        "root": str(root_path),
        "root_exists": True,
        "missing_folders": missing,
        "deleted": int(deleted),
    }


def list_resource_index_roots(conn) -> list[dict]:
    rows = conn.execute(
        """
        SELECT root_key, root_path, recursive, entry_count, updated_at
        FROM resource_index_roots
        ORDER BY updated_at DESC, root_path COLLATE NOCASE
        """
    ).fetchall()
    return [
        {
            "root_key": str(root_key or ""),
            "root_path": str(root_path or ""),
            "recursive": bool(recursive),
            "entry_count": int(entry_count or 0),
            "updated_at": float(updated_at or 0),
        }
        for root_key, root_path, recursive, entry_count, updated_at in rows
    ]


def resource_index_root_file_signatures(
    conn,
    *,
    root: str | Path,
    limit: int = 800,
) -> list[dict[str, object]]:
    root_key = _folder_key(root)
    if not root_key:
        return []
    limit_value = max(1, min(5000, int(limit or 800)))
    rows = conn.execute(
        """
        SELECT rel_path, file_size, mtime_ns
        FROM resource_index_entries
        WHERE root_key=?
        ORDER BY rel_path COLLATE NOCASE
        LIMIT ?
        """,
        (root_key, limit_value),
    ).fetchall()
    return [
        {
            "rel_path": str(rel_path or ""),
            "file_size": int(file_size or 0),
            "mtime_ns": int(mtime_ns or 0),
        }
        for rel_path, file_size, mtime_ns in rows
        if str(rel_path or "").strip()
    ]


def _resource_index_where(
    *,
    roots: list[str | Path] | None = None,
    root: str | Path | None = None,
    search: str = "",
    game: str = "",
    file_type: str = "",
    tag: str = "",
    tags_any: list[str] | tuple[str, ...] | None = None,
    folder: str | Path | None = None,
    folder_recursive: bool = False,
    missing_only: bool = False,
    available_only: bool = False,
    not_found_only: bool = False,
    manual_untagged: bool = False,
) -> tuple[str, list[object]]:
    clauses: list[str] = []
    args: list[object] = []
    root_values = list(roots or [])
    if root:
        root_values.append(root)
    root_keys = sorted({_folder_key(value) for value in root_values if str(value or "").strip()})
    if root_keys:
        clauses.append("e.root_key IN (" + ",".join("?" for _ in root_keys) + ")")
        args.extend(root_keys)
    if game:
        clauses.append("e.game=?")
        args.append(str(game).strip().lower())
    if file_type:
        clauses.append("e.file_type=?")
        args.append(str(file_type).strip().lower())
    if folder:
        folder_key = _normalized_path_text(folder)
        if folder_recursive:
            clauses.append("(e.folder_key=? OR e.folder_key LIKE ?)")
            args.extend([folder_key, folder_key + "/%"])
        else:
            clauses.append("e.folder_key=?")
            args.append(folder_key)
    if tag:
        clauses.append(
            """
            (
                EXISTS (
                    SELECT 1 FROM resource_index_entry_tags t
                    WHERE t.path_key=e.path_key AND t.tag=?
                )
                OR EXISTS (
                    SELECT 1 FROM resource_user_tags u
                    WHERE u.path_key=e.path_key AND u.tag=?
                )
            )
            """
        )
        args.extend([str(tag).strip(), str(tag).strip()])
    any_tags = [str(value).strip() for value in list(tags_any or []) if str(value).strip()]
    if any_tags:
        placeholders = ",".join("?" for _ in any_tags)
        clauses.append(
            f"""
            (
                EXISTS (
                    SELECT 1 FROM resource_index_entry_tags t
                    WHERE t.path_key=e.path_key AND t.tag IN ({placeholders})
                )
                OR EXISTS (
                    SELECT 1 FROM resource_user_tags u
                    WHERE u.path_key=e.path_key AND u.tag IN ({placeholders})
                )
            )
            """
        )
        args.extend(any_tags)
        args.extend(any_tags)
    if manual_untagged:
        clauses.append(
            """
            NOT EXISTS (
                SELECT 1 FROM resource_user_tags u
                WHERE u.path_key=e.path_key
            )
            """
        )
    if missing_only:
        clauses.append("e.missing_count > 0")
    if available_only:
        clauses.append("e.available_count > 0")
    if not_found_only:
        clauses.append("e.not_found_count > 0")
    if search:
        clauses.append(
            """
            (
                e.search_text LIKE ?
                OR EXISTS (
                    SELECT 1 FROM resource_user_tags u
                    WHERE u.path_key=e.path_key AND LOWER(u.tag) LIKE ?
                )
            )
            """
        )
        needle = f"%{str(search).strip().casefold()}%"
        args.extend([needle, needle])
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    return where, args


def count_resource_index(
    conn,
    *,
    roots: list[str | Path] | None = None,
    root: str | Path | None = None,
    search: str = "",
    game: str = "",
    file_type: str = "",
    tag: str = "",
    tags_any: list[str] | tuple[str, ...] | None = None,
    folder: str | Path | None = None,
    folder_recursive: bool = False,
    missing_only: bool = False,
    available_only: bool = False,
    not_found_only: bool = False,
    manual_untagged: bool = False,
) -> int:
    where, args = _resource_index_where(
        roots=roots,
        root=root,
        search=search,
        game=game,
        file_type=file_type,
        tag=tag,
        tags_any=tags_any,
        folder=folder,
        folder_recursive=folder_recursive,
        missing_only=missing_only,
        available_only=available_only,
        not_found_only=not_found_only,
        manual_untagged=manual_untagged,
    )
    row = conn.execute(
        f"SELECT COUNT(*) FROM resource_index_entries e {where}",
        tuple(args),
    ).fetchone()
    return int(row[0] or 0) if row else 0


def _resource_index_order_by(sort_key: str = "name", sort_descending: bool = False) -> str:
    key = str(sort_key or "name").strip().lower()
    desc = bool(sort_descending)
    direction = "DESC" if desc else "ASC"
    if key == "time":
        return f"e.mtime_ns {direction}, e.file_name COLLATE NOCASE ASC, e.path COLLATE NOCASE ASC"
    if key == "size":
        return f"e.file_size {direction}, e.file_name COLLATE NOCASE ASC, e.path COLLATE NOCASE ASC"
    return f"e.file_name COLLATE NOCASE {direction}, e.path COLLATE NOCASE {direction}"


def query_resource_index(
    conn,
    *,
    roots: list[str | Path] | None = None,
    root: str | Path | None = None,
    search: str = "",
    game: str = "",
    file_type: str = "",
    tag: str = "",
    tags_any: list[str] | tuple[str, ...] | None = None,
    folder: str | Path | None = None,
    folder_recursive: bool = False,
    missing_only: bool = False,
    available_only: bool = False,
    not_found_only: bool = False,
    manual_untagged: bool = False,
    limit: int = 500,
    offset: int = 0,
    sort_key: str = "name",
    sort_descending: bool = False,
) -> list[dict]:
    limit_value = max(1, min(5000, int(limit or 500)))
    offset_value = max(0, int(offset or 0))
    return query_resource_index_items(
        conn,
        roots=roots,
        root=root,
        search=search,
        game=game,
        file_type=file_type,
        tag=tag,
        tags_any=tags_any,
        folder=folder,
        folder_recursive=folder_recursive,
        missing_only=missing_only,
        available_only=available_only,
        not_found_only=not_found_only,
        manual_untagged=manual_untagged,
        limit=limit_value,
        offset=offset_value,
        sort_key=sort_key,
        sort_descending=sort_descending,
    )


def query_resource_index_items(
    conn,
    *,
    roots: list[str | Path] | None = None,
    root: str | Path | None = None,
    search: str = "",
    game: str = "",
    file_type: str = "",
    tag: str = "",
    tags_any: list[str] | tuple[str, ...] | None = None,
    folder: str | Path | None = None,
    folder_recursive: bool = False,
    missing_only: bool = False,
    available_only: bool = False,
    not_found_only: bool = False,
    manual_untagged: bool = False,
    limit: int | None = None,
    offset: int = 0,
    sort_key: str = "name",
    sort_descending: bool = False,
) -> list[dict]:
    where, args = _resource_index_where(
        roots=roots,
        root=root,
        search=search,
        game=game,
        file_type=file_type,
        tag=tag,
        tags_any=tags_any,
        folder=folder,
        folder_recursive=folder_recursive,
        missing_only=missing_only,
        available_only=available_only,
        not_found_only=not_found_only,
        manual_untagged=manual_untagged,
    )
    order_by = _resource_index_order_by(sort_key, sort_descending)
    limit_sql = ""
    query_args: tuple[object, ...] = tuple(args)
    if limit is not None:
        limit_sql = "LIMIT ? OFFSET ?"
        query_args = (*args, max(1, int(limit or 1)), max(0, int(offset or 0)))
    rows = conn.execute(
        f"""
        SELECT e.item_json, GROUP_CONCAT(u.tag, char(31))
        FROM resource_index_entries e
        LEFT JOIN resource_user_tags u ON u.path_key=e.path_key
        {where}
        GROUP BY e.path_key
        ORDER BY {order_by}
        {limit_sql}
        """,
        query_args,
    ).fetchall()
    out: list[dict] = []
    for item_json, tag_blob in rows:
        try:
            item = json.loads(item_json or "{}")
            if isinstance(item, dict):
                tags = [
                    str(tag or "").strip()
                    for tag in str(tag_blob or "").split("\x1f")
                    if str(tag or "").strip()
                ]
                item["tags"] = tags
                out.append(item)
        except Exception:
            continue
    return out


def query_resource_index_layout_items(
    conn,
    *,
    roots: list[str | Path] | None = None,
    root: str | Path | None = None,
    search: str = "",
    game: str = "",
    file_type: str = "",
    tag: str = "",
    tags_any: list[str] | tuple[str, ...] | None = None,
    folder: str | Path | None = None,
    folder_recursive: bool = False,
    missing_only: bool = False,
    available_only: bool = False,
    not_found_only: bool = False,
    manual_untagged: bool = False,
    sort_key: str = "name",
    sort_descending: bool = False,
) -> list[dict[str, str]]:
    where, args = _resource_index_where(
        roots=roots,
        root=root,
        search=search,
        game=game,
        file_type=file_type,
        tag=tag,
        tags_any=tags_any,
        folder=folder,
        folder_recursive=folder_recursive,
        missing_only=missing_only,
        available_only=available_only,
        not_found_only=not_found_only,
        manual_untagged=manual_untagged,
    )
    order_by = _resource_index_order_by(sort_key, sort_descending)
    rows = conn.execute(
        f"""
        SELECT e.path_key, e.path, e.file_type,
               e.width, e.height, fc.width, fc.height, fc.image_size
        FROM resource_index_entries e
        LEFT JOIN resource_file_cache fc ON fc.path = e.path
        {where}
        ORDER BY {order_by}
        """,
        tuple(args),
    ).fetchall()
    out: list[dict[str, str]] = []
    for path_key, path, file_type, e_width, e_height, fc_width, fc_height, image_size in rows:
        width = int(fc_width or 0) or int(e_width or 0)
        height = int(fc_height or 0) or int(e_height or 0)
        out.append({
            "path_key": _normalized_path_text(path_key),
            "path": str(path or ""),
            "file_type": str(file_type or "").strip().lower(),
            "width": width,
            "height": height,
            "image_size": str(image_size or ""),
        })
    return out


def query_resource_index_keys(
    conn,
    *,
    roots: list[str | Path] | None = None,
    root: str | Path | None = None,
    search: str = "",
    game: str = "",
    file_type: str = "",
    tag: str = "",
    tags_any: list[str] | tuple[str, ...] | None = None,
    folder: str | Path | None = None,
    folder_recursive: bool = False,
    missing_only: bool = False,
    available_only: bool = False,
    not_found_only: bool = False,
    manual_untagged: bool = False,
    limit: int | None = None,
    offset: int = 0,
    sort_key: str = "name",
    sort_descending: bool = False,
) -> list[str]:
    where, args = _resource_index_where(
        roots=roots,
        root=root,
        search=search,
        game=game,
        file_type=file_type,
        tag=tag,
        tags_any=tags_any,
        folder=folder,
        folder_recursive=folder_recursive,
        missing_only=missing_only,
        available_only=available_only,
        not_found_only=not_found_only,
        manual_untagged=manual_untagged,
    )
    order_by = _resource_index_order_by(sort_key, sort_descending)
    limit_sql = ""
    query_args: tuple[object, ...] = tuple(args)
    if limit is not None:
        limit_sql = "LIMIT ? OFFSET ?"
        query_args = (*args, max(1, int(limit or 1)), max(0, int(offset or 0)))
    rows = conn.execute(
        f"""
        SELECT e.path_key
        FROM resource_index_entries e
        {where}
        ORDER BY {order_by}
        {limit_sql}
        """,
        query_args,
    ).fetchall()
    return [str(path_key or "") for (path_key,) in rows if str(path_key or "")]


def query_resource_index_path_metadata(
    conn,
    path_keys: list[str] | tuple[str, ...] | set[str] | frozenset[str],
) -> dict[str, dict[str, str]]:
    keys = []
    seen: set[str] = set()
    for value in list(path_keys or []):
        key = _normalized_path_text(value)
        if key and key not in seen:
            seen.add(key)
            keys.append(key)
    if not keys:
        return {}

    out: dict[str, dict[str, str]] = {}
    chunk_size = 800
    for start in range(0, len(keys), chunk_size):
        chunk = keys[start:start + chunk_size]
        placeholders = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"""
            SELECT path_key, path, game, file_type
            FROM resource_index_entries
            WHERE path_key IN ({placeholders})
            """,
            tuple(chunk),
        ).fetchall()
        for path_key, path, game, file_type in rows:
            key = str(path_key or "").replace("\\", "/").rstrip("/")
            if not key:
                continue
            out[key] = {
                "path_key": key,
                "path": str(path or ""),
                "game": str(game or "").strip().lower(),
                "file_type": str(file_type or "").strip().lower(),
            }
    return out


def query_resource_index_path_metadata_for_query(
    conn,
    *,
    roots: list[str | Path] | None = None,
    root: str | Path | None = None,
    search: str = "",
    game: str = "",
    file_type: str = "",
    tag: str = "",
    tags_any: list[str] | tuple[str, ...] | None = None,
    folder: str | Path | None = None,
    folder_recursive: bool = False,
    missing_only: bool = False,
    available_only: bool = False,
    not_found_only: bool = False,
    manual_untagged: bool = False,
    sort_key: str = "name",
    sort_descending: bool = False,
    ordered: bool = True,
) -> list[dict[str, str]]:
    where, args = _resource_index_where(
        roots=roots,
        root=root,
        search=search,
        game=game,
        file_type=file_type,
        tag=tag,
        tags_any=tags_any,
        folder=folder,
        folder_recursive=folder_recursive,
        missing_only=missing_only,
        available_only=available_only,
        not_found_only=not_found_only,
        manual_untagged=manual_untagged,
    )
    order_sql = f"ORDER BY {_resource_index_order_by(sort_key, sort_descending)}" if bool(ordered) else ""
    rows = conn.execute(
        f"""
        SELECT e.path_key, e.path, e.game, e.file_type
        FROM resource_index_entries e
        {where}
        {order_sql}
        """,
        tuple(args),
    ).fetchall()
    out: list[dict[str, str]] = []
    for path_key, path, game_value, file_type_value in rows:
        key = str(path_key or "").replace("\\", "/").rstrip("/")
        if not key:
            continue
        out.append({
            "path_key": key,
            "path": str(path or ""),
            "game": str(game_value or "").strip().lower(),
            "file_type": str(file_type_value or "").strip().lower(),
        })
    return out


def get_resource_index_item(conn, path: str | Path) -> dict | None:
    path_key = _normalized_path_text(path)
    if not path_key:
        return None
    row = conn.execute(
        """
        SELECT item_json
        FROM resource_index_entries
        WHERE path_key=?
        LIMIT 1
        """,
        (path_key,),
    ).fetchone()
    if not row:
        return None
    try:
        item = json.loads(row[0] or "{}")
    except Exception:
        return None
    return item if isinstance(item, dict) else None


def get_reusable_resource_index_items(conn, *, root: str | Path, recursive: bool = True) -> dict[str, dict]:
    root_path = Path(root)
    if not root_path.is_dir():
        return {}
    root_key = _folder_key(root_path)
    rows = conn.execute(
        """
        SELECT path, file_size, mtime_ns, item_json
        FROM resource_index_entries
        WHERE root_key=?
        """,
        (root_key,),
    ).fetchall()
    out: dict[str, dict] = {}
    for path_text, cached_size, cached_mtime_ns, item_json in rows:
        try:
            path = Path(str(path_text or ""))
            if not path.is_file():
                continue
            if not recursive:
                try:
                    if path.parent.resolve(strict=False) != root_path.resolve(strict=False):
                        continue
                except Exception:
                    continue
            stat = path.stat()
            if int(cached_size or 0) != int(stat.st_size):
                continue
            if int(cached_mtime_ns or 0) != int(stat.st_mtime_ns):
                continue
            item = json.loads(item_json or "{}")
            if not isinstance(item, dict):
                continue
            item["path"] = str(path.resolve(strict=False))
            item["file_name"] = path.name
            out[_normalized_path_text(path)] = item
        except Exception:
            continue
    return out


def get_resource_index_item_root(conn, path: str | Path) -> tuple[dict, str, bool] | None:
    path_key = _normalized_path_text(path)
    if not path_key:
        return None
    row = conn.execute(
        """
        SELECT e.item_json, e.root_path, r.recursive
        FROM resource_index_entries e
        LEFT JOIN resource_index_roots r ON r.root_key=e.root_key
        WHERE e.path_key=?
        LIMIT 1
        """,
        (path_key,),
    ).fetchone()
    if not row:
        return None
    item_json, root_path, recursive = row
    try:
        item = json.loads(item_json or "{}")
    except Exception:
        return None
    if not isinstance(item, dict):
        return None
    return item, str(root_path or ""), bool(recursive)


def _clean_user_tag_list(tags: list[str] | tuple[str, ...] | set[str]) -> list[str]:
    clean: list[str] = []
    for value in list(tags or []):
        tag = str(value or "").strip()
        if tag and tag not in clean:
            clean.append(tag)
    return clean


def _is_numeric_auto_tag_noise(tag: object) -> bool:
    return str(tag or "").strip().isdigit()


def get_resource_user_tags(conn, path: str | Path) -> list[str]:
    path_key = _normalized_path_text(path)
    if not path_key:
        return []
    rows = conn.execute(
        """
        SELECT tag
        FROM resource_user_tags
        WHERE path_key=?
        ORDER BY tag COLLATE NOCASE
        """,
        (path_key,),
    ).fetchall()
    return [str(tag or "") for (tag,) in rows if str(tag or "").strip()]


def get_resource_user_tags_for_paths(conn, paths: list[str | Path]) -> dict[str, list[str]]:
    keys_by_path: dict[str, str] = {}
    for path in paths:
        key = _normalized_path_text(path)
        if key:
            keys_by_path[key] = key
    keys = sorted(keys_by_path)
    if not keys:
        return {}
    out: dict[str, list[str]] = {key: [] for key in keys}
    chunk_size = 800
    for index in range(0, len(keys), chunk_size):
        chunk = keys[index:index + chunk_size]
        placeholders = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"""
            SELECT path_key, tag
            FROM resource_user_tags
            WHERE path_key IN ({placeholders})
            ORDER BY tag COLLATE NOCASE
            """,
            tuple(chunk),
        ).fetchall()
        for path_key, tag in rows:
            key = str(path_key or "")
            text = str(tag or "").strip()
            if key and text and text not in out.setdefault(key, []):
                out[key].append(text)
    return out


def set_resource_user_tags(conn, path: str | Path, tags: list[str]) -> list[str]:
    path_abs = str(Path(path).resolve(strict=False))
    path_key = _normalized_path_text(path_abs)
    if not path_key:
        return []
    clean = _clean_user_tag_list(tags)
    conn.execute("DELETE FROM resource_user_tags WHERE path_key=?", (path_key,))
    now = time.time()
    if clean:
        conn.executemany(
            """
            INSERT OR REPLACE INTO resource_user_tags(path_key, path, tag, updated_at)
            VALUES (?, ?, ?, ?)
            """,
            [(path_key, path_abs, tag, now) for tag in clean],
        )
    conn.commit()
    return clean


def add_resource_user_tag(conn, path: str | Path, tag: str) -> bool:
    text = str(tag or "").strip()
    path_abs = str(Path(path).resolve(strict=False))
    path_key = _normalized_path_text(path_abs)
    if not path_key or not text:
        return False
    conn.execute(
        """
        INSERT OR IGNORE INTO resource_user_tags(path_key, path, tag, updated_at)
        VALUES (?, ?, ?, ?)
        """,
        (path_key, path_abs, text, time.time()),
    )
    conn.commit()
    return True


def remove_resource_user_tag(conn, path: str | Path, tag: str) -> bool:
    text = str(tag or "").strip()
    path_key = _normalized_path_text(path)
    if not path_key or not text:
        return False
    cur = conn.execute(
        "DELETE FROM resource_user_tags WHERE path_key=? AND tag=?",
        (path_key, text),
    )
    conn.commit()
    return int(getattr(cur, "rowcount", 0) or 0) > 0


def rename_resource_user_tag(conn, old_tag: str, new_tag: str) -> None:
    old_text = str(old_tag or "").strip()
    new_text = str(new_tag or "").strip()
    if not old_text or not new_text or old_text == new_text:
        return
    rows = conn.execute(
        """
        SELECT path_key, path
        FROM resource_user_tags
        WHERE tag=?
        """,
        (old_text,),
    ).fetchall()
    now = time.time()
    for path_key, path_text in rows:
        conn.execute(
            """
            INSERT OR REPLACE INTO resource_user_tags(path_key, path, tag, updated_at)
            VALUES (?, ?, ?, ?)
            """,
            (str(path_key or ""), str(path_text or ""), new_text, now),
        )
    conn.execute("DELETE FROM resource_user_tags WHERE tag=?", (old_text,))
    conn.commit()


def delete_resource_user_tag(conn, tag: str) -> None:
    text = str(tag or "").strip()
    if not text:
        return
    conn.execute("DELETE FROM resource_user_tags WHERE tag=?", (text,))
    conn.commit()


def delete_resource_user_tags_for_paths(conn, paths: list[str | Path]) -> int:
    keys = sorted({_normalized_path_text(path) for path in paths if str(path or "").strip()})
    if not keys:
        return 0
    placeholders = ",".join("?" for _ in keys)
    cur = conn.execute(
        f"DELETE FROM resource_user_tags WHERE path_key IN ({placeholders})",
        tuple(keys),
    )
    conn.commit()
    return int(getattr(cur, "rowcount", 0) or 0)


def delete_resource_user_tags_for_folder(conn, folder: str | Path) -> int:
    folder_key = _normalized_path_text(folder)
    if not folder_key:
        return 0
    cur = conn.execute(
        "DELETE FROM resource_user_tags WHERE path_key=? OR path_key LIKE ?",
        (folder_key, folder_key + "/%"),
    )
    conn.commit()
    return int(getattr(cur, "rowcount", 0) or 0)


def rename_resource_user_tag_path(conn, old_path: str | Path, new_path: str | Path) -> int:
    old_key = _normalized_path_text(old_path)
    new_abs = str(Path(new_path).resolve(strict=False))
    new_key = _normalized_path_text(new_abs)
    if not old_key or not new_key or old_key == new_key:
        return 0
    cur = conn.execute(
        """
        UPDATE OR REPLACE resource_user_tags
        SET path_key=?, path=?, updated_at=?
        WHERE path_key=?
        """,
        (new_key, new_abs, time.time(), old_key),
    )
    conn.commit()
    return int(getattr(cur, "rowcount", 0) or 0)


def rename_resource_user_tag_folder(conn, old_folder: str | Path, new_folder: str | Path) -> int:
    old_dir = Path(old_folder).resolve(strict=False)
    new_dir = Path(new_folder).resolve(strict=False)
    old_key = _normalized_path_text(old_dir)
    new_key = _normalized_path_text(new_dir)
    if not old_key or not new_key or old_key == new_key:
        return 0
    rows = conn.execute(
        """
        SELECT path_key, path, tag
        FROM resource_user_tags
        WHERE path_key=? OR path_key LIKE ?
        ORDER BY path_key
        """,
        (old_key, old_key + "/%"),
    ).fetchall()
    if not rows:
        return 0
    new_rows: list[tuple[str, str, str, float]] = []
    old_keys: set[str] = set()
    now = time.time()
    for old_path_key, old_path_text, tag in rows:
        old_path_key = str(old_path_key or "")
        old_keys.add(old_path_key)
        old_path = Path(str(old_path_text or old_path_key))
        try:
            rel = old_path.resolve(strict=False).relative_to(old_dir)
        except Exception:
            rel_text = old_path_key[len(old_key):].lstrip("/")
            rel = Path(*rel_text.split("/")) if rel_text else Path()
        new_path = (new_dir / rel).resolve(strict=False)
        new_rows.append((_normalized_path_text(new_path), str(new_path), str(tag or ""), now))
    placeholders = ",".join("?" for _ in old_keys)
    conn.execute(f"DELETE FROM resource_user_tags WHERE path_key IN ({placeholders})", tuple(sorted(old_keys)))
    conn.executemany(
        """
        INSERT OR REPLACE INTO resource_user_tags(path_key, path, tag, updated_at)
        VALUES (?, ?, ?, ?)
        """,
        new_rows,
    )
    conn.commit()
    return len(new_rows)


def resource_user_tag_counts(conn, *, roots: list[str | Path] | None = None, root: str | Path | None = None) -> dict[str, int]:
    root_values = list(roots or [])
    if root:
        root_values.append(root)
    root_keys = sorted({_folder_key(value) for value in root_values if str(value or "").strip()})
    clauses = ["u.tag<>''"]
    args: list[object] = []
    if root_keys:
        clauses.append("e.root_key IN (" + ",".join("?" for _ in root_keys) + ")")
        args.extend(root_keys)
    where = "WHERE " + " AND ".join(clauses)
    rows = conn.execute(
        f"""
        SELECT u.tag, COUNT(DISTINCT u.path_key)
        FROM resource_user_tags u
        LEFT JOIN resource_index_entries e ON e.path_key=u.path_key
        {where}
        GROUP BY u.tag
        """,
        tuple(args),
    ).fetchall()
    return {str(tag or ""): int(count or 0) for tag, count in rows if str(tag or "").strip()}


def delete_resource_index_paths(conn, paths: list[str | Path]) -> int:
    keys = sorted({_normalized_path_text(path) for path in paths if str(path or "").strip()})
    if not keys:
        return 0
    placeholders = ",".join("?" for _ in keys)
    conn.execute(
        f"DELETE FROM resource_index_skipped_png WHERE path_key IN ({placeholders})",
        tuple(keys),
    )
    conn.execute(
        f"DELETE FROM resource_index_entry_tags WHERE path_key IN ({placeholders})",
        tuple(keys),
    )
    cur = conn.execute(
        f"DELETE FROM resource_index_entries WHERE path_key IN ({placeholders})",
        tuple(keys),
    )
    conn.commit()
    return int(getattr(cur, "rowcount", 0) or 0)


def delete_resource_index_folder(conn, folder: str | Path) -> int:
    folder_key = _normalized_path_text(folder)
    if not folder_key:
        return 0
    rows = conn.execute(
        """
        SELECT DISTINCT root_key
        FROM resource_index_entries
        WHERE path_key=? OR path_key LIKE ?
        """,
        (folder_key, folder_key + "/%"),
    ).fetchall()
    root_keys = [str(row[0] or "") for row in rows if str(row[0] or "")]
    conn.execute(
        """
        DELETE FROM resource_index_skipped_png
        WHERE path_key=? OR path_key LIKE ?
        """,
        (folder_key, folder_key + "/%"),
    )
    conn.execute(
        """
        DELETE FROM resource_index_entry_tags
        WHERE path_key IN (
            SELECT path_key FROM resource_index_entries
            WHERE path_key=? OR path_key LIKE ?
        )
        """,
        (folder_key, folder_key + "/%"),
    )
    cur = conn.execute(
        """
        DELETE FROM resource_index_entries
        WHERE path_key=? OR path_key LIKE ?
        """,
        (folder_key, folder_key + "/%"),
    )
    now = time.time()
    for root_key in root_keys:
        row = conn.execute(
            "SELECT COUNT(*) FROM resource_index_entries WHERE root_key=?",
            (root_key,),
        ).fetchone()
        count = int(row[0] or 0) if row else 0
        if count > 0:
            conn.execute(
                "UPDATE resource_index_roots SET entry_count=?, updated_at=? WHERE root_key=?",
                (count, now, root_key),
            )
        else:
            conn.execute("DELETE FROM resource_index_roots WHERE root_key=?", (root_key,))
    conn.commit()
    return int(getattr(cur, "rowcount", 0) or 0)


def rename_resource_index_folder(conn, old_folder: str | Path, new_folder: str | Path) -> int:
    old_dir = Path(old_folder).resolve(strict=False)
    new_dir = Path(new_folder).resolve(strict=False)
    old_key = _normalized_path_text(old_dir)
    new_key = _normalized_path_text(new_dir)
    if not old_key or not new_key or old_key == new_key:
        return 0

    rows = conn.execute(
        """
        SELECT *
        FROM resource_index_entries
        WHERE path_key=? OR path_key LIKE ?
        ORDER BY path_key
        """,
        (old_key, old_key + "/%"),
    ).fetchall()
    if not rows:
        root_row = conn.execute(
            "SELECT recursive, entry_count FROM resource_index_roots WHERE root_key=?",
            (old_key,),
        ).fetchone()
        if root_row:
            conn.execute(
                """
                INSERT OR REPLACE INTO resource_index_roots
                (root_key, root_path, recursive, version, entry_count, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (new_key, str(new_dir), int(root_row[0] or 1), RESOURCE_INDEX_VERSION, int(root_row[1] or 0), time.time()),
            )
            conn.execute("DELETE FROM resource_index_roots WHERE root_key=?", (old_key,))
            conn.commit()
        return 0

    columns = [str(item[0]) for item in conn.execute("SELECT * FROM resource_index_entries LIMIT 0").description]
    now = time.time()
    moved_rows = []
    tag_rows = []
    old_path_keys: list[str] = []
    touched_roots: set[str] = set()
    for row in rows:
        data = dict(zip(columns, row))
        old_path_key = str(data.get("path_key") or "")
        old_path_keys.append(old_path_key)
        old_path = Path(str(data.get("path") or old_path_key))
        try:
            rel = old_path.resolve(strict=False).relative_to(old_dir)
        except Exception:
            rel_text = old_path_key[len(old_key):].lstrip("/")
            rel = Path(*rel_text.split("/")) if rel_text else Path()
        new_path = (new_dir / rel).resolve(strict=False)
        new_path_key = _normalized_path_text(new_path)

        root_path = Path(str(data.get("root_path") or ""))
        try:
            root_rel = root_path.resolve(strict=False).relative_to(old_dir)
            new_root_path = (new_dir / root_rel).resolve(strict=False)
        except Exception:
            new_root_path = root_path.resolve(strict=False)
        new_root_key = _normalized_path_text(new_root_path)
        touched_roots.add(str(data.get("root_key") or ""))
        touched_roots.add(new_root_key)

        try:
            item = json.loads(str(data.get("item_json") or "{}"))
        except Exception:
            item = {}
        if isinstance(item, dict):
            item["path"] = str(new_path)
            item["file_name"] = new_path.name
        data.update({
            "path_key": new_path_key,
            "root_key": new_root_key,
            "root_path": str(new_root_path),
            "rel_path": _resource_index_rel_path(new_root_path, new_path),
            "folder_key": _normalized_path_text(new_path.parent),
            "path": str(new_path),
            "file_name": new_path.name,
            "item_json": json.dumps(item if isinstance(item, dict) else {}, ensure_ascii=False, separators=(",", ":")),
            "search_text": str(data.get("search_text") or "").replace(str(old_path), str(new_path)).replace(old_key, new_path_key),
            "updated_at": now,
        })
        moved_rows.append(tuple(data[column] for column in columns))

        tags = conn.execute(
            "SELECT tag, source FROM resource_index_entry_tags WHERE path_key=?",
            (old_path_key,),
        ).fetchall()
        for tag, source in tags:
            tag_rows.append((new_path_key, str(tag or ""), str(source or "manual")))

    placeholders = ",".join("?" for _ in old_path_keys)
    conn.execute(f"DELETE FROM resource_index_entry_tags WHERE path_key IN ({placeholders})", tuple(old_path_keys))
    conn.execute(f"DELETE FROM resource_index_entries WHERE path_key IN ({placeholders})", tuple(old_path_keys))
    conn.executemany(
        f"""
        INSERT OR REPLACE INTO resource_index_entries
        ({", ".join(columns)})
        VALUES ({", ".join("?" for _ in columns)})
        """,
        moved_rows,
    )
    if tag_rows:
        conn.executemany(
            """
            INSERT OR REPLACE INTO resource_index_entry_tags(path_key, tag, source)
            VALUES (?, ?, ?)
            """,
            tag_rows,
        )

    root_row = conn.execute(
        "SELECT recursive FROM resource_index_roots WHERE root_key=?",
        (old_key,),
    ).fetchone()
    if root_row:
        conn.execute(
            """
            INSERT OR REPLACE INTO resource_index_roots
            (root_key, root_path, recursive, version, entry_count, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (new_key, str(new_dir), int(root_row[0] or 1), RESOURCE_INDEX_VERSION, len(moved_rows), now),
        )
        conn.execute("DELETE FROM resource_index_roots WHERE root_key=?", (old_key,))

    for root_key in sorted(root for root in touched_roots if root):
        row = conn.execute(
            "SELECT COUNT(*) FROM resource_index_entries WHERE root_key=?",
            (root_key,),
        ).fetchone()
        count = int(row[0] or 0) if row else 0
        if count > 0:
            conn.execute(
                "UPDATE resource_index_roots SET entry_count=?, updated_at=? WHERE root_key=?",
                (count, now, root_key),
            )
        else:
            conn.execute("DELETE FROM resource_index_roots WHERE root_key=?", (root_key,))
    conn.commit()
    return len(moved_rows)


def query_resource_index_page(
    conn,
    *,
    roots: list[str | Path] | None = None,
    root: str | Path | None = None,
    search: str = "",
    game: str = "",
    file_type: str = "",
    tag: str = "",
    tags_any: list[str] | tuple[str, ...] | None = None,
    folder: str | Path | None = None,
    folder_recursive: bool = False,
    missing_only: bool = False,
    available_only: bool = False,
    not_found_only: bool = False,
    manual_untagged: bool = False,
    limit: int = 500,
    offset: int = 0,
    include_total: bool = True,
    sort_key: str = "name",
    sort_descending: bool = False,
) -> dict[str, object]:
    limit_value = max(1, min(5000, int(limit or 500)))
    offset_value = max(0, int(offset or 0))
    total = None
    if include_total:
        total = count_resource_index(
            conn,
            roots=roots,
            root=root,
            search=search,
            game=game,
            file_type=file_type,
            tag=tag,
            tags_any=tags_any,
            folder=folder,
            folder_recursive=folder_recursive,
            missing_only=missing_only,
            available_only=available_only,
            not_found_only=not_found_only,
            manual_untagged=manual_untagged,
        )
    items = query_resource_index(
        conn,
        roots=roots,
        root=root,
        search=search,
        game=game,
        file_type=file_type,
        tag=tag,
        tags_any=tags_any,
        folder=folder,
        folder_recursive=folder_recursive,
        missing_only=missing_only,
        available_only=available_only,
        not_found_only=not_found_only,
        manual_untagged=manual_untagged,
        limit=limit_value,
        offset=offset_value,
        sort_key=sort_key,
        sort_descending=sort_descending,
    )
    out: dict[str, object] = {"limit": limit_value, "offset": offset_value, "items": items}
    if total is not None:
        out["total"] = total
    return out


def resource_index_tag_counts(
    conn,
    *,
    roots: list[str | Path] | None = None,
    root: str | Path | None = None,
    file_type: str = "",
    source: str = "",
) -> dict[str, int]:
    source_text = str(source or "").strip()
    if source_text in {"manual", "user"}:
        if file_type:
            root_values = list(roots or [])
            if root:
                root_values.append(root)
            root_keys = sorted({_folder_key(value) for value in root_values if str(value or "").strip()})
            clauses = ["u.tag<>''"]
            args: list[object] = []
            if root_keys:
                clauses.append("e.root_key IN (" + ",".join("?" for _ in root_keys) + ")")
                args.extend(root_keys)
            clauses.append("e.file_type=?")
            args.append(str(file_type).strip().lower())
            where = "WHERE " + " AND ".join(clauses)
            rows = conn.execute(
                f"""
                SELECT u.tag, COUNT(DISTINCT u.path_key)
                FROM resource_user_tags u
                JOIN resource_index_entries e ON e.path_key=u.path_key
                {where}
                GROUP BY u.tag
                """,
                tuple(args),
            ).fetchall()
            return {str(tag or ""): int(count or 0) for tag, count in rows if str(tag or "").strip()}
        return resource_user_tag_counts(conn, roots=roots, root=root)

    where, args = _resource_index_where(roots=roots, root=root, file_type=file_type)
    if source_text:
        where = f"{where} AND t.source=?" if where else "WHERE t.source=?"
        args.append(source_text)
    elif source_text == "":
        where = f"{where} AND t.source='auto'" if where else "WHERE t.source='auto'"
    where = f"{where} AND t.tag<>''" if where else "WHERE t.tag<>''"
    rows = conn.execute(
        f"""
        SELECT t.tag, COUNT(DISTINCT e.path_key)
        FROM resource_index_entries e
        JOIN resource_index_entry_tags t ON t.path_key=e.path_key
        {where}
        GROUP BY t.tag
        """,
        tuple(args),
    ).fetchall()
    counts = {
        str(tag or ""): int(count or 0)
        for tag, count in rows
        if str(tag or "").strip() and not _is_numeric_auto_tag_noise(tag)
    }
    if not source_text:
        for tag, count in resource_user_tag_counts(conn, roots=roots, root=root).items():
            counts[tag] = counts.get(tag, 0) + int(count or 0)
    return counts


def resource_index_tagged_count(
    conn,
    *,
    roots: list[str | Path] | None = None,
    root: str | Path | None = None,
    source: str = "",
) -> int:
    source_text = str(source or "").strip()
    if source_text in {"manual", "user"}:
        root_values = list(roots or [])
        if root:
            root_values.append(root)
        root_keys = sorted({_folder_key(value) for value in root_values if str(value or "").strip()})
        clauses = []
        args: list[object] = []
        if root_keys:
            clauses.append("e.root_key IN (" + ",".join("?" for _ in root_keys) + ")")
            args.extend(root_keys)
        where = "WHERE " + " AND ".join(clauses) if clauses else ""
        row = conn.execute(
            f"""
            SELECT COUNT(DISTINCT u.path_key)
            FROM resource_user_tags u
            LEFT JOIN resource_index_entries e ON e.path_key=u.path_key
            {where}
            """,
            tuple(args),
        ).fetchone()
        return int(row[0] or 0) if row else 0
    where, args = _resource_index_where(roots=roots, root=root)
    if source_text:
        source_clause = " AND t.source=?"
        exists_clause = """
            EXISTS (
                SELECT 1 FROM resource_index_entry_tags t
                WHERE t.path_key=e.path_key__SOURCE_CLAUSE__
            )
        """.replace("__SOURCE_CLAUSE__", source_clause)
    else:
        exists_clause = """
            (
                EXISTS (
                    SELECT 1 FROM resource_index_entry_tags t
                    WHERE t.path_key=e.path_key AND t.source='auto'
                )
                OR EXISTS (
                    SELECT 1 FROM resource_user_tags u
                    WHERE u.path_key=e.path_key
                )
            )
        """
    if source_text:
        args.append(source_text)
    where = f"{where} AND {exists_clause}" if where else f"WHERE {exists_clause}"
    row = conn.execute(
        f"SELECT COUNT(*) FROM resource_index_entries e {where}",
        tuple(args),
    ).fetchone()
    return int(row[0] or 0) if row else 0


def rename_resource_index_manual_tag(conn, old_tag: str, new_tag: str) -> None:
    old_text = str(old_tag or "").strip()
    new_text = str(new_tag or "").strip()
    if not old_text or not new_text or old_text == new_text:
        return
    rename_resource_user_tag(conn, old_text, new_text)


def delete_resource_index_manual_tag(conn, tag: str) -> None:
    text = str(tag or "").strip()
    if not text:
        return
    delete_resource_user_tag(conn, text)


def delete_resource_index_tag(conn, tag: str) -> None:
    text = str(tag or "").strip()
    if not text:
        return
    conn.execute(
        "DELETE FROM resource_index_entry_tags WHERE tag=?",
        (text,),
    )
    conn.commit()


def reset_resource_index(conn, *, root: str | Path | None = None) -> None:
    if root:
        root_key = _folder_key(root)
        conn.execute("DELETE FROM resource_index_entries WHERE root_key=?", (root_key,))
        conn.execute("DELETE FROM resource_index_roots WHERE root_key=?", (root_key,))
        conn.execute("DELETE FROM resource_index_skipped_png WHERE root_key=?", (root_key,))
    else:
        conn.execute("DELETE FROM resource_index_entries")
        conn.execute("DELETE FROM resource_index_roots")
        conn.execute("DELETE FROM resource_index_skipped_png")
    conn.execute(
        """
        DELETE FROM resource_index_entry_tags
        WHERE path_key NOT IN (SELECT path_key FROM resource_index_entries)
        """
    )
    conn.commit()


def refresh_resource_index_root_count(conn, *, root: str | Path) -> int:
    root_key = _folder_key(root)
    row = conn.execute(
        "SELECT COUNT(*) FROM resource_index_entries WHERE root_key=?",
        (root_key,),
    ).fetchone()
    count = int(row[0] or 0) if row else 0
    conn.execute(
        """
        UPDATE resource_index_roots
        SET entry_count=?, updated_at=?
        WHERE root_key=?
        """,
        (count, time.time(), root_key),
    )
    conn.commit()
    return count


def write_scan_report_manifest(
    folder: str | Path,
    *,
    options_key: str,
    signature: str,
    item_count: int,
    index_count: int | None = None,
    cached: bool = True,
) -> None:
    path = scan_manifest_path(folder)
    if path is None:
        return
    payload = {}
    if path.is_file():
        try:
            payload = json.loads(path.read_text(encoding="utf-8") or "{}")
        except Exception:
            payload = {}
    payload["scan_report"] = {
        "version": RESOURCE_SCAN_REPORT_VERSION,
        "options_key": str(options_key),
        "signature": str(signature),
        "item_count": int(item_count or 0),
        "index_count": int(index_count if index_count is not None else item_count or 0),
        "cached": bool(cached),
        "updated_at": time.time(),
    }
    try:
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def get_resource_index_manifest(folder: str | Path) -> dict:
    path = scan_manifest_path(folder)
    if path is None or not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8") or "{}")
    except Exception:
        return {}
    index_manifest = payload.get("resource_index") if isinstance(payload, dict) else None
    return dict(index_manifest or {}) if isinstance(index_manifest, dict) else {}


def write_resource_index_manifest(
    folder: str | Path,
    *,
    recursive: bool,
    signature: str,
    index_count: int,
) -> None:
    path = scan_manifest_path(folder)
    if path is None:
        return
    payload = {}
    if path.is_file():
        try:
            payload = json.loads(path.read_text(encoding="utf-8") or "{}")
        except Exception:
            payload = {}
    payload["resource_index"] = {
        "version": RESOURCE_INDEX_VERSION,
        "folder": str(Path(folder).resolve(strict=False)) if folder else "",
        "recursive": bool(recursive),
        "signature": str(signature),
        "index_count": int(index_count or 0),
        "updated_at": time.time(),
    }
    try:
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def mark_resource_index_manifest_dirty(folder: str | Path, *, reason: str = "incremental") -> None:
    path = scan_manifest_path(folder)
    if path is None:
        return
    payload = {}
    if path.is_file():
        try:
            payload = json.loads(path.read_text(encoding="utf-8") or "{}")
        except Exception:
            payload = {}
    manifest = payload.get("resource_index") if isinstance(payload, dict) else None
    if not isinstance(manifest, dict):
        manifest = {}
    manifest["dirty"] = True
    manifest["dirty_reason"] = str(reason or "incremental")
    manifest["updated_at"] = time.time()
    payload["resource_index"] = manifest
    try:
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def resource_index_manifest_is_fresh(folder: str | Path, *, recursive: bool = True) -> bool:
    manifest = get_resource_index_manifest(folder)
    if not manifest:
        return False
    if bool(manifest.get("dirty", False)):
        return False
    if int(manifest.get("version", 0) or 0) != RESOURCE_INDEX_VERSION:
        return False
    if bool(manifest.get("recursive", True)) != bool(recursive):
        return False
    if int(manifest.get("index_count", 0) or 0) <= 0:
        return False
    return str(manifest.get("signature", "") or "") == resource_index_signature(folder, recursive=bool(recursive))


def refresh_resource_index_manifest(folder: str | Path, *, recursive: bool | None = None, conn=None) -> bool:
    """Recompute the on-disk signature + index count and write a clean manifest.

    Used after precise in-app file operations: the index rows were already
    updated precisely, so we only need to re-stamp the manifest so the next
    folder-open is a genuine clean hit (signature matches disk) instead of
    triggering a parse-heavy full diff.  Stat-only tree walk, no card parsing.

    When ``recursive`` is None it is taken from the existing manifest (default
    True), so callers that only know the root path do not need to track it.
    Returns True on success.
    """
    if not folder:
        return False
    if recursive is None:
        try:
            existing = get_resource_index_manifest(folder)
        except Exception:
            existing = {}
        recursive = bool(existing.get("recursive", True)) if existing else True
    try:
        signature = resource_index_signature(folder, recursive=bool(recursive))
    except Exception:
        return False
    if not signature:
        return False
    index_count = 0
    if conn is not None:
        try:
            index_count = int(count_resource_index(conn, root=folder) or 0)
        except Exception:
            index_count = 0
    try:
        write_resource_index_manifest(
            folder,
            recursive=bool(recursive),
            signature=signature,
            index_count=index_count,
        )
        return True
    except Exception:
        return False


def get_thumbnail_prewarm_manifest(folder: str | Path, *, cache_base: str | Path | None = None) -> dict:
    path = thumbnail_prewarm_manifest_path(folder, cache_base=cache_base)
    if path is None or not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8") or "{}")
    except Exception:
        return {}
    return dict(payload or {}) if isinstance(payload, dict) else {}


def write_thumbnail_prewarm_manifest(
    folder: str | Path,
    *,
    recursive: bool = True,
    signature: str,
    index_count: int,
    thumb_base_height: int,
    cache_base: str | Path | None = None,
) -> None:
    path = thumbnail_prewarm_manifest_path(folder, cache_base=cache_base)
    if path is None:
        return
    payload = {
        "version": RESOURCE_INDEX_VERSION,
        "folder": str(Path(folder).resolve(strict=False)) if folder else "",
        "recursive": bool(recursive),
        "signature": str(signature or ""),
        "index_count": int(index_count or 0),
        "thumb_base_height": int(thumb_base_height or 0),
        "updated_at": time.time(),
    }
    try:
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def thumbnail_prewarm_manifest_is_fresh(
    folder: str | Path,
    *,
    recursive: bool = True,
    signature: str,
    index_count: int,
    thumb_base_height: int,
    cache_base: str | Path | None = None,
) -> bool:
    manifest = get_thumbnail_prewarm_manifest(folder, cache_base=cache_base)
    if not manifest:
        return False
    if int(manifest.get("version", 0) or 0) != RESOURCE_INDEX_VERSION:
        return False
    if bool(manifest.get("recursive", True)) != bool(recursive):
        return False
    if str(manifest.get("signature", "") or "") != str(signature or ""):
        return False
    if int(manifest.get("index_count", 0) or 0) != int(index_count or 0):
        return False
    return int(manifest.get("thumb_base_height", 0) or 0) == int(thumb_base_height or 0)


def report_snapshot_signature(report, folder: str | Path = "", progress_callback=None) -> str:
    items = list(getattr(report, "items", []) or [])
    root: Path | None = None
    if folder:
        try:
            root = Path(folder).resolve(strict=False)
        except Exception:
            root = None
    total = len(items)
    rows = []
    for index, item in enumerate(items, 1):
        if progress_callback and (index == 1 or index % 100 == 0 or index == total):
            try:
                path_text = str(getattr(item, "path", "") or "")
                if progress_callback(index, max(total, 1), path_text or tr("report.report_snapshot_signature.text_a53797e15f")) is False:
                    return ""
            except Exception:
                pass
        rows.append(_item_signature_row(item, root))
    rows.sort()
    raw = "\n".join([
        f"version={RESOURCE_BROWSER_SNAPSHOT_VERSION}",
        f"folder={_folder_key(folder)}",
        f"count={len(rows)}",
        *rows,
    ])
    return sha1(raw.encode("utf-8", errors="ignore")).hexdigest()


def get_browser_snapshot(conn, folder: str | Path, signature: str) -> dict | None:
    row = conn.execute(
        """
        SELECT entries_json, category_counts_json, folder_paths_json, folder_counts_json
        FROM resource_browser_snapshot
        WHERE folder_key=? AND signature=? AND version=?
        """,
        (_folder_key(folder), str(signature), RESOURCE_BROWSER_SNAPSHOT_VERSION),
    ).fetchone()
    if not row:
        return None
    try:
        entries_json, category_counts_json, folder_paths_json, folder_counts_json = row
        return {
            "entries": json.loads(entries_json or "[]"),
            "category_counts": json.loads(category_counts_json or "{}"),
            "folder_paths_by_key": json.loads(folder_paths_json or "{}"),
            "folder_counts_by_key": json.loads(folder_counts_json or "{}"),
        }
    except Exception:
        return None


def put_browser_snapshot(
    conn,
    folder: str | Path,
    signature: str,
    *,
    entries: list[dict],
    category_counts: dict,
    folder_paths_by_key: dict,
    folder_counts_by_key: dict,
) -> None:
    conn.execute(
        """
        INSERT OR REPLACE INTO resource_browser_snapshot
        (
            folder_key,
            signature,
            version,
            entries_json,
            category_counts_json,
            folder_paths_json,
            folder_counts_json,
            updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            _folder_key(folder),
            str(signature),
            RESOURCE_BROWSER_SNAPSHOT_VERSION,
            json.dumps(entries, ensure_ascii=False, separators=(",", ":")),
            json.dumps(category_counts, ensure_ascii=False, separators=(",", ":")),
            json.dumps({str(k): str(v) for k, v in folder_paths_by_key.items()}, ensure_ascii=False, separators=(",", ":")),
            json.dumps(folder_counts_by_key, ensure_ascii=False, separators=(",", ":")),
            time.time(),
        ),
    )
    conn.commit()


def write_scan_manifest(folder: str | Path, signature: str, *, entry_count: int) -> None:
    path = scan_manifest_path(folder)
    if path is None:
        return
    payload = {}
    if path.is_file():
        try:
            payload = json.loads(path.read_text(encoding="utf-8") or "{}")
        except Exception:
            payload = {}
    payload.update({
        "version": RESOURCE_BROWSER_SNAPSHOT_VERSION,
        "folder": str(Path(folder).resolve(strict=False)) if folder else "",
        "signature": str(signature),
        "entry_count": int(entry_count or 0),
        "updated_at": time.time(),
        "cache": {
            "database": "resource_browser_cache.sqlite3",
            "thumbnails": "thumbnails",
        },
    })
    try:
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass
