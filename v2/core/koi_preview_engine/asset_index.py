from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable


@dataclass(frozen=True)
class CharaAssetInfo:
    path_id: int
    name: str = ""
    type: str = ""
    type_id: str = ""
    container: str = ""
    package_name: str = ""
    main_data_hint: str = ""
    prefab_name: str = ""
    source: str = ""
    size: int = 0


@dataclass
class CharaAssetIndex:
    source_path: Path
    by_path_id: dict[int, CharaAssetInfo] = field(default_factory=dict)

    def get(self, path_id: int | str | None) -> CharaAssetInfo | None:
        key = _safe_int(path_id)
        return self.by_path_id.get(key) if key else None

    def search_by_name(self, name: str, *, type_name: str = "", limit: int = 20) -> list[CharaAssetInfo]:
        needle = _norm(name)
        if not needle:
            return []
        out: list[CharaAssetInfo] = []
        for item in self.by_path_id.values():
            if type_name and item.type != type_name:
                continue
            hay = " ".join([item.name, item.container, item.package_name, item.main_data_hint, item.prefab_name])
            if needle in _norm(hay):
                out.append(item)
                if limit and len(out) >= limit:
                    break
        return out


def load_chara_asset_index(path: str | Path) -> CharaAssetIndex:
    source = Path(path)
    if not source.exists():
        return CharaAssetIndex(source_path=source)
    if source.suffix.lower() == ".json":
        return _load_json_index(source)
    if source.suffix.lower() == ".xml":
        return _load_xml_index(source)
    return CharaAssetIndex(source_path=source)


def describe_asset(asset: CharaAssetInfo | None) -> str:
    if asset is None:
        return "(unresolved)"
    chunks = [f"{asset.type or 'Asset'}", asset.name or str(asset.path_id)]
    details = [asset.package_name, asset.main_data_hint, asset.prefab_name]
    detail_text = " / ".join(item for item in details if item)
    if detail_text:
        chunks.append(detail_text)
    return " | ".join(chunks)


def _load_json_index(path: Path) -> CharaAssetIndex:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return CharaAssetIndex(source_path=path)
    rows: list[dict[str, Any]] = []
    packages = data.get("packages") if isinstance(data, dict) else None
    if isinstance(packages, dict):
        for package in packages.values():
            if not isinstance(package, dict):
                continue
            rows.extend(item for item in package.get("assets") or [] if isinstance(item, dict))
    elif isinstance(data, list):
        rows = [item for item in data if isinstance(item, dict)]
    return CharaAssetIndex(source_path=path, by_path_id=_rows_to_map(rows))


def _load_xml_index(path: Path) -> CharaAssetIndex:
    rows: list[dict[str, Any]] = []
    try:
        for _, elem in ET.iterparse(path, events=("end",)):
            if elem.tag != "Asset":
                continue
            type_node = elem.find("Type")
            rows.append(
                {
                    "path_id": elem.findtext("PathID") or "",
                    "name": elem.findtext("Name") or "",
                    "type": (type_node.text or "").strip() if type_node is not None else "",
                    "type_id": type_node.get("id", "") if type_node is not None else "",
                    "container": elem.findtext("Container") or "",
                    "source": elem.findtext("Source") or "",
                    "size": elem.findtext("Size") or "",
                }
            )
            elem.clear()
    except Exception:
        rows = []
    return CharaAssetIndex(source_path=path, by_path_id=_rows_to_map(rows))


def _rows_to_map(rows: Iterable[dict[str, Any]]) -> dict[int, CharaAssetInfo]:
    out: dict[int, CharaAssetInfo] = {}
    for row in rows:
        path_id = _safe_int(row.get("path_id") or row.get("PathID"))
        if not path_id:
            continue
        out[path_id] = CharaAssetInfo(
            path_id=path_id,
            name=str(row.get("name") or row.get("Name") or ""),
            type=str(row.get("type") or row.get("Type") or ""),
            type_id=str(row.get("type_id") or row.get("TypeID") or ""),
            container=str(row.get("container") or row.get("Container") or ""),
            package_name=str(row.get("package_name") or ""),
            main_data_hint=str(row.get("main_data_hint") or ""),
            prefab_name=str(row.get("prefab_name") or ""),
            source=str(row.get("source") or row.get("Source") or ""),
            size=_safe_int(row.get("size") or row.get("Size")),
        )
    return out


def _safe_int(value: Any) -> int:
    try:
        return int(str(value or "").strip())
    except Exception:
        return 0


def _norm(value: str) -> str:
    return "".join(ch.lower() for ch in str(value or "") if ch.isalnum())
