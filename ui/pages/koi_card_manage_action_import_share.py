from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox, QProgressDialog

from core.koi_tools import analyze_card_mod_dependencies, detect_card
from ui.dialogs import configure_total_progress_dialog, fix_progress_dialog_width
from ui.pages.koi_card_manage_action_common import (
    _find_batch_item_by_path,
    _manage_action_target_paths,
    _rename_card_metadata,
    _sync_item_dependency_report,
)
from ui.pages.koi_card_manage_context import (
    _is_configured_game_folder,
    _manage_folder_text,
    _path_contains,
    _paths_for_game,
    _selected_game,
    update_manage_organize_button_state,
)
from ui.pages.koi_card_manage_file_ops import _copy_one_skip_existing
from ui.pages.koi_card_manage_table import _path_match_key, update_row_dependency_counts_by_path


def _infer_card_gender(self, path: str | Path, game: str = "", item=None) -> str:
    cfg = getattr(self, "koi_paths", {}) or {}
    game = str(game or getattr(item, "game", "") or "").lower()
    p = Path(path)
    for candidate_game in ([game] if game in {"kk", "kks"} else ["kk", "kks"]):
        female = str(cfg.get(f"{candidate_game}_female", "") or "").strip()
        male = str(cfg.get(f"{candidate_game}_male", "") or "").strip()
        try:
            if female and _path_contains(Path(female), p):
                return "female"
            if male and _path_contains(Path(male), p):
                return "male"
        except Exception:
            pass
    name = p.name.lower()
    if re.search(r"(^|[_\- .])(f|female|chara_f|koikatu_f)([_\- .]|$)", name) or name.startswith("koikatu_f"):
        return "female"
    if re.search(r"(^|[_\- .])(m|male|chara_m|koikatu_m)([_\- .]|$)", name) or name.startswith("koikatu_m"):
        return "male"
    try:
        card = detect_card(p, use_optional_kkloader=False, compute_sha256=False, extract_dependencies=False)
        gender = str(getattr(card, "gender", "") or "").strip().lower()
        if gender in {"female", "male"}:
            return gender
    except Exception:
        pass
    return "unknown"


def _target_dir_for_game_import(self, path: str | Path):
    item, file_type, game, _name = _rename_card_metadata(self, path)
    game = (game or getattr(item, "game", "") or "").strip().lower()
    if game not in {"kk", "kks"}:
        game = _selected_game(self, path=str(path))
    cfg = getattr(self, "koi_paths", {}) or {}
    if file_type == "character":
        gender = _infer_card_gender(self, path, game, item)
        if gender not in {"female", "male"}:
            return None, file_type, game, "\u65e0\u6cd5\u5224\u65ad\u89d2\u8272\u5361\u6027\u522b"
        target = str(cfg.get(f"{game}_{gender}", "") or "").strip()
        if not target:
            return None, file_type, game, f"\u672a\u8bbe\u7f6e {game.upper()} {gender} \u89d2\u8272\u5361\u76ee\u5f55"
        return Path(target), file_type, game, ""
    if file_type == "coordinate":
        target = str(cfg.get(f"{game}_coordinate", "") or "").strip()
        if not target:
            return None, file_type, game, f"\u672a\u8bbe\u7f6e {game.upper()} \u670d\u88c5\u5361\u76ee\u5f55"
        return Path(target), file_type, game, ""
    if file_type == "scene":
        target = str(cfg.get(f"{game}_scene", "") or "").strip()
        if not target:
            return None, file_type, game, f"\u672a\u8bbe\u7f6e {game.upper()} \u573a\u666f\u5361\u76ee\u5f55"
        return Path(target), file_type, game, ""
    return None, file_type, game, "\u53ea\u652f\u6301\u89d2\u8272\u5361\u3001\u670d\u88c5\u5361\u3001\u573a\u666f\u5361"


def _dependency_check_for_import(self, path: str | Path, game: str):
    mods, repo = _paths_for_game(self, game)
    try:
        return analyze_card_mod_dependencies(path, mods, repo, game=game), ""
    except Exception as exc:
        return None, str(exc)


