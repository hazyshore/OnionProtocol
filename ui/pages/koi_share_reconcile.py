from __future__ import annotations

import hashlib
import json
import os
import uuid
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

from core.koi_tools import (
    analyze_card_mod_dependencies,
    build_multi_card_share_package,
    load_global_zipmod_scan,
    load_global_zipmod_status,
)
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
PEER_INDEX_SCHEMA_V2 = "onion.peer_index.v2"
MOD_LEDGER_SCHEMA = "onion.mod_ledger.v1"
RECONCILE_IDENTITY_CONFIG_KEY = "share_reconcile_identity"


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


def _new_reconcile_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def _short_reconcile_id(value: object) -> str:
    text = str(value or "").strip()
    if "_" in text:
        text = text.rsplit("_", 1)[-1]
    return text[:8].upper() if text else "-"


def _default_holder_display_name() -> str:
    return (
        os.environ.get("USERNAME")
        or os.environ.get("USER")
        or "我的仓库"
    )


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _timestamp_value(value: object) -> float:
    text = str(value or "").strip()
    if not text:
        return 0.0
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed.timestamp()
    except Exception:
        return 0.0


def _identity_from_index(index: Mapping[str, object], fallback_path: str | Path = "") -> tuple[dict[str, str], dict[str, str], str]:
    holder_raw = index.get("holder") if isinstance(index.get("holder"), Mapping) else {}
    library_raw = index.get("library") if isinstance(index.get("library"), Mapping) else {}
    seed = f"{fallback_path}|{index.get('created_at') or ''}|{len(index.get('mods') or [])}"
    digest = hashlib.sha1(seed.encode("utf-8", errors="ignore")).hexdigest()
    holder_id = str(holder_raw.get("holder_id") or index.get("holder_id") or f"hld_legacy_{digest[:12]}")
    library_id = str(library_raw.get("library_id") or index.get("library_id") or f"lib_legacy_{digest[12:24]}")
    fallback_name = Path(str(fallback_path)).stem if fallback_path else "未知持有人"
    holder = {
        "holder_id": holder_id,
        "display_name": str(holder_raw.get("display_name") or index.get("display_name") or fallback_name),
    }
    library = {
        "library_id": library_id,
        "display_name": str(library_raw.get("display_name") or "默认 Mod 仓库"),
    }
    owner_key = f"{holder_id}|{library_id}"
    return holder, library, owner_key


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


