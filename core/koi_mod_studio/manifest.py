from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from .project import ModManifest


GUID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{4,127}$")
VERSION_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z_.+-]{0,63}$")


def validate_manifest(manifest: ModManifest) -> list[str]:
    errors: list[str] = []
    if not GUID_RE.fullmatch(manifest.guid):
        errors.append("GUID 必须为 5-128 位字母、数字、点、下划线或连字符，且不能以符号开头。")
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


def build_manifest_xml(manifest: ModManifest) -> bytes:
    errors = validate_manifest(manifest)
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
                {"guidOld": old_guid.strip(), "guidNew": manifest.guid, "migrationType": "GUID"},
            )
    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="utf-8", xml_declaration=True, short_empty_elements=True) + b"\n"
