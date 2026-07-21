from __future__ import annotations


from app.i18n import tr

import json
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .custom_coordinate_parser import ParsedAccessorySlot, ParsedCharacterIds, ParsedColorInfo, parse_character_card_ids
from .game_profiles import get_game_profile
from .zipmod_preview_index import ZipmodPreviewIndex, build_card_zipmod_preview_index


@dataclass
class PreciseIndexAsset:
    name: str = ""
    type: str = ""
    type_id: str = ""
    path_id: str = ""
    container: str = ""
    source: str = ""
    size: int = 0
    prefab_name: str = ""
    main_data_hint: str = ""

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PreciseIndexAsset":
        return cls(
            name=str(data.get("name") or ""),
            type=str(data.get("type") or ""),
            type_id=str(data.get("type_id") or ""),
            path_id=str(data.get("path_id") or ""),
            container=str(data.get("container") or ""),
            source=str(data.get("source") or ""),
            size=int(data.get("size") or 0),
            prefab_name=str(data.get("prefab_name") or ""),
            main_data_hint=str(data.get("main_data_hint") or ""),
        )

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class PreciseIndexEntry:
    list_name: str
    id: int
    category_no: int = -1
    name: str = ""
    main_ab: str = ""
    main_data: str = ""
    thumb_ab: str = ""
    thumb_tex: str = ""
    source_path: str = ""
    source_container: str = ""
    raw_info: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Dict[str, Any], *, source_container: str = "") -> "PreciseIndexEntry":
        return cls(
            list_name=str(data.get("list_name") or ""),
            id=int(data.get("id") or 0),
            category_no=int(data.get("category_no") if data.get("category_no") is not None else -1),
            name=str(data.get("name") or ""),
            main_ab=str(data.get("main_ab") or ""),
            main_data=str(data.get("main_data") or ""),
            thumb_ab=str(data.get("thumb_ab") or ""),
            thumb_tex=str(data.get("thumb_tex") or ""),
            source_path=str(data.get("source_path") or ""),
            source_container=source_container,
            raw_info=dict(data.get("raw_info") or {}),
        )

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class PreciseAssetGroup:
    package_name: str
    main_data: str
    asset_count: int = 0
    type_counts: Dict[str, int] = field(default_factory=dict)
    assets: List[PreciseIndexAsset] = field(default_factory=list)

    @property
    def mesh_count(self) -> int:
        return int(self.type_counts.get("Mesh", 0))

    @property
    def texture_count(self) -> int:
        return int(self.type_counts.get("Texture2D", 0)) + int(self.type_counts.get("Sprite", 0))

    @property
    def mono_behaviour_count(self) -> int:
        return int(self.type_counts.get("MonoBehaviour", 0))

    def to_dict(self) -> dict:
        return {
            "package_name": self.package_name,
            "main_data": self.main_data,
            "asset_count": self.asset_count,
            "type_counts": dict(self.type_counts),
            "mesh_count": self.mesh_count,
            "texture_count": self.texture_count,
            "mono_behaviour_count": self.mono_behaviour_count,
            "assets": [asset.to_dict() for asset in self.assets],
        }


@dataclass
class PreciseCardAssetSlot:
    group: str
    slot_index: int
    slot_name: str
    item_id: int
    status: str = "missing"
    list_name: str = ""
    tried_lists: List[str] = field(default_factory=list)
    category_no: int = -1
    name: str = ""
    main_ab: str = ""
    main_data: str = ""
    thumb_ab: str = ""
    thumb_tex: str = ""
    source_container: str = ""
    note: str = ""
    color_infos: List[ParsedColorInfo] = field(default_factory=list)
    texture_slots: Dict[str, str] = field(default_factory=dict)
    texture_names: List[str] = field(default_factory=list)
    accessory_type_id: int = 0
    parent_key: str = ""
    add_move_position: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    add_move_rotation: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    add_move_scale: Tuple[float, float, float] = (1.0, 1.0, 1.0)
    asset_group: Optional[PreciseAssetGroup] = None

    @property
    def mesh_count(self) -> int:
        return self.asset_group.mesh_count if self.asset_group else 0

    @property
    def texture_count(self) -> int:
        return self.asset_group.texture_count if self.asset_group else 0

    @property
    def asset_count(self) -> int:
        return self.asset_group.asset_count if self.asset_group else 0

    def to_dict(self) -> dict:
        data = asdict(self)
        data["mesh_count"] = self.mesh_count
        data["texture_count"] = self.texture_count
        data["asset_count"] = self.asset_count
        data["asset_group"] = self.asset_group.to_dict() if self.asset_group else None
        return data


