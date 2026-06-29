# 卡片浏览器 v2 依赖报告：把缺失 Mod 和依赖检查结果格式化给 UI 操作使用。
from __future__ import annotations

from core.koi_loader.dependency_analysis import dependency_resolution_note, dependency_source_label
from core.koi_loader.zipmod_cache import lookup_zipmod_info


# 这个函数块负责处理formatreq，供卡片浏览器 v2 调用链复用。
def _format_req(req) -> str:
    parts = [req.guid]
    if req.source:
        parts.append(f"来源：{dependency_source_label(req.source)}")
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
def dependency_report_to_text(report) -> str:
    lines = [
        "Mod 缺失检查报告",
        "=" * 42,
        f"卡片：{report.card_path}",
        f"检查目标：{report.game.upper()}",
        f"游戏 Mods：{report.game_mods_path}",
        f"Mod 仓库：{report.repository_path or '未设置'}",
        "",
        f"OnionKoiLoader 提取 GUID：{len(report.required)}",
        f"游戏已安装：{len(report.installed)}",
        f"游戏缺失：{len(report.missing)}",
        f"仓库可补齐：{len(report.available)}",
        f"仓库未找到：{len(report.not_found)}",
        "",
    ]
    if report.available:
        lines.append("仓库可补齐：")
        for req in report.available:
            info, _matched_guid = lookup_zipmod_info(report.repo_index, req.guid)
            name = info.name if info else "未知"
            rel = info.relative_path if info else ""
            note = dependency_resolution_note(report, req)
            note_text = f" | {note}" if note else ""
            lines.append(f"- {_format_req(req)} | {name} | {rel}{note_text}")
        lines.append("")
    if report.not_found:
        lines.append("仓库未找到：")
        for req in report.not_found:
            note = dependency_resolution_note(report, req)
            note_text = f" | {note}" if note else ""
            lines.append(f"- {_format_req(req)}{note_text}")
        lines.append("")
    if report.installed:
        lines.append("已安装：")
        for req in report.installed[:120]:
            info, _matched_guid = lookup_zipmod_info(report.game_index, req.guid)
            note = dependency_resolution_note(report, req)
            note_text = f" | {note}" if note else ""
            lines.append(f"- {_format_req(req)} | {info.name if info else '未知'}{note_text}")
        if len(report.installed) > 120:
            lines.append(f"... 已安装列表过长，剩余 {len(report.installed) - 120} 项已省略")
        lines.append("")
    if getattr(report, "shader_required", None):
        lines.append("MaterialEditor Shader：")
        for req in getattr(report, "shader_required", []) or []:
            shader_name = str(getattr(req, "shader_name", "") or "").strip()
            resolution = report.shader_resolution_for(shader_name) if hasattr(report, "shader_resolution_for") else None
            status = str(getattr(resolution, "status", "") or "not_found")
            label = {"installed": "已安装", "available": "仓库有", "not_found": "缺失"}.get(status, status)
            mod_name = str(getattr(resolution, "mod_name", "") or "")
            rel = str(getattr(resolution, "relative_path", "") or "")
            diagnostic = str(getattr(resolution, "diagnostic", "") or "").strip()
            detail = f"材质 {getattr(req, 'material_count', 0) or 0} 处"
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
        lines.append("解析来源统计：")
        for source, count in sorted(source_count.items(), key=lambda pair: pair[0]):
            lines.append(f"- {source or 'unknown'}：{count}")
        lines.append("")
    if report.game_duplicates or report.repo_duplicates or report.game_bad_files or report.repo_bad_files or report.warnings:
        lines.append("扫描提示：")
        if report.game_duplicates:
            lines.append(f"- 游戏 Mods 重复 GUID：{len(report.game_duplicates)}")
        if report.repo_duplicates:
            lines.append(f"- Mod 仓库重复 GUID：{len(report.repo_duplicates)}")
        if report.game_bad_files:
            lines.append(f"- 游戏 Mods 无法读取 manifest：{len(report.game_bad_files)}")
        if report.repo_bad_files:
            lines.append(f"- Mod 仓库无法读取 manifest：{len(report.repo_bad_files)}")
        for warning in report.warnings:
            lines.append(f"- {warning}")
    return "\n".join(lines)
