"""Missing Mod list import and export actions."""

from __future__ import annotations

from pathlib import Path

import json

import zipfile

from PySide6.QtWidgets import (
    QFileDialog,
    QMessageBox,
)

from ui.resource_browser_v2.file_ops import _path_match_key

from core.koi_tools import (
    load_global_zipmod_scan_for_guids,
)

from core.koi_loader.zipmod_cache import lookup_zipmod_hit


from ui.mod_repository.check_queue import _queue_card_game, mod_check_queue_paths

from ui.mod_repository.common import _log_zipmod_report

from ui.mod_repository.state import (
    _global_zipmod_index_available,
    _global_zipmod_sources,
    _zipmod_repository_busy,
)


def _current_mod_check_reports_for_queue(self) -> tuple[list[str], dict[str, object]]:
    paths = [path for path in mod_check_queue_paths(self) if Path(path).is_file()]
    reports = getattr(self, "koi_zipmod_mod_check_reports", {}) or {}
    keys = [_path_match_key(path) for path in paths]
    if not paths or not keys:
        return paths, {}
    if not all(key in reports for key in keys):
        return paths, {}
    return paths, {key: reports[key] for key in keys}


def _missing_list_records_from_reports(
    self, paths: list[str], reports: dict[str, object]
) -> list[dict[str, str]]:
    records: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for path in paths:
        report = reports.get(_path_match_key(path))
        if report is None:
            continue
        card_name = Path(str(getattr(report, "card_path", "") or path)).name
        game = (
            str(getattr(report, "game", "") or _queue_card_game(self, path) or "kk")
            .strip()
            .upper()
        )
        if game not in {"KK", "KKS"}:
            game = "KK"
        for req in getattr(report, "not_found", []) or []:
            guid = str(getattr(req, "guid", "") or "").strip().lower()
            if not guid:
                continue
            key = (guid, card_name, game)
            if key in seen:
                continue
            seen.add(key)
            records.append({"guid": guid, "card_name": card_name, "game": game})
    return records