@dataclass
class PreciseCardAssetReport:
    card_path: str
    game: str
    game_title: str
    characustom_index_path: str
    chara_asset_index_path: str
    hair_ids: List[int] = field(default_factory=list)
    coordinate_index: int = 0
    clothes_ids: List[int] = field(default_factory=list)
    sub_part_ids: List[int] = field(default_factory=list)
    accessory_ids: List[int] = field(default_factory=list)
    accessory_slots: List[ParsedAccessorySlot] = field(default_factory=list)
    mod_zipmods: List[Dict[str, str]] = field(default_factory=list)
    mod_zipmod_paths: List[str] = field(default_factory=list)
    missing_mod_guids: List[str] = field(default_factory=list)
    slots: List[PreciseCardAssetSlot] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    @property
    def resolved_count(self) -> int:
        return sum(1 for slot in self.slots if slot.status == "resolved")

    @property
    def missing_count(self) -> int:
        return sum(1 for slot in self.slots if slot.status != "resolved")

    @property
    def mesh_count(self) -> int:
        return sum(slot.mesh_count for slot in self.slots)

    @property
    def asset_count(self) -> int:
        return sum(slot.asset_count for slot in self.slots)

    def to_dict(self) -> dict:
        return {
            "card_path": self.card_path,
            "game": self.game,
            "game_title": self.game_title,
            "characustom_index_path": self.characustom_index_path,
            "chara_asset_index_path": self.chara_asset_index_path,
            "hair_ids": list(self.hair_ids),
            "coordinate_index": self.coordinate_index,
            "clothes_ids": list(self.clothes_ids),
            "sub_part_ids": list(self.sub_part_ids),
            "accessory_ids": list(self.accessory_ids),
            "accessory_slots": [slot.to_dict() for slot in self.accessory_slots],
            "mod_zipmods": [dict(item) for item in self.mod_zipmods],
            "mod_zipmod_paths": list(self.mod_zipmod_paths),
            "missing_mod_guids": list(self.missing_mod_guids),
            "resolved_count": self.resolved_count,
            "missing_count": self.missing_count,
            "asset_count": self.asset_count,
            "mesh_count": self.mesh_count,
            "slots": [slot.to_dict() for slot in self.slots],
            "warnings": list(self.warnings),
        }


