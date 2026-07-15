from __future__ import annotations

import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from core.koi_mod_studio import (
    ModListEntry,
    TextureAssetRef,
    TextureOrigin,
    create_mod_project,
    decode_texture_preview,
    extract_bundle_texture_copy,
    index_bundle_textures,
    index_all_project_textures,
    index_project_textures,
)


class _Object:
    def __init__(self, type_name: str, path_id: int, data):
        self.type = types.SimpleNamespace(name=type_name)
        self.path_id = path_id
        self._data = data

    def read(self):
        return self._data


class TexturePreviewTests(unittest.TestCase):
    def test_local_rgba_preview_and_cache_invalidation(self):
        with tempfile.TemporaryDirectory() as raw:
            project = create_mod_project(Path(raw) / "project")
            source = project.root / "Textures" / "alpha.png"
            image = Image.new("RGBA", (8, 4), (255, 0, 0, 128))
            image.save(source)

            assets = index_project_textures(project)
            self.assertEqual(len(assets), 1)
            self.assertEqual(assets[0].dimensions, "8 × 4")
            first = decode_texture_preview(project, assets[0])
            second = decode_texture_preview(project, assets[0])
            self.assertTrue(first.ok)
            self.assertTrue(first.has_alpha)
            self.assertTrue(second.cached)

            Image.new("RGBA", (4, 4), (0, 255, 0, 255)).save(source)
            refreshed = index_project_textures(project)[0]
            third = decode_texture_preview(project, refreshed)
            self.assertTrue(third.ok)
            self.assertFalse(third.cached)
            self.assertFalse(third.has_alpha)

    def test_bundle_texture_is_read_only_and_can_extract_copy(self):
        with tempfile.TemporaryDirectory() as raw:
            project = create_mod_project(Path(raw) / "project")
            bundle = project.root / "Imported" / "sample.unity3d"
            bundle.write_bytes(b"bundle")
            texture_data = types.SimpleNamespace(
                m_Name="Diffuse",
                m_Width=16,
                m_Height=8,
                m_TextureFormat="DXT5",
                m_MipCount=4,
                image=Image.new("RGBA", (16, 8), (10, 20, 30, 100)),
            )
            environment = types.SimpleNamespace(
                objects=[_Object("Texture2D", 42, texture_data)]
            )
            unitypy = types.SimpleNamespace(load=lambda _raw: environment)
            with (
                patch.dict(sys.modules, {"UnityPy": unitypy}),
                patch(
                    "core.koi_mod_studio.texture_preview.analyze_imported_bundle",
                    side_effect=RuntimeError("not needed"),
                ),
            ):
                assets = index_bundle_textures(project, "Imported/sample.unity3d")
                self.assertEqual(len(assets), 1)
                self.assertTrue(assets[0].read_only)
                self.assertEqual(assets[0].origin, TextureOrigin.IMPORTED_BUNDLE)
                preview = decode_texture_preview(project, assets[0])
                self.assertTrue(preview.ok)
                relative = extract_bundle_texture_copy(project, assets[0])
            self.assertTrue((project.root / relative).is_file())
            self.assertEqual(bundle.read_bytes(), b"bundle")

    def test_missing_and_oversized_sources_return_errors(self):
        with tempfile.TemporaryDirectory() as raw:
            project = create_mod_project(Path(raw) / "project")
            missing = TextureAssetRef(
                resource_id="missing",
                origin=TextureOrigin.PROJECT_FILE,
                name="missing",
                source_path="Textures/missing.png",
            )
            result = decode_texture_preview(project, missing)
            self.assertFalse(result.ok)
            self.assertTrue(result.errors)

    def test_bundle_index_builds_renderer_material_texture_links(self):
        with tempfile.TemporaryDirectory() as raw:
            project = create_mod_project(Path(raw) / "project")
            bundle = project.root / "Imported" / "linked.unity3d"
            bundle.write_bytes(b"linked-bundle")
            texture_data = types.SimpleNamespace(
                m_Name="MainTex",
                m_Width=32,
                m_Height=16,
                m_TextureFormat="DXT5",
                m_MipCount=3,
                image=Image.new("RGBA", (32, 16), (1, 2, 3, 255)),
            )
            texture_pointer = types.SimpleNamespace(
                component=types.SimpleNamespace(path_id=42)
            )
            texture_environment = types.SimpleNamespace(m_Texture=texture_pointer)
            material_data = types.SimpleNamespace(
                m_Name="BodyMat",
                m_Shader=types.SimpleNamespace(
                    read=lambda: types.SimpleNamespace(m_Name="KK/Item")
                ),
                m_SavedProperties=types.SimpleNamespace(
                    m_TexEnvs=[("_MainTex", texture_environment)]
                ),
            )
            environment = types.SimpleNamespace(
                objects=[
                    _Object("Texture2D", 42, texture_data),
                    _Object("Material", 7, material_data),
                ]
            )
            analysis = types.SimpleNamespace(
                objects=[
                    types.SimpleNamespace(
                        path_id=7,
                        type_name="Material",
                        hierarchy_path="",
                        references=[],
                    ),
                    types.SimpleNamespace(
                        path_id=9,
                        type_name="SkinnedMeshRenderer",
                        hierarchy_path="hair/N_move/n_c",
                        references=[7],
                    ),
                ]
            )
            with (
                patch.dict(
                    sys.modules,
                    {"UnityPy": types.SimpleNamespace(load=lambda _raw: environment)},
                ),
                patch(
                    "core.koi_mod_studio.texture_preview.analyze_imported_bundle",
                    return_value=analysis,
                ),
            ):
                texture = index_bundle_textures(project, "Imported/linked.unity3d")[0]
            self.assertEqual(len(texture.links), 1)
            self.assertEqual(texture.links[0].renderer_path, "hair/N_move/n_c")
            self.assertEqual(texture.links[0].material_name, "BodyMat")
            self.assertEqual(texture.links[0].property_name, "_MainTex")
            self.assertEqual(texture.links[0].shader, "KK/Item")
            self.assertTrue(texture.source_sha256)

    def test_cancelled_preview_and_oversized_metadata_fail_safely(self):
        with tempfile.TemporaryDirectory() as raw:
            project = create_mod_project(Path(raw) / "project")
            source = project.root / "Textures" / "tiny.png"
            Image.new("RGBA", (1, 1), (0, 0, 0, 0)).save(source)
            texture = index_project_textures(project)[0]
            cancelled = threading.Event()
            cancelled.set()
            result = decode_texture_preview(project, texture, cancel_event=cancelled)
            self.assertFalse(result.ok)
            self.assertIn("取消", "".join(result.errors))

            oversized = types.SimpleNamespace(size=(20_000, 2), load=lambda: None)
            with patch(
                "core.koi_mod_studio.texture_preview._read_source_image",
                return_value=oversized,
            ):
                result = decode_texture_preview(project, texture)
            self.assertFalse(result.ok)
            self.assertIn("超过预览上限", "".join(result.errors))

    def test_safe_edit_chalist_bundle_is_included_in_texture_index(self):
        with tempfile.TemporaryDirectory() as raw:
            project = create_mod_project(Path(raw) / "project")
            project.list_entries = [
                ModListEntry("top", 1, "Top", "chara/top.unity3d", "p_top")
            ]
            bundle = project.root / "Imported" / "chara" / "top.unity3d"
            bundle.parent.mkdir(parents=True)
            bundle.write_bytes(b"bundle")
            texture_data = types.SimpleNamespace(
                m_Name="Top_MainTex",
                m_Width=8,
                m_Height=8,
                m_TextureFormat="DXT5",
                m_MipCount=1,
                image=Image.new("RGBA", (8, 8), (1, 2, 3, 255)),
            )
            environment = types.SimpleNamespace(
                objects=[_Object("Texture2D", 42, texture_data)]
            )
            with (
                patch.dict(
                    sys.modules,
                    {"UnityPy": types.SimpleNamespace(load=lambda _raw: environment)},
                ),
                patch(
                    "core.koi_mod_studio.texture_preview.analyze_imported_bundle",
                    side_effect=RuntimeError("not needed"),
                ),
            ):
                assets = index_all_project_textures(project)
            self.assertEqual(len(assets), 1)
            self.assertEqual(assets[0].bundle_path, "Imported/chara/top.unity3d")


if __name__ == "__main__":
    unittest.main()
