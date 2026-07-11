"""Dependency result table construction and selection scope."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt

from PySide6.QtWidgets import (
    QTableWidgetItem,
)

from ui.resource_browser_v2.file_ops import _path_match_key

from core.koi_loader.models import ZipmodScanResult

from core.koi_loader.zipmod_cache import AUTHOR_ORGANIZE_FOLDER


from ui.mod_repository.common import (
    _mod_check_queue_req_detail,
    _mod_check_queue_req_guid,
)


MOD_USAGE_CARD_PATH_ROLE = int(Qt.ItemDataRole.UserRole.value) + 3

MOD_USAGE_GUID_ROLE = int(Qt.ItemDataRole.UserRole.value) + 4

MOD_USAGE_ROW_ID_ROLE = int(Qt.ItemDataRole.UserRole.value) + 5

COPYABLE_LOCAL_STATUSES = {"仓库可补", "GUID命中需确认", "Shader仓库有"}

SCENE_AUTHOR_ORGANIZE_FOLDER = "ForStudioScenesLoading"


def _queue_report_local_status(report, req) -> tuple[str, str, str]:
    guid = _mod_check_queue_req_guid(req)
    resolution = (
        report.resolution_for(guid)
        if report is not None and hasattr(report, "resolution_for")
        else None
    )
    status = str(getattr(resolution, "status", "") or "").strip().lower()
    if status == "installed":
        label = "已安装"
    elif status == "available":
        label = "仓库可补"
    elif status == "guid_only":
        label = "GUID命中需确认"
    elif status == "mismatch":
        label = "版本不匹配"
    else:
        label = "仓库未找到"
    mod_name = str(getattr(resolution, "mod_name", "") or "")
    path = str(
        getattr(resolution, "path", "")
        or getattr(resolution, "relative_path", "")
        or ""
    )
    return label, mod_name, path


def _queue_report_shader_status(report, shader_req) -> tuple[str, str, str, str]:
    shader_name = str(getattr(shader_req, "shader_name", "") or "").strip()
    resolution = (
        report.shader_resolution_for(shader_name)
        if report is not None and hasattr(report, "shader_resolution_for")
        else None
    )
    status = str(getattr(resolution, "status", "") or "").strip().lower()
    if status == "installed":
        label = "Shader已安装"
    elif status == "available":
        label = "Shader仓库有"
    else:
        label = "Shader缺失"
    mod_name = str(getattr(resolution, "mod_name", "") or "")
    path = str(
        getattr(resolution, "path", "")
        or getattr(resolution, "relative_path", "")
        or ""
    )
    diagnostic = str(getattr(resolution, "diagnostic", "") or "")
    return label, mod_name, path, diagnostic


def _mod_check_queue_card_type_label(card_type: str) -> str:
    value = str(card_type or "").strip().lower()
    if value == "scene":
        return "场景卡"
    if value == "coordinate":
        return "服装卡"
    return "角色卡"


def _target_folder_for_mod_requirement(card_type: str, source: str) -> str:
    card_type = str(card_type or "").strip().lower()
    source = str(source or "").strip().lower()
    if card_type == "scene" and source.startswith("scene_modid"):
        return SCENE_AUTHOR_ORGANIZE_FOLDER
    return AUTHOR_ORGANIZE_FOLDER


def _mod_requirement_source_label(card_type: str, source: str) -> str:
    source = str(source or "").strip().lower()
    if str(card_type or "").strip().lower() == "scene":
        if source.startswith("scene_modid"):
            return "场景本体"
        if source.startswith("scene_embedded_kkex"):
            return "内嵌角色"
    return ""


def _merge_zipmod_scans(
    scans: list[object], *, root: str = ""
) -> ZipmodScanResult | None:
    usable = [scan for scan in scans if scan is not None]
    if not usable:
        return None
    merged = ZipmodScanResult(
        root=root or ";".join(str(getattr(scan, "root", "") or "") for scan in usable)
    )
    for scan in usable:
        for guid, info in (getattr(scan, "index", {}) or {}).items():
            key = str(guid or "").strip().lower()
            if not key:
                continue
            if key in merged.index:
                merged.duplicates.append(info)
            else:
                merged.index[key] = info
        merged.duplicates.extend(list(getattr(scan, "duplicates", []) or []))
        merged.bad_files.extend(list(getattr(scan, "bad_files", []) or []))
        merged.warnings.extend(list(getattr(scan, "warnings", []) or []))
    return merged


def _initial_cloud_status_for_mod_usage(self, guid: str, local_status: str) -> str:
    if local_status not in {"仓库未找到", "Shader缺失"}:
        return ""
    return "未检查"


def _build_mod_usage_rows_from_reports(
    self, paths: list[str], reports: dict[str, object]
) -> list[dict[str, str]]:
    from ui.mod_repository.check_queue import (
        _mod_check_queue_metadata_for_path,
        _queue_card_game,
    )

    rows: list[dict[str, str]] = []
    for path in paths:
        report = reports.get(_path_match_key(path))
        if report is None:
            continue
        card_path = str(getattr(report, "card_path", "") or path)
        card_name = Path(card_path).name
        game = str(
            getattr(report, "game", "") or _queue_card_game(self, path) or ""
        ).upper()
        card_type = (
            str(
                getattr(report, "card_type", "")
                or _mod_check_queue_metadata_for_path(self, path).get("file_type", "")
                or ""
            )
            .strip()
            .lower()
        )
        for req in getattr(report, "required", []) or []:
            guid = _mod_check_queue_req_guid(req)
            if not guid:
                continue
            local_status, mod_name, mod_path = _queue_report_local_status(report, req)
            resolution = (
                report.resolution_for(guid)
                if hasattr(report, "resolution_for")
                else None
            )
            source = str(getattr(req, "source", "") or "")
            target_folder = _target_folder_for_mod_requirement(card_type, source)
            source_label = _mod_requirement_source_label(card_type, source)
            rows.append(
                {
                    "card": card_name,
                    "card_path": card_path,
                    "card_type": card_type,
                    "game": game,
                    "guid": guid,
                    "shader_name": "",
                    "category": str(getattr(req, "category", "") or ""),
                    "slot": str(getattr(req, "slot", "") or ""),
                    "property_name": str(getattr(req, "property_name", "") or ""),
                    "local_status": local_status,
                    "cloud_status": _initial_cloud_status_for_mod_usage(
                        self, guid, local_status
                    ),
                    "cloud_name": "",
                    "mod_name": mod_name,
                    "source": source,
                    "source_label": source_label,
                    "target_folder": target_folder,
                    "detail": _mod_check_queue_req_detail(req),
                    "diagnostic": str(getattr(resolution, "diagnostic", "") or ""),
                    "path": mod_path,
                }
            )
        for shader_req in getattr(report, "shader_required", []) or []:
            shader_name = str(getattr(shader_req, "shader_name", "") or "").strip()
            if not shader_name:
                continue
            local_status, mod_name, mod_path, diagnostic = _queue_report_shader_status(
                report, shader_req
            )
            samples = list(getattr(shader_req, "sample_materials", []) or [])
            detail = f"MaterialEditor Shader | materials={getattr(shader_req, 'material_count', 0) or 0}"
            if samples:
                detail += " | " + ", ".join(str(item) for item in samples[:4])
            rows.append(
                {
                    "card": card_name,
                    "card_path": card_path,
                    "card_type": card_type,
                    "game": game,
                    "guid": "",
                    "shader_name": shader_name,
                    "local_status": local_status,
                    "cloud_status": _initial_cloud_status_for_mod_usage(
                        self, "", local_status
                    ),
                    "cloud_name": "",
                    "mod_name": mod_name or shader_name,
                    "source": "materialeditor_shader",
                    "source_label": "",
                    "target_folder": AUTHOR_ORGANIZE_FOLDER,
                    "detail": detail,
                    "diagnostic": diagnostic,
                    "path": mod_path,
                }
            )
    return rows


def _mod_usage_item(value: object, row: dict[str, str]) -> QTableWidgetItem:
    item = QTableWidgetItem(str(value or ""))
    item.setData(MOD_USAGE_CARD_PATH_ROLE, row.get("card_path", ""))
    item.setData(MOD_USAGE_GUID_ROLE, row.get("guid", ""))
    item.setData(MOD_USAGE_ROW_ID_ROLE, row.get("_usage_row_id", ""))
    tip_parts = [
        f"卡片：{row.get('card_path', '')}",
    ]
    if row.get("guid"):
        tip_parts.append(f"GUID：{row.get('guid', '')}")
    if row.get("shader_name"):
        tip_parts.append(f"Shader：{row.get('shader_name', '')}")
    if row.get("detail"):
        tip_parts.append(f"详情：{row.get('detail')}")
    if row.get("source_label"):
        tip_parts.append(f"来源：{row.get('source_label')}")
    if row.get("target_folder"):
        tip_parts.append(f"复制目标：Mods/{row.get('target_folder')}/作者名")
    if row.get("diagnostic"):
        tip_parts.append(f"诊断：{row.get('diagnostic')}")
    if row.get("_cloud_candidates"):
        tip_parts.append(f"云端候选：{len(row.get('_cloud_candidates') or [])} 个")
    if row.get("path"):
        tip_parts.append(f"路径：{row.get('path')}")
    item.setToolTip("\n".join(part for part in tip_parts if part))
    local_status = row.get("local_status", "")
    cloud_status = row.get("cloud_status", "")
    if cloud_status in {"云端可补", "云端Shader可补"}:
        item.setForeground(Qt.GlobalColor.darkCyan)
    elif cloud_status == "云端多候选需确认":
        item.setForeground(Qt.GlobalColor.darkMagenta)
    elif local_status == "仓库未找到":
        item.setForeground(Qt.GlobalColor.red)
    elif local_status == "仓库可补":
        item.setForeground(Qt.GlobalColor.darkYellow)
    elif local_status in {"GUID命中需确认", "版本不匹配", "Shader缺失"}:
        item.setForeground(Qt.GlobalColor.darkMagenta)
    elif local_status == "Shader仓库有":
        item.setForeground(Qt.GlobalColor.darkYellow)
    elif local_status in {"已安装", "已下载", "已下载到仓库"}:
        item.setForeground(Qt.GlobalColor.darkGreen)
    elif local_status == "Shader已安装":
        item.setForeground(Qt.GlobalColor.darkGreen)
    return item


def _mod_usage_filter_accepts(row: dict[str, str], mode: str) -> bool:
    if mode == "all":
        return True
    if mode == "installed":
        return row.get("local_status") == "已安装"
    if mode == "missing":
        return row.get("local_status") in {
            "仓库可补",
            "仓库未找到",
            "GUID命中需确认",
            "版本不匹配",
            "Shader仓库有",
            "Shader缺失",
        }
    if mode == "available":
        return row.get("local_status") in COPYABLE_LOCAL_STATUSES
    if mode == "not_found":
        return row.get("local_status") == "仓库未找到"
    if mode == "cloud_available":
        return row.get("cloud_status") in {"云端可补", "云端Shader可补"}
    if mode == "cloud_checked":
        return bool(row.get("cloud_status")) and row.get("cloud_status") != "未检查"
    return True


def _ensure_mod_usage_row_ids(rows: list[dict[str, str]]) -> None:
    for index, row in enumerate(rows):
        if not row.get("_usage_row_id"):
            card = _path_match_key(row.get("card_path", ""))
            guid = str(row.get("guid", "") or "").strip().lower()
            shader_name = str(row.get("shader_name", "") or "").strip().lower()
            target_folder = str(row.get("target_folder", "") or "").strip().lower()
            row["_usage_row_id"] = (
                f"{index}:{card}:{guid or shader_name}:{target_folder}"
            )


def _selected_mod_usage_row_ids(self) -> set[str]:
    table = getattr(self, "koi_zipmod_mod_usage_table", None)
    if table is None:
        return set()
    selection = table.selectionModel()
    selected_rows = selection.selectedRows() if selection is not None else []
    row_ids: set[str] = set()
    for index in selected_rows:
        item = table.item(int(index.row()), 0)
        if item is None:
            continue
        row_id = str(item.data(MOD_USAGE_ROW_ID_ROLE) or "").strip()
        if row_id:
            row_ids.add(row_id)
    return row_ids


def _mod_usage_rows_for_current_scope(self) -> tuple[list[dict[str, str]], bool]:
    rows = list(getattr(self, "koi_zipmod_mod_usage_rows", []) or [])
    selected_ids = _selected_mod_usage_row_ids(self)
    if not selected_ids:
        return rows, False
    return [
        row for row in rows if str(row.get("_usage_row_id", "") or "") in selected_ids
    ], True


def _update_mod_usage_cloud_button_state(self) -> None:
    scoped_rows, has_selection = _mod_usage_rows_for_current_scope(self)
    scope_text = "选中行" if has_selection else "当前表格"
    busy = bool(getattr(self, "koi_zipmod_operation_busy", False))
    has_cloud_check_target = any(
        (
            row.get("local_status") == "仓库未找到"
            and bool(str(row.get("guid", "") or "").strip())
        )
        or (
            row.get("local_status") == "Shader缺失"
            and bool(str(row.get("shader_name", "") or "").strip())
            and str(row.get("card_type", "") or "").strip().lower() != "scene"
        )
        for row in scoped_rows
    )
    has_cloud_download_target = any(
        (
            row.get("cloud_status") in {"云端可补", "云端Shader可补"}
            and row.get("_cloud_entry") is not None
        )
        or (
            row.get("cloud_status") == "云端多候选需确认"
            and bool(row.get("_cloud_candidates"))
        )
        for row in scoped_rows
    )
    has_copy_target = any(
        row.get("local_status") in COPYABLE_LOCAL_STATUSES for row in scoped_rows
    )

    copy_button = getattr(self, "koi_zipmod_mod_copy_button", None)
    if copy_button is not None:
        copy_button.setEnabled((not busy) and has_copy_target)
        if busy:
            copy_button.setToolTip("当前 Mod 仓库任务执行中")
        elif has_copy_target:
            copy_button.setToolTip(
                f"复制{scope_text}中可补的部件/Shader Mod；选中依赖行时只复制选中的可补项。"
            )
        else:
            copy_button.setToolTip(f"{scope_text}没有可复制的部件/Shader Mod。")

    status_button = getattr(self, "koi_zipmod_cloud_status_button", None)
    if status_button is not None:
        status_button.setEnabled((not busy) and has_cloud_check_target)
        if busy:
            status_button.setToolTip("当前 Mod 仓库任务执行中")
        elif has_cloud_check_target:
            status_button.setToolTip(
                f"检查{scope_text}中的缺失 GUID / Shader 是否云端可补；选中依赖行时只检查选中项。"
            )
        else:
            status_button.setToolTip(
                f"{scope_text}没有需要检查云端的缺失 GUID / Shader。"
            )

    download_button = getattr(self, "koi_zipmod_cloud_download_button", None)
    if download_button is not None:
        download_button.setEnabled((not busy) and has_cloud_download_target)
        if busy:
            download_button.setToolTip("当前 Mod 仓库任务执行中")
        elif has_cloud_download_target:
            download_button.setToolTip(
                f"下载{scope_text}中“云端可补”的部件/Shader Mod；多候选会先弹窗手动选择。"
            )
        else:
            download_button.setToolTip(
                f"{scope_text}没有云端可补 Mod；请先检查云端状态。"
            )


def refresh_mod_usage_table(self) -> None:
    table = getattr(self, "koi_zipmod_mod_usage_table", None)
    if table is None:
        return
    rows = list(getattr(self, "koi_zipmod_mod_usage_rows", []) or [])
    _ensure_mod_usage_row_ids(rows)
    combo = getattr(self, "koi_zipmod_mod_usage_filter", None)
    mode = str((combo.currentData() if combo is not None else "all") or "all")
    filtered = [row for row in rows if _mod_usage_filter_accepts(row, mode)]
    table.setSortingEnabled(False)
    table.setRowCount(len(filtered))
    for index, row in enumerate(filtered):
        display_mod_name = (
            row.get("cloud_name")
            if row.get("cloud_status") in {"云端可补", "云端Shader可补"}
            and not row.get("mod_name")
            else row.get("mod_name")
        )
        values = [
            row.get("card", ""),
            row.get("game", ""),
            row.get("guid", ""),
            display_mod_name or "",
            row.get("local_status", ""),
            row.get("cloud_status", ""),
        ]
        for column, value in enumerate(values):
            table.setItem(index, column, _mod_usage_item(value, row))
        table.setRowHeight(index, 28)
    table.setSortingEnabled(True)
    label = getattr(self, "koi_zipmod_mod_usage_summary", None)
    if label is not None:
        total = len(rows)
        cloud_available = sum(
            1
            for row in rows
            if row.get("cloud_status") in {"云端可补", "云端Shader可补"}
        )
        cloud_candidates = sum(
            1 for row in rows if row.get("cloud_status") == "云端多候选需确认"
        )
        suffix = ""
        if cloud_available:
            suffix += f"｜云端可补 {cloud_available}"
        if cloud_candidates:
            suffix += f"｜多候选 {cloud_candidates}"
        label.setText(f"表格：{len(filtered)} / {total} 行" + suffix)
    _update_mod_usage_cloud_button_state(self)


def toggle_zipmod_result_view(self) -> None:
    stack = getattr(self, "koi_zipmod_result_stack", None)
    if stack is None:
        return
    target = 0
    stack.setCurrentIndex(target)
    button = getattr(self, "koi_zipmod_result_view_button", None)
    if button is not None:
        button.setText("卡片依赖")
        button.setEnabled(False)
