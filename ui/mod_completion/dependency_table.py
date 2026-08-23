"""Dependency result table construction and selection scope."""

from __future__ import annotations

from pathlib import Path

from app.i18n import tr

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt

from PySide6.QtGui import QBrush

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

LOCAL_INSTALLED = "installed"
LOCAL_REPOSITORY_AVAILABLE = "repository_available"
LOCAL_GUID_ONLY = "guid_only"
LOCAL_VERSION_MISMATCH = "version_mismatch"
LOCAL_NOT_FOUND = "not_found"
LOCAL_SHADER_INSTALLED = "shader_installed"
LOCAL_SHADER_BUILTIN = "shader_builtin"
LOCAL_SHADER_REPOSITORY_AVAILABLE = "shader_repository_available"
LOCAL_SHADER_UNMATCHED = "shader_unmatched"
# Accept the old internal name while transient rows from older callers are normalized.
LOCAL_SHADER_MISSING = LOCAL_SHADER_UNMATCHED
LOCAL_DOWNLOADED = "downloaded"
LOCAL_DOWNLOADED_TO_REPOSITORY = "downloaded_to_repository"

CLOUD_UNCHECKED = "unchecked"
CLOUD_AVAILABLE = "available"
CLOUD_SHADER_AVAILABLE = "shader_available"
CLOUD_MULTI_CANDIDATE = "multi_candidate"
CLOUD_DOWNLOADED = "downloaded"
CLOUD_NOT_LISTED = "not_listed"

COPYABLE_LOCAL_STATUSES = {
    LOCAL_REPOSITORY_AVAILABLE,
    LOCAL_GUID_ONLY,
    LOCAL_SHADER_REPOSITORY_AVAILABLE,
}

CLOUD_GUID_QUERY_LOCAL_STATUSES = {
    LOCAL_NOT_FOUND,
    LOCAL_GUID_ONLY,
    LOCAL_VERSION_MISMATCH,
}

# i18n: exclude-start - legacy Chinese status values are accepted only as migration aliases
_LEGACY_LOCAL_STATUS_IDS = {
    "已安装": LOCAL_INSTALLED,
    "仓库可补": LOCAL_REPOSITORY_AVAILABLE,
    "GUID命中需确认": LOCAL_GUID_ONLY,
    "版本不匹配": LOCAL_VERSION_MISMATCH,
    "仓库未找到": LOCAL_NOT_FOUND,
    "Shader已安装": LOCAL_SHADER_INSTALLED,
    "游戏内置 Shader": LOCAL_SHADER_BUILTIN,
    "Shader仓库有": LOCAL_SHADER_REPOSITORY_AVAILABLE,
    "Shader缺失": LOCAL_SHADER_UNMATCHED,
    "Shader来源未匹配": LOCAL_SHADER_UNMATCHED,
    "shader_missing": LOCAL_SHADER_UNMATCHED,
    "已下载": LOCAL_DOWNLOADED,
    "已下载到仓库": LOCAL_DOWNLOADED_TO_REPOSITORY,
}

_LEGACY_CLOUD_STATUS_IDS = {
    "未检查": CLOUD_UNCHECKED,
    "云端可补": CLOUD_AVAILABLE,
    "云端Shader可补": CLOUD_SHADER_AVAILABLE,
    "云端多候选需确认": CLOUD_MULTI_CANDIDATE,
    "已下载": CLOUD_DOWNLOADED,
    "未收录": CLOUD_NOT_LISTED,
}
# i18n: exclude-end

_LOCAL_STATUS_LABEL_KEYS = {
    LOCAL_INSTALLED: "modrepo.status.local.installed",
    LOCAL_REPOSITORY_AVAILABLE: "modrepo.status.local.repository_available",
    LOCAL_GUID_ONLY: "modrepo.status.local.guid_only",
    LOCAL_VERSION_MISMATCH: "modrepo.status.local.version_mismatch",
    LOCAL_NOT_FOUND: "modrepo.status.local.not_found",
    LOCAL_SHADER_INSTALLED: "modrepo.status.local.shader_installed",
    LOCAL_SHADER_BUILTIN: "modrepo.status.local.shader_builtin",
    LOCAL_SHADER_REPOSITORY_AVAILABLE: "modrepo.status.local.shader_repository_available",
    LOCAL_SHADER_UNMATCHED: "modrepo.status.local.shader_unmatched",
    LOCAL_DOWNLOADED: "modrepo.status.local.downloaded",
    LOCAL_DOWNLOADED_TO_REPOSITORY: "modrepo.status.local.downloaded_to_repository",
}

