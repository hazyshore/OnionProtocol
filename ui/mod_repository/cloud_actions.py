"""Cloud completion queries, candidate selection, and downloads."""

from __future__ import annotations

from pathlib import Path

import time

from PySide6.QtCore import QThread, Signal

from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
)

from ui.dialogs import ThemedDialog

from ui.resource_browser_v2.file_ops import _path_match_key

from core.koi_tools import (
    add_zipmods_to_global_index,
)

from core.koi_loader.cloud_mirror import (
    CloudMirrorEntry,
    download_cloud_mirror_entry,
    normalize_cloud_config,
    resolve_cloud_mirror_v2,
)


from ui.mod_repository.dependency_table import (
    _mod_usage_rows_for_current_scope,
    refresh_mod_usage_table,
)

from ui.mod_repository.state import (
    _configured_mod_repositories,
    _invalidate_zipmod_status_cache,
    _set_zipmod_repository_busy,
    _zipmod_repository_busy,
)


def check_mod_usage_cloud_status(self) -> None:
    if _zipmod_repository_busy(self):
        QMessageBox.information(self, "提示", "当前 Mod 仓库任务执行中，请稍候。")
        return
    rows, has_selection = _mod_usage_rows_for_current_scope(self)
    requirements: list[dict[str, str]] = []
    seen_reqs: set[tuple[str, str, str, str]] = set()
    for row in rows:
        if row.get("local_status") != "仓库未找到":
            continue
        guid = str(row.get("guid", "") or "").strip().lower()
        if not guid:
            continue
        category = str(row.get("category", "") or "").strip()
        slot = str(row.get("slot", "") or "").strip()
        property_name = str(row.get("property_name", "") or "").strip()
        key = (guid, category, slot, property_name)
        if key in seen_reqs:
            continue
        seen_reqs.add(key)
        requirements.append(
            {
                "guid": guid,
                "category": category,
                "slot": slot,
                "property_name": property_name,
            }
        )
    shaders = sorted(
        {
            str(row.get("shader_name", "") or "").strip()
            for row in rows
            if row.get("local_status") == "Shader缺失"
            and str(row.get("card_type", "") or "").strip().lower() != "scene"
            and str(row.get("shader_name", "") or "").strip()
        },
        key=str.lower,
    )
    if not requirements and not shaders:
        scope = "选中行里" if has_selection else "当前表格"
        QMessageBox.information(
            self,
            "提示",
            f"{scope}没有需要查询云端的缺失 GUID / Shader。\n\n本地可补的 Mod 请使用复制可补。",
        )
        return
    cfg = getattr(self, "koi_paths", {}) or {}
    config = normalize_cloud_config(
        cfg.get("cloud_mirror", {})
        if isinstance(cfg.get("cloud_mirror", {}), dict)
        else {}
    )
    if not config.is_ready:
        QMessageBox.information(
            self, "云端补全未启用", "请先到软件设置里启用云端 Mod 补全并填写 Endpoint。"
        )
        return
    scope_text = "选中" if has_selection else "全部"
    total_targets = len(requirements) + len(shaders)
    _set_cloud_download_progress(
        self,
        0,
        max(
            1,
            (total_targets + max(1, int(config.max_guids_per_request or 80)) - 1)
            // max(1, int(config.max_guids_per_request or 80)),
        ),
        f"准备检查{scope_text} {len(requirements)} 个 GUID / {len(shaders)} 个 Shader",
    )
    _set_zipmod_repository_busy(
        self, True, f"正在检查云端状态：{scope_text} {total_targets} 项"
    )
    worker = _CloudStatusCheckWorker(requirements, shaders, config)
    self.koi_zipmod_cloud_status_worker = worker
    worker.progress.connect(
        lambda current, total, message: _set_cloud_download_progress(
            self, current, total, message
        )
    )
    worker.finishedResult.connect(
        lambda result: _finish_cloud_status_check(self, result)
    )
    worker.finished.connect(worker.deleteLater)
    worker.start()


