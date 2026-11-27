import hashlib
import io
import tempfile
import time
import unittest
import urllib.error
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from core.koi_loader.cloud_mirror import (
    CloudMirrorConfig,
    CloudMirrorEntry,
    CloudMirrorHttpClient,
    download_cloud_mirror_entry,
    get_cloud_member_status,
    request_cloud_mirror_candidate_ticket,
    resolve_cloud_mirror_guids,
    resolve_cloud_mirror_v2,
)


def _write_zipmod(path: Path, guid: str, name: str = "Cloud Test Mod", shaders: list[str] | None = None) -> None:
    shader_xml = ""
    if shaders:
        shader_xml = "<MaterialEditor>" + "".join(f'<Shader Name="{shader}" />' for shader in shaders) + "</MaterialEditor>"
    manifest = f"""<?xml version="1.0" encoding="utf-8"?>
<manifest schema-ver="1">
  <guid>{guid}</guid>
  <name>{name}</name>
  <version>1.0</version>
  <author>tester</author>
  {shader_xml}
</manifest>
""".encode("utf-8")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.xml", manifest)
        zf.writestr("abdata/test.unity3d", b"dummy")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class _Response:
    def __init__(self, data: bytes) -> None:
        self._data = data
        self._offset = 0

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read(self, size: int = -1) -> bytes:
        if size is None or size < 0:
            size = len(self._data) - self._offset
        chunk = self._data[self._offset:self._offset + size]
        self._offset += len(chunk)
        return chunk


