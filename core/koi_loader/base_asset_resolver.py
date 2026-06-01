from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import List, Optional, Sequence

from .base_resource_index import BaseResourceIndex, build_base_resource_index
from .chalist_parser import ChaListEntry
from .custom_coordinate_parser import ParsedCharacterIds, ParsedColorInfo, parse_character_card_ids
from .game_profiles import KoiGameProfile, get_game_profile


_COMPOSITE_TOP_RULES = {
    1: (
        "sailor",
        (
            ("cpo_sailor_a", 200, "水手服 A"),
            ("cpo_sailor_b", 201, "水手服 B"),
            ("cpo_sailor_c", 202, "水手服 C"),
        ),
    ),
    2: (
        "jacket",
        (
            ("cpo_jacket_a", 210, "夹克 A"),
            ("cpo_jacket_b", 211, "夹克 B"),
            ("cpo_jacket_c", 212, "夹克 C"),
        ),
    ),
}


@dataclass
class ResolvedKoiResource:
    group: str
    slot_index: int
    slot_name: str
    item_id: int
    list_name: str = ""
    name: str = ""
    main_ab: str = ""
    main_data: str = ""
    thumb_ab: str = ""
    thumb_tex: str = ""
    category_no: int = -1
    source_path: str = ""
    status: str = "missing"
    note: str = ""
    tried_lists: List[str] = field(default_factory=list)
    color_infos: List[ParsedColorInfo] = field(default_factory=list)

    @property
    def is_resolved(self) -> bool:
        return self.status == "resolved"

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class CharacterResourceResolveReport:
    card_path: str
    game: str
    game_title: str
    list_source: str = ""
    hair_ids: List[int] = field(default_factory=list)
    coordinate_index: int = 0
    clothes_ids: List[int] = field(default_factory=list)
    sub_part_ids: List[int] = field(default_factory=list)
    base_parts: List[ResolvedKoiResource] = field(default_factory=list)
    hair: List[ResolvedKoiResource] = field(default_factory=list)
    clothes: List[ResolvedKoiResource] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    @property
    def resolved_count(self) -> int:
        return sum(1 for item in self.base_parts + self.hair + self.clothes if item.is_resolved)

    @property
    def missing_count(self) -> int:
        return sum(1 for item in self.base_parts + self.hair + self.clothes if not item.is_resolved)

    def to_dict(self) -> dict:
        return {
            "card_path": self.card_path,
            "game": self.game,
            "game_title": self.game_title,
            "list_source": self.list_source,
            "hair_ids": list(self.hair_ids),
            "coordinate_index": self.coordinate_index,
            "clothes_ids": list(self.clothes_ids),
            "sub_part_ids": list(self.sub_part_ids),
            "resolved_count": self.resolved_count,
            "missing_count": self.missing_count,
            "base_parts": [item.to_dict() for item in self.base_parts],
            "hair": [item.to_dict() for item in self.hair],
            "clothes": [item.to_dict() for item in self.clothes],
            "warnings": list(self.warnings),
        }


def _entry_to_resource(
    *,
    group: str,
    slot_index: int,
    slot_name: str,
    item_id: int,
    entry: Optional[ChaListEntry],
    tried_lists: Sequence[str],
    note: str = "",
    color_infos: Sequence[ParsedColorInfo] = (),
) -> ResolvedKoiResource:
    if entry is None:
        return ResolvedKoiResource(
            group=group,
            slot_index=slot_index,
            slot_name=slot_name,
            item_id=int(item_id),
            status="missing",
            note=note or "未在 ChaListData 中找到该 ID。",
            tried_lists=list(tried_lists),
            color_infos=list(color_infos),
        )
    status = "resolved"
    entry_note = note
    if entry.main_data.lower() == "p_dummy":
        status = "dummy"
        entry_note = entry_note or "MainData 为 p_dummy，可能需要结合 subPartsId 或复合服装规则继续解析。"
    return ResolvedKoiResource(
        group=group,
        slot_index=slot_index,
        slot_name=slot_name,
        item_id=int(item_id),
        list_name=entry.list_name,
        name=entry.name,
        main_ab=entry.main_ab,
        main_data=entry.main_data,
        thumb_ab=entry.thumb_ab,
        thumb_tex=entry.thumb_tex,
        category_no=entry.category_no,
        source_path=entry.source_path,
        status=status,
        note=entry_note,
        tried_lists=list(tried_lists),
        color_infos=list(color_infos),
    )


