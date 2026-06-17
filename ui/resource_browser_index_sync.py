from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from core.koi_loader import resource_browser_cache as rb_cache
from core.koi_loader.card_detector import detect_card
from ui.resource_browser_index_personality import apply_fast_character_personality


Detector = Callable[[Path], dict | None]


@dataclass(frozen=True)
class IndexFileState:
    path_key: str
    path: str
    file_size: int
    mtime_ns: int


@dataclass(frozen=True)
class DiskFileState:
    path_key: str
    path: Path
    file_size: int
    mtime_ns: int


@dataclass(frozen=True)
class ResourceIndexDiff:
    added: tuple[DiskFileState, ...]
    modified: tuple[DiskFileState, ...]
    deleted: tuple[IndexFileState, ...]

    @property
    def changed_count(self) -> int:
        return len(self.added) + len(self.modified) + len(self.deleted)


@dataclass(frozen=True)
class ResourceIndexSyncResult:
    folder: str
    root: str
    recursive: bool
    added: int
    modified: int
    deleted: int
    upserted: int
    skipped: int
    total: int
    manifest_written: bool

    @property
    def changed(self) -> int:
        return self.added + self.modified + self.deleted

    def to_dict(self) -> dict[str, object]:
        return {
            "folder": self.folder,
            "root": self.root,
            "recursive": self.recursive,
            "changed": self.changed,
            "added": self.added,
            "modified": self.modified,
            "deleted": self.deleted,
            "stale": self.deleted,
            "upserted": self.upserted,
            "skipped": self.skipped,
            "total": self.total,
            "manifest_written": self.manifest_written,
            "error": "",
        }


def is_resource_cache_path(path: Path) -> bool:
    return any(part.lower() == rb_cache.LOCAL_RESOURCE_CACHE_DIR for part in path.parts)


