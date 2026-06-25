# 卡片浏览器扫描缓存：读取和复用卡片管理扫描报告缓存。
from __future__ import annotations

from dataclasses import fields
from pathlib import Path

from core.koi_loader import resource_browser_cache as rb_cache
from core.koi_tools import BatchKoiItem, BatchKoiReport
from ui.resource_browser_v2.indexing.scan_filters import _prune_missing_manage_report_items


# 这个函数块负责处理batch报告来源dict，保持旧扫描数据和 v2 索引服务一致。
def _batch_report_from_dict(data: dict) -> BatchKoiReport:
    item_fields = {field.name for field in fields(BatchKoiItem)}
    report_fields = {field.name for field in fields(BatchKoiReport)}
    raw_items = list(data.get("items") or [])
    items = [
        BatchKoiItem(**{key: value for key, value in dict(raw).items() if key in item_fields})
        for raw in raw_items
        if isinstance(raw, dict)
    ]
    payload = {key: value for key, value in data.items() if key in report_fields and key != "items"}
    payload["items"] = items
    report = BatchKoiReport(**payload)
    try:
        if int(getattr(report, "scanned_files", 0) or 0) > len(items):
            setattr(report, "_report_items_limited", True)
    except Exception:
        pass
    return report


# 这个函数块负责处理扫描缓存键，保持旧扫描数据和 v2 索引服务一致。
def _scan_cache_keys(options: dict) -> tuple[str, str]:
    if options.get("options_key") and options.get("signature"):
        return str(options["options_key"]), str(options["signature"])
    options_key = rb_cache.scan_options_key(
        folder=options["folder"],
        recursive=options["recursive"],
        game=options["game"],
        game_mods_path=options["mods"],
        repository_path=options["repo"],
        check_dependencies=options["check_dependencies"],
        mods_by_game=options["mods_by_game"],
    )
    card_type_filter = str(options.get("card_type_filter", "all") or "all").strip().lower()
    if card_type_filter != "all":
        options_key = f"{options_key}:type-{card_type_filter}"
    signature = rb_cache.scan_report_signature(
        folder=options["folder"],
        recursive=options["recursive"],
        game=options["game"],
        game_mods_path=options["mods"],
        repository_path=options["repo"],
        check_dependencies=options["check_dependencies"],
        mods_by_game=options["mods_by_game"],
    )
    return options_key, signature


# 这个函数块负责处理扫描依赖签名，保持旧扫描数据和 v2 索引服务一致。
def _scan_dependency_signature(options: dict) -> str:
    if options.get("dependency_signature"):
        return str(options["dependency_signature"])
    return rb_cache.scan_dependency_signature(
        game=options["game"],
        game_mods_path=options["mods"],
        repository_path=options["repo"],
        check_dependencies=options["check_dependencies"],
        mods_by_game=options["mods_by_game"],
    )


# 这个函数块负责处理streaming扫描缓存键，保持旧扫描数据和 v2 索引服务一致。
def _streaming_scan_cache_keys(options: dict) -> tuple[str, str]:
    options_key = rb_cache.scan_options_key(
        folder=options["folder"],
        recursive=options["recursive"],
        game=options["game"],
        game_mods_path=options["mods"],
        repository_path=options["repo"],
        check_dependencies=options["check_dependencies"],
        mods_by_game=options["mods_by_game"],
    )
    card_type_filter = str(options.get("card_type_filter", "all") or "all").strip().lower()
    if card_type_filter != "all":
        options_key = f"{options_key}:type-{card_type_filter}"
    return options_key, f"streaming-index-v{rb_cache.RESOURCE_INDEX_VERSION}"


# 这个函数块负责处理扫描条目缓存键，保持旧扫描数据和 v2 索引服务一致。
def _scan_item_cache_key(folder: str, path: str | Path) -> str:
    file_path = Path(path)
    try:
        root = Path(folder).resolve(strict=False)
        return str(file_path.resolve(strict=False).relative_to(root)).replace("\\", "/").rstrip("/").lower()
    except Exception:
        return str(file_path.resolve(strict=False)).replace("\\", "/").rstrip("/").lower()


