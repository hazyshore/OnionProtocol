# 卡片浏览器索引同步：把磁盘扫描结果增量写入 resource_browser_cache。
from __future__ import annotations


from app.i18n import tr
from hashlib import sha1
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from core.koi_loader import resource_browser_cache as rb_cache
from core.koi_loader.card_item_filter import item_should_show_in_card_browser
from core.koi_loader.card_detector import detect_card
from ui.resource_browser_v2.browser.index_personality import apply_fast_character_personality


Detector = Callable[[Path], dict | None]
ProgressCallback = Callable[[dict[str, object]], None]
CancelCallback = Callable[[], bool]


# 这个类块封装资源索引同步Cancelled，集中维护浏览器 UI 核心的状态和回调。
class ResourceIndexSyncCancelled(Exception):
    pass


# 这个类块封装资源索引同步请求，集中维护浏览器 UI 核心的状态和回调。
@dataclass(frozen=True)
class ResourceIndexSyncRequest:
    root: str
    folder: str
    recursive: bool
    reason: str = ""
    root_recursive: bool | None = None
    priority: int = 50

    # 这个函数块负责处理创建，服务浏览器网格、侧栏或详情的当前运行路径。
    @classmethod
    def create(
        cls,
        *,
        root: str | Path,
        folder: str | Path | None = None,
        recursive: bool,
        reason: str = "",
        root_recursive: bool | None = None,
        priority: int = 50,
    ) -> "ResourceIndexSyncRequest":
        root_path = Path(root).resolve(strict=False)
        folder_path = Path(folder).resolve(strict=False) if folder is not None else root_path
        return cls(
            root=str(root_path),
            folder=str(folder_path),
            recursive=bool(recursive),
            reason=str(reason or ""),
            root_recursive=root_recursive,
            priority=int(priority),
        )

    # 这个函数块负责处理根目录键，服务浏览器网格、侧栏或详情的当前运行路径。
    @property
    def root_key(self) -> str:
        return rb_cache._folder_key(self.root)

    # 这个函数块负责处理文件夹键，服务浏览器网格、侧栏或详情的当前运行路径。
    @property
    def folder_key(self) -> str:
        return rb_cache._folder_key(self.folder)

    # 这个函数块负责判断根目录scope条件，给调用方提供布尔决策。
    @property
    def is_root_scope(self) -> bool:
        return self.root_key == self.folder_key

    # 这个函数块负责处理到dict，服务浏览器网格、侧栏或详情的当前运行路径。
    def to_dict(self) -> dict[str, object]:
        return {
            "root": self.root,
            "folder": self.folder,
            "recursive": self.recursive,
            "reason": self.reason,
            "root_recursive": self.root_recursive,
            "priority": self.priority,
        }

    # 这个函数块负责处理来源dict，服务浏览器网格、侧栏或详情的当前运行路径。
    @classmethod
    def from_dict(cls, data: dict[str, object]) -> "ResourceIndexSyncRequest":
        return cls.create(
            root=str(data.get("root") or data.get("folder") or ""),
            folder=str(data.get("folder") or data.get("root") or ""),
            recursive=bool(data.get("recursive")),
            reason=str(data.get("reason") or ""),
            root_recursive=data.get("root_recursive") if isinstance(data.get("root_recursive"), bool) else None,
            priority=int(data.get("priority") or 50),
        )


# 这个类块封装资源索引同步指标，集中维护浏览器 UI 核心的状态和回调。
@dataclass(frozen=True)
class ResourceIndexSyncMetrics:
    disk_snapshot_ms: float = 0.0
    index_snapshot_ms: float = 0.0
    diff_ms: float = 0.0
    apply_ms: float = 0.0
    total_ms: float = 0.0

    # 这个函数块负责处理到dict，服务浏览器网格、侧栏或详情的当前运行路径。
    def to_dict(self) -> dict[str, float]:
        return {
            "disk_snapshot_ms": round(float(self.disk_snapshot_ms), 3),
            "index_snapshot_ms": round(float(self.index_snapshot_ms), 3),
            "diff_ms": round(float(self.diff_ms), 3),
            "apply_ms": round(float(self.apply_ms), 3),
            "total_ms": round(float(self.total_ms), 3),
        }


# 这个类块封装索引文件状态，集中维护浏览器 UI 核心的状态和回调。
@dataclass(frozen=True)
class IndexFileState:
    path_key: str
    path: str
    file_size: int
    mtime_ns: int


# 这个类块封装Disk文件状态，集中维护浏览器 UI 核心的状态和回调。
@dataclass(frozen=True)
class DiskFileState:
    path_key: str
    path: Path
    file_size: int
    mtime_ns: int


