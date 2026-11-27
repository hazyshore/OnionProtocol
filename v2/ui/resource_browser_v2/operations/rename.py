# 卡片浏览器重命名操作：迁移旧管理页重命名和选中恢复逻辑。
from __future__ import annotations


from app.i18n import tr
from pathlib import Path

from PySide6.QtWidgets import QMessageBox

from ui.resource_browser_v2.shared import (
    selected_card_paths as _selected_manage_card_paths,
    sync_item_to_index as _sync_manage_item_to_index,
)
from ui.resource_browser_v2.operations.common import _rename_card_metadata
from ui.resource_browser_v2.file_ops import _path_match_key, _rename_unique_target, _sanitize_card_filename_part
from ui.resource_browser_v2.indexing.table_bridge import populate_card_table


# 这个函数块负责处理invalidcharacter重命名name，保持旧动作入口统一走 v2 operations。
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


# 这个函数块负责处理重命名目标卡片路径，保持旧动作入口统一走 v2 operations。
def _rename_target_card_paths(self) -> list[str]:
    return _selected_manage_card_paths(self)


# 这个函数块负责处理重命名已选卡片按卡片name，保持旧动作入口统一走 v2 operations。
def rename_selected_cards_by_card_name(self):
    paths = _rename_target_card_paths(self)
    if not paths:
        QMessageBox.information(self, tr("card_browser.organize_current_manage_folder.text_ab3656a956"), tr("card_browser.rename_selected_cards_by_card_name.text_62a0d2e286"))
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
            skipped_other.append(tr("card_browser.organize_current_manage_folder.text_4312137d73", value1=source.name or raw_path))
            continue

        item, file_type, game, name = _rename_card_metadata(self, source)
        if file_type == "coordinate":
            skipped_clothes.append(source.name)
            continue
        if file_type != "character":
            skipped_other.append(tr("card_browser.rename_selected_cards_by_card_name.text_3ac03c5dd1", value1=source.name))
            continue
        if game not in {"kk", "kks"}:
            skipped_other.append(tr("card_browser.rename_selected_cards_by_card_name.text_03858f8ee4", value1=source.name))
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
        QMessageBox.information(self, tr("card_browser.organize_current_manage_folder.text_ab3656a956"), tr("card_browser.rename_selected_cards_by_card_name.text_b33ad81f83"))
        return

    preview_lines = [
        tr("card_browser.rename_selected_cards_by_card_name.text_8476292327", value1=len(plan)),
        tr("card_browser.rename_selected_cards_by_card_name.text_175668626b", value1=len(skipped_clothes)),
        tr("card_browser.rename_selected_cards_by_card_name.text_4767a59c7b", value1=len(skipped_other)),
        tr("card_browser.rename_selected_cards_by_card_name.text_a45f67f893", value1=len(skipped_empty_name)),
        tr("card_browser.rename_selected_cards_by_card_name.text_833d2c5e75", value1=len(skipped_invalid_name)),
        tr("card_browser.rename_selected_cards_by_card_name.text_88dad55fe1", value1=len(skipped_same_name)),
    ]
    if errors:
        preview_lines.append(tr("card_browser.rename_selected_cards_by_card_name.text_74cc41e9cd", value1=len(errors)))
    preview_lines.append("")
    if plan:
        preview_lines.append(tr("card_browser.rename_selected_cards_by_card_name.text_ccc34ded03"))
        for source, target, _item in plan[:10]:
            preview_lines.append(f"{source.name}  ->  {target.name}")
        if len(plan) > 10:
            preview_lines.append(tr("card_browser.confirm_and_copy_game_import_plan.text_8d36e67185", value1=len(plan) - 10))
        preview_lines.append("")
    if skipped_clothes:
        preview_lines.append(tr("card_browser.rename_selected_cards_by_card_name.text_054e48d8e7"))
        preview_lines.extend(f"- {name}" for name in skipped_clothes[:8])
        if len(skipped_clothes) > 8:
            preview_lines.append(tr("card_browser.confirm_and_copy_game_import_plan.text_8d36e67185", value1=len(skipped_clothes) - 8))
        preview_lines.append("")
    if skipped_other or skipped_empty_name or skipped_invalid_name or errors:
        preview_lines.append(tr("card_browser.rename_selected_cards_by_card_name.text_230b8862dc"))
        combined = (
            skipped_other[:5]
            + [tr("card_browser.rename_selected_cards_by_card_name.text_a551662026", value1=name) for name in skipped_empty_name[:5]]
            + [tr("card_browser.rename_selected_cards_by_card_name.text_3cf9ce89ab", value1=line) for line in skipped_invalid_name[:5]]
            + errors[:5]
        )
        preview_lines.extend(f"- {line}" for line in combined[:10])
        preview_lines.append("")
    preview_lines.append(tr("card_browser.confirm_copy_available_group_plan.text_9bc048ac21"))

    if not plan:
        QMessageBox.information(self, tr("card_browser.rename_selected_cards_by_card_name.text_d108a7cf39"), "\n".join(preview_lines[:-1]))
        return

    ret = QMessageBox.question(
        self,
        tr("card_browser.rename_selected_cards_by_card_name.text_7bc962eda6"),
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
            browser = getattr(self, "koi_manage_embedded_resource_browser", None)
            select = getattr(browser, "_select_by_path", None)
            if callable(select):
                try:
                    select(selected_after)
                except RuntimeError:
                    pass

    if hasattr(self, "log"):
        lines = [
            tr("card_browser.rename_selected_cards_by_card_name.text_873f0b9019", value1=renamed, value2=len(failed)),
            tr("card_browser.rename_selected_cards_by_card_name.text_6f71f6ccc1", value1=len(skipped_clothes), value2=len(skipped_other), value3=len(skipped_empty_name), value4=len(skipped_invalid_name), value5=len(skipped_same_name)),
        ]
        if failed:
            lines.append(tr("card_browser.rename_selected_cards_by_card_name.text_ebb72a557c"))
            lines.extend(f"  - {line}" for line in failed[:10])
        self.log("\n".join(lines))

    message = (
        tr("card_browser.rename_selected_cards_by_card_name.text_96493c9a5d", value1=renamed, value2=len(skipped_clothes), value3=len(skipped_other), value4=len(skipped_empty_name), value5=len(skipped_invalid_name), value6=len(skipped_same_name))
    )
    if failed:
        message += tr("card_browser.rename_selected_cards_by_card_name.text_b90da21d80", value1=len(failed)) + "\n".join(failed[:8])
    QMessageBox.information(self, tr("card_browser.rename_selected_cards_by_card_name.text_b0efd19205"), message)
