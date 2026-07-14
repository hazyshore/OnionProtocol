import unittest

from core.koi_loader.zipmod_reader import parse_manifest_xml
from core.koi_mod_studio import ModListEntry, ModManifest, build_chalist_csv, build_manifest_xml
from core.koi_mod_studio.chalist import parse_chalist_csv
from core.koi_mod_studio.manifest import validate_manifest


class ModStudioManifestChaListTests(unittest.TestCase):
    def test_manifest_escapes_text_and_emits_explicit_migration_pair(self):
        manifest = ModManifest(
            guid="com.example.hat",
            name="Hat & <Ribbon>",
            author="A&B",
            version="1.2.0",
            description="safe <xml>",
            migration_guids=["com.example.oldhat"],
        )
        raw = build_manifest_xml(manifest)
        parsed = parse_manifest_xml(raw)
        self.assertEqual(parsed["guid"], manifest.guid)
        self.assertEqual(parsed["name"], manifest.name)
        self.assertEqual(parsed["migration_guids"], ["com.example.oldhat"])
        self.assertIn(b"&amp;", raw)

    def test_manifest_rejects_duplicate_or_self_migration(self):
        manifest = ModManifest(guid="com.example.mod", name="x", author="a", migration_guids=["com.example.mod"])
        self.assertTrue(validate_manifest(manifest))

    def test_legacy_guid_can_be_preserved_in_compatibility_mode(self):
        manifest = ModManifest(guid="[moonlight]legacy-mod-[2026.06.10]", name="Legacy", author="A", version="1.0")
        self.assertTrue(validate_manifest(manifest))
        self.assertEqual(validate_manifest(manifest, compatibility=True), [])
        parsed = parse_manifest_xml(build_manifest_xml(manifest, compatibility=True))
        self.assertEqual(parsed["guid"], manifest.guid)

    def test_compatibility_mode_still_rejects_empty_guid_and_invalid_xml_text(self):
        empty = ModManifest(guid="", name="Legacy", author="A")
        invalid = ModManifest(guid="legacy-guid", name="Bad\x01Name", author="A")
        self.assertTrue(validate_manifest(empty, compatibility=True))
        self.assertTrue(validate_manifest(invalid, compatibility=True))

    def test_legacy_list_fields_can_be_re_emitted_in_compatibility_mode(self):
        entry = ModListEntry("accessory_head", 0, "", "", "")
        with self.assertRaises(ValueError):
            build_chalist_csv(entry)
        raw = build_chalist_csv(entry, compatibility=True)
        self.assertIn(b"MainAB", raw)

    def test_accessory_chalist_roundtrip_preserves_required_fields(self):
        entry = ModListEntry(
            category="accessory_back" if False else "accessory_body",
            item_id=700001,
            name="Back Pack",
            main_ab="chara/onion/backpack.unity3d",
            main_data="p_backpack",
            thumb_ab="chara/onion/thumb.unity3d",
            thumb_tex="backpack_thumb",
        )
        raw = build_chalist_csv(entry)
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf125\r\n0\r\n0\r\n"))
        parsed = parse_chalist_csv(raw)
        self.assertEqual(parsed.category, "accessory_body")
        self.assertEqual(parsed.item_id, entry.item_id)
        self.assertEqual(parsed.main_ab, entry.main_ab)
        self.assertEqual(parsed.extra["Parent"], "a_n_back")

    def test_clothing_category_numbers_are_stable(self):
        expected = {"top": 105, "bottom": 106, "bra": 107, "shorts": 108, "gloves": 109, "pantyhose": 110, "socks": 111, "shoes": 112}
        for category, category_no in expected.items():
            entry = ModListEntry(category, 1, category, "chara/a.unity3d", "p_a")
            raw = build_chalist_csv(entry).decode("utf-8-sig")
            self.assertEqual(int(raw.splitlines()[0]), category_no)

    def test_real_style_padded_category_line_is_accepted(self):
        raw = (
            "105,,,,,,,,\r\n"
            "0,,,,,,,,\r\n"
            "Assets/Illusion/example.bytes,,,,\r\n"
            "ID,Kind,Possess,Name,MainManifest,MainAB,MainData,ThumbAB,ThumbTex\r\n"
            "5802436,5,2,Example,abdata,chara/example.unity3d,p_example,,\r\n"
        ).encode("utf-8")
        entry = parse_chalist_csv(raw)
        self.assertEqual(entry.category, "top")
        self.assertEqual(entry.main_data, "p_example")


if __name__ == "__main__":
    unittest.main()
