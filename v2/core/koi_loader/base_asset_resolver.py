from __future__ import annotations


from app.i18n import tr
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
            ("cpo_sailor_a", 200, tr("report.module.text_3e095a45c7")),
            ("cpo_sailor_b", 201, tr("report.module.text_8f90bebedf")),
            ("cpo_sailor_c", 202, tr("report.module.text_95871fa464")),
        ),
    ),
    2: (
        "jacket",
        (
            ("cpo_jacket_a", 210, tr("report.module.text_3114f6667a")),
            ("cpo_jacket_b", 211, tr("report.module.text_4779b54584")),
            ("cpo_jacket_c", 212, tr("report.module.text_5d3c7339b5")),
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
            note=note or tr("report.entry_to_resource.text_7f92bdda92"),
            tried_lists=list(tried_lists),
            color_infos=list(color_infos),
        )
    status = "resolved"
    entry_note = note
    if entry.main_data.lower() == "p_dummy":
        status = "dummy"
        entry_note = entry_note or tr("report.entry_to_resource.text_e206f9013e")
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
        slot_name=tr("report.module.text_60c0c8849b"),
        item_id=head_id,
        entry=head_entry,
        tried_lists=[f"category 100 headId {head_id}"],
        note="" if head_entry is not None else tr("report.resolve_parsed_character_resources.text_b1f0918b54", value1=head_id),
    ))

    report.hair_ids = hair_ids
    for slot, item_id in enumerate(hair_ids):
        slot_name = _slot_label(profile.hair_slot_labels, slot, tr("report.resolve_parsed_character_resources.text_59034db755", value1=slot))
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
            report.warnings.append(tr("report.resolve_parsed_character_resources.text_0fea5e0c3f", value1=coordinate_index))
            coordinate_index = 0
            report.coordinate_index = 0
        coord = coord_sets[coordinate_index]
        report.clothes_ids = list(coord.clothes_part_ids)
        report.sub_part_ids = list(coord.sub_part_ids)
        for slot, item_id in enumerate(coord.clothes_part_ids):
            slot_name = _slot_label(profile.clothing_slot_labels, slot, tr("report.resolve_parsed_character_resources.text_24ffe9d114", value1=slot))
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
        report.warnings.append(tr("report.resolve_parsed_character_resources.text_509863ff10"))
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
            note="" if entry is not None else tr("report.resolve_composite_top_resources.text_48c739800b", value1=category_no, value2=sub_id),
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
    lines.append(tr("report.character_resource_report_to_text.text_686382925f"))
    lines.append("")
    lines.append(tr("report.character_preview_assembly_report_to_text.text_4a814c192b", value1=report.card_path))
    lines.append(tr("report.character_preview_assembly_report_to_text.text_3b2a54b6b3", value1=report.game_title, value2=report.game))
    lines.append(tr("report.precise_bundle_locate_report_to_text.text_af546c7be8", value1=report.list_source or tr("report.character_resource_report_to_text.text_8c577dc72c")))
    lines.append(tr("report.character_resource_report_to_text.text_b2b5896191", value1=report.coordinate_index))
    lines.append(tr("report.character_resource_report_to_text.text_ef82d0f055", value1=report.resolved_count, value2=report.missing_count))
    lines.append("")
    lines.append(tr("report.character_resource_report_to_text.text_4c1c72301a"))
    if not report.base_parts:
        lines.append(tr("report.character_resource_report_to_text.text_061dac0c17"))
    for item in report.base_parts:
        lines.extend(_resource_lines(item))
    lines.append("")
    lines.append(tr("report.character_resource_report_to_text.text_f44f0fff87"))
    if not report.hair:
        lines.append(tr("report.character_resource_report_to_text.text_4c3630cfa7"))
    for item in report.hair:
        lines.extend(_resource_lines(item))
    lines.append("")
    lines.append(tr("report.character_resource_report_to_text.text_e360e71bfc"))
    if report.sub_part_ids:
        lines.append("subPartsId：" + ", ".join(str(v) for v in report.sub_part_ids))
        lines.append("")
    if not report.clothes:
        lines.append(tr("report.character_resource_report_to_text.text_da8f1cebe8"))
    for item in report.clothes:
        lines.extend(_resource_lines(item))
    if report.warnings:
        lines.append("")
        lines.append(tr("report.character_preview_assembly_report_to_text.text_cda4950d84"))
        for warning in report.warnings[:80]:
            lines.append(f"- {warning}")
    return "\n".join(lines)


def _resource_lines(item: ResolvedKoiResource) -> List[str]:
    lines = [f"### {item.slot_name}"]
    lines.append(f"- ID：{item.item_id}")
    lines.append(tr("report.precise_asset_export_report_to_text.text_b1f0a703e1", value1=item.status))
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
        lines.append(tr("report.character_preview_assembly_report_to_text.text_3833cc1e5e", value1=item.note))
    if item.tried_lists and not item.list_name:
        lines.append(tr("report.resource_lines.text_4698ab888d") + ", ".join(item.tried_lists))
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