# 这个类块封装Skipped文件状态，集中维护浏览器 UI 核心的状态和回调。
@dataclass(frozen=True)
class SkippedFileState:
    path_key: str
    file_size: int
    mtime_ns: int


# 这个类块封装资源索引Diff，集中维护浏览器 UI 核心的状态和回调。
@dataclass(frozen=True)
class ResourceIndexDiff:
    added: tuple[DiskFileState, ...]
    modified: tuple[DiskFileState, ...]
    deleted: tuple[IndexFileState, ...]

    # 这个函数块负责处理changedcount，服务浏览器网格、侧栏或详情的当前运行路径。
    @property
    def changed_count(self) -> int:
        return len(self.added) + len(self.modified) + len(self.deleted)


# 这个类块封装资源索引同步结果，集中维护浏览器 UI 核心的状态和回调。
@dataclass(frozen=True)
class ResourceIndexSyncResult:
    folder: str
    root: str
    recursive: bool
    reason: str
    added: int
    modified: int
    deleted: int
    upserted: int
    skipped: int
    total: int
    manifest_written: bool
    cancelled: bool = False
    metrics: ResourceIndexSyncMetrics = ResourceIndexSyncMetrics()

    # 这个函数块负责处理changed，服务浏览器网格、侧栏或详情的当前运行路径。
    @property
    def changed(self) -> int:
        return self.added + self.modified + self.deleted

    # 这个函数块负责处理到dict，服务浏览器网格、侧栏或详情的当前运行路径。
    def to_dict(self) -> dict[str, object]:
        return {
            "folder": self.folder,
            "root": self.root,
            "recursive": self.recursive,
            "reason": self.reason,
            "changed": self.changed,
            "added": self.added,
            "modified": self.modified,
            "deleted": self.deleted,
            "stale": self.deleted,
            "upserted": self.upserted,
            "skipped": self.skipped,
            "total": self.total,
            "manifest_written": self.manifest_written,
            "cancelled": self.cancelled,
            "metrics": self.metrics.to_dict(),
            "error": "",
        }


# 这个函数块负责判断资源缓存路径条件，给调用方提供布尔决策。
def is_resource_cache_path(path: Path) -> bool:
    return any(part.lower() == rb_cache.LOCAL_RESOURCE_CACHE_DIR for part in path.parts)


# 这个函数块负责处理emit进度，服务浏览器网格、侧栏或详情的当前运行路径。
def _emit_progress(
    callback: ProgressCallback | None,
    *,
    stage: str,
    current: int = 0,
    total: int = 0,
    text: str = "",
) -> None:
    if callback is None:
        return
    try:
        callback({
            "stage": str(stage or ""),
            "current": int(current or 0),
            "total": int(total or 0),
            "text": str(text or ""),
        })
    except Exception:
        pass


# 这个函数块负责判断cancelled条件，给调用方提供布尔决策。
def _is_cancelled(callback: CancelCallback | None) -> bool:
    if callback is None:
        return False
    try:
        return bool(callback())
    except Exception:
        return False


# 这个函数块负责处理raiseifcancelled，服务浏览器网格、侧栏或详情的当前运行路径。
def _raise_if_cancelled(callback: CancelCallback | None) -> None:
    if _is_cancelled(callback):
        raise ResourceIndexSyncCancelled()


