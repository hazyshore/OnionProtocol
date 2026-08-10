from __future__ import annotations

import hashlib
import json
from pathlib import Path

from tools import publish_mod_update_index as publisher


class _FakeCosClient:
    def __init__(self) -> None:
        self.uploads: list[dict[str, object]] = []
        self.heads: list[str] = []

    def upload_file(self, **kwargs):
        self.uploads.append(kwargs)
        return {"ETag": "fake"}

    def head_object(self, *, Bucket: str, Key: str):
        self.heads.append(Key)
        return {"ContentLength": 1}


def test_publish_uses_verified_file_upload_and_latest_pointer(tmp_path: Path, monkeypatch):
    for game in ("kk", "kks"):
        output = tmp_path / game
        output.mkdir()
        (output / f"{game}_catalog.json").write_text('{"complete":true}', encoding="utf-8")
        (output / f"{game}_catalog.json.gz").write_bytes(b"compressed-index")

    client = _FakeCosClient()
    monkeypatch.setattr(publisher, "_load_cos_client", lambda: client)
    monkeypatch.setenv("COS_BUCKET", "index-bucket")
    monkeypatch.setenv("COS_REGION", "ap-shanghai")
    monkeypatch.setenv("TENCENTCLOUD_SECRET_ID", "id")
    monkeypatch.setenv("TENCENTCLOUD_SECRET_KEY", "key")
    monkeypatch.setenv("COS_PREFIX", "mod-index")

    result = publisher.publish_index(tmp_path, release_id="test-release")

    assert len(client.uploads) == 5
    assert all("LocalFilePath" in item for item in client.uploads)
    assert all(item["PartSize"] == 16 and item["MAXThread"] == 4 for item in client.uploads)
    assert client.uploads[-1]["Key"] == "mod-index/latest.json"
    assert client.heads[-1] == "mod-index/latest.json"
    assert result["release_id"] == "test-release"

    pointer = json.loads((tmp_path / "latest.json").read_text(encoding="utf-8"))
    assert pointer["artifacts"]["kk_json"]["bytes"] == len('{"complete":true}')
    assert pointer["artifacts"]["kk_json"]["sha256"] == hashlib.sha256(b'{"complete":true}').hexdigest()