def _mod_entry_from_zipmod_info(info) -> dict[str, object]:
    guid = _normalize_guid(getattr(info, "guid", ""))
    aliases = [_normalize_guid(item) for item in getattr(info, "migration_guids", []) or [] if _normalize_guid(item)]
    return {
        "guid": guid,
        "aliases": aliases,
        "file_name": str(getattr(info, "file_name", "") or Path(str(getattr(info, "path", "") or guid)).name),
        "name": str(getattr(info, "name", "") or getattr(info, "file_name", "") or guid),
        "version": str(getattr(info, "version", "") or ""),
        "author": str(getattr(info, "author", "") or ""),
        "game": str(getattr(info, "game", "") or ""),
        "path": str(getattr(info, "path", "") or ""),
        "relative_path": str(getattr(info, "relative_path", "") or ""),
        "source_root": str(getattr(info, "source_root", "") or ""),
        "manifest_path": str(getattr(info, "manifest_path", "") or ""),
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


def _scan_mod_sources_from_global_index(
    sources: Iterable[Mapping[str, object]],
    progress_callback: Callable[[str], bool] | None = None,
) -> tuple[list[dict[str, object]], list[str]]:
    mods: list[dict[str, object]] = []
    errors: list[str] = []
    seen_files: set[str] = set()
    for source in sources or []:
        source_key = str(source.get("source_key") or "").strip()
        root = str(source.get("root") or "").strip()
        label = str(source.get("label") or source_key or root or "Mod 来源")
        if not source_key or not root:
            continue
        if progress_callback is not None and progress_callback(f"正在读取全局 Mod 索引：{label}") is False:
            raise RuntimeError("用户取消生成索引。")
        scan = load_global_zipmod_scan(source_key, root)
        if scan is None:
            errors.append(f"未找到匹配的全局索引来源：{label} | {root}")
            continue
        for info in (getattr(scan, "index", {}) or {}).values():
            path_text = str(getattr(info, "path", "") or "")
            key = path_text.lower() or f"{source_key}:{_normalize_guid(getattr(info, 'guid', ''))}"
            if not key or key in seen_files:
                continue
            seen_files.add(key)
            entry = _mod_entry_from_zipmod_info(info)
            if entry.get("guid"):
                mods.append(entry)
        for warning in getattr(scan, "bad_files", []) or []:
            errors.append(f"{label} | {warning}")
    return mods, errors


def build_peer_index(
    *,
    mod_roots: Iterable[str | Path],
    mod_sources: Iterable[Mapping[str, object]] | None = None,
    holder: Mapping[str, object] | None = None,
    library: Mapping[str, object] | None = None,
    progress_callback: Callable[[str], bool] | None = None,
) -> dict[str, object]:
    if mod_sources is not None:
        mods, errors = _scan_mod_sources_from_global_index(mod_sources, progress_callback=progress_callback)
    else:
        mods, errors = _scan_mod_roots(mod_roots, progress_callback=progress_callback)
    holder_data = dict(holder or {})
    library_data = dict(library or {})
    holder_data.setdefault("holder_id", _new_reconcile_id("hld"))
    holder_data.setdefault("display_name", _default_holder_display_name())
    library_data.setdefault("library_id", _new_reconcile_id("lib"))
    library_data.setdefault("display_name", "默认 Mod 仓库")
    return {
        "schema": PEER_INDEX_SCHEMA_V2,
        "snapshot_id": _new_reconcile_id("idx"),
        "created_at": _now_iso(),
        "holder": holder_data,
        "library": library_data,
        "mods": mods,
        "errors": errors,
    }


def save_peer_index(index: Mapping[str, object], output_path: str | Path) -> None:
    Path(output_path).write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")


def load_peer_index(path: str | Path) -> dict[str, object]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("索引文件格式无效。")
    if str(data.get("schema") or "") not in {PEER_INDEX_SCHEMA, PEER_INDEX_SCHEMA_V2, MOD_LEDGER_SCHEMA}:
        raise ValueError("这不是 OnionProtocol 离线对账索引或 Mod 群账本。")
    return data


def peer_index_summary(index: Mapping[str, object]) -> str:
    if str(index.get("schema") or "") == MOD_LEDGER_SCHEMA:
        return mod_ledger_summary(index)
    mods = index.get("mods") or []
    errors = index.get("errors") or []
    holder, library, _owner_key = _identity_from_index(index)
    return (
        f"持有人：{holder.get('display_name') or '-'}（{_short_reconcile_id(holder.get('holder_id'))}）\n"
        f"仓库：{library.get('display_name') or '-'}（{_short_reconcile_id(library.get('library_id'))}）\n"
        f"生成时间：{index.get('created_at') or '-'}\n"
        f"快照：{_short_reconcile_id(index.get('snapshot_id'))}\n"
        f"Mod：{len(mods)} 个\n"
        f"索引异常：{len(errors)} 条"
    )


def _ledger_mods(index: Mapping[str, object]) -> Mapping[str, object]:
    mods = index.get("mods") or {}
    return mods if isinstance(mods, Mapping) else {}


def _mod_display_identity(item: Mapping[str, object]) -> dict[str, object]:
    return {
        "guid": _normalize_guid(item.get("guid")),
        "file_name": str(item.get("file_name") or ""),
        "name": str(item.get("name") or item.get("file_name") or item.get("guid") or ""),
        "version": str(item.get("version") or ""),
        "author": str(item.get("author") or ""),
        "game": str(item.get("game") or ""),
        "aliases": [_normalize_guid(alias) for alias in item.get("aliases") or [] if _normalize_guid(alias)],
    }


def _add_index_to_ledger(ledger: dict[str, object], index: Mapping[str, object], source_path: str | Path = "") -> None:
    holder, library, owner_key = _identity_from_index(index, source_path)
    holders = ledger.setdefault("holders", {})
    libraries = ledger.setdefault("libraries", {})
    snapshots = ledger.setdefault("snapshots", [])
    mods = ledger.setdefault("mods", {})
    snapshot_created_at = str(index.get("created_at") or "")
    snapshot_id = str(index.get("snapshot_id") or _new_reconcile_id("idx"))
    if isinstance(holders, dict):
        holders[holder["holder_id"]] = holder
    if isinstance(libraries, dict):
        libraries[library["library_id"]] = {
            **library,
            "holder_id": holder["holder_id"],
        }
    if isinstance(snapshots, list):
        existing = [
            item for item in snapshots
            if isinstance(item, Mapping)
            and str(item.get("holder_id") or "") == holder["holder_id"]
            and str(item.get("library_id") or "") == library["library_id"]
        ]
        latest_existing = max((_timestamp_value(item.get("created_at")) for item in existing), default=0.0)
        incoming_time = _timestamp_value(snapshot_created_at)
        if latest_existing and incoming_time < latest_existing:
            return
        snapshots[:] = [
            item for item in snapshots
            if not (
                isinstance(item, Mapping)
                and str(item.get("holder_id") or "") == holder["holder_id"]
                and str(item.get("library_id") or "") == library["library_id"]
            )
        ]
        if isinstance(mods, dict):
            empty_guids: list[str] = []
            for guid, mod in list(mods.items()):
                if not isinstance(mod, dict):
                    continue
                owners = mod.get("owners") or []
                if isinstance(owners, list):
                    mod["owners"] = [
                        owner for owner in owners
                        if not (isinstance(owner, Mapping) and str(owner.get("owner_key") or "") == owner_key)
                    ]
                    if not mod["owners"]:
                        empty_guids.append(str(guid))
            for guid in empty_guids:
                mods.pop(guid, None)
        snapshots.append({
            "snapshot_id": snapshot_id,
            "created_at": snapshot_created_at,
            "source_path": str(source_path or ""),
            "holder_id": holder["holder_id"],
            "library_id": library["library_id"],
        })
    if not isinstance(mods, dict):
        return
    for item in index.get("mods") or []:
        if not isinstance(item, Mapping):
            continue
        guid = _normalize_guid(item.get("guid"))
        if not guid:
            continue
        entry = mods.setdefault(guid, _mod_display_identity(item))
        if not isinstance(entry, dict):
            continue
        aliases = set(entry.get("aliases") or [])
        aliases.update(_normalize_guid(alias) for alias in item.get("aliases") or [] if _normalize_guid(alias))
        entry["aliases"] = sorted(aliases)
        owners = entry.setdefault("owners", [])
        if not isinstance(owners, list):
            entry["owners"] = owners = []
        if not any(str(owner.get("owner_key") or "") == owner_key for owner in owners if isinstance(owner, Mapping)):
            owners.append({
                "owner_key": owner_key,
                "holder_id": holder["holder_id"],
                "holder_name": holder["display_name"],
                "library_id": library["library_id"],
                "library_name": library["display_name"],
                "relative_path": str(item.get("relative_path") or item.get("file_name") or ""),
                "file_name": str(item.get("file_name") or ""),
            })


def merge_reconcile_documents(paths: Iterable[str | Path]) -> dict[str, object]:
    now = _now_iso()
    ledger: dict[str, object] = {
        "schema": MOD_LEDGER_SCHEMA,
        "created_at": now,
        "updated_at": now,
        "holders": {},
        "libraries": {},
        "snapshots": [],
        "mods": {},
        "errors": [],
    }
    errors = ledger["errors"]
    for path in paths:
        try:
            data = load_peer_index(path)
            schema = str(data.get("schema") or "")
            if schema == MOD_LEDGER_SCHEMA:
                created_at = str(data.get("created_at") or "").strip()
                if created_at:
                    current_created = str(ledger.get("created_at") or "")
                    if not current_created or _timestamp_value(created_at) < _timestamp_value(current_created):
                        ledger["created_at"] = created_at
                for snapshot in data.get("snapshots") or []:
                    if isinstance(snapshot, Mapping):
                        holder_id = str(snapshot.get("holder_id") or "")
                        library_id = str(snapshot.get("library_id") or "")
                        holder = (data.get("holders") or {}).get(holder_id, {}) if isinstance(data.get("holders"), Mapping) else {}
                        library = (data.get("libraries") or {}).get(library_id, {}) if isinstance(data.get("libraries"), Mapping) else {}
                        pseudo = {
                            "schema": PEER_INDEX_SCHEMA_V2,
                            "snapshot_id": snapshot.get("snapshot_id"),
                            "created_at": snapshot.get("created_at"),
                            "holder": holder,
                            "library": library,
                            "mods": [],
                        }
                        for guid, mod in _ledger_mods(data).items():
                            if not isinstance(mod, Mapping):
                                continue
                            owners = mod.get("owners") or []
                            if any(
                                isinstance(owner, Mapping)
                                and str(owner.get("holder_id") or "") == holder_id
                                and str(owner.get("library_id") or "") == library_id
                                for owner in owners
                            ):
                                pseudo["mods"].append({**dict(mod), "guid": str(guid)})
                        _add_index_to_ledger(ledger, pseudo, snapshot.get("source_path") or path)
            else:
                _add_index_to_ledger(ledger, data, path)
        except Exception as exc:
            if isinstance(errors, list):
                errors.append(f"{path} | {exc}")
    ledger["updated_at"] = now
    return ledger


def mod_ledger_summary(ledger: Mapping[str, object]) -> str:
    holders = ledger.get("holders") or {}
    libraries = ledger.get("libraries") or {}
    snapshots = ledger.get("snapshots") or []
    mods = _ledger_mods(ledger)
    errors = ledger.get("errors") or []
    lines = [
        "Mod 群账本",
        f"生成时间：{ledger.get('created_at') or '-'}",
        f"更新时间：{ledger.get('updated_at') or '-'}",
        f"持有人：{len(holders) if isinstance(holders, Mapping) else 0} 个",
        f"仓库：{len(libraries) if isinstance(libraries, Mapping) else 0} 个",
        f"快照：{len(snapshots) if isinstance(snapshots, list) else 0} 份",
        f"唯一 Mod：{len(mods)} 个",
        f"导入异常：{len(errors) if isinstance(errors, list) else 0} 条",
    ]
    if isinstance(holders, Mapping) and holders:
        lines.append("")
        lines.append("持有人列表：")
        for holder in list(holders.values())[:20]:
            if not isinstance(holder, Mapping):
                continue
            lines.append(f"- {holder.get('display_name') or '-'}（{_short_reconcile_id(holder.get('holder_id'))}）")
    return "\n".join(lines)


def _peer_guid_map(index: Mapping[str, object]) -> dict[str, dict[str, object]]:
    out: dict[str, dict[str, object]] = {}
    if str(index.get("schema") or "") == MOD_LEDGER_SCHEMA:
        for guid, item in _ledger_mods(index).items():
            if not isinstance(item, Mapping):
                continue
            key = _normalize_guid(guid or item.get("guid"))
            if key:
                out.setdefault(key, dict(item))
            for alias in item.get("aliases") or []:
                alias_key = _normalize_guid(alias)
                if alias_key:
                    out.setdefault(alias_key, dict(item))
        return out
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
        f"参与依赖分析卡片：{len(result.cards)} 张",
        f"对方已有依赖：{len(result.owned)} 个",
        f"对方缺失，我本地可补：{len(result.missing_local_available)} 个",
        f"对方缺失，我本地也没有：{len(result.missing_local_missing)} 个",
        f"G大整合规则风险：{len(result.baseline_risk)} 个",
        f"版本疑似不同：{len(result.version_mismatch)} 个",
    ]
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


