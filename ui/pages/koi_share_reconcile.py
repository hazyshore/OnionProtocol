from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, Mapping

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.koi_tools import analyze_card_mod_dependencies, build_multi_card_share_package, detect_card
from core.koi_loader.g_pack_baseline import is_builtin_guid_baseline_path, load_guid_baseline
from core.koi_loader.zipmod_reader import iter_zipmod_files, read_zipmod_manifest
from ui.dialogs import fix_progress_dialog_width
from ui.pages.koi_share_options import (
    _checkbox_checked,
    _detect_card_info,
    _folder_only_block_reason,
    _g_pack_baseline_display_text,
    _g_pack_baseline_json_path,
    _game_from_card,
    _paths_for_game,
    _share_export_gender_for_card,
    _share_folder_only,
    _share_package_layout,
)


PEER_INDEX_SCHEMA = "onion.peer_index.v1"


@dataclass
class ReconcileRow:
    card: str
    guid: str
    status: str
    local_status: str = ""
    source_path: str = ""
    name: str = ""
    version: str = ""
    note: str = ""


@dataclass
class ReconcileResult:
    peer_index_path: str
    peer_summary: str
    cards: list[str] = field(default_factory=list)
    card_owned: list[str] = field(default_factory=list)
    card_missing: list[str] = field(default_factory=list)
    card_name_mismatch: list[str] = field(default_factory=list)
    owned: list[ReconcileRow] = field(default_factory=list)
    missing_local_available: list[ReconcileRow] = field(default_factory=list)
    missing_local_missing: list[ReconcileRow] = field(default_factory=list)
    baseline_risk: list[ReconcileRow] = field(default_factory=list)
    version_mismatch: list[ReconcileRow] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def missing_pack_guids(self) -> set[str]:
        return {row.guid for row in self.missing_local_available if row.guid}


def _normalize_guid(value: object) -> str:
    return str(value or "").strip().lower()


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _mod_entry_from_manifest(path: Path, root: Path, manifest: Mapping[str, object]) -> dict[str, object]:
    guid = _normalize_guid(manifest.get("guid"))
    rel = str(path.relative_to(root)) if _is_relative_to(path, root) else path.name
    aliases = [_normalize_guid(item) for item in manifest.get("migration_guids") or [] if _normalize_guid(item)]
    return {
        "guid": guid,
        "aliases": aliases,
        "file_name": path.name,
        "name": str(manifest.get("name") or path.stem),
        "version": str(manifest.get("version") or ""),
        "author": str(manifest.get("author") or ""),
        "game": str(manifest.get("game") or ""),
        "path": str(path),
        "relative_path": rel,
        "source_root": str(root),
        "manifest_path": str(manifest.get("manifest_path") or ""),
    }