class PreciseCharaIndex:
    def __init__(
        self,
        characustom_index: str | Path,
        chara_asset_index: str | Path,
        *,
        zipmod_preview_index: ZipmodPreviewIndex | None = None,
    ) -> None:
        self.characustom_index_path = str(Path(characustom_index))
        self.chara_asset_index_path = str(Path(chara_asset_index))
        self._entries_by_list_id: Dict[tuple[str, int], PreciseIndexEntry] = {}
        self._entries_by_category_id: Dict[tuple[int, int], List[PreciseIndexEntry]] = {}
        self._asset_packages: Dict[str, Dict[str, Any]] = {}
        self._load_characustom(Path(characustom_index))
        if zipmod_preview_index is not None:
            self._load_zipmod_preview_entries(zipmod_preview_index)
        self._load_chara_assets(Path(chara_asset_index))

    def _load_characustom(self, path: Path) -> None:
        data = json.loads(path.read_text(encoding="utf-8"))
        for item in data.get("lists") or []:
            source_container = str(item.get("source_container") or "")
            for raw_entry in item.get("entries") or []:
                entry = PreciseIndexEntry.from_dict(raw_entry, source_container=source_container)
                self._register_entry(entry, prefer=False)

    def _load_zipmod_preview_entries(self, index: ZipmodPreviewIndex) -> None:
        for entry in index.entries:
            raw_info = dict(entry.raw_info or {})
            source_container = str(raw_info.get("__zipmod_entry") or entry.source_path or "")
            precise = PreciseIndexEntry(
                list_name=entry.list_name,
                id=int(entry.id),
                category_no=int(entry.category_no),
                name=entry.name,
                main_ab=entry.main_ab,
                main_data=entry.main_data,
                thumb_ab=entry.thumb_ab,
                thumb_tex=entry.thumb_tex,
                source_path=entry.source_path,
                source_container=source_container,
                raw_info=raw_info,
            )
            self._register_entry(precise, prefer=True)

    def _register_entry(self, entry: PreciseIndexEntry, *, prefer: bool) -> None:
        for list_name in _entry_list_aliases(entry.list_name, entry.source_container):
            key = (_norm_key(list_name), int(entry.id))
            if prefer:
                self._entries_by_list_id[key] = entry
            else:
                self._entries_by_list_id.setdefault(key, entry)
        if entry.category_no >= 0:
            bucket = self._entries_by_category_id.setdefault((int(entry.category_no), int(entry.id)), [])
            if prefer:
                bucket.insert(0, entry)
            else:
                bucket.append(entry)

    def _load_chara_assets(self, path: Path) -> None:
        data = json.loads(path.read_text(encoding="utf-8"))
        self._asset_packages = {str(k).lower(): v for k, v in dict(data.get("packages") or {}).items()}

    def find_entry(self, list_name: str, item_id: int) -> Optional[PreciseIndexEntry]:
        return self._entries_by_list_id.get((_norm_key(list_name), int(item_id)))

    def find_first_entry(self, list_names: Sequence[str], item_id: int) -> Optional[PreciseIndexEntry]:
        for list_name in list_names:
            found = self.find_entry(list_name, item_id)
            if found is not None:
                return found
        return None

    def find_category_entries(self, category_no: int, item_id: int) -> List[PreciseIndexEntry]:
        return list(self._entries_by_category_id.get((int(category_no), int(item_id)), []))

    def find_asset_group(self, list_name: str, main_data: str, *, main_ab: str = "") -> Optional[PreciseAssetGroup]:
        main_data_key = _norm_key(main_data)
        if not main_data_key:
            return None
        for package in _package_candidates(list_name, main_ab):
            package_data = self._asset_packages.get(package)
            if not package_data:
                continue
            prefabs = dict(package_data.get("prefabs") or {})
            raw_group = prefabs.get(main_data_key)
            if raw_group is None:
                # JSON keys preserve original case.  Fall back to case-insensitive scan.
                raw_group = next((v for k, v in prefabs.items() if _norm_key(k) == main_data_key), None)
            if not raw_group:
                continue
            assets = [PreciseIndexAsset.from_dict(item) for item in raw_group.get("assets") or []]
            return PreciseAssetGroup(
                package_name=str(package_data.get("package_name") or package),
                main_data=str(raw_group.get("main_data_hint") or main_data),
                asset_count=int(raw_group.get("asset_count") or len(assets)),
                type_counts={str(k): int(v) for k, v in dict(raw_group.get("type_counts") or {}).items()},
                assets=assets,
            )
        return None

    def find_nested_asset_group(self, package_name: str, child_name: str, main_data: str) -> Optional[PreciseAssetGroup]:
        package_data = self._asset_packages.get(_norm_key(package_name))
        main_data_key = _norm_key(main_data)
        child_key = _norm_key(child_name)
        if not package_data or not main_data_key or not child_key:
            return None
        prefabs = dict(package_data.get("prefabs") or {})
        raw_group = prefabs.get(child_key)
        if raw_group is None:
            for alias in _entry_list_aliases(child_name, ""):
                alias_key = _norm_key(alias)
                if alias_key != child_key:
                    raw_group = prefabs.get(alias_key)
                    if raw_group is not None:
                        break
        if raw_group is None:
            raw_group = next((v for k, v in prefabs.items() if _norm_key(k) == child_key), None)
        if not raw_group:
            return None
        assets = [PreciseIndexAsset.from_dict(item) for item in raw_group.get("assets") or []]
        matched = [asset for asset in assets if _norm_key(asset.prefab_name) == main_data_key]
        if not matched:
            return None
        counts = Counter(asset.type or "Unknown" for asset in matched)
        return PreciseAssetGroup(
            package_name=f"{package_data.get('package_name') or package_name}/{child_name}",
            main_data=main_data,
            asset_count=len(matched),
            type_counts={str(key): int(value) for key, value in sorted(counts.items())},
            assets=matched,
        )