def _index_guid_set(index: Mapping[str, object]) -> set[str]:
    return {
        _normalize_guid(item.get("guid"))
        for item in index.get("mods") or []
        if isinstance(item, Mapping) and _normalize_guid(item.get("guid"))
    }


def _ledger_owner_label(owner: Mapping[str, object]) -> str:
    holder = str(owner.get("holder_name") or owner.get("holder_id") or "未知持有人")
    library = str(owner.get("library_name") or "")
    short = _short_reconcile_id(owner.get("holder_id"))
    return f"{holder}/{library}({short})" if library else f"{holder}({short})"


def ledger_owner_options(ledger: Mapping[str, object] | None) -> list[dict[str, object]]:
    if not isinstance(ledger, Mapping):
        return []
    out: dict[str, dict[str, object]] = {}
    for item in _ledger_mods(ledger).values():
        if not isinstance(item, Mapping):
            continue
        for owner in item.get("owners") or []:
            if not isinstance(owner, Mapping):
                continue
            owner_key = str(owner.get("owner_key") or "")
            if not owner_key:
                continue
            row = out.setdefault(owner_key, {
                "owner_key": owner_key,
                "holder_id": str(owner.get("holder_id") or ""),
                "holder_name": str(owner.get("holder_name") or owner.get("holder_id") or "未知持有人"),
                "library_id": str(owner.get("library_id") or ""),
                "library_name": str(owner.get("library_name") or ""),
                "mod_count": 0,
            })
            row["mod_count"] = int(row.get("mod_count") or 0) + 1
    options = list(out.values())
    for option in options:
        label = _ledger_owner_label({
            "holder_id": option.get("holder_id"),
            "holder_name": option.get("holder_name"),
            "library_name": option.get("library_name"),
        })
        option["label"] = f"{label} - {int(option.get('mod_count') or 0)} 个 Mod"
    options.sort(key=lambda item: (str(item.get("holder_name") or "").lower(), str(item.get("library_name") or "").lower()))
    return options


