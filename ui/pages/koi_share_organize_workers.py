from __future__ import annotations

import shutil
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, Signal, Slot

from core.koi_tools import build_multi_card_share_package


class ShareOrganizeScanWorker(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        *,
        root: str | Path,
        recursive: bool,
        output_root: str,
        layout_mode: str,
        title: str,
        mode: str,
        classify_file: Callable[[Path, Path, str, str], dict[str, object] | None],
        safe_group_name: Callable[[object], str],
        size_label: Callable[[Path], str],
        size_bytes: Callable[[Path], int],
    ) -> None:
        super().__init__()
        self.root = Path(root)
        self.recursive = bool(recursive)
        self.output_root = str(output_root or "")
        self.layout_mode = str(layout_mode or "centralized")
        self.title = str(title or "扫描文件夹")
        self.mode = str(mode or "mixed")
        self.classify_file = classify_file
        self.safe_group_name = safe_group_name
        self.size_label = size_label
        self.size_bytes = size_bytes
        self.cancelled = False

    @Slot()
    def cancel(self) -> None:
        self.cancelled = True

    @Slot()
    def run(self) -> None:
        rows: list[dict[str, object]] = []
        scanned = 0
        try:
            self.progress.emit(0, 1, f"正在统计{self.title}文件数量...")
            iterator = self.root.rglob("*") if self.recursive else self.root.iterdir()
            paths = [path for path in iterator if path.is_file()]
            total = max(len(paths), 1)
            self.progress.emit(0, total, f"正在{self.title}...")
            for scanned, path in enumerate(paths, 1):
                if self.cancelled:
                    break
                try:
                    row = self.classify_file(path, self.root, self.output_root, self.layout_mode)
                except Exception as exc:
                    row = {
                        "path": str(path),
                        "file_name": path.name,
                        "type_label": "错误",
                        "name": "-",
                        "game": "",
                        "file_type": "error",
                        "scene_author": "",
                        "suffix": path.suffix.lower() or "-",
                        "target_label": "跳过",
                        "action_label": "跳过",
                        "target_kind": "skip",
                        "target_subdir": "",
                        "group_name": self.safe_group_name(path),
                        "size_label": self.size_label(path),
                        "size_bytes": self.size_bytes(path),
                        "status": f"识别失败：{exc}",
                    }
                if row is not None:
                    rows.append(row)
                if scanned == 1 or scanned % 50 == 0:
                    self.progress.emit(scanned, total, f"正在扫描：{scanned}/{len(paths)}\n{path.name}\n已识别 {len(rows)} 项")
            self.finished.emit({
                "mode": self.mode,
                "root": str(self.root),
                "rows": rows,
                "scanned": scanned,
                "cancelled": bool(self.cancelled),
            })
        except Exception as exc:
            self.failed.emit(str(exc))


