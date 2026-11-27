from __future__ import annotations


from app.i18n import tr

import html
import json
import re
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Callable, Iterable, Optional

from .zipmod_cache import default_cache_path

REMOTE_SCHEMA = """
CREATE TABLE IF NOT EXISTS zipmod_remote_sources (
    source_key TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    root_url TEXT NOT NULL,
    source_type TEXT NOT NULL DEFAULT 'sideloader',
    enabled INTEGER NOT NULL DEFAULT 1,
    last_scan_started_at REAL NOT NULL DEFAULT 0,
    last_scan_finished_at REAL NOT NULL DEFAULT 0,
    last_status TEXT NOT NULL DEFAULT '',
    last_error TEXT NOT NULL DEFAULT '',
    metadata TEXT NOT NULL DEFAULT '{}',
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_zipmod_remote_sources_enabled ON zipmod_remote_sources(enabled);

CREATE TABLE IF NOT EXISTS zipmod_remote_links (
    source_key TEXT NOT NULL,
    url TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    relative_path TEXT NOT NULL DEFAULT '',
    directory_url TEXT NOT NULL DEFAULT '',
    size_text TEXT NOT NULL DEFAULT '',
    size_bytes INTEGER NOT NULL DEFAULT 0,
    upload_time_text TEXT NOT NULL DEFAULT '',
    file_ext TEXT NOT NULL DEFAULT '',
    file_type TEXT NOT NULL DEFAULT '',
    is_invalid INTEGER NOT NULL DEFAULT 0,
    first_seen_at REAL NOT NULL,
    last_seen_at REAL NOT NULL,
    payload TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY(source_key, url)
);
CREATE INDEX IF NOT EXISTS idx_zipmod_remote_links_source ON zipmod_remote_links(source_key);
CREATE INDEX IF NOT EXISTS idx_zipmod_remote_links_name ON zipmod_remote_links(name);
CREATE INDEX IF NOT EXISTS idx_zipmod_remote_links_ext ON zipmod_remote_links(file_ext);
"""

ZIPMOD_REMOTE_EXTS = {".zipmod", ".zip", ".zipmodzip", ".zi_mod", ".zi_"}


@dataclass
class ZipmodRemoteSource:
    source_key: str
    name: str
    root_url: str
    source_type: str = "sideloader"
    enabled: bool = True
    last_scan_started_at: float = 0.0
    last_scan_finished_at: float = 0.0
    last_status: str = ""
    last_error: str = ""
    metadata: dict[str, object] = field(default_factory=dict)
    updated_at: float = 0.0

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass
class ZipmodRemoteLink:
    source_key: str
    url: str
    name: str = ""
    display_name: str = ""
    description: str = ""
    relative_path: str = ""
    directory_url: str = ""
    size_text: str = ""
    size_bytes: int = 0
    upload_time_text: str = ""
    file_ext: str = ""
    file_type: str = ""
    is_invalid: bool = False
    first_seen_at: float = 0.0
    last_seen_at: float = 0.0
    payload: dict[str, object] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass
class SideloaderDirectoryEntry:
    url: str
    name: str
    is_directory: bool = False
    size_text: str = ""
    size_bytes: int = 0
    upload_time_text: str = ""
    description: str = ""


@dataclass
class ZipmodRemoteScrapeResult:
    source_key: str
    root_url: str
    visited_pages: int = 0
    discovered_links: int = 0
    stored_links: int = 0
    skipped_links: int = 0
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    cancelled: bool = False


class _AutoIndexParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows: list[list[dict[str, object]]] = []
        self._in_tr = False
        self._current_row: list[dict[str, object]] = []
        self._current_cell: dict[str, object] | None = None
        self._current_link: dict[str, str] | None = None

    def handle_starttag(self, tag: str, attrs):
        tag = tag.lower()
        attrs_dict = {str(k).lower(): str(v or "") for k, v in attrs}
        if tag == "tr":
            self._in_tr = True
            self._current_row = []
        elif self._in_tr and tag in {"td", "th"}:
            self._current_cell = {"class": attrs_dict.get("class", ""), "text": "", "href": ""}
        elif self._current_cell is not None and tag == "a":
            self._current_link = {"href": attrs_dict.get("href", ""), "text": ""}

    def handle_endtag(self, tag: str):
        tag = tag.lower()
        if tag == "a" and self._current_link is not None:
            if self._current_cell is not None:
                if not self._current_cell.get("href"):
                    self._current_cell["href"] = self._current_link.get("href", "")
                if self._current_link.get("text"):
                    text = str(self._current_cell.get("text") or "")
                    self._current_cell["text"] = (text + self._current_link["text"]).strip()
            self._current_link = None
        elif tag in {"td", "th"} and self._current_cell is not None:
            self._current_row.append(self._current_cell)
            self._current_cell = None
        elif tag == "tr" and self._in_tr:
            if self._current_row:
                self.rows.append(self._current_row)
            self._current_row = []
            self._in_tr = False

    def handle_data(self, data: str):
        text = str(data or "")
        if self._current_link is not None:
            self._current_link["text"] = (self._current_link.get("text", "") + text).strip()
        elif self._current_cell is not None:
            current = str(self._current_cell.get("text") or "")
            self._current_cell["text"] = (current + text).strip()