def build_precise_card_asset_report(
    card_path: str | Path,
    characustom_index: str | Path,
    chara_asset_index: str | Path,
    *,
    game: str = "auto",
    coordinate_index: int = 0,
    mods_root: str | Path | None = None,
    include_zipmods: bool = True,
) -> PreciseCardAssetReport:
    parsed = parse_character_card_ids(card_path, game=game)
    profile = get_game_profile(parsed.profile_key if str(game or "auto").lower() == "auto" else game)
    zipmod_preview = (
        build_card_zipmod_preview_index(card_path, mods_root, game=profile.key)
        if include_zipmods and mods_root
        else ZipmodPreviewIndex(mods_root=str(mods_root or ""))
    )
    index = PreciseCharaIndex(characustom_index, chara_asset_index, zipmod_preview_index=zipmod_preview)
    report = PreciseCardAssetReport(
        card_path=str(card_path),
        game=profile.key,
        game_title=profile.title,
        characustom_index_path=str(characustom_index),
        chara_asset_index_path=str(chara_asset_index),
        coordinate_index=coordinate_index,
        warnings=list(parsed.warnings) + list(parsed.custom.warnings) + list(parsed.coordinate.warnings),
    )
    report.mod_zipmods = [source.to_dict() for source in zipmod_preview.sources]
    report.mod_zipmod_paths = zipmod_preview.zipmod_paths
    report.missing_mod_guids = list(zipmod_preview.missing_guids)
    report.warnings.extend(zipmod_preview.warnings)
    if zipmod_preview.entries:
        report.warnings.append(
            f"Loaded {len(zipmod_preview.entries)} zipmod ChaList entries from {len(zipmod_preview.sources)} card mod(s)."
        )
    if zipmod_preview.missing_guids:
        report.warnings.append(f"Missing card zipmods: {', '.join(zipmod_preview.missing_guids[:20])}")

    report.slots.append(_resolve_base_body_slot(index, parsed))
    report.slots.append(_resolve_base_head_slot(index, parsed))

    report.hair_ids = list(parsed.custom.hair.part_ids)
    for slot, item_id in enumerate(report.hair_ids):
        resolved_slot = _resolve_slot(
            index,
            group="hair",
            slot_index=slot,
            slot_name=_slot_label(profile.hair_slot_labels, slot, f"hair part {slot}"),
            item_id=item_id,
            candidates=profile.hair_candidates_for_slot(slot),
        )
        resolved_slot.color_infos = _hair_color_infos(parsed, slot)
        report.slots.append(resolved_slot)

    coord = _coordinate_set(parsed, coordinate_index, report)
    if coord is not None:
        report.clothes_ids = list(coord.clothes_part_ids)
        report.sub_part_ids = list(coord.sub_part_ids)
        report.accessory_ids = list(coord.accessory_ids)
        report.accessory_slots = list(coord.accessory_slots)
        for slot, item_id in enumerate(report.clothes_ids):
            resolved_slot = _resolve_slot(
                index,
                group="clothes",
                slot_index=slot,
                slot_name=_slot_label(profile.clothing_slot_labels, slot, f"clothes part {slot}"),
                item_id=item_id,
                candidates=profile.clothing_candidates_for_slot(slot),
            )
            resolved_slot.color_infos = list(coord.clothes_colors[slot]) if slot < len(coord.clothes_colors) else []
            report.slots.append(resolved_slot)
            if slot == 0:
                report.slots.extend(_resolve_composite_top_slots(
                    index,
                    item_id=item_id,
                    sub_part_ids=coord.sub_part_ids,
                    parent_slot_name=resolved_slot.slot_name,
                    color_infos=resolved_slot.color_infos,
                ))
        for accessory_slot in report.accessory_slots:
            report.slots.append(_resolve_accessory_slot(index, accessory_slot))
    else:
        report.warnings.append("No Coordinate set was parsed, so clothes/accessory IDs were not resolved.")
    return report


def _resolve_base_head_slot(index: PreciseCharaIndex, parsed: ParsedCharacterIds) -> PreciseCardAssetSlot:
    face_style = getattr(parsed.custom, "face_style", None)
    head_id = int(getattr(face_style, "head_id", 0) or _custom_int(parsed.custom.face_raw, "headId", default=0))
    slot = PreciseCardAssetSlot(
        group="head",
        slot_index=0,
        slot_name=tr("report.module.text_60c0c8849b"),
        item_id=head_id,
        tried_lists=[f"category 100 headId {head_id}"],
    )
    entry = _prefer_head_entry(index.find_category_entries(100, head_id), head_id)
    if entry is None:
        slot.status = "missing_chalist"
        slot.note = f"No category 100 head entry for headId {head_id}."
        return slot
    slot.list_name = entry.list_name
    slot.category_no = entry.category_no
    slot.name = entry.name
    slot.main_ab = entry.main_ab
    slot.main_data = entry.main_data
    slot.thumb_ab = entry.thumb_ab
    slot.thumb_tex = entry.thumb_tex
    slot.source_container = entry.source_container
    slot.texture_slots = _entry_texture_slots(entry)
    slot.texture_names = list(slot.texture_slots.values())
    if not entry.main_data:
        slot.status = "missing_main_data"
        slot.note = "Head ChaListData entry has no MainData."
        return slot
    if entry.main_data.lower() == "p_dummy":
        slot.status = "dummy"
        slot.note = "Head MainData is p_dummy; no base head mesh can be exported."
        return slot
    asset_group = index.find_asset_group(entry.list_name, entry.main_data, main_ab=entry.main_ab)
    if asset_group is None:
        return _mark_unindexed_resolved(slot, "Head MainData was not found in chara asset index; exporter will probe MainAB directly.")
    slot.asset_group = asset_group
    slot.status = "resolved"
    slot.note = f"Resolved head {asset_group.asset_count} assets, Mesh={asset_group.mesh_count}."
    return slot


