import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
EDITOR = ROOT / "tools" / "unity_mod_bridge" / "Assets" / "Editor"


def _code_without_literals(source: str) -> str:
    source = re.sub(r'@"(?:[^"]|"")*"', '""', source, flags=re.DOTALL)
    source = re.sub(r'"(?:\\.|[^"\\])*"', '""', source, flags=re.DOTALL)
    source = re.sub(r"//.*?$|/\*.*?\*/", "", source, flags=re.MULTILINE | re.DOTALL)
    return source


class ModStudioBridgeSourceTests(unittest.TestCase):
    def test_owned_unity_bridge_sources_are_shipped_and_lexically_balanced(self):
        expected = {
            "OnionModBuilder.cs",
            "OnionRebuildBridge.cs",
            "OnionMeshRebuilder.cs",
            "OnionGltfExporter.cs",
        }
        self.assertTrue(expected.issubset({item.name for item in EDITOR.glob("*.cs")}))
        for path in EDITOR.glob("*.cs"):
            code = _code_without_literals(path.read_text(encoding="utf-8"))
            self.assertEqual(code.count("{"), code.count("}"), path.name)
            self.assertNotIn("using var ", code, path.name)
            self.assertNotIn("Array.Empty", code, path.name)

    def test_gltf_export_contract_contains_skin_material_texture_and_sidecar(self):
        source = (EDITOR / "OnionGltfExporter.cs").read_text(encoding="utf-8")
        for token in (
            "POSITION",
            "NORMAL",
            "TANGENT",
            "TEXCOORD_0",
            "JOINTS_0",
            "WEIGHTS_0",
            "inverseBindMatrices",
            "baseColorTexture",
            "EncodeToPNG",
            ".onion.json",
            "GetBlendShapeFrameVertices",
        ):
            self.assertIn(token, source)
        self.assertIn("new Vector3(value.x,value.y,-value.z)", source)

    def test_old_and_new_prefab_apis_are_compile_guarded(self):
        source = (EDITOR / "OnionRebuildBridge.cs").read_text(encoding="utf-8")
        self.assertRegex(
            source,
            r"#if UNITY_2018_3_OR_NEWER\s+PrefabUtility\.SaveAsPrefabAsset",
        )
        self.assertIn("PrefabUtility.CreatePrefab", source)
        self.assertIn(
            "#if !UNITY_2017_3_OR_NEWER",
            (EDITOR / "OnionMeshRebuilder.cs").read_text(encoding="utf-8"),
        )

    def test_pyinstaller_spec_bundles_both_external_bridges(self):
        spec = (ROOT / "OnionProtocol.spec").read_text(encoding="utf-8")
        self.assertIn("tools/unity_mod_bridge", spec)
        self.assertIn("tools/blender_bridge", spec)


if __name__ == "__main__":
    unittest.main()
