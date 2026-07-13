from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from .dependency_reader import extract_requirements_from_card
from .models import ModRequirement, ZipmodInfo
from .zipmod_cache import load_global_zipmod_scan, lookup_zipmod_info, scan_zipmods_result_cached


@dataclass
class CardResourceLink:
    """A relation between one card requirement GUID and a local zipmod file.

    The linker is intentionally read-only. It does not open Unity assets by
    default; it uses the zipmod index/resource counters already collected from
    manifest + zip shell scanning. Deep UnityPy reading remains an explicit
    action in the legacy card-resource diagnostics pipeline.
    """

    guid: str
    status: str = "missing"  # installed / repository / missing
    source_label: str = "未找到"
    requirement_source: str = ""
    raw_key: str = ""
    slot: str = ""
    local_slot: str = ""
    category: str = ""
    property_name: str = ""
    ext_id: str = ""
    zipmod_name: str = ""
    zipmod_guid: str = ""
    zipmod_path: str = ""
    zipmod_relative_path: str = ""
    zipmod_file_name: str = ""
    zipmod_version: str = ""
    zipmod_author: str = ""
    zipmod_game: str = ""
    zipmod_enabled: bool = False
    assetbundle_count: int = 0
    bundle_candidate_count: int = 0
    texture_file_count: int = 0
    thumbnail_count: int = 0
    list_file_count: int = 0
    text_file_count: int = 0
    total_entries: int = 0
    file_size: int = 0

    @property
    def has_preview_assets(self) -> bool:
        return (self.assetbundle_count + self.bundle_candidate_count + self.texture_file_count + self.thumbnail_count) > 0

    @property
    def preview_score(self) -> int:
        # Mesh-readable candidates are hidden inside AssetBundles, so weight them
        # above loose textures. This only helps select a useful first zipmod.
        return self.assetbundle_count * 12 + self.bundle_candidate_count * 6 + self.texture_file_count * 2 + self.thumbnail_count

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


@dataclass
class CardResourceLinkReport:
    card_path: str
    card_file_name: str
    game: str = "kk"
    game_mods_path: str = ""
    repository_path: str = ""
    required_count: int = 0
    installed_count: int = 0
    repository_count: int = 0
    missing_count: int = 0
    preview_candidate_count: int = 0
    linked_assetbundle_count: int = 0
    linked_texture_count: int = 0
    linked_thumbnail_count: int = 0
    linked_list_count: int = 0
    links: List[CardResourceLink] = field(default_factory=list)
    game_bad_files: List[str] = field(default_factory=list)
    repo_bad_files: List[str] = field(default_factory=list)
    game_duplicates: List[str] = field(default_factory=list)
    repo_duplicates: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    @property
    def linked_paths(self) -> List[str]:
        seen: set[str] = set()
        paths: list[str] = []
        status_rank = {"installed": 0, "repository": 1, "missing": 2}
        for link in sorted(self.links, key=lambda item: (status_rank.get(item.status, 9), -item.preview_score, item.guid)):
            if link.zipmod_path and link.zipmod_path not in seen:
                seen.add(link.zipmod_path)
                paths.append(link.zipmod_path)
        return paths

    @property
    def first_preview_path(self) -> str:
        return self.linked_paths[0] if self.linked_paths else ""

    def to_dict(self) -> Dict[str, object]:
        data = asdict(self)
        data["linked_paths"] = self.linked_paths
        data["first_preview_path"] = self.first_preview_path
        return data


def _scan_or_empty(root: str | Path | None, source_key: str | None = None):
    if root is None:
        return None
    text = str(root).strip()
    if not text:
        return None
    p = Path(text)
    if not p.is_dir():
        return None
    if source_key:
        scan = load_global_zipmod_scan(source_key, p)
        if scan is not None:
            return scan
    scan = scan_zipmods_result_cached(p)
    scan.warnings.append("未找到匹配的全局 Zipmod 索引，已回退为实时目录扫描。")
    return scan


def _duplicate_labels(items: List[ZipmodInfo]) -> List[str]:
    return [f"{item.guid} | {item.relative_path or item.file_name}" for item in items[:200]]