def default_card_item_for_index(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        card = detect_card(
            path,
            use_optional_kkloader=False,
            compute_sha256=False,
            extract_dependencies=False,
        )
    except Exception:
        return None
    file_type = {
        "kk_character": "character",
        "kk_character_sp": "character",
        "kk_character_steam": "character",
        "kks_character": "character",
        "clothes": "coordinate",
        "scene": "scene",
    }.get(str(card.card_type or ""), "png")
    game = "kks" if str(card.card_type or "") == "kks_character" else "kk"
    status = "已识别"
    error = ""
    if not bool(card.is_png):
        file_type = "error"
        status = "不是 PNG"
        error = str(card.note or "")
    elif not bool(card.is_card):
        status = "普通 PNG" if str(card.card_label or "") == "普通 PNG" else "未知附加数据"
    if file_type == "png" and status == "普通 PNG":
        return None
    data = {
        "path": str(path.resolve(strict=False)),
        "file_name": path.name,
        "game": game,
        "game_mods_path": "",
        "file_type": file_type,
        "label": str(card.card_label or "未知"),
        "marker": str(card.marker or ""),
        "is_card": bool(card.is_card),
        "is_png": bool(card.is_png),
        "file_size": int(card.file_size or 0),
        "png_size": int(card.png_size or 0),
        "extra_size": int(card.extra_size or 0),
        "sha256": str(card.sha256 or ""),
        "name": str(card.character_name or ""),
        "nickname": str(card.nickname or ""),
        "personality": str(getattr(card, "personality", "") or ""),
        "personality_id": getattr(card, "personality_id", None),
        "personality_name": str(getattr(card, "personality_name", "") or ""),
        "version": str(card.version or ""),
        "product_no": str(card.product_no or ""),
        "has_kkex": bool(card.has_kkex),
        "has_about": bool(card.has_about),
        "status": status,
        "error": error,
    }
    apply_fast_character_personality(data, path)
    return data


def scan_disk_png_snapshot(folder: str | Path, *, recursive: bool) -> dict[str, DiskFileState]:
    root = Path(folder)
    if not root.is_dir():
        return {}
    iterator = root.rglob("*.png") if recursive else root.glob("*.png")
    out: dict[str, DiskFileState] = {}
    for path in iterator:
        if not path.is_file() or is_resource_cache_path(path):
            continue
        try:
            stat = path.stat()
            resolved = path.resolve(strict=False)
        except Exception:
            continue
        key = rb_cache._folder_key(resolved)
        if not key:
            continue
        out[key] = DiskFileState(
            path_key=key,
            path=resolved,
            file_size=int(stat.st_size),
            mtime_ns=int(stat.st_mtime_ns),
        )
    return out


def load_index_snapshot(
    conn,
    *,
    root: str | Path,
    folder: str | Path | None = None,
    recursive: bool,
) -> dict[str, IndexFileState]:
    root_key = rb_cache._folder_key(root)
    if not root_key:
        return {}
    clauses = ["root_key=?"]
    args: list[str] = [root_key]
    if folder is not None:
        folder_key = rb_cache._folder_key(folder)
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
        SELECT path_key, path, file_size, mtime_ns
        FROM resource_index_entries
        WHERE {where}
        """,
        tuple(args),
    ).fetchall()
    return {
        str(path_key or ""): IndexFileState(
            path_key=str(path_key or ""),
            path=str(path or ""),
            file_size=int(file_size or 0),
            mtime_ns=int(mtime_ns or 0),
        )
        for path_key, path, file_size, mtime_ns in rows
        if str(path_key or "")
    }


def calculate_index_diff(
    indexed: dict[str, IndexFileState],
    disk: dict[str, DiskFileState],
) -> ResourceIndexDiff:
    added: list[DiskFileState] = []
    modified: list[DiskFileState] = []
    deleted: list[IndexFileState] = []
    for key, state in indexed.items():
        if key and key not in disk:
            deleted.append(state)
    for key, state in disk.items():
        cached = indexed.get(key)
        if cached is None:
            added.append(state)
        elif cached.file_size != state.file_size or cached.mtime_ns != state.mtime_ns:
            modified.append(state)
    return ResourceIndexDiff(
        added=tuple(sorted(added, key=lambda item: str(item.path).lower())),
        modified=tuple(sorted(modified, key=lambda item: str(item.path).lower())),
        deleted=tuple(sorted(deleted, key=lambda item: item.path.lower())),
    )


def _flush_index_items(conn, *, root: Path, root_recursive: bool, items: list[dict]) -> int:
    if not items:
        return 0
    return int(
        rb_cache.put_resource_index_items(
            conn,
            root=root,
            recursive=root_recursive,
            items=items,
            replace_root=False,
        )
        or 0
    )


def apply_index_diff(
    conn,
    *,
    root: str | Path,
    folder: str | Path,
    recursive: bool,
    diff: ResourceIndexDiff,
    detector: Detector = default_card_item_for_index,
    batch_size: int = 200,
    root_recursive: bool | None = None,
) -> ResourceIndexSyncResult:
    root_path = Path(root).resolve(strict=False)
    folder_path = Path(folder).resolve(strict=False)
    full_root_sync = rb_cache._folder_key(root_path) == rb_cache._folder_key(folder_path)
    if root_recursive is None:
        index_root_recursive = bool(recursive) if full_root_sync else True
    else:
        index_root_recursive = bool(root_recursive)
    delete_paths = [state.path for state in diff.deleted] + [
        str(state.path) for state in diff.modified
    ]
    if delete_paths:
        rb_cache.delete_resource_index_paths(conn, delete_paths)

    upserted = 0
    skipped = 0
    batch: list[dict] = []
    for state in [*diff.added, *diff.modified]:
        item = detector(state.path)
        if item is None:
            skipped += 1
            continue
        batch.append(item)
        if len(batch) >= max(1, int(batch_size or 200)):
            upserted += _flush_index_items(conn, root=root_path, root_recursive=index_root_recursive, items=batch)
            batch = []
    upserted += _flush_index_items(conn, root=root_path, root_recursive=index_root_recursive, items=batch)

    total = rb_cache.refresh_resource_index_root_count(conn, root=root_path)
    manifest_written = False
    if full_root_sync:
        try:
            signature = rb_cache.resource_index_signature(root_path, recursive=index_root_recursive)
            if signature:
                rb_cache.write_resource_index_manifest(
                    root_path,
                    recursive=index_root_recursive,
                    signature=signature,
                    index_count=total,
                )
                manifest_written = True
        except Exception:
            pass
    elif diff.changed_count > 0:
        rb_cache.mark_resource_index_manifest_dirty(root_path, reason="folder-diff")

    return ResourceIndexSyncResult(
        folder=str(folder_path),
        root=str(root_path),
        recursive=bool(recursive),
        added=len(diff.added),
        modified=len(diff.modified),
        deleted=len(diff.deleted),
        upserted=upserted,
        skipped=skipped,
        total=total,
        manifest_written=manifest_written,
    )


def sync_resource_index_scope(
    conn,
    *,
    root: str | Path,
    folder: str | Path | None = None,
    recursive: bool,
    root_recursive: bool | None = None,
    detector: Detector = default_card_item_for_index,
    batch_size: int = 200,
) -> ResourceIndexSyncResult:
    root_path = Path(root).resolve(strict=False)
    folder_path = Path(folder).resolve(strict=False) if folder is not None else root_path
    indexed = load_index_snapshot(conn, root=root_path, folder=folder_path, recursive=recursive)
    disk = scan_disk_png_snapshot(folder_path, recursive=recursive)
    diff = calculate_index_diff(indexed, disk)
    return apply_index_diff(
        conn,
        root=root_path,
        folder=folder_path,
        recursive=recursive,
        diff=diff,
        detector=detector,
        batch_size=batch_size,
        root_recursive=root_recursive,
    )