def _resolve_base_body_slot(index: PreciseCharaIndex, parsed: ParsedCharacterIds) -> PreciseCardAssetSlot:
    main_data = "p_cm_body_00" if _is_male_card(parsed) else "p_cf_body_00"
    package_name = f"{main_data}.prefab"
    slot = PreciseCardAssetSlot(
        group="body",
        slot_index=0,
        slot_name="base body",
        item_id=0,
        list_name=package_name,
        main_ab=package_name,
        main_data=main_data,
        tried_lists=[package_name, main_data],
    )
    slot.texture_slots = (
        {"MainTex": "cm_body_00_t", "ColorMaskTex": "cm_body_00_mc"}
        if _is_male_card(parsed)
        else {"MainTex": "cf_body_00_t", "ColorMaskTex": "cf_body_00_mc"}
    )
    slot.texture_names = list(slot.texture_slots.values())
    asset_group = index.find_asset_group(slot.list_name, slot.main_data, main_ab=slot.main_ab)
    if asset_group is None:
        return _mark_unindexed_resolved(slot, f"Base body {main_data} was not found in chara asset index; exporter will probe MainAB directly.")
    slot.main_ab = "chara/oo_base.unity3d"
    slot.asset_group = asset_group
    slot.status = "resolved"
    slot.note = f"Resolved base body {asset_group.asset_count} assets, Mesh={asset_group.mesh_count}."
    return slot


def _is_male_card(parsed: ParsedCharacterIds) -> bool:
    hay = f"{getattr(parsed, 'profile_key', '')} {getattr(parsed, 'sex', '')} {getattr(parsed, 'gender', '')}".lower()
    return "male" in hay or "man" in hay or "cm_" in hay


def _hair_color_infos(parsed: ParsedCharacterIds, slot_index: int) -> List[ParsedColorInfo]:
    hair = getattr(getattr(parsed, "custom", None), "hair", None)
    raw_object = getattr(hair, "raw_object", None)
    if not isinstance(raw_object, dict):
        return []
    parts = raw_object.get("parts")
    if not isinstance(parts, (list, tuple)) or slot_index < 0 or slot_index >= len(parts):
        return []
    part = parts[slot_index]
    if not isinstance(part, dict):
        return []
    colors: List[ParsedColorInfo] = []
    for key in ("baseColor", "startColor", "endColor", "outlineColor"):
        color = _rgba_from_value(part.get(key))
        if color is not None:
            colors.append(ParsedColorInfo(base_color=color))
    return colors


def _rgba_from_value(value: Any) -> tuple[float, float, float, float] | None:
    if not isinstance(value, (list, tuple)) or len(value) < 3:
        return None
    try:
        values = [float(item) for item in list(value)[:4]]
    except Exception:
        return None
    while len(values) < 4:
        values.append(1.0)
    if any(item > 1.01 for item in values):
        values = [item / 255.0 for item in values]
    return tuple(max(0.0, min(1.0, item)) for item in values[:4])  # type: ignore[return-value]


def _resolve_slot(
    index: PreciseCharaIndex,
    *,
    group: str,
    slot_index: int,
    slot_name: str,
    item_id: int,
    candidates: Sequence[str],
) -> PreciseCardAssetSlot:
    slot = PreciseCardAssetSlot(
        group=group,
        slot_index=slot_index,
        slot_name=slot_name,
        item_id=int(item_id),
        tried_lists=list(candidates),
    )
    entry = index.find_first_entry(candidates, item_id)
    if entry is None:
        slot.status = "missing_chalist"
        slot.note = "No matching list_name + ID entry in characustom index."
        return slot
    slot.list_name = entry.list_name
    slot.category_no = entry.category_no
    slot.name = entry.name
    slot.main_ab = entry.main_ab
    slot.main_data = entry.main_data
    slot.thumb_ab = entry.thumb_ab
    slot.thumb_tex = entry.thumb_tex
    slot.source_container = entry.source_container
    slot.texture_slots = _entry_texture_slots(entry)
    slot.texture_names = list(slot.texture_slots.values())
    if not entry.main_data:
        slot.status = "missing_main_data"
        slot.note = "ChaListData entry has no MainData."
        return slot
    if entry.main_data.lower() == "p_dummy":
        slot.status = "dummy"
        slot.note = "MainData is p_dummy; this needs subPartsId/composite rules."
        return slot
    asset_group = index.find_asset_group(entry.list_name, entry.main_data, main_ab=entry.main_ab)
    if asset_group is None:
        return _mark_unindexed_resolved(slot, "MainData was not found in chara asset index; exporter will probe MainAB directly.")
    slot.asset_group = asset_group
    slot.status = "resolved"
    slot.note = f"Resolved {asset_group.asset_count} assets, Mesh={asset_group.mesh_count}."
    return slot