_CLOUD_STATUS_LABEL_KEYS = {
    CLOUD_UNCHECKED: "modrepo.status.cloud.unchecked",
    CLOUD_AVAILABLE: "modrepo.status.cloud.available",
    CLOUD_SHADER_AVAILABLE: "modrepo.status.cloud.shader_available",
    CLOUD_MULTI_CANDIDATE: "modrepo.status.cloud.multi_candidate",
    CLOUD_DOWNLOADED: "modrepo.status.cloud.downloaded",
    CLOUD_NOT_LISTED: "modrepo.status.cloud.not_listed",
}

SCENE_AUTHOR_ORGANIZE_FOLDER = "ForStudioScenesLoading"


def normalize_local_status(value: object) -> str:
    text = str(value or "").strip()
    return _LEGACY_LOCAL_STATUS_IDS.get(text, text)


def normalize_cloud_status(value: object) -> str:
    text = str(value or "").strip()
    return _LEGACY_CLOUD_STATUS_IDS.get(text, text)


def local_status_label(value: object) -> str:
    code = normalize_local_status(value)
    key = _LOCAL_STATUS_LABEL_KEYS.get(code)
    return tr(key) if key else code


def cloud_status_label(value: object) -> str:
    code = normalize_cloud_status(value)
    key = _CLOUD_STATUS_LABEL_KEYS.get(code)
    return tr(key) if key else code


def _queue_report_local_status(report, req) -> tuple[str, str, str]:
    guid = _mod_check_queue_req_guid(req)
    resolution = (
        report.resolution_for(guid)
        if report is not None and hasattr(report, "resolution_for")
        else None
    )
    status = str(getattr(resolution, "status", "") or "").strip().lower()
    if status == "installed":
        label = LOCAL_INSTALLED
    elif status == "available":
        label = LOCAL_REPOSITORY_AVAILABLE
    elif status == "guid_only":
        label = LOCAL_GUID_ONLY
    elif status == "mismatch":
        label = LOCAL_VERSION_MISMATCH
    else:
        label = LOCAL_NOT_FOUND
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
    if status == "builtin":
        label = LOCAL_SHADER_BUILTIN
    elif status == "installed":
        label = LOCAL_SHADER_INSTALLED
    elif status == "available":
        label = LOCAL_SHADER_REPOSITORY_AVAILABLE
    else:
        label = LOCAL_SHADER_UNMATCHED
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
        return tr("modrepo.card_type.scene")
    if value == "coordinate":
        return tr("modrepo.card_type.coordinate")
    return tr("modrepo.card_type.character")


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
            return tr("modrepo.requirement_source.scene")
        if source.startswith("scene_embedded_kkex"):
            return tr("modrepo.requirement_source.embedded_character")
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
    if normalize_local_status(local_status) not in {
        *CLOUD_GUID_QUERY_LOCAL_STATUSES,
        LOCAL_SHADER_UNMATCHED,
    }:
        return ""
    return CLOUD_UNCHECKED