def _mod_usage_cloud_scope_summary(
    rows: list[dict[str, str]], checked_items: int
) -> list[str]:
    missing_rows = [
        row
        for row in rows
        if row.get("local_status")
        in {"仓库可补", "仓库未找到", "GUID命中需确认", "版本不匹配", "Shader缺失"}
    ]
    repo_available_rows = [row for row in rows if row.get("local_status") == "仓库可补"]
    repo_guid_only_rows = [
        row for row in rows if row.get("local_status") == "GUID命中需确认"
    ]
    repo_mismatch_rows = [
        row for row in rows if row.get("local_status") == "版本不匹配"
    ]
    repo_not_found_rows = [
        row for row in rows if row.get("local_status") == "仓库未找到"
    ]
    shader_not_found_rows = [
        row for row in rows if row.get("local_status") == "Shader缺失"
    ]
    lines = [
        "",
        f"本地缺失表格项：{len(missing_rows)} 项",
        f"- 仓库可补：{len(repo_available_rows)} 项",
        f"- GUID 命中需确认：{len(repo_guid_only_rows)} 项",
        f"- 版本不匹配：{len(repo_mismatch_rows)} 项",
        f"- 仓库未找到：{len(repo_not_found_rows)} 项",
        f"- Shader 缺失：{len(shader_not_found_rows)} 项",
    ]
    lines.append(f"本次云端检查 GUID / Shader：{checked_items} 项")
    return lines


def _cloud_candidate_entry_from_dict(
    parent: object, candidate: dict[str, object]
) -> CloudMirrorEntry:
    parent_kind = str(getattr(parent, "kind", "guid") or "guid").strip().lower()
    parent_guid = str(getattr(parent, "guid", "") or "").strip().lower()
    parent_shader = str(getattr(parent, "shader_name", "") or "")
    migrations = candidate.get("migration_guids") or []
    if not isinstance(migrations, list):
        migrations = []
    status = str(candidate.get("status") or "").strip().lower()
    if not status and (
        candidate.get("ticket")
        or candidate.get("download_url")
        or candidate.get("url")
        or candidate.get("sha256")
    ):
        status = "available"
    return CloudMirrorEntry(
        guid=str(candidate.get("guid") or candidate.get("expected_guid") or parent_guid)
        .strip()
        .lower(),
        status=status or "not_found",
        kind=str(candidate.get("kind") or parent_kind or "guid").strip().lower(),
        shader_name=str(
            candidate.get("shader_name")
            or candidate.get("shader")
            or candidate.get("expected_shader")
            or parent_shader
        ),
        name=str(candidate.get("name") or ""),
        version=str(candidate.get("version") or ""),
        author=str(candidate.get("author") or ""),
        size=int(candidate.get("size") or 0),
        sha256=str(candidate.get("sha256") or "").strip().lower(),
        ticket=str(candidate.get("ticket") or ""),
        download_url=str(candidate.get("download_url") or candidate.get("url") or ""),
        primary_guid=str(
            candidate.get("primary_guid") or candidate.get("guid") or parent_guid
        )
        .strip()
        .lower(),
        migration_guids=[
            str(item or "").strip().lower()
            for item in migrations
            if str(item or "").strip()
        ],
        match_confidence=str(
            candidate.get("match_confidence")
            or candidate.get("confidence")
            or getattr(parent, "match_confidence", "")
            or ""
        )
        .strip()
        .lower(),
        expected_guid=str(
            candidate.get("expected_guid") or parent_guid or candidate.get("guid") or ""
        )
        .strip()
        .lower(),
        expected_shader=str(
            candidate.get("expected_shader")
            or parent_shader
            or candidate.get("shader_name")
            or ""
        ),
        expires_at=float(
            candidate.get("expires_at") or getattr(parent, "expires_at", 0.0) or 0.0
        ),
    )


def _cloud_candidate_entries_for_row(row: dict[str, object]) -> list[CloudMirrorEntry]:
    parent = row.get("_cloud_multi_entry") or row.get("_cloud_entry")
    entries: list[CloudMirrorEntry] = []
    for candidate in list(row.get("_cloud_candidates") or []):
        if isinstance(candidate, CloudMirrorEntry):
            entries.append(candidate)
        elif isinstance(candidate, dict):
            entries.append(_cloud_candidate_entry_from_dict(parent, candidate))
    return _dedupe_cloud_candidate_entries(entries)


def _dedupe_cloud_candidate_entries(
    entries: list[CloudMirrorEntry],
) -> list[CloudMirrorEntry]:
    out: list[CloudMirrorEntry] = []
    by_key: dict[str, CloudMirrorEntry] = {}
    for entry in entries:
        key = str(entry.sha256 or "").strip().lower()
        if not key:
            key = "|".join(
                [
                    str(entry.guid or "").strip().lower(),
                    str(entry.shader_name or "").strip().lower(),
                    str(entry.name or "").strip().lower(),
                    str(entry.version or "").strip().lower(),
                    str(entry.author or "").strip().lower(),
                ]
            )
        if not key:
            out.append(entry)
            continue
        existing = by_key.get(key)
        if existing is None:
            by_key[key] = entry
            out.append(entry)
            continue
        if not existing.ticket and entry.ticket:
            existing.ticket = entry.ticket
        if not existing.download_url and entry.download_url:
            existing.download_url = entry.download_url
        for attr in (
            "guid",
            "kind",
            "shader_name",
            "name",
            "version",
            "author",
            "primary_guid",
            "match_confidence",
            "expected_guid",
            "expected_shader",
        ):
            if not getattr(existing, attr, "") and getattr(entry, attr, ""):
                setattr(existing, attr, getattr(entry, attr))
        if not existing.size and entry.size:
            existing.size = entry.size
        if not existing.migration_guids and entry.migration_guids:
            existing.migration_guids = list(entry.migration_guids)
        if not existing.expires_at and entry.expires_at:
            existing.expires_at = entry.expires_at
    return out