_COMPOSITE_TOP_RULES = {
    1: (
        "parts_sailor",
        (
            ("cpo_sailor_a", 200, "sailor A"),
            ("cpo_sailor_b", 201, "sailor B"),
            ("cpo_sailor_c", 202, "sailor C"),
        ),
    ),
    2: (
        "parts_jacket",
        (
            ("cpo_jacket_a", 210, "jacket A"),
            ("cpo_jacket_b", 211, "jacket B"),
            ("cpo_jacket_c", 212, "jacket C"),
        ),
    ),
}


def _resolve_composite_top_slots(
    index: PreciseCharaIndex,
    *,
    item_id: int,
    sub_part_ids: Sequence[int],
    parent_slot_name: str,
    color_infos: Sequence[ParsedColorInfo] = (),
) -> List[PreciseCardAssetSlot]:
    rule = _COMPOSITE_TOP_RULES.get(int(item_id))
    if not rule or not sub_part_ids:
        return []
    package_name, parts = rule
    out: list[PreciseCardAssetSlot] = []
    for sub_index, (list_prefix, category_no, label) in enumerate(parts):
        if sub_index >= len(sub_part_ids):
            continue
        sub_id = int(sub_part_ids[sub_index])
        out.append(_resolve_composite_part_slot(
            index,
            package_name=package_name,
            list_prefix=list_prefix,
            category_no=category_no,
            sub_index=sub_index,
            sub_id=sub_id,
            label=f"{parent_slot_name} / {label}",
            color_infos=color_infos,
        ))
    return out


def _resolve_composite_part_slot(
    index: PreciseCharaIndex,
    *,
    package_name: str,
    list_prefix: str,
    category_no: int,
    sub_index: int,
    sub_id: int,
    label: str,
    color_infos: Sequence[ParsedColorInfo] = (),
) -> PreciseCardAssetSlot:
    slot = PreciseCardAssetSlot(
        group="composite_clothes",
        slot_index=sub_index,
        slot_name=label,
        item_id=sub_id,
        tried_lists=[f"{list_prefix}_* category {category_no}"],
        color_infos=list(color_infos),
    )
    entries = index.find_category_entries(category_no, sub_id)
    entry = next((item for item in entries if _norm_key(item.list_name).startswith(_norm_key(list_prefix))), None)
    if entry is None:
        slot.status = "missing_chalist"
        slot.note = f"No category {category_no} composite entry for subPartsId {sub_id}."
        return slot
    slot.list_name = entry.list_name
    slot.category_no = entry.category_no
    slot.name = entry.name
    slot.main_ab = entry.main_ab
    slot.main_data = entry.main_data
    slot.thumb_ab = entry.thumb_ab
    slot.thumb_tex = entry.thumb_tex
    slot.source_container = entry.source_container
    slot.texture_slots = _entry_texture_slots(entry)
    slot.texture_names = list(slot.texture_slots.values())
    if not entry.main_data:
        slot.status = "missing_main_data"
        slot.note = "Composite ChaListData entry has no MainData."
        return slot
    if entry.main_data.lower() == "p_dummy":
        slot.status = "dummy"
        slot.note = "Composite MainData is p_dummy; this sub part is empty."
        return slot
    asset_group = index.find_nested_asset_group(package_name, entry.list_name, entry.main_data)
    if asset_group is None:
        return _mark_unindexed_resolved(slot, f"Composite MainData was not found in {package_name}/{entry.list_name}; exporter will probe MainAB directly.")
    slot.asset_group = asset_group
    slot.status = "resolved"
    slot.note = f"Resolved composite {asset_group.asset_count} assets, Mesh={asset_group.mesh_count}."
    return slot