def _is_relative_to(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except Exception:
        return False


def _scan_mod_roots(
    roots: Iterable[str | Path],
    progress_callback: Callable[[str], bool] | None = None,
) -> tuple[list[dict[str, object]], list[str]]:
    mods: list[dict[str, object]] = []
    errors: list[str] = []
    seen_files: set[str] = set()
    for raw_root in roots:
        root = Path(str(raw_root or "")).expanduser()
        if not root.is_dir():
            continue
        if progress_callback is not None and progress_callback(f"正在扫描 Mod：{root}") is False:
            raise RuntimeError("用户取消生成索引。")
        for path in iter_zipmod_files(root):
            key = str(path.resolve(strict=False)).lower()
            if key in seen_files:
                continue
            seen_files.add(key)
            manifest = read_zipmod_manifest(path)
            if not manifest or not manifest.get("guid"):
                errors.append(f"manifest 不可用：{path}")
                continue
            mods.append(_mod_entry_from_manifest(path, root, manifest))
            if progress_callback is not None and len(mods) % 25 == 0:
                if progress_callback(f"已读取 Mod manifest：{len(mods)} 个") is False:
                    raise RuntimeError("用户取消生成索引。")
    return mods, errors


def _card_entry(path: str | Path) -> dict[str, object]:
    p = Path(path)
    info = detect_card(p, use_optional_kkloader=False, compute_sha256=False, extract_dependencies=False)
    return {
        "file_name": p.name,
        "path": str(p),
        "sha256": _file_sha256(p),
        "game": "kks" if str(getattr(info, "card_type", "") or "").startswith("kks") else "kk",
        "file_type": str(getattr(info, "card_type", "") or ""),
        "character_name": str(getattr(info, "character_name", "") or ""),
        "nickname": str(getattr(info, "nickname", "") or ""),
    }


def build_peer_index(
    *,
    mod_roots: Iterable[str | Path],
    card_paths: Iterable[str | Path] = (),
    progress_callback: Callable[[str], bool] | None = None,
) -> dict[str, object]:
    mods, errors = _scan_mod_roots(mod_roots, progress_callback=progress_callback)
    cards: list[dict[str, object]] = []
    seen_cards: set[str] = set()
    for raw in card_paths or []:
        path = Path(raw)
        key = str(path.resolve(strict=False)).lower()
        if key in seen_cards or not path.is_file() or path.suffix.lower() != ".png":
            continue
        seen_cards.add(key)
        try:
            cards.append(_card_entry(path))
        except Exception as exc:
            errors.append(f"卡片索引失败：{path} | {exc}")
    return {
        "schema": PEER_INDEX_SCHEMA,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "mods": mods,
        "cards": cards,
        "errors": errors,
    }


def save_peer_index(index: Mapping[str, object], output_path: str | Path) -> None:
    Path(output_path).write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")


def load_peer_index(path: str | Path) -> dict[str, object]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("索引文件格式无效。")
    if str(data.get("schema") or "") != PEER_INDEX_SCHEMA:
        raise ValueError("这不是 OnionProtocol 离线对账索引。")
    return data


def peer_index_summary(index: Mapping[str, object]) -> str:
    mods = index.get("mods") or []
    cards = index.get("cards") or []
    errors = index.get("errors") or []
    return (
        f"生成时间：{index.get('created_at') or '-'}\n"
        f"Mod：{len(mods)} 个\n"
        f"卡片：{len(cards)} 张\n"
        f"索引异常：{len(errors)} 条"
    )


def _peer_guid_map(index: Mapping[str, object]) -> dict[str, dict[str, object]]:
    out: dict[str, dict[str, object]] = {}
    for item in index.get("mods") or []:
        if not isinstance(item, Mapping):
            continue
        guid = _normalize_guid(item.get("guid"))
        if guid:
            out.setdefault(guid, dict(item))
        for alias in item.get("aliases") or []:
            alias_key = _normalize_guid(alias)
            if alias_key:
                out.setdefault(alias_key, dict(item))
    return out


def _peer_card_maps(index: Mapping[str, object]) -> tuple[set[str], set[str]]:
    hashes: set[str] = set()
    names: set[str] = set()
    for item in index.get("cards") or []:
        if not isinstance(item, Mapping):
            continue
        sha = str(item.get("sha256") or "").strip().lower()
        name = str(item.get("file_name") or "").strip().lower()
        if sha:
            hashes.add(sha)
        if name:
            names.add(name)
    return hashes, names


def _compare_cards_to_peer(cards: Iterable[Path], peer_index: Mapping[str, object], result: ReconcileResult) -> None:
    peer_hashes, peer_names = _peer_card_maps(peer_index)
    for card in cards:
        try:
            sha = _file_sha256(card)
        except Exception as exc:
            result.errors.append(f"{card.name}：卡片哈希失败：{exc}")
            continue
        name_key = card.name.lower()
        if sha and sha in peer_hashes:
            result.card_owned.append(card.name)
        elif name_key in peer_names:
            result.card_name_mismatch.append(card.name)
        else:
            result.card_missing.append(card.name)


def _local_mod_for_guid(report, guid: str):
    resolution = report.resolution_for(guid)
    if resolution is not None and getattr(resolution, "path", ""):
        return {
            "status": getattr(resolution, "status", ""),
            "path": getattr(resolution, "path", ""),
            "name": getattr(resolution, "mod_name", ""),
            "version": "",
        }
    for index in (getattr(report, "game_index", {}) or {}, getattr(report, "repo_index", {}) or {}):
        item = index.get(_normalize_guid(guid))
        if item is not None:
            return {
                "status": "installed",
                "path": getattr(item, "path", ""),
                "name": getattr(item, "name", ""),
                "version": getattr(item, "version", ""),
            }
    return None


def analyze_reconcile(
    *,
    cards: Iterable[str | Path],
    peer_index_path: str | Path,
    card_games: Mapping[str, str],
    game_mods_paths: Mapping[str, str],
    repository_path: str,
    include_installed: bool,
    include_repository: bool,
    guid_baseline_path: str = "",
    scope: str = "cards_mods",
    progress_callback: Callable[[int, int, str], bool] | None = None,
) -> ReconcileResult:
    peer_index = load_peer_index(peer_index_path)
    peer_guids = _peer_guid_map(peer_index)
    baseline = load_guid_baseline(guid_baseline_path) if guid_baseline_path else None
    card_list = [Path(path) for path in cards if Path(path).is_file()]
    result = ReconcileResult(
        peer_index_path=str(peer_index_path),
        peer_summary=peer_index_summary(peer_index),
        cards=[str(path) for path in card_list],
    )
    scope = str(scope or "cards_mods")
    if scope in {"cards", "cards_mods"}:
        _compare_cards_to_peer(card_list, peer_index, result)
    if scope == "cards":
        if progress_callback is not None:
            progress_callback(1, 1, "卡片对账完成")
        return result
    total = max(len(card_list), 1)
    for index, card in enumerate(card_list, 1):
        if progress_callback is not None:
            if progress_callback(index - 1, total, f"正在对账：{index}/{len(card_list)}\n{card.name}") is False:
                raise RuntimeError("用户取消对账。")
        key = str(card.resolve(strict=False)).lower()
        game = str(card_games.get(str(card), card_games.get(key, "kk")) or "kk").lower()
        if game not in {"kk", "kks"}:
            game = "kk"
        try:
            report = analyze_card_mod_dependencies(
                card,
                game_mods_paths.get(game, "") if include_installed else "",
                repository_path if include_repository else "",
                game=game,
                collect_plugin_records=False,
            )
        except Exception as exc:
            result.errors.append(f"{card.name}：依赖分析失败：{exc}")
            continue
        for req in report.required:
            guid = _normalize_guid(getattr(req, "guid", ""))
            if not guid:
                continue
            peer_item = peer_guids.get(guid)
            local_item = _local_mod_for_guid(report, guid)
            g_hit = baseline.lookup(guid) if baseline else None
            row = ReconcileRow(
                card=card.name,
                guid=guid,
                status="peer_owned" if peer_item else "peer_missing",
                local_status=str((local_item or {}).get("status", "")),
                source_path=str((local_item or {}).get("path", "")),
                name=str((local_item or peer_item or {}).get("name", "")),
                version=str((local_item or peer_item or {}).get("version", "")),
            )
            if peer_item:
                result.owned.append(row)
                local_version = str((local_item or {}).get("version", "") or "")
                peer_version = str(peer_item.get("version", "") or "")
                if local_version and peer_version and local_version != peer_version:
                    result.version_mismatch.append(ReconcileRow(
                        card=card.name,
                        guid=guid,
                        status="version_mismatch",
                        local_status=row.local_status,
                        source_path=row.source_path,
                        name=row.name,
                        version=f"我：{local_version} / 对方：{peer_version}",
                    ))
                continue
            if local_item:
                result.missing_local_available.append(row)
            else:
                result.missing_local_missing.append(row)
            if g_hit is not None:
                result.baseline_risk.append(ReconcileRow(
                    card=card.name,
                    guid=guid,
                    status="g_pack_risk",
                    local_status=row.local_status,
                    source_path=row.source_path,
                    name=row.name or str(getattr(g_hit, "name", "") or ""),
                    version=row.version or str(getattr(g_hit, "version", "") or ""),
                    note="命中 G大整合基准，但对方索引里没有。",
                ))
    if progress_callback is not None:
        progress_callback(total, total, "对账完成")
    return result


def reconcile_result_text(result: ReconcileResult) -> str:
    lines = [
        "离线对账结果",
        "=" * 42,
        f"对方索引：{result.peer_index_path}",
        result.peer_summary,
        "",
        f"参与对账卡片：{len(result.cards)} 张",
        f"对方已有卡片：{len(result.card_owned)} 张",
        f"对方缺失卡片：{len(result.card_missing)} 张",
        f"同名但内容不同：{len(result.card_name_mismatch)} 张",
        f"对方已有依赖：{len(result.owned)} 个",
        f"对方缺失，我本地可补：{len(result.missing_local_available)} 个",
        f"对方缺失，我本地也没有：{len(result.missing_local_missing)} 个",
        f"G大整合规则风险：{len(result.baseline_risk)} 个",
        f"版本疑似不同：{len(result.version_mismatch)} 个",
    ]
    if result.card_missing:
        lines.extend(["", f"对方缺失卡片：{len(result.card_missing)} 张"])
        lines.extend(f"- {name}" for name in result.card_missing[:80])
    if result.card_name_mismatch:
        lines.extend(["", f"同名但内容不同：{len(result.card_name_mismatch)} 张"])
        lines.extend(f"- {name}" for name in result.card_name_mismatch[:80])
    _append_rows(lines, "对方缺失，我本地可补", result.missing_local_available, show_path=True)
    _append_rows(lines, "G大整合规则风险", result.baseline_risk, show_path=True)
    _append_rows(lines, "对方缺失，我本地也没有", result.missing_local_missing, show_path=False)
    _append_rows(lines, "版本疑似不同", result.version_mismatch, show_path=False)
    if result.errors:
        lines.extend(["", f"异常：{len(result.errors)} 条"])
        lines.extend(f"- {item}" for item in result.errors[:40])
    return "\n".join(lines)


def _append_rows(lines: list[str], title: str, rows: list[ReconcileRow], *, show_path: bool) -> None:
    if not rows:
        return
    lines.extend(["", f"{title}："])
    for row in rows[:80]:
        detail = f"{row.guid}"
        if row.name:
            detail += f" | {row.name}"
        if row.version:
            detail += f" | {row.version}"
        if row.note:
            detail += f" | {row.note}"
        if show_path and row.source_path:
            detail += f" | {row.source_path}"
        lines.append(f"- {row.card} | {detail}")
    if len(rows) > 80:
        lines.append(f"... 其余 {len(rows) - 80} 项已省略")


def _configured_index_mod_roots(self) -> list[str]:
    cfg = getattr(self, "koi_paths", {}) or {}
    roots: list[str] = []
    for key in ("kk_mods", "kks_mods", "mod_repository"):
        value = str(cfg.get(key, "") or "").strip()
        if value and value not in roots:
            roots.append(value)
    return roots


def setup_share_import_tab(
    self,
    tab: QWidget,
    choose_file_callback,
    choose_folder_callback,
    choose_target_folder_callback,
    preview_widget_factory,
    preview_callback,
    import_callback,
    open_callback,
) -> None:
    layout = QVBoxLayout(tab)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)

    group, group_layout = self.create_card("分享包预览")
    hint = QLabel("先选择 OnionProtocol 分享包或仅分类文件夹，确认里面的卡片与 Mod 内容，再选择导入到自选文件夹或游戏目录。")
    hint.setObjectName("ToolHintLabel")
    hint.setWordWrap(True)
    group_layout.addWidget(hint)

    package_row = QHBoxLayout()
    self.koi_share_import_package_line = QLineEdit()
    self.koi_share_import_package_line.setObjectName("PathLineEdit")
    self.koi_share_import_package_line.setReadOnly(True)
    self.koi_share_import_package_line.setPlaceholderText("选择 OnionProtocol 分享包 zip 或仅分类文件夹")
    btn_choose_file = QPushButton("选择分享包")
    btn_choose_file.clicked.connect(lambda: choose_file_callback(self))
    btn_choose_folder = QPushButton("选择分类文件夹")
    btn_choose_folder.clicked.connect(lambda: choose_folder_callback(self))
    package_row.addWidget(self.koi_share_import_package_line, 1)
    package_row.addWidget(btn_choose_file)
    package_row.addWidget(btn_choose_folder)
    group_layout.addLayout(package_row)

    self.koi_share_import_card_preview = preview_widget_factory(tab)
    group_layout.addWidget(self.koi_share_import_card_preview, 1)

    info_group, info_layout = self.create_card("分享包信息")
    self.koi_share_import_preview_report = QTextEdit()
    self.koi_share_import_preview_report.setReadOnly(True)
    self.koi_share_import_preview_report.setObjectName("LogText")
    self.koi_share_import_preview_report.setPlaceholderText("分享包统计、导入计划和跳过项会显示在这里。")
    self.koi_share_import_preview_report.setMaximumHeight(150)
    info_layout.addWidget(self.koi_share_import_preview_report)

    target_group, target_layout = self.create_card("导入目标")
    target_hint = QLabel("导入到自选文件夹会保留分享包内的 cards/mods 或按角色分组结构；导入到游戏目录会按 KK/KKS 配置路径放置卡片和 Mod。")
    target_hint.setObjectName("ToolHintLabel")
    target_hint.setWordWrap(True)
    target_layout.addWidget(target_hint)

    target_row = QHBoxLayout()
    target_row.addWidget(QLabel("目标"))
    self.koi_share_import_target_combo = QComboBox()
    self.koi_share_import_target_combo.addItem("导入到自选文件夹", "folder")
    self.koi_share_import_target_combo.addItem("导入到游戏目录", "game")
    target_row.addWidget(self.koi_share_import_target_combo)
    self.koi_share_import_target_folder_line = QLineEdit()
    self.koi_share_import_target_folder_line.setObjectName("PathLineEdit")
    self.koi_share_import_target_folder_line.setReadOnly(True)
    self.koi_share_import_target_folder_line.setPlaceholderText("选择自选导入文件夹")
    btn_target_folder = QPushButton("选择目标文件夹")
    btn_target_folder.clicked.connect(lambda: choose_target_folder_callback(self))
    target_row.addWidget(self.koi_share_import_target_folder_line, 1)
    target_row.addWidget(btn_target_folder)
    target_layout.addLayout(target_row)

    def refresh_target_state():
        folder_mode = self.koi_share_import_target_combo.currentData() == "folder"
        self.koi_share_import_target_folder_line.setEnabled(folder_mode)
        btn_target_folder.setEnabled(folder_mode)
        preview_callback(self)

    self.koi_share_import_target_combo.currentIndexChanged.connect(lambda *_: refresh_target_state())

    opts = QHBoxLayout()
    self.koi_share_import_cards_check = QCheckBox("导入卡片")
    self.koi_share_import_cards_check.setChecked(True)
    self.koi_share_import_mods_check = QCheckBox("导入 Mod")
    self.koi_share_import_mods_check.setChecked(True)
    self.koi_share_import_cards_check.toggled.connect(lambda *_: preview_callback(self))
    self.koi_share_import_mods_check.toggled.connect(lambda *_: preview_callback(self))
    opts.addWidget(self.koi_share_import_cards_check)
    opts.addWidget(self.koi_share_import_mods_check)
    opts.addStretch(1)
    target_layout.addLayout(opts)

    row = QHBoxLayout()
    btn_import = QPushButton("执行导入")
    btn_import.setObjectName("PrimaryActionButton")
    btn_import.clicked.connect(lambda: import_callback(self))
    btn_open = QPushButton("打开最近输出目录")
    btn_open.clicked.connect(lambda: open_callback(self))
    for button in (btn_import, btn_open):
        button.setFixedHeight(30)
        row.addWidget(button)
    row.addStretch(1)
    target_layout.addLayout(row)

    layout.addWidget(group)
    layout.addWidget(info_group)
    layout.addWidget(target_group)
    layout.addStretch(1)


