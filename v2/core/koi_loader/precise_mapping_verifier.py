from __future__ import annotations


from app.i18n import tr
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import List

from .base_asset_resolver import (
    CharacterResourceResolveReport,
    character_resource_report_to_text,
    resolve_character_card_resources,
)
from .custom_coordinate_parser import ParsedCharacterIds, parse_character_card_ids


@dataclass
class MappingCheckItem:
    level: str
    message: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class PreciseMappingVerificationReport:
    """Core-only verification report for the real ID mapping pipeline.

    This deliberately stops at character-card IDs and ChaListData mapping.  It
    does not open AssetBundles, export Meshes, or start a 3D viewer.  Use it as
    the first gate before any preview work.
    """

    card_path: str
    list_source: str
    game: str
    parsed: ParsedCharacterIds
    resources: CharacterResourceResolveReport
    checks: List[MappingCheckItem] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not any(item.level == "error" for item in self.checks)

    @property
    def warning_count(self) -> int:
        return sum(1 for item in self.checks if item.level == "warning")

    @property
    def error_count(self) -> int:
        return sum(1 for item in self.checks if item.level == "error")

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "warning_count": self.warning_count,
            "error_count": self.error_count,
            "card_path": self.card_path,
            "list_source": self.list_source,
            "game": self.game,
            "parsed": self.parsed.to_dict(),
            "resources": self.resources.to_dict(),
            "checks": [item.to_dict() for item in self.checks],
        }


def verify_precise_mapping(
    card_path: str | Path,
    list_source: str | Path,
    *,
    game: str = "auto",
    coordinate_index: int = 0,
    max_files: int = 0,
) -> PreciseMappingVerificationReport:
    parsed = parse_character_card_ids(card_path, game=game)
    resources = resolve_character_card_resources(
        card_path,
        list_source,
        game=game,
        coordinate_index=coordinate_index,
        max_files=max_files,
    )
    checks = _build_checks(parsed, resources)
    return PreciseMappingVerificationReport(
        card_path=str(card_path),
        list_source=str(list_source),
        game=resources.game,
        parsed=parsed,
        resources=resources,
        checks=checks,
    )


def _build_checks(parsed: ParsedCharacterIds, resources: CharacterResourceResolveReport) -> List[MappingCheckItem]:
    checks: list[MappingCheckItem] = []

    if not parsed.custom.hair.part_ids:
        checks.append(MappingCheckItem("error", tr("report.build_checks.text_0a9f4e67fc")))
    else:
        checks.append(MappingCheckItem("ok", tr("report.build_checks.text_a69927a59f", value1=parsed.custom.hair.part_ids)))

    if not parsed.coordinate.sets:
        checks.append(MappingCheckItem("error", tr("report.build_checks.text_2370ae6500")))
    else:
        first = parsed.coordinate.sets[0]
        if not first.clothes_part_ids:
            checks.append(MappingCheckItem("error", tr("report.build_checks.text_6f5f073d4e")))
        else:
            checks.append(MappingCheckItem("ok", tr("report.build_checks.text_f818b6f41f", value1=first.clothes_part_ids)))
        if first.sub_part_ids:
            checks.append(MappingCheckItem("ok", f"Coordinate[0] subPartsId：{first.sub_part_ids}"))
        else:
            checks.append(MappingCheckItem("warning", tr("report.build_checks.text_97a1d04a1b")))

    if not resources.hair:
        checks.append(MappingCheckItem("error", tr("report.build_checks.text_44ab1d71a1")))
    else:
        resolved_hair = [item for item in resources.hair if item.status in {"resolved", "dummy"}]
        if resolved_hair:
            checks.append(MappingCheckItem("ok", tr("report.build_checks.text_f84bd12152", value1=len(resolved_hair), value2=len(resources.hair))))
        else:
            checks.append(MappingCheckItem("error", tr("report.build_checks.text_f20e690124")))

    if not resources.clothes:
        checks.append(MappingCheckItem("error", tr("report.build_checks.text_63a2adf66c")))
    else:
        resolved_clothes = [item for item in resources.clothes if item.status in {"resolved", "dummy"}]
        if resolved_clothes:
            checks.append(MappingCheckItem("ok", tr("report.build_checks.text_4219fe19e3", value1=len(resolved_clothes), value2=len(resources.clothes))))
        else:
            checks.append(MappingCheckItem("error", tr("report.build_checks.text_6e51a6793f")))

    dummy = [item for item in resources.hair + resources.clothes if item.status == "dummy"]
    if dummy:
        checks.append(MappingCheckItem("warning", tr("report.build_checks.text_5542064656", value1=len(dummy))))

    missing = [item for item in resources.hair + resources.clothes if item.status == "missing"]
    if missing:
        checks.append(MappingCheckItem("warning", tr("report.build_checks.text_ef97d57ff4", value1=len(missing))))

    for warning in (parsed.warnings + resources.warnings)[:12]:
        checks.append(MappingCheckItem("warning", str(warning)))

    return checks