# 这个函数块负责处理默认卡片条目用于索引，服务浏览器网格、侧栏或详情的当前运行路径。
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
    if not bool(card.is_card):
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
    status = tr("batch.status.identified")
    error = ""
    if not bool(card.is_png):
        file_type = "error"
        status = tr("batch.status.not_png")
        error = str(card.note or "")
    data = {
        "path": str(path.resolve(strict=False)),
        "file_name": path.name,
        "game": game,
        "game_mods_path": "",
        "file_type": file_type,
        "label": str(card.card_label or tr("batch.label.unknown")),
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
    if not item_should_show_in_card_browser(data):
        return None
    apply_fast_character_personality(data, path)
    return data


# 这个函数块负责处理扫描diskpngsnapshot，服务浏览器网格、侧栏或详情的当前运行路径。
def scan_disk_png_snapshot(
    folder: str | Path,
    *,
    recursive: bool,
    progress_callback: ProgressCallback | None = None,
    should_cancel: CancelCallback | None = None,
) -> dict[str, DiskFileState]:
    root = Path(folder)
    if not root.is_dir():
        return {}
    iterator = root.rglob("*.png") if recursive else root.glob("*.png")
    out: dict[str, DiskFileState] = {}
    _emit_progress(progress_callback, stage="disk", text=str(root))
    for index, path in enumerate(iterator, 1):
        if index == 1 or index % 250 == 0:
            _emit_progress(progress_callback, stage="disk", current=index, total=0, text=str(path))
        if index % 250 == 0:
            _raise_if_cancelled(should_cancel)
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
    _emit_progress(progress_callback, stage="disk", current=len(out), total=len(out), text=str(root))
    return out


# 这个函数块负责处理资源索引签名来源disksnapshot，服务浏览器网格、侧栏或详情的当前运行路径。
def resource_index_signature_from_disk_snapshot(
    folder: str | Path,
    *,
    recursive: bool,
    disk: dict[str, DiskFileState],
) -> str:
    root_path = Path(folder).resolve(strict=False)
    rows: list[str] = []
    for state in dict(disk or {}).values():
        try:
            rel = str(Path(state.path).resolve(strict=False).relative_to(root_path)).replace("\\", "/").lower()
        except Exception:
            rel = str(Path(state.path).resolve(strict=False)).replace("\\", "/").lower()
        rows.append(f"{rel}\t{int(state.file_size)}\t{int(state.mtime_ns)}")
    rows.sort()
    payload = "\n".join([
        f"version={rb_cache.RESOURCE_INDEX_VERSION}",
        f"folder={rb_cache._folder_key(folder)}",
        f"recursive={bool(recursive)}",
        "cards:",
        *rows,
    ])
    return sha1(payload.encode("utf-8", errors="ignore")).hexdigest()


# 这个函数块负责加载索引snapshot数据，优先复用缓存并隔离读取细节。
def load_index_snapshot(
    conn,
    *,
    root: str | Path,
    folder: str | Path | None = None,
    recursive: bool,
    progress_callback: ProgressCallback | None = None,
    should_cancel: CancelCallback | None = None,
) -> dict[str, IndexFileState]:
    _raise_if_cancelled(should_cancel)
    root_key = rb_cache._folder_key(root)
    if not root_key:
        return {}
    _emit_progress(progress_callback, stage="index", text=str(root))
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
    out = {
        str(path_key or ""): IndexFileState(
            path_key=str(path_key or ""),
            path=str(path or ""),
            file_size=int(file_size or 0),
            mtime_ns=int(mtime_ns or 0),
        )
        for path_key, path, file_size, mtime_ns in rows
        if str(path_key or "")
    }
    _emit_progress(progress_callback, stage="index", current=len(out), total=len(out), text=str(root))
    return out


# 这个函数块负责加载skippedpngsnapshot数据，优先复用缓存并隔离读取细节。
def load_skipped_png_snapshot(
    conn,
    *,
    root: str | Path,
    folder: str | Path | None = None,
    recursive: bool,
) -> dict[str, SkippedFileState]:
    rows = rb_cache.resource_index_skipped_png_snapshot(
        conn,
        root=root,
        folder=folder,
        recursive=recursive,
    )
    return {
        str(path_key or ""): SkippedFileState(
            path_key=str(path_key or ""),
            file_size=int(values[0] or 0),
            mtime_ns=int(values[1] or 0),
        )
        for path_key, values in rows.items()
        if str(path_key or "")
    }


# 这个函数块负责处理calculate索引diff，服务浏览器网格、侧栏或详情的当前运行路径。
def calculate_index_diff(
    indexed: dict[str, IndexFileState],
    disk: dict[str, DiskFileState],
    skipped: dict[str, SkippedFileState] | None = None,
) -> ResourceIndexDiff:
    skipped = skipped or {}
    added: list[DiskFileState] = []
    modified: list[DiskFileState] = []
    deleted: list[IndexFileState] = []
    for key, state in indexed.items():
        if key and key not in disk:
            deleted.append(state)
    for key, state in disk.items():
        cached = indexed.get(key)
        if cached is None:
            skipped_state = skipped.get(key)
            if (
                skipped_state is not None
                and skipped_state.file_size == state.file_size
                and skipped_state.mtime_ns == state.mtime_ns
            ):
                continue
            added.append(state)
        elif cached.file_size != state.file_size or cached.mtime_ns != state.mtime_ns:
            modified.append(state)
    return ResourceIndexDiff(
        added=tuple(sorted(added, key=lambda item: str(item.path).lower())),
        modified=tuple(sorted(modified, key=lambda item: str(item.path).lower())),
        deleted=tuple(sorted(deleted, key=lambda item: item.path.lower())),
    )


# 这个函数块负责处理flush索引条目，服务浏览器网格、侧栏或详情的当前运行路径。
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


# 这个函数块负责应用索引diff结果，把后台数据转换为当前 UI 状态。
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
    progress_callback: ProgressCallback | None = None,
    should_cancel: CancelCallback | None = None,
    reason: str = "",
    metrics: ResourceIndexSyncMetrics = ResourceIndexSyncMetrics(),
) -> ResourceIndexSyncResult:
    _raise_if_cancelled(should_cancel)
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
    _emit_progress(progress_callback, stage="apply", current=0, total=diff.changed_count, text=str(folder_path))

    upserted = 0
    skipped = 0
    items_to_write: list[dict] = []
    skipped_states: list[DiskFileState] = []
    changed_states = [*diff.added, *diff.modified]
    for index, state in enumerate(changed_states, 1):
        if index == 1 or index % 25 == 0:
            _emit_progress(
                progress_callback,
                stage="parse",
                current=index,
                total=len(changed_states),
                text=str(state.path),
            )
            _raise_if_cancelled(should_cancel)
        item = detector(state.path)
        if item is None:
            skipped += 1
            skipped_states.append(state)
            continue
        items_to_write.append(item)
    _raise_if_cancelled(should_cancel)
    if delete_paths:
        rb_cache.delete_resource_index_paths(conn, delete_paths)

    batch: list[dict] = []
    for item in items_to_write:
        batch.append(item)
        if len(batch) >= max(1, int(batch_size or 200)):
            upserted += _flush_index_items(conn, root=root_path, root_recursive=index_root_recursive, items=batch)
            batch = []
    upserted += _flush_index_items(conn, root=root_path, root_recursive=index_root_recursive, items=batch)
    if skipped_states:
        rb_cache.put_resource_index_skipped_png(
            conn,
            root=root_path,
            states=skipped_states,
            reason="not-card",
        )

    total = rb_cache.refresh_resource_index_root_count(conn, root=root_path)
    manifest_written = False
    if diff.changed_count > 0:
        rb_cache.mark_resource_index_manifest_dirty(root_path, reason="folder-diff")

    return ResourceIndexSyncResult(
        folder=str(folder_path),
        root=str(root_path),
        recursive=bool(recursive),
        reason=str(reason or ""),
        added=len(diff.added),
        modified=len(diff.modified),
        deleted=len(diff.deleted),
        upserted=upserted,
        skipped=skipped,
        total=total,
        manifest_written=manifest_written,
        metrics=metrics,
    )