def setup_share_reconcile_tab(self, tab: QWidget, queue_paths_callback) -> None:
    self._koi_share_reconcile_queue_paths = queue_paths_callback
    self.koi_share_reconcile_result = None
    layout = QVBoxLayout(tab)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)

    group, group_layout = self.create_card("离线对账")
    hint = QLabel("导入对方的资源索引后，对照当前分享队列分析对方实际缺少哪些依赖，再按缺失项生成分享包。")
    hint.setObjectName("ToolHintLabel")
    hint.setWordWrap(True)
    group_layout.addWidget(hint)

    index_row = QHBoxLayout()
    self.koi_reconcile_peer_index_line = QLineEdit()
    self.koi_reconcile_peer_index_line.setObjectName("PathLineEdit")
    self.koi_reconcile_peer_index_line.setReadOnly(True)
    self.koi_reconcile_peer_index_line.setPlaceholderText("选择对方 OnionProtocol 离线索引 JSON")
    btn_choose = QPushButton("选择对方索引")
    btn_choose.clicked.connect(lambda: choose_peer_index(self))
    btn_export = QPushButton("导出我的索引")
    btn_export.clicked.connect(lambda: export_my_peer_index(self))
    index_row.addWidget(self.koi_reconcile_peer_index_line, 1)
    index_row.addWidget(btn_choose)
    index_row.addWidget(btn_export)
    group_layout.addLayout(index_row)

    opts = QHBoxLayout()
    opts.addWidget(QLabel("对账范围"))
    self.koi_reconcile_scope_combo = QComboBox()
    self.koi_reconcile_scope_combo.addItem("卡片 + Mod", "cards_mods")
    self.koi_reconcile_scope_combo.addItem("仅 Mod", "mods")
    self.koi_reconcile_scope_combo.addItem("仅卡片索引", "cards")
    opts.addWidget(self.koi_reconcile_scope_combo)
    opts.addWidget(QLabel("排除策略"))
    self.koi_reconcile_strategy_combo = QComboBox()
    self.koi_reconcile_strategy_combo.addItem("按对方索引排除", "peer")
    self.koi_reconcile_strategy_combo.addItem("对方索引 + G大整合风险提示", "peer_g_pack")
    self.koi_reconcile_strategy_combo.addItem("不排除，只分析差异", "none")
    opts.addWidget(self.koi_reconcile_strategy_combo)
    self.koi_reconcile_pack_exclude_g_pack = QCheckBox("缺失包仍按 G大整合排除")
    self.koi_reconcile_pack_exclude_g_pack.setChecked(False)
    opts.addWidget(self.koi_reconcile_pack_exclude_g_pack)
    opts.addStretch(1)
    group_layout.addLayout(opts)

    actions = QHBoxLayout()
    btn_analyze = QPushButton("开始对账")
    btn_analyze.setObjectName("PrimaryActionButton")
    btn_analyze.clicked.connect(lambda: run_reconcile_analysis(self))
    btn_report = QPushButton("导出对账报告")
    btn_report.clicked.connect(lambda: export_reconcile_report(self))
    btn_package = QPushButton("按缺失项生成分享包")
    btn_package.clicked.connect(lambda: create_missing_share_package(self))
    for button in (btn_analyze, btn_report, btn_package):
        button.setFixedHeight(30)
        actions.addWidget(button)
    actions.addStretch(1)
    group_layout.addLayout(actions)
    layout.addWidget(group)

    result_group, result_layout = self.create_card("")
    result_group.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    title = QLabel("对账结果")
    title.setObjectName("CardTitle")
    result_layout.addWidget(title)
    self.koi_reconcile_report = QTextEdit()
    self.koi_reconcile_report.setReadOnly(True)
    self.koi_reconcile_report.setObjectName("LogTextEdit")
    self.koi_reconcile_report.setPlaceholderText("对账结果会显示在这里。")
    result_layout.addWidget(self.koi_reconcile_report, 1)
    layout.addWidget(result_group, 1)