def ledger_owned_guids_for_owner(ledger: Mapping[str, object] | None, owner_key: str) -> set[str]:
    owner_key = str(owner_key or "").strip()
    if not owner_key or not isinstance(ledger, Mapping):
        return set()
    guids: set[str] = set()
    for guid, item in _ledger_mods(ledger).items():
        if not isinstance(item, Mapping):
            continue
        owners = item.get("owners") or []
        if not any(isinstance(owner, Mapping) and str(owner.get("owner_key") or "") == owner_key for owner in owners):
            continue
        normalized = _normalize_guid(guid or item.get("guid"))
        if normalized:
            guids.add(normalized)
        for alias in item.get("aliases") or []:
            alias_key = _normalize_guid(alias)
            if alias_key:
                guids.add(alias_key)
    return guids


def compare_mod_ledger_text(local_index: Mapping[str, object], ledger: Mapping[str, object]) -> str:
    local_guids = _index_guid_set(local_index)
    local_map = _peer_guid_map(local_index)
    ledger_mods = _ledger_mods(ledger)
    holder, library, owner_key = _identity_from_index(local_index)
    other_mod_guids: set[str] = set()
    owner_missing_counts: dict[str, int] = {}
    owner_labels: dict[str, str] = {}
    only_one_owner: list[tuple[str, Mapping[str, object]]] = []
    missing_for_me: list[tuple[str, Mapping[str, object], list[Mapping[str, object]]]] = []

    for guid, item in ledger_mods.items():
        if not isinstance(item, Mapping):
            continue
        owners = [owner for owner in item.get("owners") or [] if isinstance(owner, Mapping)]
        other_owners = [owner for owner in owners if str(owner.get("owner_key") or "") != owner_key]
        if other_owners:
            other_mod_guids.add(_normalize_guid(guid))
        if len(owners) == 1:
            only_one_owner.append((str(guid), item))
        if _normalize_guid(guid) not in local_guids and other_owners:
            missing_for_me.append((str(guid), item, other_owners))
        for owner in other_owners:
            key = str(owner.get("owner_key") or "")
            if not key:
                continue
            owner_labels.setdefault(key, _ledger_owner_label(owner))
            if _normalize_guid(guid) not in local_guids:
                owner_missing_counts[key] = owner_missing_counts.get(key, 0) + 1

    local_extra = sorted(guid for guid in local_guids if guid not in other_mod_guids and guid)
    lines = [
        "Mod 群账本对账结果",
        "=" * 42,
        f"我的身份：{holder.get('display_name') or '-'} / {library.get('display_name') or '-'}（{_short_reconcile_id(holder.get('holder_id'))}）",
        f"账本生成时间：{ledger.get('created_at') or '-'}",
        f"账本更新时间：{ledger.get('updated_at') or '-'}",
        "",
        f"我的 Mod：{len(local_guids)} 个",
        f"账本唯一 Mod：{len(ledger_mods)} 个",
        f"我缺、群内有人持有：{len(missing_for_me)} 个",
        f"我有、账本其他人未记录：{len(local_extra)} 个",
        f"群内单人持有 Mod：{len(only_one_owner)} 个",
    ]
    if owner_missing_counts:
        lines.extend(["", "按持有人看我缺哪些："])
        for key, count in sorted(owner_missing_counts.items(), key=lambda item: item[1], reverse=True)[:20]:
            lines.append(f"- {owner_labels.get(key, key)}：{count} 个")
    if missing_for_me:
        lines.extend(["", "我缺、群内有人持有："])
        for guid, item, owners in missing_for_me[:120]:
            name = str(item.get("name") or item.get("file_name") or guid)
            version = str(item.get("version") or "")
            owner_text = "、".join(_ledger_owner_label(owner) for owner in owners[:4])
            if len(owners) > 4:
                owner_text += f" 等 {len(owners)} 人"
            lines.append(f"- {guid} | {name}{(' | ' + version) if version else ''} | {owner_text}")
        if len(missing_for_me) > 120:
            lines.append(f"... 其余 {len(missing_for_me) - 120} 项已省略")
    if local_extra:
        lines.extend(["", "我有、账本其他人未记录："])
        for guid in local_extra[:80]:
            item = local_map.get(guid, {})
            name = str(item.get("name") or item.get("file_name") or guid)
            version = str(item.get("version") or "")
            lines.append(f"- {guid} | {name}{(' | ' + version) if version else ''}")
        if len(local_extra) > 80:
            lines.append(f"... 其余 {len(local_extra) - 80} 项已省略")
    if ledger.get("errors"):
        lines.extend(["", "账本导入异常："])
        lines.extend(f"- {item}" for item in list(ledger.get("errors") or [])[:30])
    return "\n".join(lines)


