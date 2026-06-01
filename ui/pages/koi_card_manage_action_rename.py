from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QMessageBox

from ui.pages.koi_card_browser_action_context import (
    selected_card_paths as _selected_manage_card_paths,
    sync_item_to_index as _sync_manage_item_to_index,
)
from ui.pages.koi_card_manage_action_common import _rename_card_metadata
from ui.pages.koi_card_manage_file_ops import _rename_unique_target, _sanitize_card_filename_part
from ui.pages.koi_card_manage_preview import update_manage_preview_from_selection
from ui.pages.koi_card_manage_table import _path_match_key, _row_card_path, populate_card_table


def _invalid_character_rename_name(name: str, safe_name: str = "") -> bool:
    candidates = [str(name or "").strip(), str(safe_name or "").strip()]
    for raw in candidates:
        if not raw:
            continue
        normalized = raw.replace("\uff0c", ".").replace("\u3002", ".").strip(" ._")
        parts = [part.strip() for part in normalized.split(".") if part.strip()]
        if len(parts) >= 2 and all(part == "0" for part in parts):
            return True
    return False


def _rename_target_card_paths(self) -> list[str]:
    return _selected_manage_card_paths(self)


def rename_selected_cards_by_card_name(self):
    paths = _rename_target_card_paths(self)
    if not paths:
        QMessageBox.information(self, "\u63d0\u793a", "\u8bf7\u5148\u5728\u5361\u7247\u6d4f\u89c8\u5668\u4e2d\u9009\u62e9\u8981\u91cd\u547d\u540d\u7684\u89d2\u8272\u5361\u3002")
        return

    plan: list[tuple[Path, Path, object | None]] = []
    skipped_clothes: list[str] = []
    skipped_other: list[str] = []
    skipped_empty_name: list[str] = []
    skipped_invalid_name: list[str] = []
    skipped_same_name: list[str] = []
    errors: list[str] = []
    reserved = {_path_match_key(p) for p in paths if p}

    seen_sources: set[str] = set()
    for raw_path in paths:
        source = Path(raw_path)
        source_key = _path_match_key(source)
        if source_key in seen_sources:
            continue
        seen_sources.add(source_key)
        if not source.is_file():
            skipped_other.append(f"{source.name or raw_path}\uff1a\u6587\u4ef6\u4e0d\u5b58\u5728")
            continue

        item, file_type, game, name = _rename_card_metadata(self, source)
        if file_type == "coordinate":
            skipped_clothes.append(source.name)
            continue
        if file_type != "character":
            skipped_other.append(f"{source.name}\uff1a\u4e0d\u662f\u89d2\u8272\u5361")
            continue
        if game not in {"kk", "kks"}:
            skipped_other.append(f"{source.name}\uff1a\u65e0\u6cd5\u8bc6\u522b KK/KKS")
            continue

        safe_name = _sanitize_card_filename_part(name)
        if not safe_name:
            skipped_empty_name.append(source.name)
            continue
        if _invalid_character_rename_name(name, safe_name):
            skipped_invalid_name.append(f"{source.name}\uff1a{name or safe_name}")
            continue

        desired = source.with_name(f"{game.upper()}_{safe_name}.png")
        try:
            target = _rename_unique_target(source, desired, reserved)
        except Exception as exc:
            errors.append(f"{source.name}\uff1a{exc}")
            continue
        if source.name == target.name:
            skipped_same_name.append(source.name)
            continue
        reserved.add(_path_match_key(target))
        plan.append((source, target, item))

    if not plan and not skipped_clothes and not skipped_other and not skipped_empty_name and not skipped_invalid_name and not skipped_same_name and not errors:
        QMessageBox.information(self, "\u63d0\u793a", "\u6ca1\u6709\u9700\u8981\u91cd\u547d\u540d\u7684\u6587\u4ef6\u3002")
        return

    preview_lines = [
        f"\u5c06\u91cd\u547d\u540d\u89d2\u8272\u5361\uff1a{len(plan)} \u4e2a",
        f"\u5c06\u8df3\u8fc7\u670d\u88c5\u5361\uff1a{len(skipped_clothes)} \u4e2a",
        f"\u5c06\u8df3\u8fc7\u5176\u4ed6\u7c7b\u578b / \u65e0\u6cd5\u8bc6\u522b\uff1a{len(skipped_other)} \u4e2a",
        f"\u5c06\u8df3\u8fc7\u540d\u79f0\u4e3a\u7a7a\uff1a{len(skipped_empty_name)} \u4e2a",
        f"\u5c06\u8df3\u8fc7\u65e0\u6548\u89d2\u8272\u540d\uff1a{len(skipped_invalid_name)} \u4e2a",
        f"\u5df2\u7b26\u5408\u547d\u540d\u89c4\u5219\uff1a{len(skipped_same_name)} \u4e2a",
    ]
    if errors:
        preview_lines.append(f"\u8ba1\u5212\u9636\u6bb5\u5f02\u5e38\uff1a{len(errors)} \u4e2a")
    preview_lines.append("")
    if plan:
        preview_lines.append("\u91cd\u547d\u540d\u9884\u89c8\uff1a")
        for source, target, _item in plan[:10]:
            preview_lines.append(f"{source.name}  ->  {target.name}")
        if len(plan) > 10:
            preview_lines.append(f"... \u5176\u4f59 {len(plan) - 10} \u4e2a\u5df2\u7701\u7565")
        preview_lines.append("")
    if skipped_clothes:
        preview_lines.append("\u670d\u88c5\u5361\u5c06\u8df3\u8fc7\uff1a")
        preview_lines.extend(f"- {name}" for name in skipped_clothes[:8])
        if len(skipped_clothes) > 8:
            preview_lines.append(f"... \u5176\u4f59 {len(skipped_clothes) - 8} \u4e2a\u5df2\u7701\u7565")
        preview_lines.append("")
    if skipped_other or skipped_empty_name or skipped_invalid_name or errors:
        preview_lines.append("\u5176\u4ed6\u8df3\u8fc7 / \u5f02\u5e38\u793a\u4f8b\uff1a")
        combined = (
            skipped_other[:5]
            + [f"{name}\uff1a\u540d\u79f0\u4e3a\u7a7a" for name in skipped_empty_name[:5]]
            + [f"{line}\uff1a\u65e0\u6548\u89d2\u8272\u540d" for line in skipped_invalid_name[:5]]
            + errors[:5]
        )
        preview_lines.extend(f"- {line}" for line in combined[:10])
        preview_lines.append("")
    preview_lines.append("\u662f\u5426\u7ee7\u7eed\uff1f")

    if not plan:
        QMessageBox.information(self, "\u6ca1\u6709\u53ef\u91cd\u547d\u540d\u7684\u89d2\u8272\u5361", "\n".join(preview_lines[:-1]))
        return

    ret = QMessageBox.question(
        self,
        "\u786e\u8ba4\u6309\u5361\u7247\u540d\u91cd\u547d\u540d",
        "\n".join(preview_lines),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if ret != QMessageBox.StandardButton.Yes:
        return

    renamed = 0
    failed: list[str] = []
    selected_after = ""
    for source, target, item in plan:
        try:
            source.rename(target)
            renamed += 1
            selected_after = str(target)
            if item is not None:
                previous_path = getattr(item, "path", str(source))
                item.path = str(target)
                item.file_name = target.name
                _sync_manage_item_to_index(self, item, previous_path=previous_path)
        except Exception as exc:
            failed.append(f"{source.name}\uff1a{exc}")

    report = getattr(self, "koi_manage_last_report", None)
    if report is not None:
        populate_card_table(self, report)
        if selected_after:
            table = getattr(self, "koi_manage_table", None)
            if table is not None:
                target_key = _path_match_key(selected_after)
                for row in range(table.rowCount()):
                    if _path_match_key(_row_card_path(table, row)) == target_key:
                        table.selectRow(row)
                        break
    update_manage_preview_from_selection(self)

    if hasattr(self, "log"):
        lines = [
            f"[\u5361\u7247\u6d4f\u89c8\u5668] \u6309\u5361\u7247\u540d\u91cd\u547d\u540d\u5b8c\u6210\uff1a\u6210\u529f {renamed} \u4e2a\uff0c\u5931\u8d25 {len(failed)} \u4e2a\u3002",
            f"  \u8df3\u8fc7\u670d\u88c5\u5361\uff1a{len(skipped_clothes)} \u4e2a\uff1b\u8df3\u8fc7\u5176\u4ed6\uff1a{len(skipped_other)} \u4e2a\uff1b\u540d\u79f0\u4e3a\u7a7a\uff1a{len(skipped_empty_name)} \u4e2a\uff1b\u65e0\u6548\u89d2\u8272\u540d\uff1a{len(skipped_invalid_name)} \u4e2a\uff1b\u5df2\u7b26\u5408\u547d\u540d\uff1a{len(skipped_same_name)} \u4e2a\u3002",
        ]
        if failed:
            lines.append("  \u5931\u8d25\u793a\u4f8b\uff1a")
            lines.extend(f"  - {line}" for line in failed[:10])
        self.log("\n".join(lines))

    message = (
        f"\u6210\u529f\u91cd\u547d\u540d\uff1a{renamed} \u4e2a\n"
        f"\u8df3\u8fc7\u670d\u88c5\u5361\uff1a{len(skipped_clothes)} \u4e2a\n"
        f"\u8df3\u8fc7\u5176\u4ed6 / \u65e0\u6cd5\u8bc6\u522b\uff1a{len(skipped_other)} \u4e2a\n"
        f"\u8df3\u8fc7\u540d\u79f0\u4e3a\u7a7a\uff1a{len(skipped_empty_name)} \u4e2a\n"
        f"\u8df3\u8fc7\u65e0\u6548\u89d2\u8272\u540d\uff1a{len(skipped_invalid_name)} \u4e2a\n"
        f"\u5df2\u7b26\u5408\u547d\u540d\u89c4\u5219\uff1a{len(skipped_same_name)} \u4e2a"
    )
    if failed:
        message += f"\n\n\u5931\u8d25 {len(failed)} \u4e2a\uff1a\n" + "\n".join(failed[:8])
    QMessageBox.information(self, "\u91cd\u547d\u540d\u5b8c\u6210", message)