class CloudMirrorTests(unittest.TestCase):
    def test_http_client_creates_three_connection_keep_alive_pool(self):
        with patch("core.koi_loader.cloud_mirror.urllib.request.getproxies", return_value={}):
            client = CloudMirrorHttpClient(max_connections=3)
        try:
            self.assertTrue(client.pooling_enabled)
            self.assertEqual(client.max_connections, 3)
        finally:
            client.close()
        self.assertFalse(client.pooling_enabled)

    def test_resolve_dedupes_invalid_guids_and_chunks_requests(self):
        calls = []

        def post_json(url, payload):
            calls.append((url, payload))
            return {
                "results": [
                    {
                        "guid": guid,
                        "status": "available",
                        "name": f"{guid}.zipmod",
                        "ticket": f"ticket:{guid}",
                    }
                    for guid in payload["guids"]
                ]
            }

        config = CloudMirrorConfig(endpoint="https://worker.example/api", enabled=True, max_guids_per_request=2)
        result = resolve_cloud_mirror_guids(
            ["com.test.one", "COM.TEST.ONE", "bad/guid", "com.test.two", "com.test.three"],
            config,
            post_json=post_json,
        )

        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][0], "https://worker.example/api/resolve")
        self.assertEqual(calls[0][1]["guids"], ["com.test.one", "com.test.two"])
        self.assertEqual(calls[1][1]["guids"], ["com.test.three"])
        self.assertEqual([entry.guid for entry in result.available], ["com.test.one", "com.test.two", "com.test.three"])
        self.assertEqual(result.errors, [])

    def test_resolve_disabled_config_returns_error_without_network(self):
        result = resolve_cloud_mirror_guids(["com.test.one"], CloudMirrorConfig(endpoint="", enabled=False))

        self.assertEqual(result.available, [])
        self.assertEqual(result.errors, ["云端补全未启用或 endpoint 未配置。"])

    def test_resolve_v2_sends_requirements_and_shaders(self):
        calls = []

        def post_json(url, payload):
            calls.append((url, payload))
            return {
                "results": [
                    {
                        "kind": "guid",
                        "guid": "com.test.mod",
                        "status": "available",
                        "match_confidence": "unique_guid",
                        "sha256": "a" * 64,
                        "ticket": "ticket-guid",
                    },
                    {
                        "kind": "shader",
                        "shader_name": "xukmi/EyeWPlusTess",
                        "status": "multi_candidate",
                        "candidates": [{"sha256": "b" * 64}, {"sha256": "c" * 64}],
                    },
                ]
            }

        config = CloudMirrorConfig(endpoint="https://worker.example", enabled=True)
        result = resolve_cloud_mirror_v2(
            [{"guid": "COM.TEST.MOD", "category": "414", "slot": "1919", "property_name": "noseId"}],
            ["xukmi/EyeWPlusTess"],
            config,
            post_json=post_json,
        )

        self.assertEqual(calls[0][0], "https://worker.example/resolve")
        self.assertEqual(calls[0][1]["api_version"], 2)
        self.assertEqual(calls[0][1]["requirements"][0]["guid"], "com.test.mod")
        self.assertEqual(calls[0][1]["shaders"], ["xukmi/EyeWPlusTess"])
        self.assertEqual(result.available[0].match_confidence, "unique_guid")
        self.assertEqual(result.by_shader()["xukmi/eyewplustess"].status, "multi_candidate")
        self.assertNotIn("ticket", result.by_shader()["xukmi/eyewplustess"].candidates[0])

    def test_candidate_ticket_is_requested_after_manual_selection(self):
        calls = []
        entry = CloudMirrorEntry(
            guid="com.test.mod",
            status="available",
            kind="guid",
            sha256="a" * 64,
            name="Candidate.zipmod",
        )

        def post_json(url, payload):
            calls.append((url, payload))
            return {
                "kind": "guid",
                "guid": "com.test.mod",
                "status": "available",
                "name": "Candidate.zipmod",
                "sha256": "a" * 64,
                "ticket": "ticket-selected",
                "download_url": "https://worker.example/download/ticket/ticket-selected",
            }

        request_cloud_mirror_candidate_ticket(
            entry,
            CloudMirrorConfig(endpoint="https://worker.example", enabled=True),
            post_json=post_json,
        )

        self.assertEqual(calls, [("https://worker.example/resolve/candidate", {"kind": "guid", "sha256": "a" * 64, "guid": "com.test.mod"})])
        self.assertEqual(entry.ticket, "ticket-selected")
        self.assertTrue(entry.available)

    def test_member_status_uses_member_status_route(self):
        calls = []

        def post_json(url, payload):
            calls.append((url, payload))
            return {"tier": "paid", "quota_bytes_day": 123}

        result = get_cloud_member_status(
            CloudMirrorConfig(endpoint="https://worker.example", token="opz_paid_test", device_hash="a" * 64),
            post_json=post_json,
        )

        self.assertEqual(result["tier"], "paid")
        self.assertEqual(calls, [("https://worker.example/member/status", {})])

    def test_download_verifies_sha256_and_manifest_guid(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            source = tmp / "source.zipmod"
            _write_zipmod(source, "com.test.mod")
            entry = CloudMirrorEntry(
                guid="com.test.mod",
                status="available",
                name="Test Mod.zipmod",
                sha256=_sha256(source),
                download_url="https://download.example/mod.zipmod",
            )

            def urlopen(request, timeout=30):
                return _Response(source.read_bytes())

            result = download_cloud_mirror_entry(
                entry,
                CloudMirrorConfig(enabled=True, timeout=5),
                tmp / "mods",
                urlopen=urlopen,
            )

            self.assertTrue(result.ok, result.error)
            self.assertTrue(Path(result.path).is_file())
            self.assertEqual(result.sha256, entry.sha256)

    def test_download_selected_candidate_requests_ticket_before_transfer(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            source = tmp / "source.zipmod"
            _write_zipmod(source, "com.test.mod")
            digest = _sha256(source)
            entry = CloudMirrorEntry(
                guid="com.test.mod",
                status="available",
                kind="guid",
                name="Candidate.zipmod",
                sha256=digest,
            )
            calls = []

            def post_json(url, payload):
                calls.append((url, payload))
                return {
                    "kind": "guid",
                    "guid": "com.test.mod",
                    "status": "available",
                    "name": "Candidate.zipmod",
                    "sha256": digest,
                    "ticket": "ticket-selected",
                    "download_url": "https://worker.example/download/ticket/ticket-selected",
                }

            def urlopen(request, timeout=30):
                self.assertEqual(request.full_url, "https://worker.example/download/ticket/ticket-selected")
                return _Response(source.read_bytes())

            result = download_cloud_mirror_entry(
                entry,
                CloudMirrorConfig(endpoint="https://worker.example", enabled=True, timeout=5),
                tmp / "mods",
                post_json=post_json,
                urlopen=urlopen,
            )

            self.assertTrue(result.ok, result.error)
            self.assertEqual(calls[0][0], "https://worker.example/resolve/candidate")
            self.assertEqual(calls[0][1]["sha256"], digest)
            self.assertEqual(entry.ticket, "ticket-selected")

    def test_download_refreshes_ticket_before_transfer_when_near_expiry(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            source = tmp / "source.zipmod"
            _write_zipmod(source, "com.test.refresh")
            digest = _sha256(source)
            entry = CloudMirrorEntry(
                guid="com.test.refresh",
                status="available",
                kind="guid",
                name="Refresh.zipmod",
                sha256=digest,
                ticket="ticket-old",
                download_url="https://worker.example/download/ticket/ticket-old",
                expires_at=time.time() + 10,
            )
            calls = []

            def post_json(url, payload):
                calls.append((url, payload))
                return {
                    "kind": "guid",
                    "guid": entry.guid,
                    "status": "available",
                    "name": entry.name,
                    "sha256": digest,
                    "ticket": "ticket-fresh",
                    "download_url": "https://worker.example/download/ticket/ticket-fresh",
                    "expires_at": time.time() + 300,
                }

            def urlopen(request, timeout=30):
                self.assertEqual(request.full_url, "https://worker.example/download/ticket/ticket-fresh")
                return _Response(source.read_bytes())

            result = download_cloud_mirror_entry(
                entry,
                CloudMirrorConfig(endpoint="https://worker.example", enabled=True, timeout=5),
                tmp / "mods",
                post_json=post_json,
                urlopen=urlopen,
            )

            self.assertTrue(result.ok, result.error)
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][0], "https://worker.example/resolve/candidate")
            self.assertEqual(entry.ticket, "ticket-fresh")

    def test_download_retries_once_with_fresh_ticket_after_ticket_expired_404(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            source = tmp / "source.zipmod"
            _write_zipmod(source, "com.test.retry")
            digest = _sha256(source)
            entry = CloudMirrorEntry(
                guid="com.test.retry",
                status="available",
                kind="guid",
                name="Retry.zipmod",
                sha256=digest,
                ticket="ticket-old",
                download_url="https://worker.example/download/ticket/ticket-old",
                expires_at=time.time() + 120,
            )
            post_calls = []
            download_urls = []

            def post_json(url, payload):
                post_calls.append((url, payload))
                return {
                    "kind": "guid",
                    "guid": entry.guid,
                    "status": "available",
                    "name": entry.name,
                    "sha256": digest,
                    "ticket": "ticket-fresh",
                    "download_url": "https://worker.example/download/ticket/ticket-fresh",
                    "expires_at": time.time() + 300,
                }

            def urlopen(request, timeout=30):
                download_urls.append(request.full_url)
                if len(download_urls) == 1:
                    raise urllib.error.HTTPError(
                        request.full_url,
                        404,
                        "Not Found",
                        {},
                        io.BytesIO(b'{"error":"ticket_expired"}'),
                    )
                return _Response(source.read_bytes())

            result = download_cloud_mirror_entry(
                entry,
                CloudMirrorConfig(endpoint="https://worker.example", enabled=True, timeout=5),
                tmp / "mods",
                post_json=post_json,
                urlopen=urlopen,
            )

            self.assertTrue(result.ok, result.error)
            self.assertEqual(
                download_urls,
                [
                    "https://worker.example/download/ticket/ticket-old",
                    "https://worker.example/download/ticket/ticket-fresh",
                ],
            )
            self.assertEqual(len(post_calls), 1)
            self.assertEqual(entry.ticket, "ticket-fresh")

    def test_download_does_not_retry_object_not_found_404(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            entry = CloudMirrorEntry(
                guid="com.test.missing",
                status="available",
                kind="guid",
                name="Missing.zipmod",
                sha256="a" * 64,
                ticket="ticket-current",
                download_url="https://worker.example/download/ticket/ticket-current",
                expires_at=time.time() + 120,
            )
            post_calls = []
            download_calls = []

            def post_json(url, payload):
                post_calls.append((url, payload))
                return {}

            def urlopen(request, timeout=30):
                download_calls.append(request.full_url)
                raise urllib.error.HTTPError(
                    request.full_url,
                    404,
                    "Not Found",
                    {},
                    io.BytesIO(b'{"error":"object_not_found"}'),
                )

            result = download_cloud_mirror_entry(
                entry,
                CloudMirrorConfig(endpoint="https://worker.example", enabled=True, timeout=5),
                tmp / "mods",
                post_json=post_json,
                urlopen=urlopen,
            )

            self.assertFalse(result.ok)
            self.assertIn("object_not_found", result.error)
            self.assertEqual(len(download_calls), 1)
            self.assertEqual(post_calls, [])

    def test_download_reports_byte_progress(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            source = tmp / "source.zipmod"
            _write_zipmod(source, "com.test.progress")
            source_bytes = source.read_bytes()
            entry = CloudMirrorEntry(
                guid="com.test.progress",
                status="available",
                name="Progress.zipmod",
                size=len(source_bytes),
                download_url="https://download.example/mod.zipmod",
            )
            progress = []

            def urlopen(request, timeout=30):
                return _Response(source_bytes)

            result = download_cloud_mirror_entry(
                entry,
                CloudMirrorConfig(enabled=True, timeout=5),
                tmp / "mods",
                urlopen=urlopen,
                progress_callback=lambda downloaded, total: progress.append((downloaded, total)),
            )

            self.assertTrue(result.ok, result.error)
            self.assertGreaterEqual(len(progress), 2)
            self.assertEqual(progress[0], (0, len(source_bytes)))
            self.assertEqual(progress[-1], (len(source_bytes), len(source_bytes)))

    def test_concurrent_same_name_downloads_reserve_distinct_destinations(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            source = tmp / "source.zipmod"
            _write_zipmod(source, "com.test.concurrent")
            source_bytes = source.read_bytes()
            digest = hashlib.sha256(source_bytes).hexdigest()
            entries = [
                CloudMirrorEntry(
                    guid="com.test.concurrent",
                    status="available",
                    name="Concurrent.zipmod",
                    sha256=digest,
                    download_url=f"https://download.example/mod-{index}.zipmod",
                )
                for index in range(2)
            ]

            def download(entry):
                return download_cloud_mirror_entry(
                    entry,
                    CloudMirrorConfig(enabled=True, timeout=5),
                    tmp / "mods",
                    urlopen=lambda request, timeout=30: _Response(source_bytes),
                )

            with ThreadPoolExecutor(max_workers=2) as executor:
                results = list(executor.map(download, entries))

            self.assertTrue(all(result.ok for result in results), [result.error for result in results])
            self.assertEqual(len({result.path for result in results}), 2)
            self.assertEqual(
                sorted(path.name for path in (tmp / "mods").glob("*.zipmod")),
                ["Concurrent (1).zipmod", "Concurrent.zipmod"],
            )

    def test_download_sends_token_only_to_endpoint_host(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            source = tmp / "source.zipmod"
            _write_zipmod(source, "com.test.mod")
            entry = CloudMirrorEntry(
                guid="com.test.mod",
                status="available",
                name="Test Mod.zipmod",
                download_url="https://worker.example/download/ticket/abc",
            )
            seen_headers = {}

            def urlopen(request, timeout=30):
                seen_headers.update(dict(request.header_items()))
                return _Response(source.read_bytes())

            result = download_cloud_mirror_entry(
                entry,
                CloudMirrorConfig(endpoint="https://worker.example", token="secret", device_hash="a" * 64, enabled=True, timeout=5),
                tmp / "mods",
                urlopen=urlopen,
            )

            self.assertTrue(result.ok, result.error)
            self.assertEqual(seen_headers.get("Authorization"), "Bearer secret")
            self.assertEqual(seen_headers.get("X-onion-device") or seen_headers.get("X-Onion-Device"), "a" * 64)

    def test_download_rejects_manifest_guid_mismatch(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            source = tmp / "source.zipmod"
            _write_zipmod(source, "com.test.actual")
            entry = CloudMirrorEntry(
                guid="com.test.expected",
                status="available",
                name="Mismatch.zipmod",
                download_url="https://download.example/mod.zipmod",
            )

            def urlopen(request, timeout=30):
                return _Response(source.read_bytes())

            result = download_cloud_mirror_entry(
                entry,
                CloudMirrorConfig(enabled=True, timeout=5),
                tmp / "mods",
                urlopen=urlopen,
            )

            self.assertFalse(result.ok)
            self.assertIn("manifest GUID 不匹配", result.error)
            self.assertEqual(list((tmp / "mods").glob("*.zipmod")), [])

    def test_download_rejects_shader_mismatch(self):
        with tempfile.TemporaryDirectory() as raw_tmp:
            tmp = Path(raw_tmp)
            source = tmp / "source.zipmod"
            _write_zipmod(source, "com.test.shader", shaders=["KKUTS"])
            entry = CloudMirrorEntry(
                guid="com.test.shader",
                kind="shader",
                shader_name="xukmi/EyeWPlusTess",
                expected_shader="xukmi/EyeWPlusTess",
                status="available",
                name="Shader.zipmod",
                download_url="https://download.example/mod.zipmod",
            )

            def urlopen(request, timeout=30):
                return _Response(source.read_bytes())

            result = download_cloud_mirror_entry(
                entry,
                CloudMirrorConfig(enabled=True, timeout=5),
                tmp / "mods",
                urlopen=urlopen,
            )

            self.assertFalse(result.ok)
            self.assertIn("manifest Shader 不匹配", result.error)


if __name__ == "__main__":
    unittest.main()