def _row_cloud_available_label(row: dict[str, object]) -> str:
    return (
        "云端Shader可补"
        if str(row.get("shader_name", "") or "").strip()
        else "云端可补"
    )


def _finish_cloud_status_check(self, result: dict[str, object]) -> None:
    rows = list(getattr(self, "koi_zipmod_mod_usage_rows", []) or [])
    entries = list(result.get("entries") or [])
    by_guid = {
        str(getattr(item, "guid", "") or "").strip().lower(): item
        for item in entries
        if str(getattr(item, "kind", "guid") or "guid").lower() != "shader"
    }
    by_shader = {
        str(getattr(item, "shader_name", "") or "").strip().lower(): item
        for item in entries
        if str(getattr(item, "kind", "") or "").lower() == "shader"
    }
    for row in rows:
        entry = None
        if row.get("local_status") == "仓库未找到":
            guid = str(row.get("guid", "") or "").strip().lower()
            entry = by_guid.get(guid)
            available_label = "云端可补"
        elif row.get("local_status") == "Shader缺失":
            shader = str(row.get("shader_name", "") or "").strip().lower()
            entry = by_shader.get(shader)
            available_label = "云端Shader可补"
        else:
            continue
        if entry and getattr(entry, "available", False):
            row["cloud_status"] = available_label
            row["cloud_name"] = getattr(entry, "name", "") or ""
            row["_cloud_entry"] = entry
            row["_cloud_multi_entry"] = None
            row["_cloud_candidates"] = []
            if getattr(entry, "name", "") and not row.get("mod_name"):
                row["mod_name"] = getattr(entry, "name", "")
            row["diagnostic"] = str(
                getattr(entry, "match_confidence", "") or row.get("diagnostic", "")
            )
        elif (
            entry
            and str(getattr(entry, "status", "") or "").lower() == "multi_candidate"
        ):
            row["cloud_status"] = "云端多候选需确认"
            row["cloud_name"] = ""
            row["_cloud_entry"] = None
            row["_cloud_multi_entry"] = entry
            row["_cloud_candidates"] = list(getattr(entry, "candidates", []) or [])
            candidate_count = len(_cloud_candidate_entries_for_row(row))
            row["diagnostic"] = f"云端候选 {candidate_count} 个，需要人工确认。"
        else:
            row["cloud_status"] = "未收录"
            row["_cloud_entry"] = None
            row["_cloud_multi_entry"] = None
            row["_cloud_candidates"] = []
    self.koi_zipmod_mod_usage_rows = rows
    refresh_mod_usage_table(self)
    available_count = sum(1 for item in entries if getattr(item, "available", False))
    total_items = int(result.get("total_items") or 0)
    errors = list(result.get("errors") or [])
    _set_cloud_download_progress(self, 1, 1, "云端检查完成")
    _set_zipmod_repository_busy(self, False)
    self.koi_zipmod_cloud_status_worker = None
    message = f"云端状态检查完成：云端可补 {available_count} / {total_items}。"
    if result.get("cancelled"):
        message = f"云端状态检查已取消：云端可补 {available_count} / {total_items}。"
    message += "\n".join(_mod_usage_cloud_scope_summary(rows, total_items))
    if errors:
        message += "\n\n异常：\n" + "\n".join(str(item) for item in errors[:6])
    if hasattr(self, "log"):
        self.log("[Mod 仓库] " + message.replace("\n", "\n  "))
    QMessageBox.information(self, "云端状态", message)


def _cloud_download_destination_for_usage_row(self, row: dict[str, str]) -> Path:
    cfg = getattr(self, "koi_paths", {}) or {}
    repos = _configured_mod_repositories(cfg)
    if repos:
        return Path(str(repos[0].get("root", "") or ""))
    game = str(row.get("game", "") or "KK").strip().lower()
    mods = str(cfg.get(f"{game}_mods", "") or "").strip()
    if mods:
        return Path(mods)
    card_path = str(row.get("card_path", "") or "").strip()
    return Path(card_path).parent if card_path else Path.cwd()


