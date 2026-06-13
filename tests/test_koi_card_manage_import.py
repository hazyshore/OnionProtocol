import tempfile
import unittest
from pathlib import Path

from ui.pages.koi_card_manage_action_import_share import _infer_card_gender


class _ImportProbe:
    koi_paths = {}


class KoiCardManageImportTests(unittest.TestCase):
    def test_unknown_character_gender_defaults_to_female(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            card = Path(raw_tmp) / "neutral_character.png"
            card.write_bytes(b"not a real png")

            self.assertEqual(_infer_card_gender(_ImportProbe(), card, "kk"), "female")


if __name__ == "__main__":
    unittest.main()