def import_selected_cards_to_game(self):
    folder = _manage_folder_text(self)
    if folder and _is_configured_game_folder(self, folder):
        update_manage_organize_button_state(self)
        QMessageBox.information(self, "\u63d0\u793a", "\u5f53\u524d\u9009\u62e9\u7684\u662f\u5df2\u914d\u7f6e\u7684\u6e38\u620f\u76ee\u5f55\u6216\u5176\u5b50\u76ee\u5f55\uff0c\u4e0d\u9700\u8981\u518d\u5bfc\u5165\u5230\u6e38\u620f\u3002")
        return

    paths = _manage_action_target_paths(self)
    if not paths:
        QMessageBox.information(self, "\u63d0\u793a", "\u8bf7\u5148\u5728\u5361\u7247\u6d4f\u89c8\u5668\u4e2d\u9009\u62e9\u8981\u5bfc\u5165\u6e38\u620f\u7684\u5361\u7247\u3002")
        return

    progress = QProgressDialog("\u6b63\u5728\u68c0\u67e5\u5bfc\u5165\u9879\u76ee...", "\u53d6\u6d88", 0, len(paths), self)
    progress.setWindowTitle("\u5bfc\u5165\u5230\u6e38\u620f")
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    progress.setAutoClose(False)
    progress.setAutoReset(False)
    fix_progress_dialog_width(progress)
    configure_total_progress_dialog(progress)
    progress.show()

    plan: list[tuple[Path, Path, str, str]] = []
    skipped_missing: list[str] = []
    skipped_unsupported: list[str] = []
    skipped_target: list[str] = []
    skipped_error: list[str] = []
    seen: set[str] = set()

    for index, raw in enumerate(paths, 1):
        if progress.wasCanceled():
            break
        path = Path(raw)
        progress.setValue(index - 1)
        progress.setLabelText(f"\u6b63\u5728\u68c0\u67e5\uff1a{index}/{len(paths)}\n{path.name}")
        QApplication.processEvents()
        key = _path_match_key(path)
        if not key or key in seen:
            continue
        seen.add(key)
        if not path.is_file():
            skipped_error.append(f"{path.name or raw}\uff1a\u6587\u4ef6\u4e0d\u5b58\u5728")
            continue
        target_dir, file_type, game, reason = _target_dir_for_game_import(self, path)
        if target_dir is None:
            if file_type not in {"character", "coordinate", "scene"}:
                skipped_unsupported.append(f"{path.name}\uff1a{reason}")
            else:
                skipped_target.append(f"{path.name}\uff1a{reason}")
            continue
        dep_report, error = _dependency_check_for_import(self, path, game)
        if error:
            skipped_error.append(f"{path.name}\uff1a\u4f9d\u8d56\u68c0\u67e5\u5931\u8d25\uff1a{error}")
            continue
        if dep_report is not None and len(getattr(dep_report, "missing", []) or []) > 0:
            skipped_missing.append(f"{path.name}\uff1a\u7f3a\u5931 {len(dep_report.missing)} \u4e2a Mod")
            _sync_item_dependency_report(self, dep_report, path)
            update_row_dependency_counts_by_path(self, path, dep_report)
            continue
        if dep_report is not None:
            _sync_item_dependency_report(self, dep_report, path)
            update_row_dependency_counts_by_path(self, path, dep_report)
        plan.append((path, target_dir, file_type, game))

    progress.setValue(len(paths))
    progress.close()

    if not plan:
        message = ["\u6ca1\u6709\u53ef\u5bfc\u5165\u7684\u5361\u7247\u3002", ""]
        if skipped_missing:
            message.append(f"Mod \u7f3a\u5931\u8df3\u8fc7\uff1a{len(skipped_missing)}")
            message.extend(f"- {line}" for line in skipped_missing[:8])
        if skipped_target:
            message.append(f"\u76ee\u6807\u76ee\u5f55\u4e0d\u53ef\u7528\uff1a{len(skipped_target)}")
            message.extend(f"- {line}" for line in skipped_target[:8])
        if skipped_unsupported:
            message.append(f"\u4e0d\u652f\u6301\u7c7b\u578b\uff1a{len(skipped_unsupported)}")
        if skipped_error:
            message.append(f"\u5f02\u5e38\uff1a{len(skipped_error)}")
            message.extend(f"- {line}" for line in skipped_error[:8])
        QMessageBox.information(self, "\u5bfc\u5165\u5230\u6e38\u620f", "\n".join(message))
        return

    preview = [
        f"\u5c06\u5bfc\u5165\u5230\u6e38\u620f\uff1a{len(plan)} \u4e2a",
        f"Mod \u7f3a\u5931\u5c06\u8df3\u8fc7\uff1a{len(skipped_missing)} \u4e2a",
        f"\u76ee\u6807\u76ee\u5f55\u4e0d\u53ef\u7528\u5c06\u8df3\u8fc7\uff1a{len(skipped_target)} \u4e2a",
        f"\u4e0d\u652f\u6301\u7c7b\u578b\u5c06\u8df3\u8fc7\uff1a{len(skipped_unsupported)} \u4e2a",
        f"\u5f02\u5e38\u5c06\u8df3\u8fc7\uff1a{len(skipped_error)} \u4e2a",
        "",
        "\u5bfc\u5165\u7b56\u7565\uff1a\u53ea\u590d\u5236\uff0c\u4e0d\u79fb\u52a8\u6e90\u6587\u4ef6\uff1b\u540c\u540d\u6587\u4ef6\u5df2\u5b58\u5728\u65f6\u8df3\u8fc7\uff0c\u4e0d\u8986\u76d6\u3002",
        "",
        "\u5bfc\u5165\u9884\u89c8\uff1a",
    ]
    for path, target_dir, _file_type, game in plan[:10]:
        preview.append(f"{path.name}  ->  {game.upper()}\uff1a{target_dir}")
    if len(plan) > 10:
        preview.append(f"... \u5176\u4f59 {len(plan) - 10} \u4e2a\u5df2\u7701\u7565")
    if skipped_missing:
        preview.extend(["", "Mod \u7f3a\u5931\u8df3\u8fc7\u793a\u4f8b\uff1a"])
        preview.extend(f"- {line}" for line in skipped_missing[:8])
    preview.extend(["", "\u662f\u5426\u7ee7\u7eed\u5bfc\u5165\uff1f"])

    ret = QMessageBox.question(
        self,
        "\u786e\u8ba4\u5bfc\u5165\u5230\u6e38\u620f",
        "\n".join(preview),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if ret != QMessageBox.StandardButton.Yes:
        return

    copied = skipped_existing = 0
    copy_errors: list[str] = []
    for path, target_dir, _file_type, _game in plan:
        status, _dst, error = _copy_one_skip_existing(path, target_dir)
        if status == "copied":
            copied += 1
        elif status == "skipped":
            skipped_existing += 1
        else:
            copy_errors.append(error or path.name)

    if hasattr(self, "log"):
        lines = [
            f"[\u5361\u7247\u6d4f\u89c8\u5668] \u5bfc\u5165\u5230\u6e38\u620f\u5b8c\u6210\uff1a\u590d\u5236 {copied} \u4e2a\uff0c\u540c\u540d\u8df3\u8fc7 {skipped_existing} \u4e2a\uff0c\u590d\u5236\u5931\u8d25 {len(copy_errors)} \u4e2a\u3002",
            f"  Mod \u7f3a\u5931\u8df3\u8fc7\uff1a{len(skipped_missing)}\uff1b\u76ee\u6807\u76ee\u5f55\u4e0d\u53ef\u7528\uff1a{len(skipped_target)}\uff1b\u4e0d\u652f\u6301\u7c7b\u578b\uff1a{len(skipped_unsupported)}\uff1b\u68c0\u67e5\u5f02\u5e38\uff1a{len(skipped_error)}\u3002",
        ]
        if skipped_missing:
            lines.append("  Mod \u7f3a\u5931\u8df3\u8fc7\u793a\u4f8b\uff1a")
            lines.extend(f"  - {line}" for line in skipped_missing[:10])
        if copy_errors:
            lines.append("  \u590d\u5236\u5931\u8d25\u793a\u4f8b\uff1a")
            lines.extend(f"  - {line}" for line in copy_errors[:10])
        self.log("\n".join(lines))

    message = (
        f"\u590d\u5236\u6210\u529f\uff1a{copied} \u4e2a\n"
        f"\u540c\u540d\u5df2\u5b58\u5728\u8df3\u8fc7\uff1a{skipped_existing} \u4e2a\n"
        f"Mod \u7f3a\u5931\u8df3\u8fc7\uff1a{len(skipped_missing)} \u4e2a\n"
        f"\u76ee\u6807\u76ee\u5f55\u4e0d\u53ef\u7528\u8df3\u8fc7\uff1a{len(skipped_target)} \u4e2a\n"
        f"\u4e0d\u652f\u6301\u7c7b\u578b\u8df3\u8fc7\uff1a{len(skipped_unsupported)} \u4e2a\n"
        f"\u5f02\u5e38\u8df3\u8fc7\uff1a{len(skipped_error)} \u4e2a"
    )
    if copy_errors:
        message += f"\n\n\u590d\u5236\u5931\u8d25 {len(copy_errors)} \u4e2a\uff1a\n" + "\n".join(copy_errors[:8])
    QMessageBox.information(self, "\u5bfc\u5165\u5b8c\u6210", message)


def send_selected_cards_to_share_center(self):
    paths = _manage_action_target_paths(self)
    if not paths:
        QMessageBox.information(self, "\u63d0\u793a", "\u8bf7\u5148\u5728\u5361\u7247\u6d4f\u89c8\u5668\u4e2d\u9009\u62e9\u8981\u52a0\u5165\u5206\u4eab\u5907\u4efd\u5bfc\u5165\u7684\u5361\u7247\u3002")
        return
    try:
        from ui.pages.koi_share_page import add_cards_to_share_queue
    except Exception as exc:
        QMessageBox.warning(self, "\u53d1\u9001\u5931\u8d25", f"\u5206\u4eab\u5907\u4efd\u5bfc\u5165\u5165\u53e3\u4e0d\u53ef\u7528\uff1a{exc}")
        return

    card_metadata: dict[str, dict[str, object]] = {}
    for path in paths:
        item = _find_batch_item_by_path(self, path)
        if item is None:
            continue
        metadata = {
            "game": str(getattr(item, "game", "") or "").strip().lower(),
            "file_type": str(getattr(item, "file_type", "") or "").strip().lower(),
        }
        card_metadata[str(Path(path))] = metadata
        card_metadata[str(Path(path)).lower()] = metadata
        card_metadata[Path(path).name] = metadata

    accepted, rejected = add_cards_to_share_queue(self, paths, source_label="\u5361\u7247\u6d4f\u89c8\u5668", card_metadata=card_metadata)
    if accepted:
        if hasattr(self, "switch_page"):
            self.switch_page(4)
        if hasattr(self, "log"):
            self.log(f"[\u5361\u7247\u6d4f\u89c8\u5668] \u5df2\u53d1\u9001 {len(accepted)} \u5f20\u5361\u7247\u5230\u5206\u4eab\u5907\u4efd\u5bfc\u5165\u3002")
        if rejected:
            QMessageBox.information(self, "\u5df2\u53d1\u9001", f"\u5df2\u52a0\u5165\u5206\u4eab\u5907\u4efd\u5bfc\u5165\uff1a{len(accepted)} \u5f20\u3002\n\n\u672a\u52a0\u5165\uff1a{len(rejected)} \u9879\uff0c\u8be6\u60c5\u5df2\u663e\u793a\u5728\u5206\u4eab\u5907\u4efd\u5bfc\u5165\u62a5\u544a\u533a\u3002")
        else:
            QMessageBox.information(self, "\u5df2\u53d1\u9001", f"\u5df2\u52a0\u5165\u5206\u4eab\u5907\u4efd\u5bfc\u5165\uff1a{len(accepted)} \u5f20\u3002")
        return

    message = "\u6240\u9009\u9879\u76ee\u6ca1\u6709\u53ef\u52a0\u5165\u5206\u4eab\u961f\u5217\u7684 PNG \u89d2\u8272\u5361\u3001\u670d\u88c5\u5361\u6216\u573a\u666f\u5361\u3002"
    if rejected:
        message += "\n\n" + "\n".join(rejected[:12])
    QMessageBox.information(self, "\u672a\u53d1\u9001", message)