def _connect_remote(cache_path: str | Path | None = None):
    path = Path(cache_path) if cache_path else default_cache_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=5)
    conn.execute("PRAGMA busy_timeout=5000")
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
    except Exception:
        pass
    conn.executescript(REMOTE_SCHEMA)
    return conn


def _source_key_from_url(url: str) -> str:
    parsed = urllib.parse.urlparse(str(url or "").strip())
    host = parsed.netloc or "remote"
    path = parsed.path.strip("/").replace("/", "_")
    raw = f"{host}_{path}" if path else host
    key = re.sub(r"[^a-zA-Z0-9_.-]+", "_", raw).strip("._-").lower()
    return key or "remote"


def _normalize_root_url(url: str) -> str:
    text = str(url or "").strip()
    if not text:
        return ""
    parsed = urllib.parse.urlparse(text)
    if not parsed.scheme:
        text = "https://" + text
    if not text.endswith("/"):
        text += "/"
    return text


def _json_dict(value: object) -> str:
    if isinstance(value, dict):
        data = value
    else:
        data = {}
    return json.dumps(data, ensure_ascii=False, sort_keys=True)


def _parse_json_dict(value: object) -> dict[str, object]:
    try:
        data = json.loads(str(value or "{}"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def upsert_zipmod_remote_source(
    *,
    root_url: str,
    source_key: str = "",
    name: str = "",
    source_type: str = "sideloader",
    enabled: bool = True,
    metadata: dict[str, object] | None = None,
    cache_path: str | Path | None = None,
) -> ZipmodRemoteSource:
    root = _normalize_root_url(root_url)
    if not root:
        raise ValueError("root_url is required")
    key = str(source_key or "").strip() or _source_key_from_url(root)
    now = time.time()
    source = ZipmodRemoteSource(
        source_key=key,
        name=str(name or key).strip(),
        root_url=root,
        source_type=str(source_type or "sideloader").strip().lower(),
        enabled=bool(enabled),
        metadata=dict(metadata or {}),
        updated_at=now,
    )
    conn = _connect_remote(cache_path)
    try:
        old = conn.execute(
            "SELECT last_scan_started_at, last_scan_finished_at, last_status, last_error FROM zipmod_remote_sources WHERE source_key=?",
            (key,),
        ).fetchone()
        if old:
            source.last_scan_started_at = float(old[0] or 0)
            source.last_scan_finished_at = float(old[1] or 0)
            source.last_status = str(old[2] or "")
            source.last_error = str(old[3] or "")
        conn.execute(
            """
            INSERT OR REPLACE INTO zipmod_remote_sources(
                source_key, name, root_url, source_type, enabled,
                last_scan_started_at, last_scan_finished_at, last_status, last_error,
                metadata, updated_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                source.source_key,
                source.name,
                source.root_url,
                source.source_type,
                1 if source.enabled else 0,
                source.last_scan_started_at,
                source.last_scan_finished_at,
                source.last_status,
                source.last_error,
                _json_dict(source.metadata),
                source.updated_at,
            ),
        )
        conn.commit()
        return source
    finally:
        conn.close()


def list_zipmod_remote_sources(
    *,
    enabled_only: bool = False,
    cache_path: str | Path | None = None,
) -> list[ZipmodRemoteSource]:
    conn = _connect_remote(cache_path)
    try:
        sql = """
            SELECT source_key, name, root_url, source_type, enabled,
                   last_scan_started_at, last_scan_finished_at, last_status, last_error,
                   metadata, updated_at
            FROM zipmod_remote_sources
        """
        params: tuple = ()
        if enabled_only:
            sql += " WHERE enabled=1"
        sql += " ORDER BY name, source_key"
        rows = conn.execute(sql, params).fetchall()
        return [
            ZipmodRemoteSource(
                source_key=str(row[0] or ""),
                name=str(row[1] or ""),
                root_url=str(row[2] or ""),
                source_type=str(row[3] or ""),
                enabled=bool(row[4]),
                last_scan_started_at=float(row[5] or 0),
                last_scan_finished_at=float(row[6] or 0),
                last_status=str(row[7] or ""),
                last_error=str(row[8] or ""),
                metadata=_parse_json_dict(row[9]),
                updated_at=float(row[10] or 0),
            )
            for row in rows
        ]
    finally:
        conn.close()


def parse_size_text(value: str) -> int:
    text = html.unescape(str(value or "")).replace("\xa0", " ").strip()
    if not text or text in {"-", "--"}:
        return 0
    match = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*([kmgtp]?)(?:i?b?)?\s*$", text, re.IGNORECASE)
    if not match:
        return 0
    number = float(match.group(1))
    unit = match.group(2).lower()
    multipliers = {"": 1, "k": 1024, "m": 1024**2, "g": 1024**3, "t": 1024**4, "p": 1024**5}
    return int(number * multipliers.get(unit, 1))


def _cell_by_class(row: list[dict[str, object]], class_name: str) -> dict[str, object] | None:
    wanted = class_name.lower()
    for cell in row:
        classes = str(cell.get("class") or "").lower().split()
        if wanted in classes:
            return cell
    return None


def _row_to_entry(base_url: str, row: list[dict[str, object]]) -> SideloaderDirectoryEntry | None:
    name_cell = _cell_by_class(row, "indexcolname") or (row[0] if row else None)
    if not name_cell:
        return None
    href = str(name_cell.get("href") or "").strip()
    text = html.unescape(str(name_cell.get("text") or "")).strip()
    if not href:
        return None
    if href.startswith("?"):
        return None
    if text.lower() == "parent directory" or href in {"../", "/"}:
        return None
    url = urllib.parse.urljoin(base_url, href)
    name = urllib.parse.unquote(text or href.rsplit("/", 1)[-1])
    size_cell = _cell_by_class(row, "indexcolsize")
    time_cell = _cell_by_class(row, "indexcollastmod")
    desc_cell = _cell_by_class(row, "indexcoldesc")
    size_text = html.unescape(str(size_cell.get("text") or "")).strip() if size_cell else ""
    upload_time = html.unescape(str(time_cell.get("text") or "")).strip() if time_cell else ""
    description = html.unescape(str(desc_cell.get("text") or "")).strip() if desc_cell else ""
    parsed = urllib.parse.urlparse(url)
    is_directory = href.endswith("/") or parsed.path.endswith("/")
    return SideloaderDirectoryEntry(
        url=url,
        name=name.rstrip("/") if is_directory else name,
        is_directory=is_directory,
        size_text=size_text,
        size_bytes=parse_size_text(size_text),
        upload_time_text=upload_time,
        description=description,
    )


def parse_sideloader_autoindex(html_text: str, base_url: str) -> list[SideloaderDirectoryEntry]:
    parser = _AutoIndexParser()
    parser.feed(str(html_text or ""))
    entries: list[SideloaderDirectoryEntry] = []
    seen: set[str] = set()
    for row in parser.rows:
        entry = _row_to_entry(base_url, row)
        if entry is None:
            continue
        if entry.url in seen:
            continue
        seen.add(entry.url)
        entries.append(entry)
    return entries


def _is_zipmod_link(entry: SideloaderDirectoryEntry) -> bool:
    if entry.is_directory:
        return False
    suffix = Path(urllib.parse.urlparse(entry.url).path).suffix.lower()
    if suffix in ZIPMOD_REMOTE_EXTS:
        return True
    return any(urllib.parse.urlparse(entry.url).path.lower().endswith(ext) for ext in ZIPMOD_REMOTE_EXTS)


def _relative_url_path(root_url: str, link_url: str) -> str:
    root_path = urllib.parse.urlparse(root_url).path
    link_path = urllib.parse.urlparse(link_url).path
    try:
        rel = urllib.parse.unquote(link_path)
        base = urllib.parse.unquote(root_path)
        if rel.startswith(base):
            rel = rel[len(base):]
        return rel.strip("/")
    except Exception:
        return urllib.parse.unquote(link_path.rsplit("/", 1)[-1])


def _entry_to_link(source_key: str, root_url: str, directory_url: str, entry: SideloaderDirectoryEntry, now: float) -> ZipmodRemoteLink:
    parsed_path = urllib.parse.urlparse(entry.url).path
    file_name = urllib.parse.unquote(Path(parsed_path).name) or entry.name
    file_ext = Path(file_name).suffix.lower()
    return ZipmodRemoteLink(
        source_key=source_key,
        url=entry.url,
        name=file_name,
        display_name=entry.name or file_name,
        description=entry.description,
        relative_path=_relative_url_path(root_url, entry.url),
        directory_url=directory_url,
        size_text=entry.size_text,
        size_bytes=entry.size_bytes,
        upload_time_text=entry.upload_time_text,
        file_ext=file_ext,
        file_type="zipmod" if _is_zipmod_link(entry) else "file",
        first_seen_at=now,
        last_seen_at=now,
        payload={},
    )


def upsert_zipmod_remote_links(
    links: Iterable[ZipmodRemoteLink],
    *,
    cache_path: str | Path | None = None,
) -> int:
    rows = list(links or [])
    if not rows:
        return 0
    conn = _connect_remote(cache_path)
    try:
        stored = 0
        for link in rows:
            old = conn.execute(
                "SELECT first_seen_at FROM zipmod_remote_links WHERE source_key=? AND url=?",
                (link.source_key, link.url),
            ).fetchone()
            first_seen = float(old[0] or 0) if old else float(link.first_seen_at or time.time())
            conn.execute(
                """
                INSERT OR REPLACE INTO zipmod_remote_links(
                    source_key, url, name, display_name, description, relative_path, directory_url,
                    size_text, size_bytes, upload_time_text, file_ext, file_type, is_invalid,
                    first_seen_at, last_seen_at, payload
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    link.source_key,
                    link.url,
                    link.name,
                    link.display_name,
                    link.description,
                    link.relative_path,
                    link.directory_url,
                    link.size_text,
                    int(link.size_bytes or 0),
                    link.upload_time_text,
                    link.file_ext,
                    link.file_type,
                    1 if link.is_invalid else 0,
                    first_seen,
                    float(link.last_seen_at or time.time()),
                    _json_dict(link.payload),
                ),
            )
            stored += 1
        conn.commit()
        return stored
    finally:
        conn.close()


def query_zipmod_remote_links(
    *,
    source_key: str = "",
    keyword: str = "",
    file_type: str = "zipmod",
    limit: int = 500,
    cache_path: str | Path | None = None,
) -> list[ZipmodRemoteLink]:
    conn = _connect_remote(cache_path)
    try:
        where = ["is_invalid=0"]
        params: list[object] = []
        if source_key:
            where.append("source_key=?")
            params.append(source_key)
        if file_type:
            where.append("file_type=?")
            params.append(file_type)
        if keyword:
            needle = f"%{keyword}%"
            where.append("(name LIKE ? OR display_name LIKE ? OR relative_path LIKE ? OR description LIKE ?)")
            params.extend([needle, needle, needle, needle])
        sql = """
            SELECT source_key, url, name, display_name, description, relative_path, directory_url,
                   size_text, size_bytes, upload_time_text, file_ext, file_type, is_invalid,
                   first_seen_at, last_seen_at, payload
            FROM zipmod_remote_links
        """
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY last_seen_at DESC, name LIMIT ?"
        params.append(max(1, int(limit or 500)))
        rows = conn.execute(sql, tuple(params)).fetchall()
        return [
            ZipmodRemoteLink(
                source_key=str(row[0] or ""),
                url=str(row[1] or ""),
                name=str(row[2] or ""),
                display_name=str(row[3] or ""),
                description=str(row[4] or ""),
                relative_path=str(row[5] or ""),
                directory_url=str(row[6] or ""),
                size_text=str(row[7] or ""),
                size_bytes=int(row[8] or 0),
                upload_time_text=str(row[9] or ""),
                file_ext=str(row[10] or ""),
                file_type=str(row[11] or ""),
                is_invalid=bool(row[12]),
                first_seen_at=float(row[13] or 0),
                last_seen_at=float(row[14] or 0),
                payload=_parse_json_dict(row[15]),
            )
            for row in rows
        ]
    finally:
        conn.close()


def _fetch_text(url: str, timeout: float = 30.0) -> str:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "OnionProtocol Zipmod Remote Scraper",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read()
        content_type = response.headers.get("Content-Type", "")
    charset = "utf-8"
    match = re.search(r"charset=([^\s;]+)", content_type, re.IGNORECASE)
    if match:
        charset = match.group(1).strip()
    try:
        return raw.decode(charset, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def _update_source_scan_status(
    conn,
    source_key: str,
    *,
    started_at: float,
    finished_at: float = 0.0,
    status: str = "",
    error: str = "",
) -> None:
    conn.execute(
        """
        UPDATE zipmod_remote_sources
        SET last_scan_started_at=?, last_scan_finished_at=?, last_status=?, last_error=?, updated_at=?
        WHERE source_key=?
        """,
        (started_at, finished_at, status, error, time.time(), source_key),
    )


def scrape_sideloader_source(
    source: ZipmodRemoteSource | str,
    *,
    cache_path: str | Path | None = None,
    max_pages: int = 200,
    timeout: float = 30.0,
    fetcher: Optional[Callable[[str], str]] = None,
    progress_callback: Optional[Callable[[int, int, str], bool]] = None,
) -> ZipmodRemoteScrapeResult:
    if isinstance(source, ZipmodRemoteSource):
        remote = source
    else:
        matches = [item for item in list_zipmod_remote_sources(cache_path=cache_path) if item.source_key == str(source)]
        if not matches:
            raise ValueError(f"remote source not found: {source}")
        remote = matches[0]

    root_url = _normalize_root_url(remote.root_url)
    result = ZipmodRemoteScrapeResult(source_key=remote.source_key, root_url=root_url)
    started_at = time.time()
    conn = _connect_remote(cache_path)
    try:
        _update_source_scan_status(conn, remote.source_key, started_at=started_at, status="running")
        conn.commit()
    finally:
        conn.close()

    queue: list[str] = [root_url]
    seen_pages: set[str] = set()
    link_buffer: list[ZipmodRemoteLink] = []
    fetch = fetcher or (lambda url: _fetch_text(url, timeout=timeout))

    while queue and result.visited_pages < max(1, int(max_pages or 1)):
        page_url = queue.pop(0)
        if page_url in seen_pages:
            continue
        seen_pages.add(page_url)
        if progress_callback and progress_callback(result.visited_pages + 1, max_pages, page_url) is False:
            result.cancelled = True
            result.warnings.append(tr("report.scrape_sideloader_source.text_9212d4587f"))
            break
        try:
            page_html = fetch(page_url)
            result.visited_pages += 1
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            result.errors.append(f"{page_url} | {exc}")
            continue
        entries = parse_sideloader_autoindex(page_html, page_url)
        for entry in entries:
            if entry.is_directory:
                if entry.url.startswith(root_url) and entry.url not in seen_pages and entry.url not in queue:
                    queue.append(entry.url)
                continue
            if not _is_zipmod_link(entry):
                result.skipped_links += 1
                continue
            link_buffer.append(_entry_to_link(remote.source_key, root_url, page_url, entry, time.time()))
            result.discovered_links += 1
        if len(link_buffer) >= 100:
            try:
                result.stored_links += upsert_zipmod_remote_links(link_buffer, cache_path=cache_path)
                link_buffer.clear()
            except Exception as exc:
                result.errors.append(tr("report.scrape_sideloader_source.text_e20663a3d6", value1=exc))

    if queue and result.visited_pages >= max(1, int(max_pages or 1)):
        result.warnings.append(tr("report.scrape_sideloader_source.text_962f5425db", value1=max_pages))

    try:
        result.stored_links += upsert_zipmod_remote_links(link_buffer, cache_path=cache_path)
    except Exception as exc:
        result.errors.append(tr("report.scrape_sideloader_source.text_e20663a3d6", value1=exc))

    finished_at = time.time()
    status = "cancelled" if result.cancelled else ("error" if result.errors else "ok")
    conn = _connect_remote(cache_path)
    try:
        _update_source_scan_status(
            conn,
            remote.source_key,
            started_at=started_at,
            finished_at=finished_at,
            status=status,
            error="\n".join(result.errors[:10]),
        )
        conn.commit()
    finally:
        conn.close()
    return result