def export_missing_mod_list_from_queue(self) -> None:
    paths, reports = _current_mod_check_reports_for_queue(self)
    if not paths:
        QMessageBox.information(self, "提示", "请先把卡片加入卡片依赖检查队列。")
        return
    if not reports:
        QMessageBox.information(self, "提示", "请先检查当前队列，再导出缺失清单。")
        return
    records = _missing_list_records_from_reports(self, paths, reports)
    if not records:
        QMessageBox.information(self, "提示", "当前队列没有“仓库未找到”的 Mod。")
        return

    path, _ = QFileDialog.getSaveFileName(
        self,
        "导出缺失 Mod 清单",
        "missing_mod_guid_list.json",
        "JSON 文件 (*.json);;所有文件 (*.*)",
    )
    if not path:
        return
    target = Path(path)
    if target.suffix.lower() != ".json":
        target = target.with_suffix(".json")
    try:
        target.write_text(
            json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except Exception as exc:
        QMessageBox.warning(self, "导出失败", f"无法写入缺失清单：\n{target}\n\n{exc}")
        return

    lines = [
        "缺失 Mod 清单已导出",
        "=" * 48,
        f"文件：{target}",
        f"记录：{len(records)} 条",
        "",
        "字段：guid / card_name / game",
    ]
    for item in records[:40]:
        lines.append(f"- [{item['game']}] {item['guid']} | {item['card_name']}")
    if len(records) > 40:
        lines.append(f"... 剩余 {len(records) - 40} 条已写入文件")
    _log_zipmod_report(self, lines)
    if hasattr(self, "log"):
        self.log(f"[Mod 仓库] 已导出缺失 Mod 清单：{target}，记录 {len(records)} 条。")
    QMessageBox.information(self, "导出完成", f"已导出 {len(records)} 条缺失 GUID。")


def _load_missing_mod_list(path: str | Path) -> tuple[list[dict[str, str]], list[str]]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except Exception as exc:
        return [], [f"读取清单失败：{exc}"]
    if isinstance(data, dict):
        if isinstance(data.get("items"), list):
            data = data.get("items")
        elif isinstance(data.get("missing"), list):
            data = data.get("missing")
    if not isinstance(data, list):
        return [], ["清单格式不正确，应为 JSON 数组。"]

    records: list[dict[str, str]] = []
    errors: list[str] = []
    seen: set[tuple[str, str, str]] = set()
    for index, item in enumerate(data, 1):
        if not isinstance(item, dict):
            errors.append(f"第 {index} 项不是对象，已跳过。")
            continue
        guid = str(item.get("guid", "") or "").strip().lower()
        card_name = str(
            item.get("card_name", "") or item.get("来源卡片名", "") or ""
        ).strip()
        game = str(item.get("game", "") or item.get("游戏", "") or "").strip().upper()
        if game not in {"KK", "KKS"}:
            game = "KK" if game in {"", "KOIKATSU"} else game
        if not guid:
            errors.append(f"第 {index} 项缺少 guid，已跳过。")
            continue
        if game not in {"KK", "KKS"}:
            errors.append(f"第 {index} 项游戏不是 KK/KKS，已跳过：{game}")
            continue
        key = (guid, card_name, game)
        if key in seen:
            continue
        seen.add(key)
        records.append({"guid": guid, "card_name": card_name or "-", "game": game})
    return records, errors


def _lookup_mod_paths_for_missing_records(
    self, records: list[dict[str, str]]
) -> tuple[list[Path], list[dict[str, str]], list[str]]:
    guids = {
        str(item.get("guid", "") or "").strip().lower()
        for item in records
        if str(item.get("guid", "") or "").strip()
    }
    if not guids:
        return [], list(records), []

    scans: dict[str, object] = {}
    warnings: list[str] = []
    for source in _global_zipmod_sources(self):
        source_key = str(source.get("source_key", "") or "").strip()
        root = str(source.get("root", "") or "").strip()
        if not source_key or not root:
            continue
        root_path = Path(root)
        if not root_path.is_dir():
            warnings.append(
                f"{source.get('source_label') or source_key} 目录不可用：{root}"
            )
            continue
        try:
            scan = load_global_zipmod_scan_for_guids(source_key, guids, root_path)
        except Exception as exc:
            warnings.append(
                f"{source.get('source_label') or source_key} 查询失败：{exc}"
            )
            continue
        if scan is not None:
            scans[source_key] = scan

    found_paths: list[Path] = []
    found_source_keys: set[str] = set()
    unresolved: list[dict[str, str]] = []
    for item in records:
        guid = str(item.get("guid", "") or "").strip().lower()
        game = str(item.get("game", "") or "").strip().upper()
        if game == "KKS":
            source_order = ("kks_mods", "mod_repository", "mod_repository_2", "kk_mods")
        else:
            source_order = ("kk_mods", "mod_repository", "mod_repository_2", "kks_mods")
        hit_info = None
        for source_key in source_order:
            scan = scans.get(source_key)
            if scan is None:
                continue
            hit = lookup_zipmod_hit(getattr(scan, "index", {}) or {}, guid)
            if hit is not None:
                hit_info = hit.info
                break
        if hit_info is None:
            unresolved.append(item)
            continue
        path = Path(str(getattr(hit_info, "path", "") or ""))
        path_key = _path_match_key(path)
        if path.is_file() and path_key not in found_source_keys:
            found_source_keys.add(path_key)
            found_paths.append(path)
        elif not path.is_file():
            unresolved.append(item)
    return found_paths, unresolved, warnings


def _zip_entry_name_for_mod(path: Path, used_names: set[str]) -> str:
    safe_name = (
        str(path.name or "mod.zipmod").replace("\\", "_").replace("/", "_").strip(" .")
    )
    if not safe_name:
        safe_name = "mod.zipmod"
    base = f"mods/{safe_name}"
    if base.lower() not in used_names:
        used_names.add(base.lower())
        return base
    stem = Path(safe_name).stem or "mod"
    suffix = Path(safe_name).suffix or path.suffix or ".zipmod"
    for index in range(2, 10000):
        candidate = f"mods/{stem}__{index}{suffix}"
        key = candidate.lower()
        if key not in used_names:
            used_names.add(key)
            return candidate
    raise RuntimeError(f"无法生成压缩包内不冲突的文件名：{safe_name}")


def _write_mod_export_zip(
    zip_path: str | Path,
    mod_paths: list[Path],
    *,
    list_path: str | Path,
    records: list[dict[str, str]],
    unresolved: list[dict[str, str]],
    warnings: list[str],
) -> tuple[int, list[str], list[str]]:
    target = Path(zip_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    used_names: set[str] = set()
    exported_entries: list[dict[str, str]] = []
    errors: list[str] = []
    written = 0
    with zipfile.ZipFile(
        target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6
    ) as zf:
        for path in mod_paths:
            src = Path(path)
            if not src.is_file():
                errors.append(f"文件不存在：{src}")
                continue
            try:
                arcname = _zip_entry_name_for_mod(src, used_names)
                zf.write(src, arcname)
                written += 1
                exported_entries.append(
                    {
                        "file": arcname,
                        "source_path": str(src),
                        "file_name": src.name,
                    }
                )
            except Exception as exc:
                errors.append(f"{src.name}: {exc}")

        if unresolved:
            zf.writestr(
                "still_missing_mod_guid_list.json",
                json.dumps(unresolved, ensure_ascii=False, indent=2),
            )

        report = {
            "source_list": str(list_path),
            "record_count": len(records),
            "unique_mod_file_count": len(mod_paths),
            "packed_count": written,
            "still_missing_count": len(unresolved),
            "exported_files": exported_entries,
            "still_missing": unresolved,
            "warnings": list(warnings or []),
            "errors": list(errors or []),
        }
        zf.writestr(
            "export_report.json", json.dumps(report, ensure_ascii=False, indent=2)
        )

    return written, [item["file"] for item in exported_entries], errors


def export_mods_from_missing_mod_list(self) -> None:
    if _zipmod_repository_busy(self):
        QMessageBox.information(self, "提示", "Mod 仓库正在执行其他操作，请等待完成。")
        return
    if not _global_zipmod_index_available(self):
        QMessageBox.information(self, "提示", "请先建立全局索引，再按清单导出压缩包。")
        return
    list_path, _ = QFileDialog.getOpenFileName(
        self,
        "导入缺失 Mod 清单",
        "",
        "JSON 文件 (*.json);;所有文件 (*.*)",
    )
    if not list_path:
        return
    records, load_errors = _load_missing_mod_list(list_path)
    if not records:
        message = "清单中没有可用 GUID。"
        if load_errors:
            message += "\n\n" + "\n".join(load_errors[:8])
        QMessageBox.warning(self, "导入失败", message)
        return

    default_zip = Path(list_path).with_name(f"{Path(list_path).stem}_mods.zip")
    target_zip, _ = QFileDialog.getSaveFileName(
        self,
        "保存 Mod 压缩包",
        str(default_zip),
        "ZIP 压缩包 (*.zip);;所有文件 (*.*)",
    )
    if not target_zip:
        return
    zip_target = Path(target_zip)
    if zip_target.suffix.lower() != ".zip":
        zip_target = zip_target.with_suffix(".zip")

    found_paths, unresolved, warnings = _lookup_mod_paths_for_missing_records(
        self, records
    )
    if not found_paths:
        lines = ["按清单导出压缩包", "=" * 48, "当前全局索引没有找到可打包的 Mod。"]
        if unresolved:
            lines.extend(["", f"仍未找到：{len(unresolved)} 条"])
            lines.extend(
                f"- [{item['game']}] {item['guid']} | {item['card_name']}"
                for item in unresolved[:40]
            )
        if warnings:
            lines.extend(["", "提示：", *[f"- {item}" for item in warnings[:12]]])
        _log_zipmod_report(self, lines)
        QMessageBox.information(self, "未找到", "当前全局索引没有找到清单中的 Mod。")
        return

    try:
        packed, zip_entries, errors = _write_mod_export_zip(
            zip_target,
            found_paths,
            list_path=list_path,
            records=records,
            unresolved=unresolved,
            warnings=warnings,
        )
    except Exception as exc:
        QMessageBox.warning(
            self, "导出失败", f"无法写入 Mod 压缩包：\n{zip_target}\n\n{exc}"
        )
        return

    lines = [
        "按清单导出压缩包完成",
        "=" * 48,
        f"清单：{list_path}",
        f"压缩包：{zip_target}",
        f"清单记录：{len(records)}",
        f"找到唯一 Mod 文件：{len(found_paths)}",
        f"已打包：{packed}",
        f"仍未找到：{len(unresolved)}",
        "压缩包内报告：export_report.json",
    ]
    if unresolved:
        lines.append("压缩包内仍缺失清单：still_missing_mod_guid_list.json")
    if warnings:
        lines.extend(["", "提示：", *[f"- {item}" for item in warnings[:12]]])
    if errors:
        lines.extend(["", "异常：", *[f"- {item}" for item in errors[:12]]])
    if zip_entries:
        lines.extend(["", "打包文件："])
        lines.extend(f"- {entry}" for entry in zip_entries[:80])
        if len(zip_entries) > 80:
            lines.append(f"... 剩余 {len(zip_entries) - 80} 个文件已省略")
    _log_zipmod_report(self, lines)
    if hasattr(self, "log"):
        self.log(
            f"[Mod 仓库] 按清单导出压缩包完成：打包 {packed}，仍缺失 {len(unresolved)}。"
        )
    QMessageBox.information(
        self, "完成", f"已打包 {packed} 个 Mod。\n仍未找到 {len(unresolved)} 条。"
    )
