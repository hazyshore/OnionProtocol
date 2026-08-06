from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Iterable, List, Dict


STUDIO_ITEM_LIST_MIN_COLUMNS = 16


def _is_studio_item_list_name(name: str) -> bool:
    normalized = str(name or "").replace("\\", "/").strip("/")
    lower = normalized.casefold()
    return (
        "/studio/info/" in f"/{lower}"
        and Path(lower).name.startswith("itemlist_")
        and lower.endswith(".csv")
    )


def _decode_studio_csv(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "cp932"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8-sig", errors="replace")


def studio_csv_issues(zf, names: Iterable[str]) -> List[Dict[str, object]]:
    """Return severe Studio ItemList CSV format issues for an open ZIP.

    The first row is intentionally treated as a decorative/header row, blank
    rows are ignored, and every non-empty data row must expose at least the 16
    columns accessed by the Studio loader.
    """
    issues: list[dict[str, object]] = []
    for name in names:
        if not _is_studio_item_list_name(name):
            continue
        try:
            text = _decode_studio_csv(zf.read(name))
            reader = csv.reader(io.StringIO(text, newline=""), strict=True)
            rows: list[tuple[int, list[str]]] = []
            for row in reader:
                rows.append((int(reader.line_num or len(rows) + 1), row))
        except Exception as exc:
            issues.append(
                {
                    "kind": "parse_error",
                    "path": str(name),
                    "line": 0,
                    "actual_columns": 0,
                    "expected_columns": STUDIO_ITEM_LIST_MIN_COLUMNS,
                    "bad_row_count": 0,
                    "details": f"{type(exc).__name__}: {exc}",
                }
            )
            continue

        if not rows:
            continue

        bad_rows = [
            (line, row)
            for line, row in rows[1:]
            if any(str(value or "").strip() for value in row)
            and len(row) < STUDIO_ITEM_LIST_MIN_COLUMNS
        ]
        if bad_rows:
            first_line, first_row = bad_rows[0]
            issues.append(
                {
                    "kind": "short_row",
                    "path": str(name),
                    "line": first_line,
                    "actual_columns": len(first_row),
                    "expected_columns": STUDIO_ITEM_LIST_MIN_COLUMNS,
                    "bad_row_count": len(bad_rows),
                    "details": "",
                }
            )
    return issues
