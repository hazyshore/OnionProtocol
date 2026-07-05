# 卡片浏览器标签元数据：读写用户标签和标签索引字段。
from __future__ import annotations

import json
from pathlib import Path

from core.koi_loader import resource_browser_cache as rb_cache
from ui.resource_browser_v2.browser.image_utils import _path_key
from ui.resource_browser_v2.browser.models import ResourceBrowserEntry


# 这个类块封装资源浏览器标签元数据Mixin，集中维护浏览器 UI 核心的状态和回调。
class ResourceBrowserTagMetadataMixin:

    # 这个函数块负责处理标签元数据路径，服务浏览器网格、侧栏或详情的当前运行路径。
    def _tag_metadata_path(self) -> Path:
        context = getattr(self, "_resource_cache_context", None)
        if context is not None:
            try:
                root = Path(context.cache_root)
                root.mkdir(parents=True, exist_ok=True)
                return root / "resource_tags.json"
            except Exception:
                pass
        root = rb_cache.default_cache_root()
        root.mkdir(parents=True, exist_ok=True)
        return root / "resource_tags.json"

    # 这个函数块负责处理global标签元数据路径，服务浏览器网格、侧栏或详情的当前运行路径。
    def _global_tag_metadata_path(self) -> Path:
        override = getattr(self, "_tag_metadata_global_path_override", None)
        if override:
            return Path(override)
        root = rb_cache.default_cache_root()
        root.mkdir(parents=True, exist_ok=True)
        return root / "resource_tag_settings.json"

    # 这个函数块负责处理标签元数据数据源键，服务浏览器网格、侧栏或详情的当前运行路径。
    def _tag_metadata_source_key(self, path: Path) -> str:
        try:
            return str(path.resolve(strict=False)).replace("\\", "/").rstrip("/").lower()
        except Exception:
            return str(path or "").replace("\\", "/").rstrip("/").lower()

    # 这个函数块负责读取标签元数据payload数据，隐藏底层格式差异。
    def _read_tag_metadata_payload(self, path: Path) -> dict:
        try:
            if not path.is_file():
                return {}
            raw = json.loads(path.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else {}
        except Exception:
            return {}

    # 这个函数块负责处理cleanfavorite标签，服务浏览器网格、侧栏或详情的当前运行路径。
    def _clean_favorite_tags(self, values: object) -> set[str]:
        return {
            str(value).strip()
            for value in list(values or [])
            if str(value).strip()
        }

    # 这个函数块负责处理clean标签groups，服务浏览器网格、侧栏或详情的当前运行路径。
    def _clean_tag_groups(self, values: object) -> list[dict[str, object]]:
        groups: list[dict[str, object]] = []
        for value in list(values or []):
            if not isinstance(value, dict):
                continue
            name = str(value.get("name", "") or "").strip()
            if not name:
                continue
            existing = next((group for group in groups if str(group.get("name", "")) == name), None)
            tags: list[str] = []
            for tag_value in list(value.get("tags") or []):
                tag = str(tag_value or "").strip()
                if tag and tag not in tags:
                    tags.append(tag)
            if existing is not None:
                merged = [
                    str(tag or "").strip()
                    for tag in list(existing.get("tags") or [])
                    if str(tag or "").strip()
                ]
                for tag in tags:
                    if tag not in merged:
                        merged.append(tag)
                existing["tags"] = merged
                if not str(existing.get("description", "") or "").strip():
                    existing["description"] = str(value.get("description", "") or "").strip()
                continue
            groups.append({
                "name": name,
                "description": str(value.get("description", "") or "").strip(),
                "tags": tags,
            })
        return groups

    # 这个函数块负责加载global标签settings数据，优先复用缓存并隔离读取细节。
    def _load_global_tag_settings(self, local_raw: dict, *, local_path: Path | None = None) -> None:
        global_path = self._global_tag_metadata_path()
        global_raw = self._read_tag_metadata_payload(global_path)
        favorites = self._clean_favorite_tags(global_raw.get("favorite_tags"))
        groups = self._clean_tag_groups(global_raw.get("tag_groups"))
        migrated_sources = {
            str(value).strip()
            for value in list(global_raw.get("migrated_local_sources") or [])
            if str(value).strip()
        }
        self._migrated_local_tag_setting_sources = migrated_sources
        local_source_key = self._tag_metadata_source_key(local_path) if local_path is not None else ""
        local_already_migrated = bool(local_source_key and local_source_key in migrated_sources)
        local_favorites = set()
        local_groups: list[dict[str, object]] = []
        if not local_already_migrated:
            local_favorites = self._clean_favorite_tags(local_raw.get("favorite_tags") if isinstance(local_raw, dict) else [])
            local_groups = self._clean_tag_groups(local_raw.get("tag_groups") if isinstance(local_raw, dict) else [])
        changed = False
        if local_favorites - favorites:
            favorites.update(local_favorites)
            changed = True
        if local_groups:
            by_name = {str(group.get("name", "")): group for group in groups}
            for group in local_groups:
                name = str(group.get("name", "") or "").strip()
                if not name:
                    continue
                existing = by_name.get(name)
                if existing is None:
                    groups.append(group)
                    by_name[name] = group
                    changed = True
                    continue
                merged = [
                    str(tag or "").strip()
                    for tag in list(existing.get("tags") or [])
                    if str(tag or "").strip()
                ]
                for tag in list(group.get("tags") or []):
                    tag_text = str(tag or "").strip()
                    if tag_text and tag_text not in merged:
                        merged.append(tag_text)
                        changed = True
                if merged != list(existing.get("tags") or []):
                    existing["tags"] = merged
                if not str(existing.get("description", "") or "").strip() and str(group.get("description", "") or "").strip():
                    existing["description"] = str(group.get("description", "") or "").strip()
                    changed = True
        self._favorite_tags = favorites
        self._tag_groups = groups
        if (local_favorites or local_groups) and local_source_key:
            migrated_sources.add(local_source_key)
            self._migrated_local_tag_setting_sources = migrated_sources
            changed = True
        if changed:
            self._save_global_tag_settings()

    # 这个函数块负责保存global标签settings数据，统一落盘格式和异常边界。
    def _save_global_tag_settings(self) -> None:
        try:
            path = self._global_tag_metadata_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(
                    {
                        "favorite_tags": sorted(
                            str(tag).strip()
                            for tag in getattr(self, "_favorite_tags", set())
                            if str(tag).strip()
                        ),
                        "tag_groups": self._normalized_tag_groups(),
                        "migrated_local_sources": sorted(
                            str(value).strip()
                            for value in getattr(self, "_migrated_local_tag_setting_sources", set())
                            if str(value).strip()
                        ),
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
        except Exception:
            pass

    # 这个函数块负责加载标签元数据数据，优先复用缓存并隔离读取细节。
    def _load_tag_metadata(self) -> dict[str, list[str]]:
        self._favorite_tags: set[str] = set()
        self._tag_groups: list[dict[str, object]] = []
        self._migrated_local_tag_setting_sources: set[str] = set()
        self._resource_folder_marks: dict[str, dict[str, object]] = {}
        self._resource_favorite_folders: list[str] = []
        try:
            path = self._tag_metadata_path()
            raw = self._read_tag_metadata_payload(path)
            if isinstance(raw, dict):
                self._load_global_tag_settings(raw, local_path=path)
                folder_marks: dict[str, dict[str, object]] = {}
                favorite_folders: list[str] = []
                for key, value in dict(raw.get("folder_marks") or {}).items():
                    if not isinstance(value, dict):
                        continue
                    mark_key = str(key or "").strip()
                    if not mark_key:
                        continue
                    mark: dict[str, object] = {}
                    path_text = str(value.get("path") or "").strip()
                    if path_text:
                        mark["path"] = path_text
                    if bool(value.get("favorite")):
                        mark["favorite"] = True
                    for color_key in ("text_color", "bg_color"):
                        color_value = str(value.get(color_key) or "").strip()
                        if color_value.startswith("#") and len(color_value) in {4, 7, 9}:
                            mark[color_key] = color_value
                    if mark:
                        folder_marks[mark_key] = mark
                        if mark.get("favorite"):
                            favorite_folders.append(path_text or mark_key)
                self._resource_folder_marks = folder_marks
                self._resource_favorite_folders = favorite_folders[:50]
            source = raw.get("tags_by_path", raw) if isinstance(raw, dict) else {}
            if not isinstance(source, dict):
                return {}
            result: dict[str, list[str]] = {}
            for key, values in source.items():
                tags = []
                for value in list(values or []):
                    text = str(value).strip()
                    if text and text not in tags:
                        tags.append(text)
                if tags:
                    result[str(key)] = tags
            return result
        except Exception:
            return {}

    # 这个函数块负责处理migrateloaded标签元数据到用户store，服务浏览器网格、侧栏或详情的当前运行路径。
    def _migrate_loaded_tag_metadata_to_user_store(self) -> None:
        if not getattr(self, "_tag_metadata", None):
            return
        conn = getattr(self, "_index_cache_conn", None)
        if conn is None:
            return
        changed = False
        for key, values in list(self._tag_metadata.items()):
            tags = [
                str(value).strip()
                for value in list(values or [])
                if str(value).strip()
            ]
            if not key or not tags:
                continue
            try:
                rb_cache.set_resource_user_tags(conn, key, tags)
                changed = True
            except Exception:
                pass
        if changed:
            self._tag_metadata = {}
            self._save_tag_metadata()

    # 这个函数块负责保存标签元数据数据，统一落盘格式和异常边界。
    def _save_tag_metadata(self) -> None:
        self._save_global_tag_settings()
        try:
            path = self._tag_metadata_path()
            path.write_text(
                json.dumps(
                    {
                        "tags_by_path": self._tag_metadata,
                        "favorite_tags": sorted(
                            str(tag).strip()
                            for tag in getattr(self, "_favorite_tags", set())
                            if str(tag).strip()
                        ),
                        "tag_groups": self._normalized_tag_groups(),
                        "folder_marks": self._normalized_folder_marks(),
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
        except Exception:
            pass

    # 这个函数块负责处理normalized文件夹marks，服务浏览器网格、侧栏或详情的当前运行路径。
    def _normalized_folder_marks(self) -> dict[str, dict[str, object]]:
        marks: dict[str, dict[str, object]] = {}
        favorites: list[str] = []
        for key, value in dict(getattr(self, "_resource_folder_marks", {}) or {}).items():
            if not isinstance(value, dict):
                continue
            mark_key = str(key or "").strip()
            if not mark_key:
                continue
            mark: dict[str, object] = {}
            path_text = str(value.get("path") or "").strip()
            if path_text:
                mark["path"] = path_text
            if bool(value.get("favorite")):
                mark["favorite"] = True
            for color_key in ("text_color", "bg_color"):
                color_value = str(value.get(color_key) or "").strip()
                if color_value.startswith("#") and len(color_value) in {4, 7, 9}:
                    mark[color_key] = color_value
            if mark.get("favorite") or mark.get("text_color") or mark.get("bg_color"):
                marks[mark_key] = mark
                if mark.get("favorite"):
                    favorites.append(path_text or mark_key)
        self._resource_folder_marks = marks
        self._resource_favorite_folders = favorites[:50]
        return marks

    # 这个函数块负责处理路径after文件夹移动，服务浏览器网格、侧栏或详情的当前运行路径。
    def _path_after_folder_move(self, path: str | Path, old_folder: str | Path, new_folder: str | Path) -> Path:
        old_dir = Path(old_folder).resolve(strict=False)
        new_dir = Path(new_folder).resolve(strict=False)
        source = Path(path).resolve(strict=False)
        try:
            rel = source.relative_to(old_dir)
        except Exception:
            old_key = _path_key(old_dir)
            source_key = _path_key(source)
            rel_text = source_key[len(old_key):].lstrip("/") if old_key and source_key.startswith(old_key) else ""
            rel = Path(*rel_text.split("/")) if rel_text else Path()
        return (new_dir / rel).resolve(strict=False)

    # 这个函数块负责处理migrate文件夹元数据after移动，服务浏览器网格、侧栏或详情的当前运行路径。
    def _migrate_folder_metadata_after_move(self, old_folder: str | Path, new_folder: str | Path) -> dict[str, int]:
        old_key = _path_key(Path(old_folder).resolve(strict=False))
        new_key = _path_key(Path(new_folder).resolve(strict=False))
        if not old_key or not new_key or old_key == new_key:
            return {"marks": 0, "favorites": 0, "recent": 0}

        migrated_marks = 0
        next_marks: dict[str, dict[str, object]] = {}
        for key, value in dict(getattr(self, "_resource_folder_marks", {}) or {}).items():
            mark_key = str(key or "").strip()
            mark = dict(value) if isinstance(value, dict) else {}
            if mark_key == old_key or mark_key.startswith(old_key + "/"):
                source = str(mark.get("path") or mark_key)
                next_path = self._path_after_folder_move(source, old_folder, new_folder)
                next_key = _path_key(next_path)
                mark["path"] = str(next_path)
                next_marks[next_key] = mark
                migrated_marks += 1
            else:
                next_marks[mark_key] = mark
        self._resource_folder_marks = next_marks

        # 这个函数块负责处理migrate路径list，服务浏览器网格、侧栏或详情的当前运行路径。
        def migrate_path_list(values: list[object]) -> tuple[list[str], int]:
            out: list[str] = []
            seen: set[str] = set()
            changed = 0
            for raw in list(values or []):
                text = str(raw or "").strip()
                if not text:
                    continue
                key = _path_key(Path(text).resolve(strict=False))
                if key == old_key or key.startswith(old_key + "/"):
                    text = str(self._path_after_folder_move(text, old_folder, new_folder))
                    key = _path_key(Path(text).resolve(strict=False))
                    changed += 1
                if key and key not in seen:
                    out.append(text)
                    seen.add(key)
            return out, changed

        self._resource_favorite_folders, migrated_favorites = migrate_path_list(
            list(getattr(self, "_resource_favorite_folders", []) or [])
        )
        self._resource_recent_folders, migrated_recent = migrate_path_list(
            list(getattr(self, "_resource_recent_folders", []) or [])
        )
        self._normalized_folder_marks()
        if migrated_marks or migrated_favorites or migrated_recent:
            self._save_tag_metadata()
        return {
            "marks": migrated_marks,
            "favorites": migrated_favorites,
            "recent": migrated_recent,
        }

    # 这个函数块负责处理normalized标签groups，服务浏览器网格、侧栏或详情的当前运行路径。
    def _normalized_tag_groups(self) -> list[dict[str, object]]:
        groups: list[dict[str, object]] = []
        seen: set[str] = set()
        for value in list(getattr(self, "_tag_groups", []) or []):
            if not isinstance(value, dict):
                continue
            name = str(value.get("name", "") or "").strip()
            if not name or name in seen:
                continue
            seen.add(name)
            tags: list[str] = []
            for tag_value in list(value.get("tags") or []):
                tag = str(tag_value or "").strip()
                if tag and tag not in tags:
                    tags.append(tag)
            groups.append({
                "name": name,
                "description": str(value.get("description", "") or "").strip(),
                "tags": tags,
            })
        self._tag_groups = groups
        return groups

    # 这个函数块负责应用标签元数据到条目结果，把后台数据转换为当前 UI 状态。
    def _apply_tag_metadata_to_entries(self) -> None:
        conn = getattr(self, "_index_cache_conn", None)
        if conn is not None and self.entries:
            try:
                tags_by_key = rb_cache.get_resource_user_tags_for_paths(
                    conn,
                    [entry.path for entry in self.entries],
                )
                for entry in self.entries:
                    entry.tags = list(tags_by_key.get(_path_key(entry.path), []))
                return
            except Exception:
                pass
        for entry in self.entries:
            entry.tags = list(self._tag_metadata.get(_path_key(entry.path), []))

    # 这个函数块负责设置条目用户标签状态，确保相关控件和缓存同步变化。
    def _set_entry_user_tags(self, entry: ResourceBrowserEntry, tags: list[str]) -> list[str]:
        clean: list[str] = []
        for tag in tags:
            text = str(tag).strip()
            if text and text not in clean:
                clean.append(text)
        conn = getattr(self, "_index_cache_conn", None)
        if conn is not None:
            try:
                clean = rb_cache.set_resource_user_tags(conn, entry.path, clean)
                entry.tags = list(clean)
                self._tag_metadata.pop(_path_key(entry.path), None)
                return clean
            except Exception:
                pass
        entry.tags = clean
        key = _path_key(entry.path)
        if clean:
            self._tag_metadata[key] = clean
        else:
            self._tag_metadata.pop(key, None)
        return clean

    # 这个函数块负责处理条目auto标签，服务浏览器网格、侧栏或详情的当前运行路径。
    def _entry_auto_tags(self, entry: ResourceBrowserEntry) -> list[str]:
        return [
            str(tag).strip()
            for tag in list(getattr(entry, "auto_tags", []) or [])
            if str(tag).strip()
        ]

    # 这个函数块负责处理条目manual标签，服务浏览器网格、侧栏或详情的当前运行路径。
    def _entry_manual_tags(self, entry: ResourceBrowserEntry) -> list[str]:
        return [
            str(tag).strip()
            for tag in list(getattr(entry, "tags", []) or [])
            if str(tag).strip()
        ]

    # 这个函数块负责处理条目all标签，服务浏览器网格、侧栏或详情的当前运行路径。
    def _entry_all_tags(self, entry: ResourceBrowserEntry) -> list[str]:
        clean: list[str] = []
        for tag in self._entry_auto_tags(entry) + self._entry_manual_tags(entry):
            if tag and tag not in clean:
                clean.append(tag)
        return clean

    # 这个函数块负责处理索引标签counts，服务浏览器网格、侧栏或详情的当前运行路径。
    def _index_tag_counts(self, *, file_type: str = "", source: str = "") -> dict[str, int]:
        if not getattr(self, "_index_mode", False) or getattr(self, "_index_cache_conn", None) is None:
            return {}
        roots_getter = getattr(self, "_index_query_roots", None)
        roots = roots_getter() if callable(roots_getter) else []
        if not roots:
            return {}
        try:
            return rb_cache.resource_index_tag_counts(
                self._index_cache_conn,
                roots=roots,
                file_type=file_type,
                source=source,
            )
        except Exception:
            return {}

    # 这个函数块负责处理标签isautomatic，服务浏览器网格、侧栏或详情的当前运行路径。
    def _tag_is_automatic(self, entry: ResourceBrowserEntry, tag: str) -> bool:
        return str(tag or "").strip() in self._entry_auto_tags(entry)

    # 这个函数块负责处理标签ishiddenautonoise，服务浏览器网格、侧栏或详情的当前运行路径。
    def _tag_is_hidden_auto_noise(self, tag: str) -> bool:
        text = str(tag or "").strip()
        return bool(text and text.isdigit() and not self._tag_has_manual_usage(text))

    # 这个函数块负责处理标签hasmanualusage，服务浏览器网格、侧栏或详情的当前运行路径。
    def _tag_has_manual_usage(self, tag: str) -> bool:
        tag = str(tag or "").strip()
        if not tag:
            return False
        conn = getattr(self, "_index_cache_conn", None)
        if conn is not None and getattr(self, "_index_mode", False):
            try:
                roots_getter = getattr(self, "_index_query_roots", None)
                roots = roots_getter() if callable(roots_getter) else []
                return rb_cache.resource_user_tag_counts(conn, roots=roots).get(tag, 0) > 0
            except Exception:
                pass
        for values in self._tag_metadata.values():
            if tag in [str(value).strip() for value in list(values or [])]:
                return True
        return any(tag in self._entry_manual_tags(entry) for entry in self.entries)

    # 这个函数块负责处理all标签，服务浏览器网格、侧栏或详情的当前运行路径。
    def _all_tags(self) -> list[str]:
        index_counts = self._index_tag_counts()
        if index_counts:
            tags = set(index_counts.keys())
            for values in self._tag_metadata.values():
                tags.update(str(value).strip() for value in list(values or []) if str(value).strip())
            return sorted((tag for tag in tags if not self._tag_is_hidden_auto_noise(tag)), key=lambda text: text.lower())
        tags: set[str] = set()
        for entry in self.entries:
            tags.update(self._entry_all_tags(entry))
        return sorted((tag for tag in tags if not self._tag_is_hidden_auto_noise(tag)), key=lambda text: text.lower())

    # 这个函数块负责处理标签counts，服务浏览器网格、侧栏或详情的当前运行路径。
    def _tag_counts(self) -> dict[str, int]:
        index_counts = self._index_tag_counts()
        if index_counts:
            counts = dict(index_counts)
            for values in self._tag_metadata.values():
                for value in list(values or []):
                    tag = str(value).strip()
                    if tag and not self._tag_is_hidden_auto_noise(tag):
                        counts.setdefault(tag, 0)
            return counts
        counts: dict[str, int] = {}
        for entry in self.entries:
            for tag in self._entry_all_tags(entry):
                counts[tag] = counts.get(tag, 0) + 1
        for tag in list(counts):
            if self._tag_is_hidden_auto_noise(tag):
                counts.pop(tag, None)
        return counts

    # 这个函数块负责收集用户手动标签，供添加标签面板推荐使用，避免自动识别标签挤占推荐位。
    def _manual_tags(self) -> list[str]:
        counts = self._manual_tag_counts()
        return sorted(counts.keys(), key=lambda text: text.lower())

    # 这个函数块负责统计用户手动标签次数，只读用户标签存储和 entry.tags，不合并 auto_tags。
    def _manual_tag_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        conn = getattr(self, "_index_cache_conn", None)
        if conn is not None and getattr(self, "_index_mode", False):
            try:
                roots_getter = getattr(self, "_index_query_roots", None)
                roots = roots_getter() if callable(roots_getter) else []
                counts.update(rb_cache.resource_user_tag_counts(conn, roots=roots))
            except Exception:
                pass
        for values in getattr(self, "_tag_metadata", {}).values():
            seen: set[str] = set()
            for value in list(values or []):
                tag = str(value).strip()
                if tag and tag not in seen:
                    counts[tag] = counts.get(tag, 0) + 1
                    seen.add(tag)
        for entry in getattr(self, "entries", []) or []:
            seen = set()
            for tag in self._entry_manual_tags(entry):
                if tag and tag not in seen:
                    counts.setdefault(tag, 0)
                    seen.add(tag)
        for tag in list(counts):
            if self._tag_is_hidden_auto_noise(tag):
                counts.pop(tag, None)
        return counts

    # 这个函数块负责设置条目标签状态，确保相关控件和缓存同步变化。
    def _set_entry_tags(self, entry: ResourceBrowserEntry, tags: list[str]) -> None:
        clean: list[str] = []
        for tag in tags:
            text = str(tag).strip()
            if text and text not in clean:
                clean.append(text)
        self._set_entry_user_tags(entry, clean)
        self._save_tag_metadata()
        self._store_report_entries(self.report, self.entries)
        self._store_persistent_browser_snapshot()