# 这个函数块负责同步资源索引scope状态，保持浏览器视图和索引缓存一致。
def sync_resource_index_scope(
    conn,
    *,
    root: str | Path,
    folder: str | Path | None = None,
    recursive: bool,
    root_recursive: bool | None = None,
    detector: Detector = default_card_item_for_index,
    batch_size: int = 200,
    progress_callback: ProgressCallback | None = None,
    should_cancel: CancelCallback | None = None,
) -> ResourceIndexSyncResult:
    request = ResourceIndexSyncRequest.create(
        root=root,
        folder=folder,
        recursive=recursive,
        root_recursive=root_recursive,
    )
    return sync_resource_index_request(
        conn,
        request,
        detector=detector,
        batch_size=batch_size,
        progress_callback=progress_callback,
        should_cancel=should_cancel,
    )


# 这个函数块负责同步资源索引请求状态，保持浏览器视图和索引缓存一致。
def sync_resource_index_request(
    conn,
    request: ResourceIndexSyncRequest,
    *,
    detector: Detector = default_card_item_for_index,
    batch_size: int = 200,
    progress_callback: ProgressCallback | None = None,
    should_cancel: CancelCallback | None = None,
) -> ResourceIndexSyncResult:
    started = time.perf_counter()
    root_path = Path(request.root).resolve(strict=False)
    folder_path = Path(request.folder).resolve(strict=False)
    try:
        _emit_progress(progress_callback, stage="start", current=0, total=0, text=str(folder_path))

        index_started = time.perf_counter()
        indexed = load_index_snapshot(
            conn,
            root=root_path,
            folder=folder_path,
            recursive=request.recursive,
            progress_callback=progress_callback,
            should_cancel=should_cancel,
        )
        index_ms = (time.perf_counter() - index_started) * 1000.0

        disk_started = time.perf_counter()
        disk = scan_disk_png_snapshot(
            folder_path,
            recursive=request.recursive,
            progress_callback=progress_callback,
            should_cancel=should_cancel,
        )
        disk_ms = (time.perf_counter() - disk_started) * 1000.0

        skipped = load_skipped_png_snapshot(
            conn,
            root=root_path,
            folder=folder_path,
            recursive=request.recursive,
        )

        diff_started = time.perf_counter()
        diff = calculate_index_diff(indexed, disk, skipped)
        diff_ms = (time.perf_counter() - diff_started) * 1000.0
        _emit_progress(
            progress_callback,
            stage="diff",
            current=diff.changed_count,
            total=diff.changed_count,
            text=f"+{len(diff.added)} ~{len(diff.modified)} -{len(diff.deleted)}",
        )

        apply_started = time.perf_counter()
        metrics = ResourceIndexSyncMetrics(
            disk_snapshot_ms=disk_ms,
            index_snapshot_ms=index_ms,
            diff_ms=diff_ms,
            apply_ms=0.0,
            total_ms=0.0,
        )
        result = apply_index_diff(
            conn,
            root=root_path,
            folder=folder_path,
            recursive=request.recursive,
            diff=diff,
            detector=detector,
            batch_size=batch_size,
            root_recursive=request.root_recursive,
            progress_callback=progress_callback,
            should_cancel=should_cancel,
            reason=request.reason,
            metrics=metrics,
        )
        manifest_written = bool(result.manifest_written)
        if request.is_root_scope:
            try:
                root_recursive = bool(request.root_recursive) if request.root_recursive is not None else bool(request.recursive)
                _emit_progress(progress_callback, stage="manifest", current=len(disk), total=len(disk), text=str(root_path))
                signature = resource_index_signature_from_disk_snapshot(
                    root_path,
                    recursive=root_recursive,
                    disk=disk,
                )
                if signature:
                    rb_cache.write_resource_index_manifest(
                        root_path,
                        recursive=root_recursive,
                        signature=signature,
                        index_count=result.total,
                    )
                    manifest_written = True
            except Exception:
                manifest_written = bool(result.manifest_written)
        apply_ms = (time.perf_counter() - apply_started) * 1000.0
        total_ms = (time.perf_counter() - started) * 1000.0
        result = ResourceIndexSyncResult(
            folder=result.folder,
            root=result.root,
            recursive=result.recursive,
            reason=result.reason,
            added=result.added,
            modified=result.modified,
            deleted=result.deleted,
            upserted=result.upserted,
            skipped=result.skipped,
            total=result.total,
            manifest_written=manifest_written,
            cancelled=False,
            metrics=ResourceIndexSyncMetrics(
                disk_snapshot_ms=disk_ms,
                index_snapshot_ms=index_ms,
                diff_ms=diff_ms,
                apply_ms=apply_ms,
                total_ms=total_ms,
            ),
        )
        _emit_progress(progress_callback, stage="done", current=result.changed, total=result.changed, text=str(folder_path))
        return result
    except ResourceIndexSyncCancelled:
        total_ms = (time.perf_counter() - started) * 1000.0
        _emit_progress(progress_callback, stage="cancelled", current=0, total=0, text=str(folder_path))
        return ResourceIndexSyncResult(
            folder=str(folder_path),
            root=str(root_path),
            recursive=request.recursive,
            reason=request.reason,
            added=0,
            modified=0,
            deleted=0,
            upserted=0,
            skipped=0,
            total=0,
            manifest_written=False,
            cancelled=True,
            metrics=ResourceIndexSyncMetrics(total_ms=total_ms),
        )


# 这个函数块负责处理coalesce资源索引同步requests，服务浏览器网格、侧栏或详情的当前运行路径。
def coalesce_resource_index_sync_requests(
    requests: list[ResourceIndexSyncRequest] | tuple[ResourceIndexSyncRequest, ...],
) -> list[ResourceIndexSyncRequest]:
    by_root: dict[str, list[ResourceIndexSyncRequest]] = {}
    for request in requests:
        if request.root_key:
            by_root.setdefault(request.root_key, []).append(request)
    out: list[ResourceIndexSyncRequest] = []
    for group in by_root.values():
        group = sorted(group, key=lambda item: item.priority, reverse=True)
        root_requests = [item for item in group if item.is_root_scope]
        if root_requests or len(group) > 1:
            base = root_requests[0] if root_requests else group[0]
            out.append(
                ResourceIndexSyncRequest.create(
                    root=base.root,
                    folder=base.root,
                    recursive=True if len(group) > 1 else base.recursive,
                    root_recursive=base.root_recursive if base.root_recursive is not None else True,
                    reason=base.reason or "coalesced",
                    priority=base.priority,
                )
            )
        else:
            out.append(group[0])
    return sorted(out, key=lambda item: item.priority, reverse=True)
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
