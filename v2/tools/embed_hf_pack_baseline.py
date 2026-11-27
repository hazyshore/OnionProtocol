from __future__ import annotations

import base64
import gzip
import json
import textwrap
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "HF包.json"
TARGET = ROOT / "core" / "koi_loader" / "hf_pack_baseline_embedded.py"


def main() -> None:
    data = SOURCE.read_text(encoding="utf-8")
    obj = json.loads(data)
    encoded = base64.b64encode(gzip.compress(data.encode("utf-8"), compresslevel=9)).decode("ascii")
    lines = [
        "# Auto-generated from HF包.json.",
        "from __future__ import annotations",
        "",
        "import base64",
        "import gzip",
        "",
        f"BUILTIN_HF_PACK_BASELINE_NAME = {str(obj.get('name') or 'HF包')!r}",
        f"BUILTIN_HF_PACK_BASELINE_VERSION = {str(obj.get('version') or '')!r}",
        f"BUILTIN_HF_PACK_BASELINE_SCHEMA = {str(obj.get('schema') or '')!r}",
        f"BUILTIN_HF_PACK_BASELINE_SOURCE = {SOURCE.name!r}",
        "",
        '_BUILTIN_HF_PACK_BASELINE_GZ_B64 = """',
    ]
    lines.extend(textwrap.wrap(encoded, 96))
    lines.extend(
        [
            '"""',
            "",
            "def load_builtin_hf_pack_baseline_text() -> str:",
            '    compressed = base64.b64decode(_BUILTIN_HF_PACK_BASELINE_GZ_B64.encode("ascii"))',
            '    return gzip.decompress(compressed).decode("utf-8")',
            "",
        ]
    )
    TARGET.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