def _fill_link_from_zipmod(link: CardResourceLink, info: ZipmodInfo, status: str, source_label: str) -> CardResourceLink:
    link.status = status
    link.source_label = source_label
    link.zipmod_name = info.name
    link.zipmod_guid = info.guid
    link.zipmod_path = info.path
    link.zipmod_relative_path = info.relative_path
    link.zipmod_file_name = info.file_name
    link.zipmod_version = info.version
    link.zipmod_author = info.author
    link.zipmod_game = info.game
    link.zipmod_enabled = bool(info.enabled)
    link.assetbundle_count = int(info.assetbundle_count or 0)
    link.bundle_candidate_count = int(info.bundle_candidate_count or 0)
    link.texture_file_count = int(info.texture_file_count or 0)
    link.thumbnail_count = int(info.thumbnail_count or 0)
    link.list_file_count = int(info.list_file_count or 0)
    link.text_file_count = int(info.text_file_count or 0)
    link.total_entries = int(info.total_entries or 0)
    link.file_size = int(info.file_size or 0)
    return link


def _dedupe_requirements(requirements: List[ModRequirement]) -> List[ModRequirement]:
    by_guid: Dict[str, ModRequirement] = {}
    for req in requirements:
        guid = req.guid.strip().lower()
        if guid and guid not in by_guid:
            by_guid[guid] = req
    return [by_guid[g] for g in sorted(by_guid)]


def build_card_resource_link_report(
    card_path: str | Path,
    game_mods_path: str | Path | None = None,
    repository_path: str | Path | None = None,
    *,
    game: str = "kk",
) -> CardResourceLinkReport:
    """Link a KK/KKS card's required GUIDs to local zipmod resources.

    Priority is game Mods first, then local repository. Missing items remain in
    the report so the UI can show unresolved requirements.
    """
    card = Path(card_path)
    report = CardResourceLinkReport(
        card_path=str(card),
        card_file_name=card.name,
        game=game,
        game_mods_path=str(game_mods_path or ""),
        repository_path=str(repository_path or ""),
    )
    if not card.is_file():
        report.warnings.append(f"卡片不存在：{card}")
        return report

    requirements = _dedupe_requirements(extract_requirements_from_card(card))
    report.required_count = len(requirements)
    if not requirements:
        report.warnings.append("未提取到 Mod GUID，可能卡片未记录 UAR 数据，或当前解析器暂不支持该格式。")

    game_scan = _scan_or_empty(game_mods_path, f"{(game or 'kk').lower()}_mods")
    repo_scan = _scan_or_empty(repository_path, "mod_repository")
    if game_mods_path and game_scan is None:
        report.warnings.append(f"游戏 Mods 目录不可用：{game_mods_path}")
    if repository_path and repo_scan is None:
        report.warnings.append(f"Mod 仓库目录不可用：{repository_path}")
    if not game_mods_path:
        report.warnings.append("未提供游戏 Mods 目录，只能使用 Mod 仓库尝试关联资源。")
    if not repository_path:
        report.warnings.append("未提供 Mod 仓库目录，只能关联已安装 Mods。")
    if game_scan:
        for item in getattr(game_scan, "warnings", []) or []:
            report.warnings.append(f"游戏 Mods：{item}")
    if repo_scan:
        for item in getattr(repo_scan, "warnings", []) or []:
            report.warnings.append(f"Mod 仓库：{item}")

    game_index = game_scan.index if game_scan else {}
    repo_index = repo_scan.index if repo_scan else {}
    report.game_bad_files = list(game_scan.bad_files if game_scan else [])[:200]
    report.repo_bad_files = list(repo_scan.bad_files if repo_scan else [])[:200]
    report.game_duplicates = _duplicate_labels(game_scan.duplicates if game_scan else [])
    report.repo_duplicates = _duplicate_labels(repo_scan.duplicates if repo_scan else [])

    for req in requirements:
        link = CardResourceLink(
            guid=req.guid,
            requirement_source=req.source,
            raw_key=req.raw_key,
            slot=req.slot,
            local_slot=getattr(req, "local_slot", ""),
            category=req.category,
            property_name=req.property_name,
            ext_id=getattr(req, "ext_id", ""),
        )
        game_info, _game_guid = lookup_zipmod_info(game_index, req.guid)
        if game_info is not None:
            link = _fill_link_from_zipmod(link, game_info, "installed", "游戏 Mods")
            report.installed_count += 1
        else:
            repo_info, _repo_guid = lookup_zipmod_info(repo_index, req.guid)
            if repo_info is not None:
                link = _fill_link_from_zipmod(link, repo_info, "repository", "Mod 仓库")
                report.repository_count += 1
            else:
                report.missing_count += 1
        if link.has_preview_assets:
            report.preview_candidate_count += 1
        report.linked_assetbundle_count += link.assetbundle_count + link.bundle_candidate_count
        report.linked_texture_count += link.texture_file_count
        report.linked_thumbnail_count += link.thumbnail_count
        report.linked_list_count += link.list_file_count
        report.links.append(link)

    return report