def _resolve_accessory_slot(index: PreciseCharaIndex, accessory_slot: ParsedAccessorySlot) -> PreciseCardAssetSlot:
    slot = PreciseCardAssetSlot(
        group="accessory",
        slot_index=accessory_slot.slot_index,
        slot_name=f"type {accessory_slot.type_id} / parent {accessory_slot.parent_key or '-'}",
        item_id=accessory_slot.item_id,
        tried_lists=[f"category {accessory_slot.type_id}"],
        accessory_type_id=accessory_slot.type_id,
        parent_key=accessory_slot.parent_key,
        add_move_position=accessory_slot.add_move_position,
        add_move_rotation=accessory_slot.add_move_rotation,
        add_move_scale=accessory_slot.add_move_scale,
    )
    if accessory_slot.type_id == 120:
        slot.status = "dummy"
        slot.note = "Accessory slot is empty."
        return slot
    entries = index.find_category_entries(accessory_slot.type_id, accessory_slot.item_id)
    entry = _prefer_accessory_entry(entries, accessory_slot.type_id)
    if entry is None:
        slot.status = "missing_chalist"
        slot.note = (
            f"No accessory ChaListData entry for type={accessory_slot.type_id}, "
            f"id={accessory_slot.item_id}, parent={accessory_slot.parent_key or '-'}."
        )
        return slot
    slot.list_name = entry.list_name
    slot.category_no = entry.category_no
    slot.name = entry.name
    slot.main_ab = entry.main_ab
    slot.main_data = entry.main_data
    slot.thumb_ab = entry.thumb_ab
    slot.thumb_tex = entry.thumb_tex
    slot.source_container = entry.source_container
    slot.texture_slots = _entry_texture_slots(entry)
    slot.texture_names = list(slot.texture_slots.values())
    if not entry.main_data:
        slot.status = "missing_main_data"
        slot.note = "Accessory ChaListData entry has no MainData."
        return slot
    if entry.main_data.lower() == "p_dummy":
        slot.status = "dummy"
        slot.note = "Accessory MainData is p_dummy; this slot is empty."
        return slot
    asset_group = index.find_asset_group(entry.list_name, entry.main_data, main_ab=entry.main_ab)
    if asset_group is None:
        return _mark_unindexed_resolved(slot, "Accessory MainData was not found in chara asset index; exporter will probe MainAB directly.")
    slot.asset_group = asset_group
    slot.status = "resolved"
    slot.note = f"Resolved accessory {asset_group.asset_count} assets, Mesh={asset_group.mesh_count}."
    return slot


def _prefer_accessory_entry(entries: Sequence[PreciseIndexEntry], type_id: int) -> Optional[PreciseIndexEntry]:
    prefix = _ACCESSORY_TYPE_PREFIXES.get(int(type_id), "")
    if prefix:
        found = next((entry for entry in entries if _norm_key(entry.list_name).startswith(prefix)), None)
        if found is not None:
            return found
    return entries[0] if entries else None


def _mark_unindexed_resolved(slot: PreciseCardAssetSlot, note: str) -> PreciseCardAssetSlot:
    if slot.main_ab and slot.main_data and slot.main_data.lower() != "p_dummy":
        slot.status = "resolved"
        slot.note = note
    else:
        slot.status = "missing_assets"
        slot.note = note
    return slot


_ACCESSORY_TYPE_PREFIXES = {
    120: "ao_none",
    121: "ao_hair",
    122: "ao_head",
    123: "ao_face",
    124: "ao_neck",
    125: "ao_body",
    126: "ao_waist",
    127: "ao_leg",
    128: "ao_arm",
    129: "ao_hand",
    130: "ao_kokan",
}


def _custom_int(value, key: str, *, default: int = 0) -> int:
    if isinstance(value, dict):
        try:
            return int(value.get(key, default) or default)
        except (TypeError, ValueError):
            return int(default)
    return int(default)


def _prefer_head_entry(entries: Sequence[PreciseIndexEntry], head_id: int) -> Optional[PreciseIndexEntry]:
    found = next((entry for entry in entries if _norm_key(entry.list_name).startswith("bo_head")), None)
    if found is not None:
        return found
    return entries[0] if entries else None


def _entry_list_aliases(list_name: str, source_container: str = "") -> List[str]:
    raw = str(list_name or "")
    aliases = [raw]
    container_stem = Path(str(source_container or "")).stem
    if container_stem and raw.endswith(f"_{container_stem}"):
        aliases.append(raw[: -(len(container_stem) + 1)])
    parts = raw.rsplit("_", 1)
    if len(parts) == 2 and parts[1].isdigit():
        aliases.append(parts[0])
    out: list[str] = []
    seen: set[str] = set()
    for alias in aliases:
        key = _norm_key(alias)
        if key and key not in seen:
            out.append(alias)
            seen.add(key)
    return out


def _entry_texture_names(entry: PreciseIndexEntry) -> List[str]:
    return list(_entry_texture_slots(entry).values())


def _entry_texture_slots(entry: PreciseIndexEntry) -> Dict[str, str]:
    raw = dict(entry.raw_info or {})
    keys = (
        "MainTex",
        "MainTex02",
        "ColorMaskTex",
        "ColorMask02Tex",
        "OverBodyMask",
        "OverBraMask",
    )
    out: Dict[str, str] = {}
    seen: set[str] = set()
    for key in keys:
        value = str(raw.get(key) or "").strip()
        if not value or value == "0":
            continue
        norm = _norm_key(value)
        if norm and norm not in seen:
            out[key] = value
            seen.add(norm)
    return out


def precise_card_asset_report_to_json(report: PreciseCardAssetReport) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2)