def precise_mapping_verification_to_json(report: PreciseMappingVerificationReport) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2)


def precise_mapping_verification_to_text(report: PreciseMappingVerificationReport) -> str:
    lines: list[str] = []
    lines.append(tr("report.precise_mapping_verification_to_text.text_f9b98a3e6b"))
    lines.append("")
    lines.append(tr("report.precise_mapping_verification_to_text.text_f2355b7a91"))
    lines.append("")
    lines.append(tr("report.precise_mapping_verification_to_text.text_2bf0d2b2db", value1=tr("report.precise_mapping_verification_to_text.text_dcc4233255") if report.ok else tr("report.precise_mapping_verification_to_text.text_9c74a5aec6")))
    lines.append(tr("report.character_preview_assembly_report_to_text.text_4a814c192b", value1=report.card_path))
    lines.append(f"ChaListData：{report.list_source}")
    lines.append(tr("report.character_preview_assembly_report_to_text.text_3b2a54b6b3", value1=report.resources.game_title, value2=report.game))
    lines.append("")
    lines.append(tr("report.precise_mapping_verification_to_text.text_6e55a8cb13"))
    for item in report.checks:
        mark = {"ok": "✅", "warning": "⚠️", "error": "❌"}.get(item.level, "•")
        lines.append(f"- {mark} {item.message}")
    lines.append("")
    lines.append("## Custom / Hair")
    lines.append(f"- hair part IDs：{report.parsed.custom.hair.part_ids or tr("report.module.text_face982a4a")}")
    lines.append(f"- Custom chunks：{report.parsed.custom.chunk_count}")
    if report.parsed.custom.hair.warnings:
        for warning in report.parsed.custom.hair.warnings:
            lines.append(tr("report.precise_asset_export_report_to_text.text_546cdaa73e", value1=warning))
    lines.append("")
    lines.append("## Coordinate[0]")
    if report.parsed.coordinate.sets:
        coord = report.parsed.coordinate.sets[0]
        lines.append(f"- clothes part IDs：{coord.clothes_part_ids or tr("report.module.text_face982a4a")}")
        lines.append(f"- subPartsId：{coord.sub_part_ids or tr("report.module.text_face982a4a")}")
        lines.append(f"- accessory IDs：{coord.accessory_ids or tr("report.module.text_face982a4a")}")
    else:
        lines.append(tr("report.precise_mapping_verification_to_text.text_7edda628cb"))
    lines.append("")
    lines.append("## ID → MainAB / MainData")
    lines.append(character_resource_report_to_text(report.resources))
    return "\n".join(lines)


def save_precise_mapping_verification_report(report: PreciseMappingVerificationReport, target: str | Path) -> None:
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.suffix.lower() == ".json":
        target.write_text(precise_mapping_verification_to_json(report), encoding="utf-8")
    else:
        target.write_text(precise_mapping_verification_to_text(report), encoding="utf-8")