def _global_index_source_for_download_destination(
    self, destination: Path, row: dict[str, str]
) -> tuple[str, str, str, Path] | None:
    cfg = getattr(self, "koi_paths", {}) or {}
    destination_key = _path_match_key(destination)
    candidates = [
        ("kk_mods", "KK Mods", "kk", str(cfg.get("kk_mods", "") or "")),
        ("kks_mods", "KKS Mods", "kks", str(cfg.get("kks_mods", "") or "")),
    ]
    candidates.extend(
        (
            str(repo.get("source_key", "") or ""),
            str(repo.get("source_label", "") or ""),
            "repository",
            str(repo.get("root", "") or ""),
        )
        for repo in _configured_mod_repositories(cfg)
    )
    for source_key, source_label, game, root_text in candidates:
        if not root_text:
            continue
        root = Path(root_text)
        if _path_match_key(root) == destination_key:
            return source_key, source_label, game, root
    game = str(row.get("game", "") or "").strip().lower()
    if game in {"kk", "kks"}:
        root_text = str(cfg.get(f"{game}_mods", "") or "").strip()
        if root_text:
            return f"{game}_mods", f"{game.upper()} Mods", game, Path(root_text)
    repos = _configured_mod_repositories(cfg)
    if repos:
        repo = repos[0]
        return (
            str(repo.get("source_key", "") or "mod_repository"),
            str(repo.get("source_label", "") or "Mod 仓库"),
            "repository",
            Path(str(repo.get("root", "") or "")),
        )
    return None


def _short_sha256(value: object) -> str:
    text = str(value or "").strip().lower()
    if len(text) <= 18:
        return text
    return f"{text[:12]}...{text[-6:]}"


def _choose_cloud_candidate_for_row(
    self, row: dict[str, object]
) -> CloudMirrorEntry | list[CloudMirrorEntry] | None:
    candidates = _cloud_candidate_entries_for_row(row)
    if not candidates:
        QMessageBox.information(
            self, "云端候选", "这个多候选条目没有可展示的候选信息，请重新检查云端状态。"
        )
        return None

    target_name = str(
        row.get("guid") or row.get("shader_name") or row.get("mod_name") or ""
    ).strip()
    dialog = ThemedDialog(self, title="选择云端候选")
    dialog.setObjectName("CloudCandidateDialog")
    dialog.resize(860, 440)

    layout = dialog.content_layout
    layout.setContentsMargins(16, 14, 16, 14)
    layout.setSpacing(10)

    title = QLabel(f"为 {target_name or '当前依赖'} 选择一个云端候选")
    title.setObjectName("SectionTitleLabel")
    layout.addWidget(title)

    hint = QLabel(
        "可选择一个候选，也可下载全部唯一候选；下载后仍会校验 SHA256、manifest GUID / Shader。"
    )
    hint.setObjectName("ToolHintLabel")
    hint.setWordWrap(True)
    layout.addWidget(hint)

    table = QTableWidget(len(candidates), 7, dialog)
    table.setObjectName("CloudCandidateTable")
    table.setHorizontalHeaderLabels(
        ["Mod 名称", "版本", "作者", "大小", "SHA256", "主 GUID", "置信"]
    )
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setAlternatingRowColors(True)
    table.verticalHeader().setVisible(False)
    table.verticalHeader().setDefaultSectionSize(28)
    header = table.horizontalHeader()
    for column in range(table.columnCount()):
        header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
    table.setColumnWidth(0, 220)
    table.setColumnWidth(1, 78)
    table.setColumnWidth(2, 120)
    table.setColumnWidth(3, 82)
    table.setColumnWidth(4, 145)
    table.setColumnWidth(5, 150)
    table.setColumnWidth(6, 105)

    for index, entry in enumerate(candidates):
        values = [
            entry.name or entry.primary_guid or entry.guid or entry.shader_name,
            entry.version,
            entry.author,
            _format_mod_size(entry.size),
            _short_sha256(entry.sha256),
            entry.primary_guid or entry.guid,
            entry.match_confidence,
        ]
        tip = "\n".join(
            part
            for part in [
                f"名称：{entry.name or '-'}",
                f"GUID：{entry.guid or '-'}",
                f"主 GUID：{entry.primary_guid or '-'}",
                f"Shader：{entry.shader_name or '-'}",
                f"SHA256：{entry.sha256 or '-'}",
                f"大小：{_format_mod_size(entry.size)}",
                f"状态：{'可下载' if entry.available else '缺少下载票据'}",
            ]
            if part
        )
        for column, value in enumerate(values):
            item = QTableWidgetItem(str(value or ""))
            item.setToolTip(tip)
            table.setItem(index, column, item)
        table.setRowHeight(index, 28)

    layout.addWidget(table, 1)

    button_row = QHBoxLayout()
    button_row.addStretch(1)
    cancel_button = QPushButton("取消")
    all_button = QPushButton("下载全部候选")
    choose_button = QPushButton("选择并下载")
    choose_button.setObjectName("PrimaryActionButton")
    button_row.addWidget(cancel_button)
    button_row.addWidget(all_button)
    button_row.addWidget(choose_button)
    layout.addLayout(button_row)

    selected: dict[str, CloudMirrorEntry | list[CloudMirrorEntry] | None] = {
        "entry": None
    }

    def current_entry() -> CloudMirrorEntry | None:
        index = int(table.currentRow())
        if index < 0 or index >= len(candidates):
            return None
        return candidates[index]

    def refresh_choice_state() -> None:
        entry = current_entry()
        choose_button.setEnabled(bool(entry and entry.available))
        if entry and not entry.available:
            choose_button.setToolTip(
                "这个候选没有下载票据，请重新检查云端状态或等待云端部署更新。"
            )
        else:
            choose_button.setToolTip("")

    def accept_choice() -> None:
        entry = current_entry()
        if not entry:
            return
        if not entry.available:
            QMessageBox.information(
                dialog,
                "云端候选",
                "这个候选缺少下载票据，不能下载。请重新检查云端状态。",
            )
            return
        selected["entry"] = entry
        dialog.accept()

    def accept_all() -> None:
        available = [entry for entry in candidates if entry.available]
        if not available:
            QMessageBox.information(
                dialog,
                "云端候选",
                "这些候选都缺少下载票据，不能下载。请重新检查云端状态。",
            )
            return
        selected["entry"] = available
        dialog.accept()

    cancel_button.clicked.connect(dialog.reject)
    all_button.clicked.connect(accept_all)
    choose_button.clicked.connect(accept_choice)
    table.itemSelectionChanged.connect(refresh_choice_state)
    table.itemDoubleClicked.connect(lambda _item: accept_choice())
    first_available = next(
        (index for index, item in enumerate(candidates) if item.available), 0
    )
    table.selectRow(first_available)
    refresh_choice_state()
    all_button.setEnabled(any(item.available for item in candidates))

    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return selected["entry"]