class ShareMixedOrganizeWorker(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        *,
        rows: list[dict[str, object]],
        output_root: str | Path,
        move_mode: bool,
        skip_scene_cards: bool = False,
        strict_duplicate_check: bool = False,
        is_actionable: Callable[[dict[str, object]], tuple[bool, str]],
        resolve_destination: Callable[..., tuple[Path | None, str]],
    ) -> None:
        super().__init__()
        self.rows = [dict(row) for row in rows or []]
        self.output_root = Path(output_root)
        self.move_mode = bool(move_mode)
        self.skip_scene_cards = bool(skip_scene_cards)
        self.strict_duplicate_check = bool(strict_duplicate_check)
        self.is_actionable = is_actionable
        self.resolve_destination = resolve_destination
        self.cancelled = False

    @Slot()
    def cancel(self) -> None:
        self.cancelled = True

    @Slot()
    def run(self) -> None:
        result = {
            "rows": self.rows,
            "output_root": str(self.output_root),
            "copied": 0,
            "moved": 0,
            "skipped": 0,
            "skipped_scene_cards": 0,
            "renamed_collisions": 0,
            "skipped_same_size": 0,
            "skipped_same_hash": 0,
            "collision_hash_errors": 0,
            "errors": 0,
            "cancelled": False,
        }
        try:
            finished_statuses = {"已复制", "已移动", "已存在，跳过", "跳过场景卡"}
            actionable = [
                row
                for row in self.rows
                if str(row.get("target_kind") or "") in {"card", "mod"}
                and str(row.get("status") or "").strip() not in finished_statuses
            ]
            total = max(len(actionable), 1)
            processed = 0
            verb = "移动" if self.move_mode else "复制"
            self.progress.emit(0, total, f"正在准备{verb}...")
            for row in actionable:
                if self.cancelled:
                    result["cancelled"] = True
                    break
                processed += 1
                source = Path(str(row.get("path") or ""))
                if processed == 1 or processed % 10 == 0:
                    self.progress.emit(processed - 1, total, f"正在{verb}：{processed}/{len(actionable)}\n{source.name}")
                if self.skip_scene_cards and str(row.get("file_type") or "").strip().lower() == "scene":
                    row["status"] = "跳过场景卡"
                    row["action_label"] = "跳过"
                    row["target_kind"] = "skip"
                    result["skipped"] += 1
                    result["skipped_scene_cards"] += 1
                    continue
                ok, reason = self.is_actionable(row)
                if not ok:
                    row["status"] = reason
                    row["action_label"] = "跳过"
                    row["target_kind"] = "skip"
                    result["skipped"] += 1
                    continue
                kind = str(row.get("target_kind") or "")
                target_subdir = str(row.get("target_subdir") or ("cards" if kind == "card" else "mods"))
                target_root = self.output_root / target_subdir
                expected_target = target_root / source.name
                if self.strict_duplicate_check and expected_target.exists():
                    try:
                        same_size = source.stat().st_size == expected_target.stat().st_size
                    except Exception:
                        same_size = False
                    if same_size:
                        self.progress.emit(processed - 1, total, f"正在严格校验同名文件：{processed}/{len(actionable)}\n{source.name}")
                target, collision_status = self.resolve_destination(
                    target_root,
                    source,
                    strict_hash=self.strict_duplicate_check,
                )
                if target is None:
                    if collision_status == "skipped_same_hash":
                        row["status"] = "同名同哈希，跳过"
                        result["skipped_same_hash"] += 1
                    else:
                        row["status"] = "同名同大小，跳过"
                        result["skipped_same_size"] += 1
                    result["skipped"] += 1
                    continue
                try:
                    if self.move_mode:
                        shutil.move(str(source), str(target))
                        row["status"] = "已移动"
                        result["moved"] += 1
                    else:
                        shutil.copy2(source, target)
                        row["status"] = "已复制"
                        result["copied"] += 1
                    if collision_status.startswith("renamed_"):
                        row["status"] = f"{row['status']}（重名改名）"
                        result["renamed_collisions"] += 1
                        if collision_status == "renamed_hash_error":
                            result["collision_hash_errors"] += 1
                    row["target_label"] = str(target)
                    row["action_label"] = "已移动" if self.move_mode else "已复制"
                except Exception as exc:
                    row["status"] = f"失败：{exc}"
                    result["errors"] += 1
            self.progress.emit(processed, total, "整理完成" if not result["cancelled"] else "已取消整理")
            self.finished.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))


class SharePackageBuildWorker(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        request: dict[str, object],
        *,
        remove_source_cards_after_organize: Callable[..., tuple[int, int, list[str]]],
    ) -> None:
        super().__init__()
        self.request = dict(request or {})
        self.remove_source_cards_after_organize = remove_source_cards_after_organize
        self.cancelled = False

    @Slot()
    def cancel(self) -> None:
        self.cancelled = True

    @Slot()
    def run(self) -> None:
        action_label = str(self.request.get("action_label") or "生成分享包")

        def progress_callback(current: int, total: int, message: str) -> bool:
            self.progress.emit(int(current or 0), int(total or 0), str(message or f"正在{action_label}..."))
            return not bool(self.cancelled)

        try:
            result = build_multi_card_share_package(
                self.request.get("cards") or [],
                self.request.get("target") or "",
                self.request.get("game_mods_paths") or {},
                str(self.request.get("repo") or ""),
                card_games=self.request.get("card_games") or {},
                include_installed=bool(self.request.get("include_installed")),
                include_repository=bool(self.request.get("include_repo")),
                exclude_guid_baseline=bool(self.request.get("exclude_g_pack")),
                guid_baseline_path=str(self.request.get("g_pack_json") or ""),
                package_layout=str(self.request.get("package_layout") or "grouped"),
                output_as_folder=bool(self.request.get("folder_only")),
                card_metadata=self.request.get("card_metadata") or {},
                exclude_guids=self.request.get("reconcile_exclude_guids") or None,
                strict_duplicate_check=bool(self.request.get("strict_duplicate_check")),
                progress_callback=progress_callback,
            )
            moved_source_text = ""
            move_errors: list[str] = []
            if bool(self.request.get("folder_only")) and bool(self.request.get("move_source_after_success")) and not self.cancelled:
                progress_callback(0, max(len(self.request.get("cards") or []), 1), "正在准备移动源文件...")
                moved, skipped, move_errors = self.remove_source_cards_after_organize(
                    list(self.request.get("cards") or []),
                    result.package_path,
                    progress_callback=progress_callback,
                )
                moved_source_text = f"\n源文件移动：已移动 {moved} 个，跳过 {skipped} 个"
                if move_errors:
                    moved_source_text += f"，失败 {len(move_errors)} 个"
            self.finished.emit({
                "result": result,
                "request": self.request,
                "moved_source_text": moved_source_text,
                "move_errors": move_errors,
                "cancelled": bool(self.cancelled),
            })
        except Exception as exc:
            if self.cancelled:
                self.finished.emit({
                    "result": None,
                    "request": self.request,
                    "moved_source_text": "",
                    "move_errors": [],
                    "cancelled": True,
                    "error": str(exc),
                })
            else:
                self.failed.emit(str(exc))