def _configured_index_mod_roots(self) -> list[str]:
    cfg = getattr(self, "koi_paths", {}) or {}
    roots: list[str] = []
    for key in ("kk_mods", "kks_mods", "mod_repository"):
        value = str(cfg.get(key, "") or "").strip()
        if value and value not in roots:
            roots.append(value)
    return roots


def _configured_index_mod_sources(self) -> list[dict[str, str]]:
    cfg = getattr(self, "koi_paths", {}) or {}
    sources = [
        {"source_key": "kk_mods", "label": "KK Mods", "root": str(cfg.get("kk_mods", "") or "").strip()},
        {"source_key": "kks_mods", "label": "KKS Mods", "root": str(cfg.get("kks_mods", "") or "").strip()},
        {"source_key": "mod_repository", "label": "Mod 仓库", "root": str(cfg.get("mod_repository", "") or "").strip()},
    ]
    return [source for source in sources if source["root"]]


def _share_reconcile_global_index_missing(self, sources: Iterable[Mapping[str, object]]) -> list[str]:
    try:
        rows = load_global_zipmod_status()
    except Exception:
        rows = []
    by_key = {str(row.get("source_key") or ""): row for row in rows if str(row.get("source_key") or "")}
    missing: list[str] = []
    for source in sources or []:
        source_key = str(source.get("source_key") or "")
        root = str(source.get("root") or "").strip()
        label = str(source.get("label") or source_key or root)
        row = by_key.get(source_key)
        if not row:
            missing.append(f"{label}：尚未建立全局索引")
            continue
        cached_root = str(row.get("source_root") or "").strip()
        try:
            same_root = cached_root and Path(cached_root).resolve(strict=False) == Path(root).resolve(strict=False)
        except Exception:
            same_root = cached_root.lower() == root.lower()
        if not same_root:
            missing.append(f"{label}：全局索引路径与当前设置不一致")
    return missing


def _ensure_share_reconcile_global_index(self, sources: Iterable[Mapping[str, object]]) -> bool:
    sources = list(sources or [])
    if not sources:
        QMessageBox.information(self, "提示", "请先在软件设置里配置 KK Mods、KKS Mods 或 Mod 仓库目录。")
        return False
    missing = _share_reconcile_global_index_missing(self, sources)
    if not missing:
        return True
    message = (
        "对账需要先建立 Mod 全局索引，避免实时遍历大型 Mod 文件夹。\n\n"
        + "\n".join(f"- {item}" for item in missing[:8])
        + "\n\n是否跳转到【Mod 仓库】页建立全局索引？"
    )
    reply = QMessageBox.question(
        self,
        "需要建立 Mod 全局索引",
        message,
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.Yes,
    )
    if reply == QMessageBox.StandardButton.Yes and hasattr(self, "switch_page"):
        self.switch_page(6)
    return False


