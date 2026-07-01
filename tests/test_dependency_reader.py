import unittest

from core.koi_loader.dependency_reader import _clean_guid, extract_zipmod_requirements_from_bytes


class DependencyReaderTests(unittest.TestCase):
    def test_clean_guid_preserves_author_bracket_guid(self):
        raw = "[moonlight]芙铃-GF2-Normal-[2026.06.10]"

        self.assertEqual(_clean_guid(raw), "[moonlight]芙铃-gf2-normal-[2026.06.10]")

    def test_clean_guid_strips_simple_outer_wrapper(self):
        self.assertEqual(_clean_guid("[com.example.mod]"), "com.example.mod")

    def test_modid_slot_extraction_preserves_author_brackets(self):
        blob = "prefix ModID\x00[moonlight]休息室-默认-[2025.08.20]\x00Slot suffix".encode("utf-8")

        requirements = extract_zipmod_requirements_from_bytes(blob)

        self.assertEqual([item.guid for item in requirements], ["[moonlight]休息室-默认-[2025.08.20]"])


if __name__ == "__main__":
    unittest.main()