def resolve_parsed_character_resources(
    parsed: ParsedCharacterIds,
    index: BaseResourceIndex,
    *,
    profile: KoiGameProfile | None = None,
    coordinate_index: int = 0,
) -> CharacterResourceResolveReport:
    profile = profile or get_game_profile(parsed.profile_key)
    report = CharacterResourceResolveReport(
        card_path=parsed.source_path,
        game=profile.key,
        game_title=profile.title,
        list_source=index.source,
        coordinate_index=coordinate_index,
        warnings=list(parsed.warnings) + list(index.warnings),
    )

    hair_ids = list(parsed.custom.hair.part_ids)
    face_style = getattr(parsed.custom, "face_style", None)
    head_id = int(getattr(face_style, "head_id", 0) or _custom_int(parsed.custom.face_raw, "headId", default=0))
    head_entry = _prefer_head_entry(index.find_all_by_category_id(100, head_id), head_id)
    report.base_parts.append(_entry_to_resource(
        group="head",
        slot_index=0,
        slot_name="头部",
        item_id=head_id,
        entry=head_entry,
        tried_lists=[f"category 100 headId {head_id}"],
        note="" if head_entry is not None else f"未在 category 100 中找到 headId {head_id}。",
    ))

    report.hair_ids = hair_ids
    for slot, item_id in enumerate(hair_ids):
        slot_name = _slot_label(profile.hair_slot_labels, slot, f"发型部件 {slot}")
        candidates = profile.hair_candidates_for_slot(slot)
        entry = index.find_first_by_lists(candidates, item_id)
        report.hair.append(_entry_to_resource(
            group="hair",
            slot_index=slot,
            slot_name=slot_name,
            item_id=item_id,
            entry=entry,
            tried_lists=candidates,
        ))

    coord_sets = parsed.coordinate.sets
    if coord_sets:
        if coordinate_index < 0 or coordinate_index >= len(coord_sets):
            report.warnings.append(f"Coordinate 序号 {coordinate_index} 超出范围，已使用第 0 套。")
            coordinate_index = 0
            report.coordinate_index = 0
        coord = coord_sets[coordinate_index]
        report.clothes_ids = list(coord.clothes_part_ids)
        report.sub_part_ids = list(coord.sub_part_ids)
        for slot, item_id in enumerate(coord.clothes_part_ids):
            slot_name = _slot_label(profile.clothing_slot_labels, slot, f"服装部件 {slot}")
            candidates = profile.clothing_candidates_for_slot(slot)
            entry = index.find_first_by_lists(candidates, item_id)
            report.clothes.append(_entry_to_resource(
                group="clothes",
                slot_index=slot,
                slot_name=slot_name,
                item_id=item_id,
                entry=entry,
                tried_lists=candidates,
                color_infos=coord.clothes_colors[slot] if slot < len(coord.clothes_colors) else [],
            ))
            if slot == 0:
                report.clothes.extend(_resolve_composite_top_resources(
                    index,
                    item_id=item_id,
                    sub_part_ids=coord.sub_part_ids,
                    parent_slot_name=slot_name,
                    color_infos=coord.clothes_colors[slot] if slot < len(coord.clothes_colors) else [],
                ))
    else:
        report.warnings.append("未解析到 Coordinate 坐标集，无法解析服装 ID。")
    return report


def _resolve_composite_top_resources(
    index: BaseResourceIndex,
    *,
    item_id: int,
    sub_part_ids: Sequence[int],
    parent_slot_name: str,
    color_infos: Sequence[ParsedColorInfo] = (),
) -> List[ResolvedKoiResource]:
    rule = _COMPOSITE_TOP_RULES.get(int(item_id))
    if not rule or not sub_part_ids:
        return []
    _family_name, parts = rule
    out: list[ResolvedKoiResource] = []
    for sub_index, (list_prefix, category_no, label) in enumerate(parts):
        if sub_index >= len(sub_part_ids):
            continue
        sub_id = int(sub_part_ids[sub_index])
        entries = index.find_all_by_category_id(category_no, sub_id)
        entry = _prefer_composite_entry(entries, list_prefix)
        out.append(_entry_to_resource(
            group="composite_clothes",
            slot_index=sub_index,
            slot_name=f"{parent_slot_name} / {label}",
            item_id=sub_id,
            entry=entry,
            tried_lists=[f"{list_prefix}_* category {category_no}"],
            note="" if entry is not None else f"未在 category {category_no} 中找到 subPartsId {sub_id}。",
            color_infos=color_infos,
        ))
    return out


