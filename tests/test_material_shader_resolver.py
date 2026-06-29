import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import msgpack

from core.koi_loader.material_shader_resolver import (
    MaterialShaderResolver,
    extract_material_shader_requirements_from_card,
    read_material_editor_shaders_from_zipmod,
)
from core.koi_loader.models import MaterialShaderRequirement, ZipmodInfo, ZipmodScanResult
from core.koi_loader.zipmod_reader import read_zipmod_manifest


def _write_shader_zipmod(path: Path, guid: str, shader_names: list[str]) -> ZipmodInfo:
    shader_xml = "\n".join(f'<Shader Name="{name}" AssetBundle="chara/{name}.unity3d" />' for name in shader_names)
    manifest = f"""<?xml version="1.0" encoding="utf-8"?>
<manifest schema-ver="1">
  <guid>{guid}</guid>
  <name>{path.stem}</name>
  <version>1.0</version>
  <author>Shader Author</author>
  <MaterialEditor>
    {shader_xml}
  </MaterialEditor>
</manifest>
"""
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("manifest.xml", manifest)
    return ZipmodInfo(
        guid=guid,
        name=path.stem,
        version="1.0",
        author="Shader Author",
        description="",
        game="kk",
        schema_ver="1",
        path=str(path),
        relative_path=path.name,
        file_name=path.name,
        file_size=path.stat().st_size,
        enabled=True,
        source_root=str(path.parent),
    )


class MaterialShaderResolverTests(unittest.TestCase):
    def test_extract_material_shader_requirements_from_card_plugin_data(self):
        packed = msgpack.packb(
            [
                {"ShaderName": "KKUTS", "MaterialName": "body"},
                {"ShaderName": "KKUTS", "MaterialName": "face"},
                {"ShaderName": "xukmi/EyeWPlusTess", "MaterialName": "eyeline"},
            ],
            use_bin_type=True,
        )
        fake_card = SimpleNamespace(
            blocks={
                "KKEx": SimpleNamespace(
                    data={
                        "com.deathweasel.bepinex.materialeditor": [
                            0,
                            {"MaterialShaderList": packed},
                        ]
                    }
                )
            }
        )

        with patch("core.koi_loader.material_shader_resolver.KoiCharacterData.load", return_value=fake_card):
            requirements = extract_material_shader_requirements_from_card(Path("card.png"))

        by_name = {item.shader_name: item for item in requirements}
        self.assertEqual(by_name["KKUTS"].material_count, 2)
        self.assertEqual(by_name["KKUTS"].sample_materials, ["body", "face"])
        self.assertEqual(by_name["xukmi/EyeWPlusTess"].material_count, 1)

    def test_read_material_editor_shaders_from_zipmod_manifest(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            path = tmp / "shader.zipmod"
            _write_shader_zipmod(path, "shader.guid", ["KKUTS", "xukmi/EyeWPlus"])

            self.assertEqual(read_material_editor_shaders_from_zipmod(path), {"KKUTS", "xukmi/EyeWPlus"})
            self.assertEqual(read_zipmod_manifest(path)["material_editor_shaders"], ["KKUTS", "xukmi/EyeWPlus"])

    def test_resolver_finds_shader_provider(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            info = _write_shader_zipmod(tmp / "shader.zipmod", "shader.guid", ["KKUTS"])
            scan = ZipmodScanResult(root=str(tmp), index={"shader.guid": info})

            result = MaterialShaderResolver().resolve(
                scan,
                MaterialShaderRequirement("KKUTS", material_count=3),
                source="repository",
                confirmed_status="available",
            )

            self.assertEqual(result.status, "available")
            self.assertEqual(result.mod_guid, "shader.guid")
            self.assertEqual(result.path, str(info.path))

    def test_large_index_without_shader_metadata_asks_for_rebuild_without_manifest_scan(self):
        infos = {}
        for index in range(81):
            path = Path(f"D:/mods/mod_{index}.zipmod")
            infos[f"mod.{index}"] = ZipmodInfo(
                guid=f"mod.{index}",
                name=f"Mod {index}",
                version="1.0",
                author="",
                description="",
                game="kk",
                schema_ver="1",
                path=str(path),
                relative_path=path.name,
                file_name=path.name,
                file_size=1,
                enabled=True,
                source_root="D:/mods",
            )
        scan = ZipmodScanResult(root="D:/mods", index=infos)

        with patch("core.koi_loader.material_shader_resolver.read_material_editor_shaders_from_zipmod", side_effect=AssertionError("should not scan manifests")):
            result = MaterialShaderResolver().resolve(
                scan,
                MaterialShaderRequirement("KKUTS"),
                source="game",
                confirmed_status="installed",
            )

        self.assertEqual(result.status, "not_found")
        self.assertIn("重建全局索引", result.diagnostic)


if __name__ == "__main__":
    unittest.main()