def choose_peer_index(self) -> None:
    path, _ = QFileDialog.getOpenFileName(self, "选择对方离线索引", "", "JSON 文件 (*.json);;所有文件 (*.*)")
    if not path:
        return
    try:
        index = load_peer_index(path)
    except Exception as exc:
        QMessageBox.warning(self, "索引不可用", str(exc))
        return
    self.koi_reconcile_peer_index_line.setText(path)
    self.koi_reconcile_report.setPlainText(peer_index_summary(index))


def export_my_peer_index(self) -> None:
    roots = _configured_index_mod_roots(self)
    cards = _reconcile_queue_paths(self)
    if not roots and not cards:
        QMessageBox.information(self, "提示", "没有可导出的 Mods 路径或分享队列卡片。请先配置路径或加入卡片。")
        return
    default = Path.cwd() / f"OnionProtocol_离线索引_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    target, _ = QFileDialog.getSaveFileName(self, "导出我的离线索引", str(default), "JSON 文件 (*.json);;所有文件 (*.*)")
    if not target:
        return
    progress = QProgressDialog("正在生成离线索引...", "取消", 0, 0, self)
    progress.setWindowTitle("导出离线索引")
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    progress.setAutoClose(False)
    progress.setAutoReset(False)
    fix_progress_dialog_width(progress)
    progress.show()

    def callback(message: str) -> bool:
        progress.setLabelText(message)
        QApplication.processEvents()
        return not progress.wasCanceled()

    try:
        index = build_peer_index(mod_roots=roots, card_paths=cards, progress_callback=callback)
        save_peer_index(index, target)
        self.koi_reconcile_report.setPlainText(peer_index_summary(index))
        if hasattr(self, "log"):
            self.log(f"[分享备份导入] 已导出离线索引：{target}")
        QMessageBox.information(self, "完成", f"离线索引已导出：\n{target}")
    except Exception as exc:
        QMessageBox.warning(self, "导出失败", str(exc))
    finally:
        progress.close()