def precise_card_asset_report_to_text(report: PreciseCardAssetReport) -> str:
    lines: list[str] = []
    lines.append("# Precise card asset hit report")
    lines.append("")
    lines.append(f"Card: {report.card_path}")
    lines.append(f"Game: {report.game_title} ({report.game})")
    lines.append(f"characustom index: {report.characustom_index_path}")
    lines.append(f"chara asset index: {report.chara_asset_index_path}")
    lines.append(
        f"Summary: resolved={report.resolved_count}, missing={report.missing_count}, "
        f"assets={report.asset_count}, meshes={report.mesh_count}"
    )
    lines.append("")
    lines.append(f"Hair IDs: {', '.join(str(v) for v in report.hair_ids) or 'none'}")
    lines.append(f"Clothes IDs: {', '.join(str(v) for v in report.clothes_ids) or 'none'}")
    if report.sub_part_ids:
        lines.append(f"subPartsId: {', '.join(str(v) for v in report.sub_part_ids)}")
    if report.accessory_ids:
        lines.append(f"Accessory IDs: {', '.join(str(v) for v in report.accessory_ids)}")
    if report.accessory_slots:
        lines.append("Accessory slots:")
        for slot in report.accessory_slots:
            lines.append(
                f"- slot {slot.slot_index}: type={slot.type_id}, id={slot.item_id}, parent={slot.parent_key or '-'}"
            )
    lines.append("")
    for slot in report.slots:
        lines.append(f"## {slot.group} / {slot.slot_name}")
        lines.append(f"- ID: {slot.item_id}")
        lines.append(f"- Status: {slot.status}")
        if slot.list_name:
            lines.append(f"- List: {slot.list_name}")
        if slot.name:
            lines.append(f"- Name: {slot.name}")
        if slot.main_ab:
            lines.append(f"- MainAB: {slot.main_ab}")
        if slot.main_data:
            lines.append(f"- MainData: {slot.main_data}")
        if slot.thumb_ab or slot.thumb_tex:
            lines.append(f"- Thumb: {slot.thumb_ab} / {slot.thumb_tex}")
        if slot.source_container:
            lines.append(f"- Source container: {slot.source_container}")
        if slot.asset_group:
            lines.append(f"- Asset package: {slot.asset_group.package_name}")
            lines.append(f"- Asset count: {slot.asset_group.asset_count}")
            lines.append(f"- Type counts: {_format_counts(slot.asset_group.type_counts)}")
            meshes = [asset for asset in slot.asset_group.assets if asset.type == "Mesh"][:8]
            if meshes:
                lines.append("- Mesh candidates:")
                for asset in meshes:
                    lines.append(f"  - {asset.name or '(unnamed)'} | path_id={asset.path_id} | size={asset.size}")
        if slot.note:
            lines.append(f"- Note: {slot.note}")
        if slot.tried_lists and not slot.list_name:
            lines.append(f"- Tried lists: {', '.join(slot.tried_lists)}")
        lines.append("")
    if report.warnings:
        lines.append("## Warnings")
        for warning in report.warnings[:80]:
            lines.append(f"- {warning}")
    return "\n".join(lines)


def save_precise_card_asset_report(report: PreciseCardAssetReport, target: str | Path) -> Path:
    path = Path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix.lower() == ".json":
        path.write_text(precise_card_asset_report_to_json(report), encoding="utf-8")
    else:
        path.write_text(precise_card_asset_report_to_text(report), encoding="utf-8")
    return path


def _coordinate_set(parsed: ParsedCharacterIds, coordinate_index: int, report: PreciseCardAssetReport):
    if not parsed.coordinate.sets:
        return None
    if coordinate_index < 0 or coordinate_index >= len(parsed.coordinate.sets):
        report.warnings.append(f"Coordinate index {coordinate_index} is out of range; using 0.")
        report.coordinate_index = 0
        coordinate_index = 0
    return parsed.coordinate.sets[coordinate_index]


def _slot_label(labels: Sequence[str], index: int, fallback: str) -> str:
    if 0 <= index < len(labels):
        return str(labels[index])
    return fallback


def _package_candidates(list_name: str, main_ab: str) -> List[str]:
    out: list[str] = []

    def add(value: str) -> None:
        key = _norm_key(value)
        if key and key not in out:
            out.append(key)

    add(list_name)
    raw = str(main_ab or "").replace("\\", "/").split("/")[-1]
    add(raw)
    if raw.lower().endswith(".unity3d"):
        raw = raw[:-8]
    if raw.lower().endswith(".prefab"):
        raw = raw[:-7]
    add(raw)
    return out


def _norm_key(value: str) -> str:
    return str(value or "").strip().lower()


def _format_counts(counts: Dict[str, int]) -> str:
    if not counts:
        return "none"
    return ", ".join(f"{key}={value}" for key, value in sorted(counts.items()))