def _reconcile_identity_bucket(self) -> dict[str, str]:
    cfg = getattr(self, "koi_paths", {}) or {}
    if not isinstance(cfg, dict):
        cfg = {}
        self.koi_paths = cfg
    bucket = cfg.get(RECONCILE_IDENTITY_CONFIG_KEY)
    if not isinstance(bucket, dict):
        bucket = {}
        cfg[RECONCILE_IDENTITY_CONFIG_KEY] = bucket
    if not str(bucket.get("holder_id") or "").strip():
        bucket["holder_id"] = _new_reconcile_id("hld")
    if not str(bucket.get("library_id") or "").strip():
        bucket["library_id"] = _new_reconcile_id("lib")
    if not str(bucket.get("display_name") or "").strip():
        bucket["display_name"] = _default_holder_display_name()
    if not str(bucket.get("library_name") or "").strip():
        bucket["library_name"] = "默认 Mod 仓库"
    return bucket


def _save_reconcile_identity_from_ui(self) -> dict[str, str]:
    bucket = _reconcile_identity_bucket(self)
    display = getattr(self, "koi_reconcile_holder_name_line", None)
    library = getattr(self, "koi_reconcile_library_name_line", None)
    if display is not None:
        text = display.text().strip()
        if text:
            bucket["display_name"] = text
    if library is not None:
        text = library.text().strip()
        if text:
            bucket["library_name"] = text
    if hasattr(self, "save_config"):
        self.save_config()
    refresh_share_reconcile_identity(self)
    return bucket


