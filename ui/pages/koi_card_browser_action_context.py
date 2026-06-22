from __future__ import annotations

from dataclasses import fields
from pathlib import Path

from core.koi_loader import resource_browser_cache as rb_cache
from core.koi_loader.batch_tools import BatchKoiItem
from ui.pages.koi_card_manage_table import _path_match_key, _selected_card_path, _selected_table_card_paths


_BATCH_ITEM_FIELDS = {field.name for field in fields(BatchKoiItem)}


def _dedupe_paths(paths: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in paths:
        path = str(raw or "").strip()
        key = _path_match_key(path)
        if path and key not in seen:
            seen.add(key)
            out.append(path)
    return out


def _external_selected_paths(owner) -> list[str]:
    paths = getattr(owner, "_koi_manage_external_selected_paths", None)
    if not isinstance(paths, (list, tuple)):
        return []
    return _dedupe_paths([str(path or "") for path in paths])


def _embedded_browser_selected_paths(owner) -> list[str]:
    browser = getattr(owner, "koi_manage_embedded_resource_browser", None)
    if browser is None:
        return []
    try:
        method = getattr(browser, "_selected_action_paths", None)
        if callable(method):
            return _dedupe_paths([str(path or "") for path in method()])
    except RuntimeError:
        return []
    except Exception:
        return []
    return []


def selected_card_paths(owner) -> list[str]:
    external = _external_selected_paths(owner)
    if external:
        return external
    embedded = _embedded_browser_selected_paths(owner)
    if embedded:
        return embedded
    return _dedupe_paths(_selected_table_card_paths(owner))


def selected_card_path(owner) -> str:
    paths = selected_card_paths(owner)
    if paths:
        return paths[-1]
    return _selected_card_path(owner)


def batch_item_from_dict(raw: dict | None) -> BatchKoiItem | None:
    if not isinstance(raw, dict):
        return None
    data = {key: value for key, value in raw.items() if key in _BATCH_ITEM_FIELDS}
    path = str(data.get("path", "") or raw.get("path", "") or "").strip()
    if not path:
        return None
    data["path"] = path
    data["file_name"] = str(data.get("file_name", "") or Path(path).name)
    try:
        return BatchKoiItem(**data)
    except Exception:
        return None


def find_item_by_path(owner, path: str | Path) -> BatchKoiItem | None:
    target = _path_match_key(path)
    if not target:
        return None
    report = getattr(owner, "koi_manage_last_report", None)
    for item in list(getattr(report, "items", []) or []):
        if _path_match_key(getattr(item, "path", "")) == target:
            return item

    context = None
    try:
        context = rb_cache.connect_resource_index()
        return batch_item_from_dict(rb_cache.get_resource_index_item(context.conn, path))
    except Exception:
        return None
    finally:
        if context is not None:
            try:
                context.conn.close()
            except Exception:
                pass


def selected_item(owner) -> BatchKoiItem | None:
    path = selected_card_path(owner)
    return find_item_by_path(owner, path) if path else None


def sync_item_to_index(owner, item: BatchKoiItem, *, previous_path: str | Path | None = None) -> None:
    if item is None or not getattr(item, "path", ""):
        return
    context = None
    try:
        context = rb_cache.connect_resource_index()
        root = ""
        recursive = True
        old_path = str(previous_path or getattr(item, "path", "") or "")
        root_record = rb_cache.get_resource_index_item_root(context.conn, old_path)
        if root_record is not None:
            _old_item, root, recursive = root_record
        if not root:
            folder = getattr(owner, "koi_manage_folder_line", None)
            root = folder.text().strip() if folder is not None else ""
        if not root:
            root = str(Path(getattr(item, "path", "")).parent)
        if previous_path and _path_match_key(previous_path) != _path_match_key(getattr(item, "path", "")):
            rb_cache.rename_resource_user_tag_path(context.conn, previous_path, getattr(item, "path", ""))
            rb_cache.delete_resource_index_paths(context.conn, [previous_path])
        rb_cache.put_resource_index_items(
            context.conn,
            root=root,
            recursive=recursive,
            items=[item],
            replace_root=False,
        )
        try:
            rb_cache.refresh_resource_index_root_count(context.conn, root=root)
        except Exception:
            pass
        try:
            # Precise single-item sync already updated the index row; re-stamp the
            # manifest signature so the next open is a clean hit (no full diff).
            rb_cache.refresh_resource_index_manifest(root, recursive=recursive, conn=context.conn)
        except Exception:
            pass
    except Exception:
        return
    finally:
        if context is not None:
            try:
                context.conn.close()
            except Exception:
                pass