def _format_mod_size(size: int | float) -> str:
    value = float(size or 0)
    if value <= 0:
        return "-"
    units = ["B", "KB", "MB", "GB", "TB"]
    index = 0
    while value >= 1024 and index < len(units) - 1:
        value /= 1024
        index += 1
    if index == 0:
        return f"{int(value)} {units[index]}"
    return f"{value:.1f} {units[index]}"


def _set_cloud_download_progress(
    self, current: int, total: int, message: str = ""
) -> None:
    label = getattr(self, "koi_zipmod_cloud_download_progress_label", None)
    bar = getattr(self, "koi_zipmod_cloud_download_progress_bar", None)
    total = max(int(total or 0), 0)
    current = max(0, min(int(current or 0), total if total else current))
    if label is not None:
        label.setVisible(True)
        label.setText(f"云端任务：{current}/{total}" if total else "云端任务：准备中")
        label.setToolTip(str(message or ""))
    if bar is not None:
        bar.setVisible(True)
        bar.setMaximum(max(total, 1))
        bar.setValue(current if total else 0)
        bar.setFormat(str(message or "%p%"))


def _set_cloud_transfer_progress(
    self,
    downloaded_bytes: int,
    total_bytes: int,
    speed_bps: float,
    message: str = "",
    file_current: int = 0,
    file_total: int = 0,
) -> None:
    label = getattr(self, "koi_zipmod_cloud_download_progress_label", None)
    bar = getattr(self, "koi_zipmod_cloud_download_progress_bar", None)
    downloaded_bytes = max(int(downloaded_bytes or 0), 0)
    total_bytes = max(int(total_bytes or 0), 0)
    speed_text = f"{_format_mod_size(speed_bps)}/s" if speed_bps > 0 else "-/s"
    file_text = (
        f"文件 {int(file_current or 0)}/{int(file_total or 0)} | "
        if int(file_total or 0) > 0
        else ""
    )
    if label is not None:
        label.setVisible(True)
        total_text = _format_mod_size(total_bytes) if total_bytes else "未知大小"
        label.setText(
            f"下载进度：{file_text}{_format_mod_size(downloaded_bytes)} / {total_text} | {speed_text}"
        )
        label.setToolTip(str(message or ""))
    if bar is not None:
        bar.setVisible(True)
        bar.setMaximum(10000)
        value = int((downloaded_bytes / total_bytes) * 10000) if total_bytes > 0 else 0
        bar.setValue(max(0, min(value, 10000)))
        bar.setFormat(
            str(
                message
                or f"{file_text}{_format_mod_size(downloaded_bytes)} / {_format_mod_size(total_bytes)} | {speed_text}"
            )
        )


