# 卡片浏览器移动目录检测：寻找可复用索引的目录迁移候选。
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from core.koi_loader import resource_browser_cache as rb_cache


# 这个类块封装Moved文件夹候选，集中维护浏览器 UI 核心的状态和回调。
@dataclass(frozen=True)
class MovedFolderCandidate:
    old_root: str
    new_root: str
    old_count: int
    new_count: int
    compared_count: int
    matched_count: int
    score: float
    loose_matched_count: int = 0
    loose_score: float = 0.0
    confidence: str = "confirm"

    # 这个函数块负责处理requiresconfirmation，服务浏览器网格、侧栏或详情的当前运行路径。
    @property
    def requires_confirmation(self) -> bool:
        return self.confidence != "auto"


# 这个函数块负责处理rel键，服务浏览器网格、侧栏或详情的当前运行路径。
def _rel_key(path: Path) -> str:
    return str(path).replace("\\", "/").strip().lower()


# 这个函数块负责处理diskpngsignatures，服务浏览器网格、侧栏或详情的当前运行路径。
def _disk_png_signatures(root: str | Path, *, recursive: bool, limit: int = 800) -> dict[str, tuple[int, int]]:
    root_path = Path(root).resolve(strict=False)
    if not root_path.is_dir():
        return {}
    iterator = root_path.rglob("*.png") if recursive else root_path.glob("*.png")
    out: dict[str, tuple[int, int]] = {}
    for path in iterator:
        if len(out) >= max(1, int(limit or 800)):
            break
        try:
            if not path.is_file():
                continue
            rel = path.resolve(strict=False).relative_to(root_path)
            stat = path.stat()
        except Exception:
            continue
        out[_rel_key(rel)] = (int(stat.st_size), int(stat.st_mtime_ns))
    return out


# 这个函数块负责处理indexed根目录signatures，服务浏览器网格、侧栏或详情的当前运行路径。
def _indexed_root_signatures(conn, root: str | Path, *, limit: int = 800) -> dict[str, tuple[int, int]]:
    rows = rb_cache.resource_index_root_file_signatures(conn, root=root, limit=limit)
    out: dict[str, tuple[int, int]] = {}
    for row in rows:
        rel = _rel_key(Path(str(row.get("rel_path") or "")))
        if not rel:
            continue
        out[rel] = (int(row.get("file_size") or 0), int(row.get("mtime_ns") or 0))
    return out


# 这个函数块负责处理matchscore，服务浏览器网格、侧栏或详情的当前运行路径。
def _match_score(
    indexed: dict[str, tuple[int, int]],
    disk: dict[str, tuple[int, int]],
) -> tuple[int, int, int, float, float]:
    if not indexed or not disk:
        return 0, 0, 0, 0.0, 0.0
    compared = min(len(indexed), len(disk))
    matched = 0
    loose_matched = 0
    for rel, old_sig in indexed.items():
        new_sig = disk.get(rel)
        if new_sig is None:
            continue
        old_size, old_mtime = old_sig
        new_size, new_mtime = new_sig
        if int(old_size) == int(new_size):
            loose_matched += 1
        if int(old_size) == int(new_size) and int(old_mtime) == int(new_mtime):
            matched += 1
    if compared <= 0:
        return matched, loose_matched, compared, 0.0, 0.0
    return matched, loose_matched, compared, matched / compared, loose_matched / compared


# 这个函数块负责处理findmoved文件夹候选，服务浏览器网格、侧栏或详情的当前运行路径。
def find_moved_folder_candidate(
    conn,
    *,
    new_root: str | Path,
    recursive: bool = True,
    limit: int = 800,
    min_score: float = 0.8,
    min_loose_score: float = 0.92,
    auto_score: float = 0.98,
) -> MovedFolderCandidate | None:
    new_path = Path(new_root).resolve(strict=False)
    if not new_path.is_dir():
        return None
    disk = _disk_png_signatures(new_path, recursive=recursive, limit=limit)
    if not disk:
        return None
    try:
        roots = rb_cache.list_resource_index_roots(conn)
    except Exception:
        return None
    best: MovedFolderCandidate | None = None
    new_key = rb_cache._folder_key(new_path)
    for root in list(roots or []):
        old_root = str(root.get("root_path") or "").strip()
        old_key = str(root.get("root_key") or "").strip()
        if not old_root or old_key == new_key:
            continue
        if Path(old_root).is_dir():
            continue
        indexed = _indexed_root_signatures(conn, old_root, limit=limit)
        if not indexed:
            continue
        matched, loose_matched, compared, score, loose_score = _match_score(indexed, disk)
        if score < float(min_score) and loose_score < float(min_loose_score):
            continue
        if loose_matched < 3 and (loose_matched != len(indexed) or loose_matched != len(disk)):
            continue
        confidence = "auto" if score >= float(auto_score) and matched >= 3 else "confirm"
        candidate = MovedFolderCandidate(
            old_root=old_root,
            new_root=str(new_path),
            old_count=int(root.get("entry_count") or len(indexed)),
            new_count=len(disk),
            compared_count=compared,
            matched_count=matched,
            score=score,
            loose_matched_count=loose_matched,
            loose_score=loose_score,
            confidence=confidence,
        )
        candidate_rank = (candidate.score, candidate.loose_score, candidate.loose_matched_count)
        best_rank = (-1.0, -1.0, -1) if best is None else (best.score, best.loose_score, best.loose_matched_count)
        if candidate_rank > best_rank:
            best = candidate
    return best