def card_resource_link_report_to_json(report: CardResourceLinkReport) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2)


def save_card_resource_link_report(path: str | Path, report: CardResourceLinkReport) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(card_resource_link_report_to_json(report), encoding="utf-8")


def card_resource_link_report_to_text(report: CardResourceLinkReport, limit: int = 120) -> str:
    lines = [
        "角色卡关联资源报告",
        f"卡片：{report.card_file_name}",
        f"路径：{report.card_path}",
        f"目标游戏：{report.game.upper()}",
        f"游戏 Mods：{report.game_mods_path or '未设置'}",
        f"Mod 仓库：{report.repository_path or '未设置'}",
        "",
        "统计：",
        f"- 需求 GUID：{report.required_count}",
        f"- 已安装关联：{report.installed_count}",
        f"- 仓库可关联：{report.repository_count}",
        f"- 未找到：{report.missing_count}",
        f"- 预览候选 zipmod：{report.preview_candidate_count}",
        f"- 关联 AssetBundle/候选：{report.linked_assetbundle_count}",
        f"- 关联贴图：{report.linked_texture_count}",
        f"- 关联缩略图：{report.linked_thumbnail_count}",
        f"- 关联 List 文件：{report.linked_list_count}",
        "",
    ]
    if report.first_preview_path:
        lines.append(f"推荐预览 Zipmod：{report.first_preview_path}")
        lines.append("")

    if report.links:
        lines.append("关联明细：")
        for link in sorted(report.links, key=lambda item: (item.status == "missing", -item.preview_score, item.guid))[:limit]:
            status_label = {"installed": "已安装", "repository": "仓库可用", "missing": "未找到"}.get(link.status, link.status)
            meta = []
            if link.slot:
                meta.append(f"slot={link.slot}")
            if link.local_slot:
                meta.append(f"localSlot={link.local_slot}")
            if link.category:
                meta.append(f"category={link.category}")
            if link.property_name:
                meta.append(f"property={link.property_name}")
            if link.ext_id:
                meta.append(f"extID={link.ext_id}")
            if link.requirement_source:
                meta.append(f"source={link.requirement_source}")
            meta_text = f" | {'; '.join(meta)}" if meta else ""
            if link.zipmod_path:
                lines.append(
                    f"- {status_label} | {link.guid} | {link.zipmod_name or link.zipmod_file_name} "
                    f"| AB {link.assetbundle_count}+{link.bundle_candidate_count} / Tex {link.texture_file_count} / Thumb {link.thumbnail_count}{meta_text}"
                )
                lines.append(f"  {link.zipmod_path}")
            else:
                lines.append(f"- {status_label} | {link.guid}{meta_text}")
        if len(report.links) > limit:
            lines.append(f"... 还有 {len(report.links) - limit} 条未显示")
        lines.append("")

    if report.game_duplicates or report.repo_duplicates:
        lines.append("重复 GUID 提示：")
        for item in report.game_duplicates[:20]:
            lines.append(f"- 游戏 Mods：{item}")
        for item in report.repo_duplicates[:20]:
            lines.append(f"- Mod 仓库：{item}")
        lines.append("")

    if report.game_bad_files or report.repo_bad_files:
        lines.append("无法读取 manifest 的文件：")
        for item in report.game_bad_files[:20]:
            lines.append(f"- 游戏 Mods：{item}")
        for item in report.repo_bad_files[:20]:
            lines.append(f"- Mod 仓库：{item}")
        lines.append("")

    if report.warnings:
        lines.append("提示：")
        for item in report.warnings:
            lines.append(f"- {item}")
    return "\n".join(lines)