def _finish_cloud_mod_download(self, result: dict[str, object]) -> None:
    rows = list(getattr(self, "koi_zipmod_mod_usage_rows", []) or [])
    downloaded = {
        str(key or "").strip().lower(): str(path or "")
        for key, path in dict(result.get("downloaded") or {}).items()
        if str(key or "").strip() and str(path or "").strip()
    }
    if int(result.get("indexed_files") or 0):
        _invalidate_zipmod_status_cache(self)
    repos = _configured_mod_repositories((getattr(self, "koi_paths", {}) or {}))
    repo = str(repos[0].get("root", "") or "").strip() if repos else ""
    for row in rows:
        entry = row.get("_cloud_entry")
        key = (
            str(
                getattr(entry, "sha256", "")
                or row.get("guid", "")
                or row.get("shader_name", "")
                or ""
            )
            .strip()
            .lower()
        )
        if key in downloaded:
            row["local_status"] = "已下载到仓库" if repo else "已下载"
            row["cloud_status"] = "已下载"
            row["path"] = downloaded[key]
    self.koi_zipmod_mod_usage_rows = rows
    refresh_mod_usage_table(self)
    _set_cloud_download_progress(
        self, int(result.get("total") or 0), int(result.get("total") or 0), "下载完成"
    )
    _set_zipmod_repository_busy(self, False)
    self.koi_zipmod_cloud_download_worker = None

    errors = list(result.get("errors") or [])
    index_errors = list(result.get("index_errors") or [])
    ok = int(result.get("ok") or 0)
    total = int(result.get("total") or 0)
    message = f"云端补全下载完成：成功 {ok} / {total}，失败 {len(errors)} 个。"
    if result.get("cancelled"):
        message = f"云端补全下载已取消：成功 {ok} / {total}，失败 {len(errors)} 个。"
    indexed_files = int(result.get("indexed_files") or 0)
    indexed_rows = int(result.get("indexed_rows") or 0)
    if indexed_files:
        message += (
            f"\n已写入本地索引：文件 {indexed_files} 个，GUID 记录 {indexed_rows} 条。"
        )
    if index_errors:
        message += "\n\n索引异常：\n" + "\n".join(
            str(item) for item in index_errors[:8]
        )
    if errors:
        message += "\n\n下载异常：\n" + "\n".join(str(item) for item in errors[:8])
    if hasattr(self, "log"):
        self.log("[Mod 仓库] " + message.replace("\n", "\n  "))
    QMessageBox.information(self, "云端补全", message)


