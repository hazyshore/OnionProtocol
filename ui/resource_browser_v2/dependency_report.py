# 卡片浏览器 v2 依赖报告：把缺失 Mod 和依赖检查结果格式化给 UI 操作使用。
from __future__ import annotations


from app.i18n import tr
from core.koi_loader.dependency_analysis import dependency_resolution_note, dependency_source_label
from core.koi_loader.zipmod_cache import lookup_zipmod_info


# 这个函数块负责处理formatreq，供卡片浏览器 v2 调用链复用。
def _format_req(req) -> str:
    parts = [req.guid]
    if req.source:
        parts.append(tr("card_browser.format_req.text_9e56d01671", value1=dependency_source_label(req.source)))
    detail = []
    if req.slot:
        detail.append(f"Slot={req.slot}")
    local_slot = getattr(req, "local_slot", "")
    if local_slot:
        detail.append(f"LocalSlot={local_slot}")
    if req.category:
        detail.append(f"Category={req.category}")
    if req.property_name:
        detail.append(f"Property={req.property_name}")
    ext_id = getattr(req, "ext_id", "")
    if ext_id:
        detail.append(f"ExtID={ext_id}")
    if detail:
        parts.append(" / ".join(detail))
    return " | ".join(parts)


# 这个函数块负责处理依赖报告到文本，供卡片浏览器 v2 调用链复用。
def dependency_report_to_text(report, *, include_all: bool = False) -> str:
    lines = [
        tr("card_browser.dependency_report_to_text.text_8ccc5fe34f"),
        "=" * 42,
        tr("card_browser.dependency_report_to_text.text_fc889159aa", value1=report.card_path),
        tr("card_browser.dependency_report_to_text.text_72c4eecde7", value1=report.game.upper()),
        tr("card_browser.dependency_report_to_text.text_cc91c48e01", value1=report.game_mods_path),
        tr("card_browser.dependency_report_to_text.text_e4b5ffb6e5", value1=report.repository_path or tr("card_browser.dependency_report_to_text.text_55a04b58cd")),
        "",
        tr("card_browser.dependency_report_to_text.text_0d990e56a7", value1=len(report.required)),
        tr("card_browser.dependency_report_to_text.text_abe0edbd95", value1=len(report.installed)),
        tr("card_browser.dependency_report_to_text.text_7ece682fd2", value1=len(report.missing)),
        tr("card_browser.dependency_report_to_text.text_b34292347a", value1=len(report.available)),
        tr("card_browser.dependency_report_to_text.text_f7e9b65141", value1=len(report.not_found)),
        "",
    ]
    if report.available:
        lines.append(tr("card_browser.dependency_report_to_text.text_5c8ed5fe42"))
        for req in report.available:
            info, _matched_guid = lookup_zipmod_info(report.repo_index, req.guid)
            name = info.name if info else tr("batch.label.unknown")
            rel = info.relative_path if info else ""
            note = dependency_resolution_note(report, req)
            note_text = f" | {note}" if note else ""
            lines.append(f"- {_format_req(req)} | {name} | {rel}{note_text}")
        lines.append("")
    if report.not_found:
        lines.append(tr("card_browser.dependency_report_to_text.text_3fa6d79c4d"))
        for req in report.not_found:
            note = dependency_resolution_note(report, req)
            note_text = f" | {note}" if note else ""
            lines.append(f"- {_format_req(req)}{note_text}")
        lines.append("")
    if report.installed:
        lines.append(tr("card_browser.dependency_report_to_text.text_bf96eed541"))
        installed = list(report.installed or [])
        visible_installed = installed if include_all else installed[:120]
        for req in visible_installed:
            info, _matched_guid = lookup_zipmod_info(report.game_index, req.guid)
            note = dependency_resolution_note(report, req)
            note_text = f" | {note}" if note else ""
            lines.append(f"- {_format_req(req)} | {info.name if info else tr("batch.label.unknown")}{note_text}")
        if not include_all and len(installed) > 120:
            lines.append(tr("card_browser.dependency_report_to_text.text_c5b8470bca", value1=len(report.installed) - 120))
        lines.append("")
    if getattr(report, "shader_required", None):
        lines.append("MaterialEditor Shader：")
        for req in getattr(report, "shader_required", []) or []:
            shader_name = str(getattr(req, "shader_name", "") or "").strip()
            resolution = report.shader_resolution_for(shader_name) if hasattr(report, "shader_resolution_for") else None
            status = str(getattr(resolution, "status", "") or "not_found")
            label = {
                "installed": tr("card_browser.dependency_report_to_text.text_eb88ff57c9"),
                "available": tr("card_browser.dependency_report_to_text.text_ce35695630"),
                "not_found": tr("modrepo.status.local.shader_unmatched"),
            }.get(status, status)
            mod_name = str(getattr(resolution, "mod_name", "") or "")
            rel = str(getattr(resolution, "relative_path", "") or "")
            diagnostic = str(getattr(resolution, "diagnostic", "") or "").strip()
            detail = tr("card_browser.dependency_report_to_text.text_304d211bfe", value1=getattr(req, 'material_count', 0) or 0)
            samples = list(getattr(req, "sample_materials", []) or [])
            if samples:
                detail += " | " + ", ".join(str(item) for item in samples[:4])
            note = " | ".join(item for item in [label, mod_name, rel, detail, diagnostic] if item)
            lines.append(f"- {shader_name} | {note}")
        lines.append("")
    source_count = {}
    for req in report.required:
        source_count[req.source] = source_count.get(req.source, 0) + 1
    if source_count:
        lines.append(tr("card_browser.dependency_report_to_text.text_b81af20a38"))
        for source, count in sorted(source_count.items(), key=lambda pair: pair[0]):
            lines.append(f"- {source or 'unknown'}：{count}")
        lines.append("")
    if report.game_duplicates or report.repo_duplicates or report.game_bad_files or report.repo_bad_files or report.warnings:
        lines.append(tr("card_browser.dependency_report_to_text.text_fd2455c3c0"))
        if report.game_duplicates:
            lines.append(tr("card_browser.dependency_report_to_text.text_3863d902d3", value1=len(report.game_duplicates)))
        if report.repo_duplicates:
            lines.append(tr("card_browser.dependency_report_to_text.text_3318e56b6b", value1=len(report.repo_duplicates)))
        if report.game_bad_files:
            lines.append(tr("card_browser.dependency_report_to_text.text_46204a398d", value1=len(report.game_bad_files)))
        if report.repo_bad_files:
            lines.append(tr("card_browser.dependency_report_to_text.text_d70baf20f1", value1=len(report.repo_bad_files)))
        for warning in report.warnings:
            lines.append(f"- {warning}")
    return "\n".join(lines)