def run_reconcile_analysis(self) -> None:
    path = self.koi_reconcile_peer_index_line.text().strip()
    if not path:
        QMessageBox.information(self, "提示", "请先选择对方离线索引。")
        return
    cards = _reconcile_queue_paths(self)
    if not cards:
        QMessageBox.information(self, "提示", "请先在生成分享包页把卡片加入分享队列。")
        return
    card_games: dict[str, str] = {}
    invalid: list[str] = []
    for card in cards:
        try:
            card_path = Path(card)
            game = _game_from_card(self, card)
            card_games[str(card_path)] = game
            card_games[str(card_path.resolve(strict=False)).lower()] = game
        except Exception as exc:
            invalid.append(f"{Path(card).name}：{exc}")
    if invalid:
        QMessageBox.warning(self, "队列中存在无效卡片", "\n".join(invalid[:12]))
        return
    kk_mods, repo = _paths_for_game(self, "kk")
    kks_mods, _repo2 = _paths_for_game(self, "kks")
    include_installed = _checkbox_checked(self, "koi_share_include_installed", True)
    include_repo = _checkbox_checked(self, "koi_share_include_repo", True)
    strategy = self.koi_reconcile_strategy_combo.currentData()
    g_pack_json = _g_pack_baseline_json_path(self) if strategy == "peer_g_pack" else ""
    progress = QProgressDialog("正在对账...", "取消", 0, len(cards), self)
    progress.setWindowTitle("离线对账")
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    progress.setAutoClose(False)
    progress.setAutoReset(False)
    fix_progress_dialog_width(progress)
    progress.show()

    def callback(current: int, total: int, message: str) -> bool:
        progress.setMaximum(max(total, 1))
        progress.setValue(min(max(current, 0), max(total, 1)))
        progress.setLabelText(message)
        QApplication.processEvents()
        return not progress.wasCanceled()

    try:
        result = analyze_reconcile(
            cards=cards,
            peer_index_path=path,
            card_games=card_games,
            game_mods_paths={"kk": kk_mods, "kks": kks_mods},
            repository_path=repo,
            include_installed=include_installed,
            include_repository=include_repo,
            guid_baseline_path=g_pack_json,
            scope=self.koi_reconcile_scope_combo.currentData(),
            progress_callback=callback,
        )
        self.koi_share_reconcile_result = result
        text = reconcile_result_text(result)
        self.koi_reconcile_report.setPlainText(text)
        if hasattr(self, "log"):
            self.log(f"[分享备份导入] {text}")
    except Exception as exc:
        QMessageBox.warning(self, "对账失败", str(exc))
    finally:
        progress.close()