def _prefer_composite_entry(entries: Sequence[ChaListEntry], list_prefix: str) -> Optional[ChaListEntry]:
    prefix = _norm_key(list_prefix)
    found = next((entry for entry in entries if _norm_key(entry.list_name).startswith(prefix)), None)
    if found is not None:
        return found
    return entries[0] if entries else None


def _norm_key(value: str) -> str:
    return str(value or "").replace("\\", "/").split("/")[-1].lower()


def _custom_int(value, key: str, *, default: int = 0) -> int:
    if isinstance(value, dict):
        try:
            return int(value.get(key, default) or default)
        except (TypeError, ValueError):
            return int(default)
    return int(default)


def _prefer_head_entry(entries: Sequence[ChaListEntry], head_id: int) -> Optional[ChaListEntry]:
    if not entries and int(head_id) == 0:
        return None
    found = next((entry for entry in entries if _norm_key(entry.list_name).startswith("bo_head")), None)
    if found is not None:
        return found
    return entries[0] if entries else None


def resolve_character_card_resources(
    card_path: str | Path,
    list_source: str | Path,
    *,
    game: str = "auto",
    coordinate_index: int = 0,
    max_files: int = 0,
) -> CharacterResourceResolveReport:
    parsed = parse_character_card_ids(card_path, game=game)
    profile = get_game_profile(parsed.profile_key if game == "auto" else game)
    build = build_base_resource_index(list_source, game=profile.key, max_files=max_files)
    report = resolve_parsed_character_resources(parsed, build.index, profile=profile, coordinate_index=coordinate_index)
    report.warnings.extend(build.errors[:50])
    return report


def _slot_label(labels: Sequence[str], index: int, fallback: str) -> str:
    if 0 <= index < len(labels):
        return str(labels[index])
    return fallback


def character_resource_report_to_json(report: CharacterResourceResolveReport) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2)


def character_resource_report_to_text(report: CharacterResourceResolveReport) -> str:
    lines: list[str] = []
    lines.append("# 角色卡真实资源映射报告")
    lines.append("")
    lines.append(f"角色卡：{report.card_path}")
    lines.append(f"游戏类型：{report.game_title} ({report.game})")
    lines.append(f"ChaListData 来源：{report.list_source or '未指定'}")
    lines.append(f"解析坐标：第 {report.coordinate_index} 套")
    lines.append(f"解析结果：resolved={report.resolved_count}, missing/dummy={report.missing_count}")
    lines.append("")
    lines.append("## 基础身体 / 头部")
    if not report.base_parts:
        lines.append("未解析到基础部件。")
    for item in report.base_parts:
        lines.extend(_resource_lines(item))
    lines.append("")
    lines.append("## 发型")
    if not report.hair:
        lines.append("未解析到发型部件。")
    for item in report.hair:
        lines.extend(_resource_lines(item))
    lines.append("")
    lines.append("## 服装 / 鞋袜")
    if report.sub_part_ids:
        lines.append("subPartsId：" + ", ".join(str(v) for v in report.sub_part_ids))
        lines.append("")
    if not report.clothes:
        lines.append("未解析到服装部件。")
    for item in report.clothes:
        lines.extend(_resource_lines(item))
    if report.warnings:
        lines.append("")
        lines.append("## 警告")
        for warning in report.warnings[:80]:
            lines.append(f"- {warning}")
    return "\n".join(lines)


def _resource_lines(item: ResolvedKoiResource) -> List[str]:
    lines = [f"### {item.slot_name}"]
    lines.append(f"- ID：{item.item_id}")
    lines.append(f"- 状态：{item.status}")
    if item.list_name:
        lines.append(f"- List：{item.list_name}")
    if item.name:
        lines.append(f"- Name：{item.name}")
    if item.main_ab:
        lines.append(f"- MainAB：{item.main_ab}")
    if item.main_data:
        lines.append(f"- MainData：{item.main_data}")
    if item.thumb_ab or item.thumb_tex:
        lines.append(f"- Thumb：{item.thumb_ab} / {item.thumb_tex}")
    if item.note:
        lines.append(f"- 备注：{item.note}")
    if item.tried_lists and not item.list_name:
        lines.append("- 已尝试列表：" + ", ".join(item.tried_lists))
    lines.append("")
    return lines


def save_character_resource_report(report: CharacterResourceResolveReport, target: str | Path, *, format: str = "auto") -> Path:
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    fmt = format.lower()
    if fmt == "auto":
        fmt = "json" if target.suffix.lower() == ".json" else "text"
    if fmt == "json":
        target.write_text(character_resource_report_to_json(report), encoding="utf-8")
    else:
        target.write_text(character_resource_report_to_text(report), encoding="utf-8")
    return target
