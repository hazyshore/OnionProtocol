import csv
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from core.koi_loader import batch_tools
from core.koi_loader.scene_timeline import SceneTimelineInfo


class BatchTimelineIntegrationTests(unittest.TestCase):
    def test_scene_timeline_is_scanned_without_dependency_check_and_exported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            card_path = root / "scene.png"
            card_path.write_bytes(b"not-read-by-mocked-detector")
            detected = SimpleNamespace(
                card_type="scene",
                card_label="scene",
                marker="KStudio",
                is_card=True,
                is_png=True,
                file_size=card_path.stat().st_size,
                png_size=0,
                extra_size=1,
                sha256="",
                character_name="",
                nickname="",
                personality="",
                personality_id=None,
                personality_name="",
                version="1.0",
                product_no="",
                has_kkex=False,
                has_about=False,
            )
            timeline = SceneTimelineInfo(
                classification="animation",
                timeline_present=True,
                duration_seconds=65.2,
                duration_known=True,
                sfx_detected=True,
                classification_confidence="high",
            )
            with (
                patch.object(batch_tools, "detect_card", return_value=detected),
                patch.object(batch_tools, "inspect_scene_timeline", return_value=timeline) as inspect,
            ):
                report = batch_tools.build_batch_koi_report(
                    root,
                    check_dependencies=False,
                    max_files=None,
                )
            inspect.assert_called_once_with(card_path)
            self.assertEqual(report.scene_timeline_animation, 1)
            self.assertEqual(report.scene_sfx_cards, 1)
            self.assertEqual(report.items[0].scene_timeline_duration_seconds, 65.2)

            output = root / "report.csv"
            batch_tools.save_batch_report_csv(output, report)
            with output.open(encoding="utf-8-sig", newline="") as handle:
                row = next(csv.DictReader(handle))
            self.assertEqual(row["scene_timeline_classification"], "animation")
            self.assertEqual(row["scene_sfx_detected"], "True")


if __name__ == "__main__":
    unittest.main()
