import json
import tempfile
import unittest
from pathlib import Path

from ui.rich_text import resolve_rich_text, resolve_segment_style, segments_to_plain_text, segments_to_safe_html
from ui.themes import load_theme


class RichTextTests(unittest.TestCase):
    def test_resolves_segments_roles_effects_and_escapes_html(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rich.json"
            path.write_text(
                json.dumps({
                    "name": "Rich",
                    "colors": {"accent_alt": "#44aaff", "text_strong": "#ffffff"},
                    "rich_text_roles": {
                        "plain": {"color": "text_strong", "font_weight": "weight_title"},
                        "em": {"color": "accent_alt", "effect": "neon"},
                    },
                    "text_effects": {
                        "neon": {
                            "fill": "accent_alt",
                            "glow": {"color": "accent_alt", "radius": 20, "layers": 3, "alpha": 2},
                            "animation": {"type": "glitch", "intensity": 9, "speed": 2},
                        }
                    },
                    "rich_text": {
                        "page.demo.title": [
                            {"text": "<RE>", "role": "plain"},
                            {"text": "异世界", "role": "em"},
                        ]
                    },
                }),
                encoding="utf-8",
            )
            theme = load_theme(path, tmp)

        segments = resolve_rich_text(theme, "page.demo.title", "fallback")
        self.assertEqual(segments_to_plain_text(segments), "<RE>异世界")
        html = segments_to_safe_html(segments, theme)
        self.assertIn("&lt;RE&gt;", html)
        self.assertNotIn("<RE>", html)
        style = resolve_segment_style(theme, segments[1])
        self.assertEqual(style["color"], "#44aaff")
        self.assertEqual(style["effect_config"]["glow"]["alpha"], 1.0)
        self.assertEqual(style["effect_config"]["animation"]["intensity"], 0.35)

    def test_missing_key_falls_back_to_plain_segment(self):
        theme = load_theme("builtin:mahiro_rust_pastel", Path(__file__).resolve().parents[1])
        segments = resolve_rich_text(theme, "missing.key", "普通标题")
        self.assertEqual(segments, [{"text": "普通标题"}])


if __name__ == "__main__":
    unittest.main()