def download_mod_usage_cloud_available(self) -> None:
    if _zipmod_repository_busy(self):
        QMessageBox.information(self, "提示", "当前 Mod 仓库任务执行中，请稍候。")
        return
    rows, has_selection = _mod_usage_rows_for_current_scope(self)
    target_rows = [
        row
        for row in rows
        if (
            row.get("cloud_status") in {"云端可补", "云端Shader可补"}
            and row.get("_cloud_entry") is not None
        )
        or (
            row.get("cloud_status") == "云端多候选需确认"
            and bool(row.get("_cloud_candidates"))
        )
    ]
    if not target_rows:
        scope = "选中的行里" if has_selection else ""
        QMessageBox.information(
            self,
            "提示",
            f"{scope}没有云端可补的部件/Shader Mod。请先点击“检查选中/全部云端”。",
        )
        return
    config = normalize_cloud_config(
        (getattr(self, "koi_paths", {}) or {}).get("cloud_mirror", {})
    )
    if not config.is_ready:
        QMessageBox.information(
            self, "云端补全未启用", "请先到软件设置里启用云端 Mod 补全并填写 Endpoint。"
        )
        return
    available_rows: list[dict[str, object]] = []
    for row in target_rows:
        if row.get("cloud_status") == "云端多候选需确认":
            selected_entry = _choose_cloud_candidate_for_row(self, row)
            if selected_entry is None:
                return
            if isinstance(selected_entry, list):
                selected_entries = [
                    entry for entry in selected_entry if entry.available
                ]
                if not selected_entries:
                    return
                row["_cloud_entry"] = selected_entries[0]
                row["cloud_status"] = _row_cloud_available_label(row)
                row["cloud_name"] = f"已选择 {len(selected_entries)} 个候选"
                row["diagnostic"] = (
                    f"已选择全部云端候选：{len(selected_entries)} 个唯一文件。"
                )
                for entry in selected_entries:
                    queued_row = dict(row)
                    queued_row["_cloud_entry"] = entry
                    queued_row["cloud_name"] = entry.name or ""
                    available_rows.append(queued_row)
                continue
            row["_cloud_entry"] = selected_entry
            row["cloud_status"] = _row_cloud_available_label(row)
            row["cloud_name"] = selected_entry.name or ""
            if selected_entry.name and not row.get("mod_name"):
                row["mod_name"] = selected_entry.name
            row["diagnostic"] = (
                f"已选择云端候选：{selected_entry.match_confidence or 'manual'} | sha256={_short_sha256(selected_entry.sha256)}"
            )
        available_rows.append(row)
    refresh_mod_usage_table(self)
    by_file: dict[str, dict[str, object]] = {}
    for row in available_rows:
        entry = row.get("_cloud_entry")
        key = (
            str(
                getattr(entry, "sha256", "")
                or row.get("guid", "")
                or row.get("shader_name", "")
                or ""
            )
            .strip()
            .lower()
        )
        if key and key not in by_file:
            by_file[key] = {"row": row, "entry": entry}
    destination_counts: dict[str, int] = {}
    total_size = 0
    for item in by_file.values():
        destination = _cloud_download_destination_for_usage_row(self, item["row"])
        destination_counts[str(destination)] = (
            destination_counts.get(str(destination), 0) + 1
        )
        total_size += int(getattr(item.get("entry"), "size", 0) or 0)
    scope = "选中的" if has_selection else "全部"
    lines = [
        f"将下载{scope} {len(by_file)} 个云端可补部件/Shader Mod。",
        f"预计大小：{_format_mod_size(total_size)}",
        "",
    ]
    for destination, count in destination_counts.items():
        lines.append(f"- {count} 个 -> {destination}")
    lines.extend(["", "下载后会校验 SHA256、manifest GUID / Shader。是否继续？"])
    if (
        QMessageBox.question(
            self,
            "确认云端补全下载",
            "\n".join(lines),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        != QMessageBox.StandardButton.Yes
    ):
        return

    jobs: list[dict[str, object]] = []
    for key, item in by_file.items():
        row = item["row"]
        entry = item["entry"]
        destination = _cloud_download_destination_for_usage_row(self, row)
        jobs.append(
            {
                "key": key,
                "guid": str(row.get("guid", "") or "").strip().lower(),
                "shader_name": str(row.get("shader_name", "") or "").strip(),
                "entry": entry,
                "destination": str(destination),
                "index_source": _global_index_source_for_download_destination(
                    self, destination, row
                ),
                "size": int(getattr(entry, "size", 0) or 0),
                "total_size": total_size,
            }
        )

    _set_cloud_download_progress(
        self, 0, len(jobs), f"准备下载，预计大小 {_format_mod_size(total_size)}"
    )
    _set_zipmod_repository_busy(self, True, f"正在下载云端可补 Mod：0/{len(jobs)}")
    worker = _CloudModDownloadWorker(jobs, config)
    self.koi_zipmod_cloud_download_worker = worker
    worker.progress.connect(
        lambda current, total, message: _set_cloud_download_progress(
            self, current, total, message
        )
    )
    worker.transferProgress.connect(
        lambda downloaded, total, speed, message, file_current, file_total: (
            _set_cloud_transfer_progress(
                self, downloaded, total, speed, message, file_current, file_total
            )
        )
    )
    worker.finishedResult.connect(
        lambda result: _finish_cloud_mod_download(self, result)
    )
    worker.finished.connect(worker.deleteLater)
    worker.start()


class _CloudModDownloadWorker(QThread):
    progress = Signal(int, int, str)
    transferProgress = Signal(object, object, object, str, int, int)
    finishedResult = Signal(dict)

    def __init__(self, jobs: list[dict[str, object]], config) -> None:
        super().__init__()
        self.jobs = list(jobs or [])
        self.config = config

    def run(self) -> None:
        total = len(self.jobs)
        total_size = sum(int(job.get("size") or 0) for job in self.jobs)
        completed_size = 0
        started_at = time.monotonic()
        ok = 0
        errors: list[str] = []
        downloaded: dict[str, str] = {}
        index_jobs: dict[tuple[str, str, str, str], list[str]] = {}
        cancelled = False
        for index, job in enumerate(self.jobs, 1):
            if self.isInterruptionRequested():
                cancelled = True
                break
            job_key = (
                str(job.get("key") or job.get("guid") or job.get("shader_name") or "")
                .strip()
                .lower()
            )
            guid = str(job.get("guid", "") or "").strip().lower()
            shader_name = str(job.get("shader_name", "") or "").strip()
            entry = job.get("entry")
            destination = Path(str(job.get("destination") or ""))
            label = str(
                getattr(entry, "name", "") or guid or shader_name or destination.name
            )
            size_text = _format_mod_size(
                int(job.get("size") or getattr(entry, "size", 0) or 0)
            )
            total_size_text = _format_mod_size(int(job.get("total_size") or 0))
            self.progress.emit(
                index - 1,
                total,
                f"正在下载：{index}/{total}  {label}（{size_text} / 合计 {total_size_text}）",
            )
            file_progress = {"downloaded": 0}

            def on_progress(
                downloaded: int, _file_total: int, *, current_label: str = label
            ) -> None:
                file_progress["downloaded"] = max(int(downloaded or 0), 0)
                overall = completed_size + file_progress["downloaded"]
                elapsed = max(time.monotonic() - started_at, 0.001)
                speed = overall / elapsed
                self.transferProgress.emit(
                    overall,
                    total_size,
                    speed,
                    f"正在下载：{index}/{total}  {current_label}",
                    index,
                    total,
                )

            result = download_cloud_mirror_entry(
                entry, self.config, destination, progress_callback=on_progress
            )
            if result.ok:
                ok += 1
                downloaded[job_key] = result.path
                completed_size += int(
                    job.get("size") or file_progress.get("downloaded") or 0
                )
                index_source = job.get("index_source")
                if index_source:
                    source_key, source_label, game, root = index_source
                    index_jobs.setdefault(
                        (str(source_key), str(source_label), str(game), str(root)), []
                    ).append(result.path)
            else:
                completed_size += int(file_progress.get("downloaded") or 0)
                errors.append(
                    f"{guid or shader_name or job_key} | {label or '-'} | {result.error}"
                )
            self.progress.emit(
                index, total, f"已处理：{index}/{total}  {label}（{size_text}）"
            )

        indexed_files = 0
        indexed_rows = 0
        index_errors: list[str] = []
        if index_jobs and not cancelled:
            self.progress.emit(total, total, "正在写入本地索引...")
        for (source_key, source_label, game, root), paths in index_jobs.items():
            if self.isInterruptionRequested():
                cancelled = True
                break
            try:
                result = add_zipmods_to_global_index(
                    paths,
                    source_key=source_key,
                    source_label=source_label,
                    game=game,
                    root=root,
                )
                indexed_files += int(result.get("indexed_files") or 0)
                indexed_rows += int(result.get("indexed_rows") or 0)
                index_errors.extend(
                    str(item) for item in result.get("bad_files", []) or []
                )
            except Exception as exc:
                index_errors.append(f"{source_label} 增量索引失败：{exc}")

        self.finishedResult.emit(
            {
                "ok": ok,
                "total": total,
                "cancelled": cancelled,
                "errors": errors,
                "downloaded": downloaded,
                "indexed_files": indexed_files,
                "indexed_rows": indexed_rows,
                "index_errors": index_errors,
            }
        )


class _CloudStatusCheckWorker(QThread):
    progress = Signal(int, int, str)
    finishedResult = Signal(dict)

    def __init__(
        self, requirements: list[dict[str, str]], shaders: list[str], config
    ) -> None:
        super().__init__()
        self.requirements = list(requirements or [])
        self.shaders = list(shaders or [])
        self.config = config

    def run(self) -> None:
        limit = max(
            1, min(80, int(getattr(self.config, "max_guids_per_request", 80) or 80))
        )
        total_items = max(len(self.requirements), len(self.shaders))
        chunks = list(range(0, total_items, limit)) or [0]
        total = len(chunks)
        entries = []
        errors: list[str] = []
        cancelled = False
        for index, start in enumerate(chunks, 1):
            if self.isInterruptionRequested():
                cancelled = True
                break
            req_chunk = self.requirements[start : start + limit]
            shader_chunk = self.shaders[start : start + limit]
            self.progress.emit(
                index - 1,
                total,
                f"正在检查云端：{index}/{total} 批，{len(req_chunk)} 个 GUID / {len(shader_chunk)} 个 Shader",
            )
            result = resolve_cloud_mirror_v2(req_chunk, shader_chunk, self.config)
            entries.extend(result.entries)
            errors.extend(result.errors)
            self.progress.emit(index, total, f"已检查云端：{index}/{total} 批")
        self.finishedResult.emit(
            {
                "entries": entries,
                "errors": errors,
                "total_items": len(self.requirements) + len(self.shaders),
                "cancelled": cancelled,
            }
        )
