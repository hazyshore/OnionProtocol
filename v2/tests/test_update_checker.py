import json
import unittest

from core.update_checker import (
    UPDATE_STATUS_AVAILABLE,
    UPDATE_STATUS_ERROR,
    UPDATE_STATUS_UNCONFIGURED,
    UPDATE_STATUS_UP_TO_DATE,
    check_for_updates,
    compare_versions,
    load_update_manifest,
    normalize_update_check_config,
)


class _FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read(self, _limit=-1):
        return json.dumps(self.payload).encode("utf-8")


class UpdateCheckerTests(unittest.TestCase):
    def test_semver_number_comparison_does_not_sort_as_text(self):
        self.assertEqual(compare_versions("2.0.10-alpha", "2.0.9-alpha"), 1)
        self.assertEqual(compare_versions("2.0.8-alpha", "2.0.8 Alpha"), 0)
        self.assertEqual(compare_versions("2.0.8-beta", "2.0.8-alpha"), 1)
        self.assertEqual(compare_versions("2.0.8", "2.0.8-rc1"), 1)

    def test_manifest_can_be_single_channel(self):
        manifest = load_update_manifest(
            {
                "version": "2.0.9-alpha",
                "display_version": "2.0.9 Alpha",
                "notes": ["修复路径检测", "优化关于页"],
                "download_url": "https://example.com/setup.exe",
            },
            "alpha",
        )

        self.assertEqual(manifest.version, "2.0.9-alpha")
        self.assertEqual(manifest.shown_version, "2.0.9 Alpha")
        self.assertEqual(manifest.notes[0], "修复路径检测")
        self.assertEqual(manifest.action_url, "https://example.com/setup.exe")

    def test_manifest_can_select_channel_payload(self):
        manifest = load_update_manifest(
            {
                "page_url": "https://example.com/releases",
                "channels": {
                    "stable": {"version": "2.0.8"},
                    "alpha": {
                        "version": "2.1.0-alpha",
                        "release_date": "2026-06-20",
                    },
                },
            },
            "alpha",
        )

        self.assertEqual(manifest.version, "2.1.0-alpha")
        self.assertEqual(manifest.page_url, "https://example.com/releases")
        self.assertEqual(manifest.release_date, "2026-06-20")

    def test_default_config_uses_builtin_manifest_url(self):
        config = normalize_update_check_config({})

        self.assertIn("latest-alpha.json", config["manifest_url"])

    def test_check_reports_unconfigured_for_channel_without_default_source(self):
        result = check_for_updates(normalize_update_check_config({"channel": "custom"}), current_version="2.0.8-alpha")

        self.assertEqual(result.status, UPDATE_STATUS_UNCONFIGURED)

    def test_normalize_config_accepts_string_boolean(self):
        config = normalize_update_check_config({"enabled": "false"})

        self.assertFalse(config["enabled"])

    def test_check_reports_available_update(self):
        def fake_urlopen(request, timeout=8):
            self.assertEqual(request.full_url, "https://example.com/latest-alpha.json")
            self.assertGreaterEqual(timeout, 1)
            return _FakeResponse({"version": "2.0.9-alpha"})

        result = check_for_updates(
            {
                "enabled": True,
                "channel": "alpha",
                "manifest_url": "https://example.com/latest-alpha.json",
            },
            current_version="2.0.8-alpha",
            urlopen=fake_urlopen,
        )

        self.assertEqual(result.status, UPDATE_STATUS_AVAILABLE)
        self.assertEqual(result.manifest.version, "2.0.9-alpha")

    def test_builtin_source_falls_back_to_github_when_primary_fails(self):
        seen_urls = []

        def fake_urlopen(request, timeout=8):
            seen_urls.append(request.full_url)
            if "oss-cn-beijing" in request.full_url:
                raise OSError("primary unavailable")
            return _FakeResponse({"version": "2.0.9-alpha"})

        result = check_for_updates(
            {"enabled": True, "channel": "alpha"},
            current_version="2.0.8-alpha",
            urlopen=fake_urlopen,
        )

        self.assertEqual(result.status, UPDATE_STATUS_AVAILABLE)
        self.assertEqual(len(seen_urls), 2)
        self.assertIn("oss-cn-beijing", seen_urls[0])
        self.assertIn("raw.githubusercontent.com", seen_urls[1])
        self.assertEqual(result.checked_url, seen_urls[1])

    def test_old_github_builtin_config_migrates_to_oss_primary(self):
        config = normalize_update_check_config(
            {
                "enabled": True,
                "channel": "alpha",
                "manifest_url": "https://raw.githubusercontent.com/hazyshore/OnionProtocol/main/updates/latest-alpha.json",
            }
        )

        self.assertIn("oss-cn-beijing", config["manifest_url"])
        self.assertTrue(config["use_builtin_fallbacks"])

    def test_custom_source_does_not_use_builtin_fallback(self):
        seen_urls = []

        def fake_urlopen(request, timeout=8):
            seen_urls.append(request.full_url)
            raise OSError("custom unavailable")

        result = check_for_updates(
            {
                "enabled": True,
                "channel": "alpha",
                "manifest_url": "https://example.com/latest-alpha.json",
            },
            current_version="2.0.8-alpha",
            urlopen=fake_urlopen,
        )

        self.assertEqual(result.status, UPDATE_STATUS_ERROR)
        self.assertEqual(seen_urls, ["https://example.com/latest-alpha.json"])

    def test_check_reports_up_to_date(self):
        def fake_urlopen(_request, timeout=8):
            return _FakeResponse({"version": "2.0.8-alpha"})

        result = check_for_updates(
            {
                "enabled": True,
                "channel": "alpha",
                "manifest_url": "https://example.com/latest-alpha.json",
            },
            current_version="2.0.8-alpha",
            urlopen=fake_urlopen,
        )

        self.assertEqual(result.status, UPDATE_STATUS_UP_TO_DATE)


if __name__ == "__main__":
    unittest.main()
