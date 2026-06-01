from __future__ import annotations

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
        checks.append(MappingCheckItem("error", "Custom.hair 没有解析出发型部件 ID。"))
    else:
        checks.append(MappingCheckItem("ok", f"Custom.hair 发型 ID：{parsed.custom.hair.part_ids}"))

    if not parsed.coordinate.sets:
        checks.append(MappingCheckItem("error", "Coordinate 没有解析出坐标/服装数据。"))
    else:
        first = parsed.coordinate.sets[0]
        if not first.clothes_part_ids:
            checks.append(MappingCheckItem("error", "Coordinate[0] 没有解析出 9 个服装部件 ID。"))
        else:
            checks.append(MappingCheckItem("ok", f"Coordinate[0] 服装 ID：{first.clothes_part_ids}"))
        if first.sub_part_ids:
            checks.append(MappingCheckItem("ok", f"Coordinate[0] subPartsId：{first.sub_part_ids}"))
        else:
            checks.append(MappingCheckItem("warning", "Coordinate[0] 未识别 subPartsId，复合服装 p_dummy 可能无法继续细分。"))

    if not resources.hair:
        checks.append(MappingCheckItem("error", "没有生成发型资源映射结果。"))
    else:
        resolved_hair = [item for item in resources.hair if item.status in {"resolved", "dummy"}]
        if resolved_hair:
            checks.append(MappingCheckItem("ok", f"发型映射命中 {len(resolved_hair)}/{len(resources.hair)} 项。"))
        else:
            checks.append(MappingCheckItem("error", "发型 ID 未能在 ChaListData 中命中任何 MainAB/MainData。"))

    if not resources.clothes:
        checks.append(MappingCheckItem("error", "没有生成服装资源映射结果。"))
    else:
        resolved_clothes = [item for item in resources.clothes if item.status in {"resolved", "dummy"}]
        if resolved_clothes:
            checks.append(MappingCheckItem("ok", f"服装/鞋袜映射命中 {len(resolved_clothes)}/{len(resources.clothes)} 项。"))
        else:
            checks.append(MappingCheckItem("error", "服装/鞋袜 ID 未能在 ChaListData 中命中任何 MainAB/MainData。"))

    dummy = [item for item in resources.hair + resources.clothes if item.status == "dummy"]
    if dummy:
        checks.append(MappingCheckItem("warning", f"发现 {len(dummy)} 个 p_dummy 复合条目，需要后续结合 subPartsId 或复合服装规则。"))

    missing = [item for item in resources.hair + resources.clothes if item.status == "missing"]
    if missing:
        checks.append(MappingCheckItem("warning", f"仍有 {len(missing)} 个 ID 未命中，优先检查 ChaListData 是否完整或 slot → list 映射是否正确。"))

    for warning in (parsed.warnings + resources.warnings)[:12]:
        checks.append(MappingCheckItem("warning", str(warning)))

    return checks


def precise_mapping_verification_to_json(report: PreciseMappingVerificationReport) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2)


def precise_mapping_verification_to_text(report: PreciseMappingVerificationReport) -> str:
    lines: list[str] = []
    lines.append("# 角色卡真实 ID / ChaListData 映射验证报告")
    lines.append("")
    lines.append("本报告只验证底层链路，不打开 AssetBundle、不导出 Mesh、不启动 3D 预览。")
    lines.append("")
    lines.append(f"状态：{'通过' if report.ok else '需要修正'}")
    lines.append(f"角色卡：{report.card_path}")
    lines.append(f"ChaListData：{report.list_source}")
    lines.append(f"游戏类型：{report.resources.game_title} ({report.game})")
    lines.append("")
    lines.append("## 核心检查")
    for item in report.checks:
        mark = {"ok": "✅", "warning": "⚠️", "error": "❌"}.get(item.level, "•")
        lines.append(f"- {mark} {item.message}")
    lines.append("")
    lines.append("## Custom / Hair")
    lines.append(f"- hair part IDs：{report.parsed.custom.hair.part_ids or '未识别'}")
    lines.append(f"- Custom chunks：{report.parsed.custom.chunk_count}")
    if report.parsed.custom.hair.warnings:
        for warning in report.parsed.custom.hair.warnings:
            lines.append(f"- 警告：{warning}")
    lines.append("")
    lines.append("## Coordinate[0]")
    if report.parsed.coordinate.sets:
        coord = report.parsed.coordinate.sets[0]
        lines.append(f"- clothes part IDs：{coord.clothes_part_ids or '未识别'}")
        lines.append(f"- subPartsId：{coord.sub_part_ids or '未识别'}")
        lines.append(f"- accessory IDs：{coord.accessory_ids or '未识别'}")
    else:
        lines.append("- 未解析到 Coordinate 坐标集。")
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
