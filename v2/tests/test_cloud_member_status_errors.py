import io
import unittest
import urllib.error
from unittest.mock import patch

from app.i18n import configure_i18n
from core.koi_loader.cloud_mirror import (
    CloudMemberStatusError,
    CloudMirrorConfig,
    get_cloud_member_status,
)
from ui.pages.settings_page import _cloud_member_status_error_text


class CloudMemberStatusErrorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        configure_i18n("zh-CN")

    def test_connection_refused_is_retried_and_marked_as_network_not_key(self):
        calls = []

        def post_json(url, payload):
            calls.append((url, payload))
            raise urllib.error.URLError(ConnectionRefusedError(10061, "actively refused"))

        with patch("core.koi_loader.cloud_mirror.time.sleep"):
            with self.assertRaises(CloudMemberStatusError) as raised:
                get_cloud_member_status(
                    CloudMirrorConfig(endpoint="https://worker.example", token="opz_paid_test"),
                    post_json=post_json,
                )

        self.assertEqual(len(calls), 3)
        self.assertEqual(raised.exception.category, "connection_refused")
        self.assertEqual(raised.exception.attempts, 3)
        message = _cloud_member_status_error_text(raised.exception)
        self.assertIn("不代表 Key 失效", message)
        self.assertIn("10061", message)

    def test_unauthorized_is_not_retried(self):
        calls = []

        def post_json(url, payload):
            calls.append((url, payload))
            raise urllib.error.HTTPError(url, 401, "Unauthorized", {}, io.BytesIO(b'{"error":"unauthorized"}'))

        with patch("core.koi_loader.cloud_mirror.time.sleep"):
            with self.assertRaises(CloudMemberStatusError) as raised:
                get_cloud_member_status(
                    CloudMirrorConfig(endpoint="https://worker.example", token="bad-key"),
                    post_json=post_json,
                )

        self.assertEqual(len(calls), 1)
        self.assertEqual(raised.exception.category, "invalid_key")
        self.assertIn("会员 Key 未被识别", _cloud_member_status_error_text(raised.exception))

    def test_server_error_is_retried(self):
        calls = []

        def post_json(url, payload):
            calls.append((url, payload))
            raise urllib.error.HTTPError(url, 503, "Unavailable", {}, io.BytesIO(b""))

        with patch("core.koi_loader.cloud_mirror.time.sleep"):
            with self.assertRaises(CloudMemberStatusError) as raised:
                get_cloud_member_status(
                    CloudMirrorConfig(endpoint="https://worker.example", token="opz_paid_test"),
                    post_json=post_json,
                )

        self.assertEqual(len(calls), 3)
        self.assertEqual(raised.exception.category, "server")


if __name__ == "__main__":
    unittest.main()