# 这个函数块负责保存管理页资源索引结果，便于索引或缩略图后续复用。 这里兼容旧卡片管理扫描入口。
def _store_manage_resource_index(options: dict, report: BatchKoiReport) -> int:
    ctx = None
    try:
        ctx = rb_cache.connect_resource_index()
        return rb_cache.put_resource_index_items(
            ctx.conn,
            root=options["folder"],
            recursive=bool(options.get("recursive", True)),
            items=[item.to_dict() for item in list(getattr(report, "items", []) or [])],
        )
    except Exception:
        return 0
    finally:
        if ctx is not None:
            try:
                ctx.conn.close()
            except Exception:
                pass


# 这个函数块负责处理管理页资源索引count，保持旧扫描数据和 v2 索引服务一致。
def _manage_resource_index_count(options: dict) -> int:
    ctx = None
    try:
        ctx = rb_cache.connect_resource_index()
        return int(rb_cache.resource_index_stats(ctx.conn, root=options["folder"]).get("total", 0) or 0)
    except Exception:
        return 0
    finally:
        if ctx is not None:
            try:
                ctx.conn.close()
            except Exception:
                pass


# 这个函数块负责处理管理页资源索引stats，保持旧扫描数据和 v2 索引服务一致。
def _manage_resource_index_stats(options: dict) -> dict[str, int]:
    ctx = None
    try:
        ctx = rb_cache.connect_resource_index()
        return {
            str(key): int(value or 0)
            for key, value in rb_cache.resource_index_stats(ctx.conn, root=options["folder"]).items()
        }
    except Exception:
        return {}
    finally:
        if ctx is not None:
            try:
                ctx.conn.close()
            except Exception:
                pass


# 这个函数块负责加载管理页资源索引reusable条目数据，优先复用缓存并隔离读取细节。 这里兼容旧卡片管理扫描入口。
def _load_manage_resource_index_reusable_items(options: dict) -> dict[str, BatchKoiItem]:
    ctx = None
    try:
        ctx = rb_cache.connect_resource_index()
        records = rb_cache.get_reusable_resource_index_items(
            ctx.conn,
            root=options["folder"],
            recursive=bool(options.get("recursive", True)),
        )
        item_fields = {field.name for field in fields(BatchKoiItem)}
        reusable: dict[str, BatchKoiItem] = {}
        for key, raw_item in records.items():
            if not isinstance(raw_item, dict):
                continue
            try:
                reusable[str(key)] = BatchKoiItem(
                    **{field_name: value for field_name, value in raw_item.items() if field_name in item_fields}
                )
            except Exception:
                continue
        return reusable
    except Exception:
        return {}
    finally:
        if ctx is not None:
            try:
                ctx.conn.close()
            except Exception:
                pass


# 这个函数块负责加载管理页扫描条目缓存数据，优先复用缓存并隔离读取细节。 这里兼容旧卡片管理扫描入口。
def _load_manage_scan_item_cache(options: dict) -> dict[str, BatchKoiItem]:
    ctx = None
    try:
        options_key, _signature = _scan_cache_keys(options)
        dependency_signature = _scan_dependency_signature(options)
        ctx = rb_cache.connect_for_folder(options["folder"])
        records = rb_cache.get_scan_item_cache(
            ctx.conn,
            folder=options["folder"],
            options_key=options_key,
            dependency_signature=dependency_signature,
        )
        item_fields = {field.name for field in fields(BatchKoiItem)}
        reusable: dict[str, BatchKoiItem] = {}
        for path in Path(options["folder"]).glob("**/*.png" if options["recursive"] else "*.png"):
            if not path.is_file() or any(part.lower() == rb_cache.LOCAL_RESOURCE_CACHE_DIR for part in path.parts):
                continue
            path_key = _scan_item_cache_key(options["folder"], path)
            record = records.get(path_key)
            if not record:
                continue
            try:
                stat = path.stat()
                if int(record.get("file_size", -1)) != int(stat.st_size):
                    continue
                if int(record.get("mtime_ns", -1)) != int(stat.st_mtime_ns):
                    continue
                raw_item = dict(record.get("item") or {})
                reusable[str(path.resolve(strict=False)).replace("\\", "/").rstrip("/").lower()] = BatchKoiItem(
                    **{key: value for key, value in raw_item.items() if key in item_fields}
                )
            except Exception:
                continue
        return reusable
    except Exception:
        return {}
    finally:
        if ctx is not None:
            try:
                ctx.conn.close()
            except Exception:
                pass