def refresh_share_reconcile_identity(self) -> None:
    bucket = _reconcile_identity_bucket(self)
    holder_line = getattr(self, "koi_reconcile_holder_name_line", None)
    library_line = getattr(self, "koi_reconcile_library_name_line", None)
    identity_label = getattr(self, "koi_reconcile_identity_label", None)
    if holder_line is not None:
        holder_line.setText(str(bucket.get("display_name") or ""))
    if library_line is not None:
        library_line.setText(str(bucket.get("library_name") or ""))
    if identity_label is not None:
        identity_label.setText(
            f"识别码 {_short_reconcile_id(bucket.get('holder_id'))} / 仓库 {_short_reconcile_id(bucket.get('library_id'))}"
        )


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

    group, group_layout = self.create_card("分享包预览", "KoiSharePanel")
    group_layout.setContentsMargins(18, 14, 18, 14)
    group_layout.setSpacing(7)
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

    info_group, info_layout = self.create_card("分享包信息", "KoiSharePanel")
    info_layout.setContentsMargins(18, 14, 18, 14)
    info_layout.setSpacing(7)
    self.koi_share_import_preview_report = QTextEdit()
    self.koi_share_import_preview_report.setReadOnly(True)
    self.koi_share_import_preview_report.setObjectName("LogText")
    self.koi_share_import_preview_report.setPlaceholderText("分享包统计、导入计划和跳过项会显示在这里。")
    self.koi_share_import_preview_report.setMaximumHeight(150)
    info_layout.addWidget(self.koi_share_import_preview_report)

    target_group, target_layout = self.create_card("导入目标", "KoiSharePanel")
    target_layout.setContentsMargins(18, 14, 18, 14)
    target_layout.setSpacing(7)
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
    self.refresh_share_reconcile_identity = lambda: refresh_share_reconcile_identity(self)
    layout = QVBoxLayout(tab)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)

    group, group_layout = self.create_card("Mod 对账账本", "KoiSharePanel")
    group_layout.setContentsMargins(18, 14, 18, 14)
    group_layout.setSpacing(7)
    hint = QLabel("导入一个或多个个人索引/群账本后，会合并成“唯一 Mod + 持有人列表”，默认只对账 Mod 文件；卡片依赖补齐仍可作为单独模式使用。")
    hint.setObjectName("ToolHintLabel")
    hint.setWordWrap(True)
    group_layout.addWidget(hint)

    identity_row = QHBoxLayout()
    identity_row.addWidget(QLabel("我的识别"))
    self.koi_reconcile_holder_name_line = QLineEdit()
    self.koi_reconcile_holder_name_line.setPlaceholderText("持有人昵称")
    self.koi_reconcile_holder_name_line.editingFinished.connect(lambda: _save_reconcile_identity_from_ui(self))
    identity_row.addWidget(self.koi_reconcile_holder_name_line)
    self.koi_reconcile_library_name_line = QLineEdit()
    self.koi_reconcile_library_name_line.setPlaceholderText("仓库名称")
    self.koi_reconcile_library_name_line.editingFinished.connect(lambda: _save_reconcile_identity_from_ui(self))
    identity_row.addWidget(self.koi_reconcile_library_name_line)
    self.koi_reconcile_identity_label = QLabel("")
    self.koi_reconcile_identity_label.setObjectName("ToolHintLabel")
    identity_row.addWidget(self.koi_reconcile_identity_label)
    identity_row.addStretch(1)
    group_layout.addLayout(identity_row)
    refresh_share_reconcile_identity(self)

    index_row = QHBoxLayout()
    self.koi_reconcile_peer_index_line = QLineEdit()
    self.koi_reconcile_peer_index_line.setObjectName("PathLineEdit")
    self.koi_reconcile_peer_index_line.setReadOnly(True)
    self.koi_reconcile_peer_index_line.setPlaceholderText("选择对方索引或已合并的 Mod 群账本 JSON，可多选")
    btn_choose = QPushButton("导入索引/账本")
    btn_choose.clicked.connect(lambda: choose_peer_index(self))
    btn_export = QPushButton("导出我的 Mod 索引")
    btn_export.clicked.connect(lambda: export_my_peer_index(self))
    btn_export_ledger = QPushButton("导出当前账本")
    btn_export_ledger.clicked.connect(lambda: export_current_mod_ledger(self))
    index_row.addWidget(self.koi_reconcile_peer_index_line, 1)
    index_row.addWidget(btn_choose)
    index_row.addWidget(btn_export)
    index_row.addWidget(btn_export_ledger)
    group_layout.addLayout(index_row)

    opts = QHBoxLayout()
    opts.addWidget(QLabel("对账模式"))
    self.koi_reconcile_scope_combo = QComboBox()
    self.koi_reconcile_scope_combo.addItem("Mod 群账本", "mod_ledger")
    self.koi_reconcile_scope_combo.addItem("按分享队列补齐 Mod", "cards_mods")
    opts.addWidget(self.koi_reconcile_scope_combo)
    opts.addWidget(QLabel("排除策略"))
    self.koi_reconcile_strategy_combo = QComboBox()
    self.koi_reconcile_strategy_combo.addItem("按导入账本排除", "peer")
    self.koi_reconcile_strategy_combo.addItem("导入账本 + G大整合风险提示", "peer_g_pack")
    self.koi_reconcile_strategy_combo.addItem("不排除，只分析差异", "none")
    opts.addWidget(self.koi_reconcile_strategy_combo)
    self.koi_reconcile_pack_exclude_g_pack = QCheckBox("缺失包仍按 G大整合排除")
    self.koi_reconcile_pack_exclude_g_pack.setChecked(False)
    opts.addWidget(self.koi_reconcile_pack_exclude_g_pack)
    opts.addStretch(1)
    group_layout.addLayout(opts)

    actions = QHBoxLayout()
    btn_analyze = QPushButton("分析账本")
    btn_analyze.setObjectName("PrimaryActionButton")
    btn_analyze.clicked.connect(lambda: run_reconcile_analysis(self))
    btn_report = QPushButton("导出对账报告")
    btn_report.clicked.connect(lambda: export_reconcile_report(self))
    btn_package = QPushButton("按队列缺失 Mod 生成分享包")
    btn_package.clicked.connect(lambda: create_missing_share_package(self))
    for button in (btn_analyze, btn_report, btn_package):
        button.setFixedHeight(30)
        actions.addWidget(button)
    actions.addStretch(1)
    group_layout.addLayout(actions)
    layout.addWidget(group)

    result_group, result_layout = self.create_card("", "KoiShareQueuePanel")
    result_layout.setContentsMargins(18, 14, 18, 16)
    result_layout.setSpacing(8)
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
    paths, _ = QFileDialog.getOpenFileNames(self, "导入索引或 Mod 群账本", "", "JSON 文件 (*.json);;所有文件 (*.*)")
    if not paths:
        return
    try:
        ledger = merge_reconcile_documents(paths)
    except Exception as exc:
        QMessageBox.warning(self, "索引不可用", str(exc))
        return
    self.koi_reconcile_peer_index_paths = list(paths)
    self.koi_reconcile_peer_ledger = ledger
    self.koi_reconcile_peer_index_line.setText("；".join(paths) if len(paths) <= 2 else f"已导入 {len(paths)} 个索引/账本")
    self.koi_reconcile_report.setPlainText(mod_ledger_summary(ledger))
    refresh_package_combo = getattr(self, "refresh_share_package_reconcile_owner_combo", None)
    if callable(refresh_package_combo):
        refresh_package_combo()


