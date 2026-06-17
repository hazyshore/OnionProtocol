from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .personality import normalize_game_key

_SHARED_KEYS = {
    "Accessory_States",
    "KCOX",
    "KKABMPlugin.ABMData",
    "KK_PregnancyPlus",
    "KK_Profile",
    "KSOX",
    "Marco.SkinEffects",
    "MigrationHelper",
    "com.bepis.sideloader.universalautoresolver",
    "com.deathweasel.bepinex.clothingunlocker",
    "com.deathweasel.bepinex.dynamicboneeditor",
    "com.deathweasel.bepinex.eyecontrol",
    "com.deathweasel.bepinex.hairaccessorycustomizer",
    "com.deathweasel.bepinex.materialeditor",
    "com.deathweasel.bepinex.moreoutfits",
    "com.deathweasel.bepinex.pushup",
    "com.deathweasel.bepinex.uncensorselector",
    "com.snw.bepinex.breastphysicscontroller",
    "madevil.kk.ass",
    "madevil.kk.ca",
    "marco.authordata",
    "moreAccessories",
    "org.njaecha.plugins.assetimport",
    "org.njaecha.plugins.dbde",
    "org.njaecha.plugins.editfangs",
}

_KK_ONLY_KEYS = {
    "MaskRemover",
    "PluginListTool",
    "orange.spork.advikplugin",
    "picolet21.koikatsu.LewdCrest",
}

_KKS_ONLY_KEYS = {
    "org.njaecha.plugins.objimport",
}


def _normalize_key(key: Any) -> str:
    return str(key or "").strip()


def _sorted_unique(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if not item or item in seen:
            continue
        seen.add(item)
        out.append(item)
    return sorted(out, key=str.lower)


@dataclass
class PluginCompatibilityReport:
    source_game: str
    target_game: str
    source_keys: list[str] = field(default_factory=list)
    shared_keys: list[str] = field(default_factory=list)
    source_specific_keys: list[str] = field(default_factory=list)
    target_specific_keys: list[str] = field(default_factory=list)
    unknown_keys: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def has_plugins(self) -> bool:
        return bool(self.source_keys)

    @property
    def risk_count(self) -> int:
        return len(self.source_specific_keys) + len(self.unknown_keys)

    def to_text(self) -> str:
        lines = ["插件兼容："]
        lines.append(f"- 当前类型：{self.source_game.upper()}  ->  目标类型：{self.target_game.upper()}")
        if not self.source_keys:
            lines.append("- KKEx：未检测到可分析的插件键。")
            return "\n".join(lines)

        lines.append(f"- 识别到插件键：{len(self.source_keys)} 项")
        if self.shared_keys:
            lines.append(f"- 通用插件：{len(self.shared_keys)} 项")
            lines.append("  " + ", ".join(self.shared_keys))
        if self.source_specific_keys:
            lines.append(f"- 当前卡插件：{len(self.source_specific_keys)} 项")
            lines.append("  " + ", ".join(self.source_specific_keys))
        if self.target_specific_keys:
            lines.append(f"- 目标游戏插件：{len(self.target_specific_keys)} 项")
            lines.append("  " + ", ".join(self.target_specific_keys))
        if self.unknown_keys:
            lines.append(f"- 其他插件：{len(self.unknown_keys)} 项")
            lines.append("  " + ", ".join(self.unknown_keys))
        if self.notes:
            lines.append("- KKEx 数据：转换后保留。")
            for note in self.notes:
                lines.append(f"  - {note}")
        return "\n".join(lines)


def build_plugin_compatibility_report(card, target_game: str) -> PluginCompatibilityReport:
    source_game = normalize_game_key(header=getattr(card, "header", ""))
    target_game = str(target_game or "").strip().lower()
    if target_game in {"koikatsu", "koikatu"}:
        target_game = "kk"
    if target_game in {"sun", "sunshine", "koikatsu sunshine", "koikatu sunshine"}:
        target_game = "kks"
    if target_game not in {"kk", "kks"}:
        target_game = "kk"

    block = getattr(card, "blocks", {}).get("KKEx")
    data = block.data if block is not None else None
    if not isinstance(data, dict):
        return PluginCompatibilityReport(source_game=source_game, target_game=target_game, notes=["未找到可分析的 KKEx 字典。"])

    keys = _sorted_unique([_normalize_key(key) for key in data.keys()])
    shared = [key for key in keys if key in _SHARED_KEYS]
    source_specific_pool = _KK_ONLY_KEYS if source_game == "kk" else _KKS_ONLY_KEYS
    target_specific_pool = _KKS_ONLY_KEYS if target_game == "kks" else _KK_ONLY_KEYS

    source_specific = [key for key in keys if key in source_specific_pool and key not in shared]
    target_specific = [key for key in keys if key in target_specific_pool and key not in shared and key not in source_specific]
    unknown = [key for key in keys if key not in _SHARED_KEYS and key not in _KK_ONLY_KEYS and key not in _KKS_ONLY_KEYS]

    notes: list[str] = []
    for key in source_specific:
        if key == "PluginListTool":
            notes.append("PluginListTool：插件清单记录，转换后保留。")
        else:
            notes.append(f"{key}：原卡包含此插件数据，转换后保留。")
    for key in unknown:
        notes.append(f"{key}：原卡包含此插件数据，转换后保留。")

    return PluginCompatibilityReport(
        source_game=source_game,
        target_game=target_game,
        source_keys=keys,
        shared_keys=shared,
        source_specific_keys=source_specific,
        target_specific_keys=target_specific,
        unknown_keys=unknown,
        notes=notes,
    )