def export_reconcile_report(self) -> None:
    text = self.koi_reconcile_report.toPlainText()
    if not text.strip():
        QMessageBox.information(self, "提示", "没有可导出的对账报告。")
        return
    default = Path.cwd() / f"OnionProtocol_对账报告_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
    target, _ = QFileDialog.getSaveFileName(self, "导出对账报告", str(default), "文本文件 (*.txt);;所有文件 (*.*)")
    if not target:
        return
    Path(target).write_text(text, encoding="utf-8")
    QMessageBox.information(self, "完成", f"对账报告已导出：\n{target}")


def create_missing_share_package(self) -> None:
    result = getattr(self, "koi_share_reconcile_result", None)
    if result is None:
        QMessageBox.information(self, "提示", "请先完成离线对账。")
        return
    include_guids = set(result.missing_pack_guids)
    if not include_guids:
        QMessageBox.information(self, "提示", "没有“对方缺失且我本地可补”的 Mod。")
        return
    cards = _reconcile_queue_paths(self)
    if not cards:
        QMessageBox.information(self, "提示", "分享队列为空。")
        return
    card_games, card_metadata, invalid = _card_games_and_metadata(self, cards)
    if invalid:
        QMessageBox.warning(self, "队列中存在无效卡片", "\n".join(invalid[:12]))
        return
    kk_mods, repo = _paths_for_game(self, "kk")
    kks_mods, _repo2 = _paths_for_game(self, "kks")
    include_installed = _checkbox_checked(self, "koi_share_include_installed", True)
    include_repo = _checkbox_checked(self, "koi_share_include_repo", True)
    exclude_g_pack = bool(self.koi_reconcile_pack_exclude_g_pack.isChecked())
    g_pack_json = _g_pack_baseline_json_path(self) if exclude_g_pack else ""
    folder_only = _share_folder_only(self)
    package_layout = _share_package_layout(self)
    default_name = Path(cards[0]).with_name(f"OnionProtocol_对方缺失分享包_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip")
    if folder_only:
        target = QFileDialog.getExistingDirectory(self, "选择缺失分享包输出文件夹", str(default_name.with_suffix("")))
        if target:
            reason = _folder_only_block_reason(self, cards, target)
            if reason:
                QMessageBox.warning(self, "仅分类不可用", reason)
                return
    else:
        target, _ = QFileDialog.getSaveFileName(self, "保存对方缺失分享包", str(default_name), "Zip 压缩包 (*.zip);;所有文件 (*.*)")
    if not target:
        return
    progress = QProgressDialog("正在生成缺失分享包...", "取消", 0, max(len(cards), 1) + 2, self)
    progress.setWindowTitle("生成缺失分享包")
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    progress.setAutoClose(False)
    progress.setAutoReset(False)
    fix_progress_dialog_width(progress)
    progress.show()

    def callback(current: int, total: int, message: str) -> bool:
        progress.setMaximum(max(total, 1))
        progress.setValue(min(max(current, 0), max(total, 1)))
        progress.setLabelText(message or "正在生成缺失分享包...")
        QApplication.processEvents()
        return not progress.wasCanceled()

    try:
        package = build_multi_card_share_package(
            cards,
            target,
            {"kk": kk_mods, "kks": kks_mods},
            repo,
            card_games=card_games,
            include_installed=include_installed,
            include_repository=include_repo,
            exclude_guid_baseline=exclude_g_pack,
            guid_baseline_path=g_pack_json,
            package_layout=package_layout,
            output_as_folder=folder_only,
            card_metadata=card_metadata,
            include_only_guids=include_guids,
            progress_callback=callback,
        )
        self.koi_share_last_output = package.package_path
        QMessageBox.information(self, "完成", f"缺失分享包已生成：\n{package.package_path}")
        if hasattr(self, "log"):
            self.log(f"[分享备份导入] 已生成对方缺失分享包：{package.package_path} | zipmod {len(package.included_mods)} 个")
    except Exception as exc:
        QMessageBox.warning(self, "生成失败", str(exc))
    finally:
        progress.close()


def _reconcile_queue_paths(self) -> list[str]:
    callback = getattr(self, "_koi_share_reconcile_queue_paths", None)
    return callback(self) if callable(callback) else []


def _card_games_and_metadata(self, cards: list[str]) -> tuple[dict[str, str], dict[str, dict[str, str]], list[str]]:
    card_games: dict[str, str] = {}
    card_metadata: dict[str, dict[str, str]] = {}
    invalid: list[str] = []
    for card in cards:
        try:
            info = _detect_card_info(card)
            game = _game_from_card(self, card)
            card_type = str(getattr(info, "card_type", "") or "").strip().lower()
            path = Path(card)
            metadata = {
                "game": game,
                "gender": _share_export_gender_for_card(self, card, game, info),
                "file_type": card_type,
            }
            card_games[str(path)] = game
            card_games[str(path.resolve(strict=False)).lower()] = game
            card_metadata[str(path)] = metadata
            card_metadata[path.name] = metadata
        except Exception as exc:
            invalid.append(f"{Path(card).name}：{exc}")
    return card_games, card_metadata, invalid