def _build_mod_usage_rows_from_reports(
    self, paths: list[str], reports: dict[str, object]
) -> list[dict[str, str]]:
    from ui.mod_completion.check_queue import (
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


def _mod_usage_tooltip(row: dict[str, str]) -> str:
    tip_parts = [
        tr("modrepo.mod_usage_item.text_fc889159aa", value1=row.get('card_path', '')),
    ]
    if row.get("guid"):
        tip_parts.append(f"GUID：{row.get('guid', '')}")
    if row.get("shader_name"):
        tip_parts.append(f"Shader：{row.get('shader_name', '')}")
    if row.get("detail"):
        tip_parts.append(tr("modrepo.mod_usage_item.text_691b0339db", value1=row.get('detail')))
    if row.get("source_label"):
        tip_parts.append(tr("modrepo.mod_usage_item.text_9e56d01671", value1=row.get('source_label')))
    if row.get("target_folder"):
        tip_parts.append(tr("modrepo.mod_usage_item.text_617ce61510", value1=row.get('target_folder')))
    if row.get("diagnostic"):
        tip_parts.append(tr("modrepo.mod_usage_item.text_7862cf538a", value1=row.get('diagnostic')))
    if row.get("_cloud_candidates"):
        tip_parts.append(tr("modrepo.mod_usage_item.text_ef05b092de", value1=len(row.get('_cloud_candidates') or [])))
    if row.get("path"):
        tip_parts.append(tr("modrepo.mod_usage_item.text_417c47a3fd", value1=row.get('path')))
    return "\n".join(part for part in tip_parts if part)


def _mod_usage_foreground(row: dict[str, str]):
    local_status = normalize_local_status(row.get("local_status", ""))
    cloud_status = normalize_cloud_status(row.get("cloud_status", ""))
    if cloud_status in {CLOUD_AVAILABLE, CLOUD_SHADER_AVAILABLE}:
        return QBrush(Qt.GlobalColor.darkCyan)
    elif cloud_status == CLOUD_MULTI_CANDIDATE:
        return QBrush(Qt.GlobalColor.darkMagenta)
    elif local_status == LOCAL_NOT_FOUND:
        return QBrush(Qt.GlobalColor.red)
    elif local_status == LOCAL_REPOSITORY_AVAILABLE:
        return QBrush(Qt.GlobalColor.darkYellow)
    elif local_status in {LOCAL_GUID_ONLY, LOCAL_VERSION_MISMATCH, LOCAL_SHADER_UNMATCHED}:
        return QBrush(Qt.GlobalColor.darkMagenta)
    elif local_status == LOCAL_SHADER_REPOSITORY_AVAILABLE:
        return QBrush(Qt.GlobalColor.darkYellow)
    elif local_status in {LOCAL_INSTALLED, LOCAL_DOWNLOADED, LOCAL_DOWNLOADED_TO_REPOSITORY}:
        return QBrush(Qt.GlobalColor.darkGreen)
    elif local_status in {LOCAL_SHADER_BUILTIN, LOCAL_SHADER_INSTALLED}:
        return QBrush(Qt.GlobalColor.darkGreen)
    return None


def _mod_usage_display_values(row: dict[str, str]) -> list[str]:
    display_mod_name = (
        row.get("cloud_name")
        if normalize_cloud_status(row.get("cloud_status"))
        in {CLOUD_AVAILABLE, CLOUD_SHADER_AVAILABLE}
        and not row.get("mod_name")
        else row.get("mod_name")
    )
    return [
        str(row.get("card", "") or ""),
        str(row.get("game", "") or ""),
        str(row.get("guid", "") or ""),
        str(display_mod_name or ""),
        local_status_label(row.get("local_status", "")),
        cloud_status_label(row.get("cloud_status", "")),
    ]


class ModUsageTableModel(QAbstractTableModel):
    """Virtual dependency table model for very large card queues."""

    def __init__(self, columns: list[str], parent=None):
        super().__init__(parent)
        self.columns = list(columns)
        self.rows: list[dict[str, str]] = []
        self.sort_column = -1
        self.sort_order = Qt.SortOrder.AscendingOrder

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.columns)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            if 0 <= int(section) < len(self.columns):
                return self.columns[int(section)]
        return super().headerData(section, orientation, role)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self.rows)):
            return None
        row = self.rows[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            values = _mod_usage_display_values(row)
            return values[index.column()] if index.column() < len(values) else ""
        if role == Qt.ItemDataRole.ToolTipRole:
            return _mod_usage_tooltip(row)
        if role == Qt.ItemDataRole.ForegroundRole:
            return _mod_usage_foreground(row)
        if int(role) == MOD_USAGE_CARD_PATH_ROLE:
            return row.get("card_path", "")
        if int(role) == MOD_USAGE_GUID_ROLE:
            return row.get("guid", "")
        if int(role) == MOD_USAGE_ROW_ID_ROLE:
            return row.get("_usage_row_id", "")
        return None

    def set_rows(self, rows: list[dict[str, str]]) -> None:
        self.beginResetModel()
        self.rows = list(rows)
        self._sort_rows()
        self.endResetModel()

    def sort(self, column: int, order=Qt.SortOrder.AscendingOrder) -> None:
        self.layoutAboutToBeChanged.emit()
        self.sort_column = int(column)
        self.sort_order = order
        self._sort_rows()
        self.layoutChanged.emit()

    def _sort_rows(self) -> None:
        if not (0 <= self.sort_column < len(self.columns)):
            return
        column = self.sort_column
        reverse = self.sort_order == Qt.SortOrder.DescendingOrder
        self.rows.sort(
            key=lambda row: _mod_usage_display_values(row)[column].casefold(),
            reverse=reverse,
        )


def _mod_usage_filter_accepts(row: dict[str, str], mode: str) -> bool:
    if mode == "all":
        return True
    if mode == "installed":
        return normalize_local_status(row.get("local_status")) in {
            LOCAL_INSTALLED,
            LOCAL_SHADER_BUILTIN,
            LOCAL_SHADER_INSTALLED,
        }
    if mode == "missing":
        return normalize_local_status(row.get("local_status")) in {
            LOCAL_REPOSITORY_AVAILABLE,
            LOCAL_NOT_FOUND,
            LOCAL_GUID_ONLY,
            LOCAL_VERSION_MISMATCH,
            LOCAL_SHADER_REPOSITORY_AVAILABLE,
            LOCAL_SHADER_UNMATCHED,
        }
    if mode == "available":
        return normalize_local_status(row.get("local_status")) in COPYABLE_LOCAL_STATUSES
    if mode == "not_found":
        return normalize_local_status(row.get("local_status")) == LOCAL_NOT_FOUND
    if mode == "cloud_available":
        return normalize_cloud_status(row.get("cloud_status")) in {CLOUD_AVAILABLE, CLOUD_SHADER_AVAILABLE}
    if mode == "cloud_checked":
        return bool(row.get("cloud_status")) and normalize_cloud_status(row.get("cloud_status")) != CLOUD_UNCHECKED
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
        row_id = str(index.data(MOD_USAGE_ROW_ID_ROLE) or "").strip()
        if row_id:
            row_ids.add(row_id)
    return row_ids


def _mod_usage_rows_for_current_scope(self) -> tuple[list[dict[str, str]], bool]:
    rows = list(getattr(self, "koi_zipmod_mod_usage_rows", []) or [])
    selected_ids = _selected_mod_usage_row_ids(self)
    scope_mode = str(
        getattr(self, "koi_zipmod_mod_usage_scope_mode", "") or ""
    ).strip().lower()
    if scope_mode == "all":
        return rows, False
    if scope_mode == "selected":
        if not selected_ids:
            return [], True
        return [
            row
            for row in rows
            if str(row.get("_usage_row_id", "") or "") in selected_ids
        ], True
    if not selected_ids:
        return rows, False
    return [
        row for row in rows if str(row.get("_usage_row_id", "") or "") in selected_ids
    ], True


def _update_mod_usage_cloud_button_state(self) -> None:
    scoped_rows, has_selection = _mod_usage_rows_for_current_scope(self)
    scope_text = tr("modrepo.copy_available_mods_from_mod_check_queue.text_0a6f93e18b") if has_selection else tr("modrepo.check_mod_usage_cloud_status.text_cf3d3e9e4e")
    busy = bool(getattr(self, "koi_zipmod_operation_busy", False))
    has_cloud_check_target = any(
        (
            normalize_local_status(row.get("local_status"))
            in CLOUD_GUID_QUERY_LOCAL_STATUSES
            and bool(str(row.get("guid", "") or "").strip())
        )
        or (
            normalize_local_status(row.get("local_status")) == LOCAL_SHADER_UNMATCHED
            and bool(str(row.get("shader_name", "") or "").strip())
            and str(row.get("card_type", "") or "").strip().lower() != "scene"
        )
        for row in scoped_rows
    )
    has_cloud_download_target = any(
        (
            normalize_cloud_status(row.get("cloud_status")) in {CLOUD_AVAILABLE, CLOUD_SHADER_AVAILABLE}
            and row.get("_cloud_entry") is not None
        )
        or (
            normalize_cloud_status(row.get("cloud_status")) == CLOUD_MULTI_CANDIDATE
            and bool(row.get("_cloud_candidates"))
        )
        for row in scoped_rows
    )
    has_copy_target = any(
        normalize_local_status(row.get("local_status")) in COPYABLE_LOCAL_STATUSES for row in scoped_rows
    )

    copy_button = getattr(self, "koi_zipmod_mod_copy_button", None)
    if copy_button is not None:
        copy_button.setEnabled((not busy) and has_copy_target)
        if busy:
            copy_button.setToolTip(tr("modrepo.update_mod_check_queue_status.text_bf15dd3066"))
        elif has_copy_target:
            copy_button.setToolTip(
                tr("modrepo.update_mod_usage_cloud_button_state.text_c70dd68230", value1=scope_text)
            )
        else:
            copy_button.setToolTip(tr("modrepo.update_mod_usage_cloud_button_state.text_c52da92660", value1=scope_text))

    status_button = getattr(self, "koi_zipmod_cloud_status_button", None)
    if status_button is not None:
        status_button.setEnabled((not busy) and has_cloud_check_target)
        if busy:
            status_button.setToolTip(tr("modrepo.update_mod_check_queue_status.text_bf15dd3066"))
        elif has_cloud_check_target:
            status_button.setToolTip(
                tr("modrepo.update_mod_usage_cloud_button_state.text_f9e2af79d0", value1=scope_text)
            )
        else:
            status_button.setToolTip(
                tr("modrepo.update_mod_usage_cloud_button_state.text_9e2b2ebb82", value1=scope_text)
            )

    download_button = getattr(self, "koi_zipmod_cloud_download_button", None)
    if download_button is not None:
        download_button.setEnabled((not busy) and has_cloud_download_target)
        if busy:
            download_button.setToolTip(tr("modrepo.update_mod_check_queue_status.text_bf15dd3066"))
        elif has_cloud_download_target:
            download_button.setToolTip(
                tr("modrepo.update_mod_usage_cloud_button_state.text_a15024b635", value1=scope_text)
            )
        else:
            download_button.setToolTip(
                tr("modrepo.update_mod_usage_cloud_button_state.text_b9d584f8d5", value1=scope_text)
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
    model = getattr(self, "koi_zipmod_mod_usage_model", None)
    if isinstance(model, ModUsageTableModel):
        model.set_rows(filtered)
    label = getattr(self, "koi_zipmod_mod_usage_summary", None)
    if label is not None:
        total = len(rows)
        cloud_available = sum(
            1
            for row in rows
            if normalize_cloud_status(row.get("cloud_status")) in {CLOUD_AVAILABLE, CLOUD_SHADER_AVAILABLE}
        )
        cloud_candidates = sum(
            1 for row in rows if normalize_cloud_status(row.get("cloud_status")) == CLOUD_MULTI_CANDIDATE
        )
        suffix = ""
        if cloud_available:
            suffix += tr("modrepo.refresh_mod_usage_table.text_858373a798", value1=cloud_available)
        if cloud_candidates:
            suffix += tr("modrepo.refresh_mod_usage_table.text_1cded325fa", value1=cloud_candidates)
        shader_names, shader_references = shader_unmatched_counts(rows)
        if shader_references:
            suffix += tr(
                "modrepo.refresh_mod_usage_table.text_shader_unmatched_counts",
                value1=shader_names,
                value2=shader_references,
            )
        base_summary = tr(
            "modrepo.refresh_mod_usage_table.text_cb2bf4b084",
            value1=len(filtered),
            value2=total,
        )
        if hasattr(self, "mod_completion_scope_all_button"):
            installed = sum(
                1
                for row in rows
                if normalize_local_status(row.get("local_status"))
                in {
                    LOCAL_INSTALLED,
                    LOCAL_SHADER_BUILTIN,
                    LOCAL_SHADER_INSTALLED,
                    LOCAL_DOWNLOADED,
                    LOCAL_DOWNLOADED_TO_REPOSITORY,
                }
            )
            local_available = sum(
                1
                for row in rows
                if normalize_local_status(row.get("local_status"))
                in COPYABLE_LOCAL_STATUSES
            )
            unlisted = sum(
                1
                for row in rows
                if normalize_cloud_status(row.get("cloud_status")) == CLOUD_NOT_LISTED
            )
            manual = sum(
                1
                for row in rows
                if normalize_local_status(row.get("local_status"))
                in {LOCAL_GUID_ONLY, LOCAL_VERSION_MISMATCH}
                or normalize_cloud_status(row.get("cloud_status"))
                == CLOUD_MULTI_CANDIDATE
            )
            base_summary += " | " + " | ".join(
                (
                    f'{tr("modrepo.filter.installed")} {installed}',
                    f'{tr("modrepo.filter.available")} {local_available}',
                    f'{tr("modrepo.filter.cloud_available")} {cloud_available}',
                    f'{tr("modrepo.filter.not_found")} {unlisted}',
                    f'{tr("modrepo.status.cloud.multi_candidate")} {manual}',
                )
            )
        label.setText(base_summary + suffix)
    _update_mod_usage_cloud_button_state(self)


def shader_unmatched_counts(rows: list[dict[str, object]]) -> tuple[int, int]:
    """Return unique Shader names and card-reference rows without a zipmod provider."""
    names = {
        str(row.get("shader_name", "") or "").strip().lower()
        for row in rows
        if normalize_local_status(row.get("local_status")) == LOCAL_SHADER_UNMATCHED
        and str(row.get("shader_name", "") or "").strip()
    }
    references = sum(
        1
        for row in rows
        if normalize_local_status(row.get("local_status")) == LOCAL_SHADER_UNMATCHED
        and str(row.get("shader_name", "") or "").strip()
    )
    return len(names), references


def toggle_zipmod_result_view(self) -> None:
    stack = getattr(self, "koi_zipmod_result_stack", None)
    if stack is None:
        return
    target = 0
    stack.setCurrentIndex(target)
    button = getattr(self, "koi_zipmod_result_view_button", None)
    if button is not None:
        button.setText(tr("modrepo.dependencies.title"))
        button.setEnabled(False)