def export_my_peer_index(self) -> None:
    roots = _configured_index_mod_roots(self)
    sources = _configured_index_mod_sources(self)
    if not roots:
        QMessageBox.information(self, "提示", "没有可导出的 Mods 路径。请先在设置里配置 KK/KKS Mods 或 Mod 仓库。")
        return
    if not _ensure_share_reconcile_global_index(self, sources):
        return
    identity = _save_reconcile_identity_from_ui(self)
    holder = {
        "holder_id": identity.get("holder_id"),
        "display_name": identity.get("display_name"),
    }
    library = {
        "library_id": identity.get("library_id"),
        "display_name": identity.get("library_name"),
    }
    default = Path.cwd() / f"OnionProtocol_Mod索引_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    target, _ = QFileDialog.getSaveFileName(self, "导出我的 Mod 索引", str(default), "JSON 文件 (*.json);;所有文件 (*.*)")
    if not target:
        return
    progress = QProgressDialog("正在生成 Mod 索引...", "取消", 0, 0, self)
    progress.setWindowTitle("导出 Mod 索引")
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
        index = build_peer_index(
            mod_roots=roots,
            mod_sources=sources,
            holder=holder,
            library=library,
            progress_callback=callback,
        )
        save_peer_index(index, target)
        self.koi_reconcile_report.setPlainText(peer_index_summary(index))
        if hasattr(self, "log"):
            self.log(f"[分享整理导入] 已导出 Mod 索引：{target}")
        QMessageBox.information(self, "完成", f"Mod 索引已导出：\n{target}")
    except Exception as exc:
        QMessageBox.warning(self, "导出失败", str(exc))
    finally:
        progress.close()


def export_current_mod_ledger(self) -> None:
    ledger = getattr(self, "koi_reconcile_peer_ledger", None)
    if not isinstance(ledger, Mapping):
        paths = getattr(self, "koi_reconcile_peer_index_paths", None) or []
        if paths:
            ledger = merge_reconcile_documents(paths)
        else:
            QMessageBox.information(self, "提示", "请先导入一个或多个索引/账本。")
            return
    default = Path.cwd() / f"OnionProtocol_Mod群账本_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    target, _ = QFileDialog.getSaveFileName(self, "导出当前 Mod 群账本", str(default), "JSON 文件 (*.json);;所有文件 (*.*)")
    if not target:
        return
    ledger = dict(ledger)
    ledger.setdefault("created_at", _now_iso())
    ledger["updated_at"] = _now_iso()
    save_peer_index(ledger, target)
    QMessageBox.information(self, "完成", f"Mod 群账本已导出：\n{target}")


def run_reconcile_analysis(self) -> None:
    scope = str(self.koi_reconcile_scope_combo.currentData() or "mod_ledger")
    paths = list(getattr(self, "koi_reconcile_peer_index_paths", None) or [])
    path_text = self.koi_reconcile_peer_index_line.text().strip()
    if not paths and path_text and Path(path_text).is_file():
        paths = [path_text]
    if not paths and not isinstance(getattr(self, "koi_reconcile_peer_ledger", None), Mapping):
        QMessageBox.information(self, "提示", "请先导入对方索引或 Mod 群账本。")
        return
    if scope == "mod_ledger":
        roots = _configured_index_mod_roots(self)
        sources = _configured_index_mod_sources(self)
        if not roots:
            QMessageBox.information(self, "提示", "没有可扫描的本机 Mods 路径。请先在设置里配置 KK/KKS Mods 或 Mod 仓库。")
            return
        if not _ensure_share_reconcile_global_index(self, sources):
            return
        identity = _save_reconcile_identity_from_ui(self)
        holder = {
            "holder_id": identity.get("holder_id"),
            "display_name": identity.get("display_name"),
        }
        library = {
            "library_id": identity.get("library_id"),
            "display_name": identity.get("library_name"),
        }
        progress = QProgressDialog("正在读取全局 Mod 索引并分析账本...", "取消", 0, 0, self)
        progress.setWindowTitle("Mod 群账本")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        fix_progress_dialog_width(progress)
        progress.show()

        def scan_callback(message: str) -> bool:
            progress.setLabelText(message)
            QApplication.processEvents()
            return not progress.wasCanceled()

        try:
            ledger = getattr(self, "koi_reconcile_peer_ledger", None)
            if not isinstance(ledger, Mapping):
                ledger = merge_reconcile_documents(paths)
                self.koi_reconcile_peer_ledger = ledger
            local_index = build_peer_index(
                mod_roots=roots,
                mod_sources=sources,
                holder=holder,
                library=library,
                progress_callback=scan_callback,
            )
            text = compare_mod_ledger_text(local_index, ledger)
            self.koi_share_reconcile_result = None
            self.koi_reconcile_report.setPlainText(text)
            if hasattr(self, "log"):
                self.log(f"[分享整理导入] {text}")
        except Exception as exc:
            QMessageBox.warning(self, "对账失败", str(exc))
        finally:
            progress.close()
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
        peer_path = paths[0] if paths else path_text
        result = analyze_reconcile(
            cards=cards,
            peer_index_path=peer_path,
            card_games=card_games,
            game_mods_paths={"kk": kk_mods, "kks": kks_mods},
            repository_path=repo,
            include_installed=include_installed,
            include_repository=include_repo,
            guid_baseline_path=g_pack_json,
            scope=scope,
            progress_callback=callback,
        )
        self.koi_share_reconcile_result = result
        text = reconcile_result_text(result)
        self.koi_reconcile_report.setPlainText(text)
        if hasattr(self, "log"):
            self.log(f"[分享整理导入] {text}")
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
            self.log(f"[分享整理导入] 已生成对方缺失分享包：{package.package_path} | zipmod {len(package.included_mods)} 个")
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
