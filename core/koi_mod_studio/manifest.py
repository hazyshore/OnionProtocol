from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from .project import ModManifest


GUID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{4,127}$")
VERSION_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z_.+-]{0,63}$")
INVALID_XML_TEXT_RE = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F]")


def validate_manifest(
    manifest: ModManifest, *, compatibility: bool = False
) -> list[str]:
    errors: list[str] = []
    if not manifest.guid.strip():
        errors.append("GUID 不能为空。")
    for label, value in (
        ("GUID", manifest.guid),
        ("Mod 名称", manifest.name),
        ("作者", manifest.author),
        ("版本", manifest.version),
        ("描述", manifest.description),
        ("游戏", manifest.game),
        *(("迁移 GUID", item) for item in manifest.migration_guids),
    ):
        if INVALID_XML_TEXT_RE.search(value or ""):
            errors.append(f"{label} 包含 XML 不允许的控制字符。")
    if compatibility:
        return errors
    if not GUID_RE.fullmatch(manifest.guid):
        errors.append(
            "GUID 必须为 5-128 位字母、数字、点、下划线或连字符，且不能以符号开头。"
        )
    if not manifest.name.strip():
        errors.append("Mod 名称不能为空。")
    if not manifest.author.strip():
        errors.append("作者不能为空。")
    if not VERSION_RE.fullmatch(manifest.version):
        errors.append("版本格式无效。")
    primary = manifest.guid.casefold()
    seen: set[str] = set()
    for old_guid in manifest.migration_guids:
        normalized = old_guid.strip().casefold()
        if not GUID_RE.fullmatch(old_guid.strip()):
            errors.append(f"迁移 GUID 格式无效：{old_guid}")
        elif normalized == primary:
            errors.append("迁移 GUID 不能与当前 GUID 相同。")
        elif normalized in seen:
            errors.append(f"迁移 GUID 重复：{old_guid}")
        seen.add(normalized)
    return errors


def build_manifest_xml(manifest: ModManifest, *, compatibility: bool = False) -> bytes:
    errors = validate_manifest(manifest, compatibility=compatibility)
    if errors:
        raise ValueError("；".join(errors))
    root = ET.Element("manifest", {"schema-ver": "1"})
    for tag, value in (
        ("guid", manifest.guid),
        ("name", manifest.name),
        ("version", manifest.version),
        ("author", manifest.author),
        ("description", manifest.description),
        ("game", manifest.game),
    ):
        element = ET.SubElement(root, tag)
        element.text = value or ""
    if manifest.migration_guids:
        migrations = ET.SubElement(root, "migrationInfo")
        for old_guid in manifest.migration_guids:
            ET.SubElement(
                migrations,
                "migration",
                {
                    "guidOld": old_guid.strip(),
                    "guidNew": manifest.guid,
                    "migrationType": "GUID",
                },
            )
    ET.indent(root, space="  ")
    return (
        ET.tostring(
            root, encoding="utf-8", xml_declaration=True, short_empty_elements=True
        )
        + b"\n"
    )