# 这个函数块负责加载管理页incrementalreusable条目数据，优先复用缓存并隔离读取细节。 这里兼容旧卡片管理扫描入口。
def _load_manage_incremental_reusable_items(options: dict) -> dict[str, BatchKoiItem]:
    reusable = _load_manage_scan_item_cache(options)
    if bool(options.get("check_dependencies")):
        return reusable
    for key, item in _load_manage_resource_index_reusable_items(options).items():
        reusable.setdefault(key, item)
    return reusable


# 这个函数块负责加载管理页扫描缓存数据，优先复用缓存并隔离读取细节。 这里兼容旧卡片管理扫描入口。
def _load_manage_scan_cache(options: dict) -> BatchKoiReport | None:
    ctx = None
    try:
        options_key, signature = _scan_cache_keys(options)
        ctx = rb_cache.connect_for_folder(options["folder"])
        data = rb_cache.get_scan_report(
            ctx.conn,
            folder=options["folder"],
            options_key=options_key,
            signature=signature,
        )
        if not isinstance(data, dict):
            return None
        report = _batch_report_from_dict(data)
        if _prune_missing_manage_report_items(report):
            dependency_signature = _scan_dependency_signature(options)
            rb_cache.put_scan_report(
                ctx.conn,
                folder=options["folder"],
                options_key=options_key,
                signature=signature,
                report=report.to_dict(),
            )
            rb_cache.put_scan_item_cache(
                ctx.conn,
                folder=options["folder"],
                options_key=options_key,
                dependency_signature=dependency_signature,
                items=[item.to_dict() for item in list(getattr(report, "items", []) or [])],
            )
            index_count = _manage_resource_index_count(options) if options.get("streaming_index") else _store_manage_resource_index(options, report)
            rb_cache.write_scan_report_manifest(
                options["folder"],
                options_key=options_key,
                signature=signature,
                item_count=len(getattr(report, "items", []) or []),
                index_count=index_count,
            )
        else:
            index_count = _manage_resource_index_count(options) if options.get("streaming_index") else _store_manage_resource_index(options, report)
            rb_cache.write_scan_report_manifest(
                options["folder"],
                options_key=options_key,
                signature=signature,
                item_count=len(getattr(report, "items", []) or []),
                index_count=index_count,
            )
        return report
    except Exception:
        return None
    finally:
        if ctx is not None:
            try:
                ctx.conn.close()
            except Exception:
                pass


# 这个函数块负责保存管理页扫描缓存结果，便于索引或缩略图后续复用。 这里兼容旧卡片管理扫描入口。
def _store_manage_scan_cache(options: dict, report: BatchKoiReport) -> None:
    ctx = None
    try:
        options_key, signature = _scan_cache_keys(options)
        dependency_signature = _scan_dependency_signature(options)
        ctx = rb_cache.connect_for_folder(options["folder"])
        rb_cache.put_scan_report(
            ctx.conn,
            folder=options["folder"],
            options_key=options_key,
            signature=signature,
            report=report.to_dict(),
        )
        rb_cache.put_scan_item_cache(
            ctx.conn,
            folder=options["folder"],
            options_key=options_key,
            dependency_signature=dependency_signature,
            items=[item.to_dict() for item in list(getattr(report, "items", []) or [])],
        )
        index_count = _manage_resource_index_count(options) if options.get("streaming_index") else _store_manage_resource_index(options, report)
        rb_cache.write_scan_report_manifest(
            options["folder"],
            options_key=options_key,
            signature=signature,
            item_count=len(getattr(report, "items", []) or []),
            index_count=index_count,
        )
    except Exception:
        pass
    finally:
        if ctx is not None:
            try:
                ctx.conn.close()
            except Exception:
                pass
