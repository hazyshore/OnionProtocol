from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

from .models import MaterialShaderRequirement, ModRequirement
from .zipmod_cache import _connect, _path_key


MOD_CHECK_CARD_CACHE_VERSION = 1


@dataclass
class ModCheckCardCacheRecord:
    path: str
    path_key: str
    file_size: int
    mtime_ns: int
    file_type: str
    parser_version: int = MOD_CHECK_CARD_CACHE_VERSION
    requirements: list[ModRequirement] = field(default_factory=list)
    shader_requirements: list[MaterialShaderRequirement] = field(default_factory=list)
    updated_at: float = 0.0


def _ensure_schema(conn) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS mod_check_card_cache (
            path_key TEXT PRIMARY KEY,
            path TEXT NOT NULL,
            file_size INTEGER NOT NULL,
            mtime_ns INTEGER NOT NULL,
            file_type TEXT NOT NULL,
            parser_version INTEGER NOT NULL,
            requirements_json TEXT NOT NULL DEFAULT '[]',
            shaders_json TEXT NOT NULL DEFAULT '[]',
            updated_at REAL NOT NULL
        )
        """
    )


def _requirement_from_dict(raw: dict) -> ModRequirement:
    fields = {
        "guid",
        "source",
        "raw_key",
        "slot",
        "local_slot",
        "category",
        "property_name",
        "ext_id",
    }
    return ModRequirement(**{key: raw.get(key, "") for key in fields})


def _shader_from_dict(raw: dict) -> MaterialShaderRequirement:
    return MaterialShaderRequirement(
        shader_name=str(raw.get("shader_name", "") or ""),
        source=str(raw.get("source", "materialeditor") or "materialeditor"),
        material_count=int(raw.get("material_count", 0) or 0),
        sample_materials=list(raw.get("sample_materials") or []),
    )


def load_mod_check_card_cache_many(
    items: Iterable[tuple[str | Path, str]],
    *,
    cache_path: str | Path | None = None,
) -> dict[str, ModCheckCardCacheRecord]:
    cached: dict[str, ModCheckCardCacheRecord] = {}
    requested: dict[str, tuple[Path, str, object]] = {}
    for raw_path, raw_type in items:
        path = Path(raw_path)
        try:
            stat = path.stat()
        except OSError:
            continue
        requested[_path_key(path)] = (
            path,
            str(raw_type or "").strip().lower(),
            stat,
        )
    if not requested:
        return cached

    conn = _connect(cache_path)
    try:
        _ensure_schema(conn)
        rows = conn.execute(
            """
            SELECT path_key, path, file_size, mtime_ns, file_type, parser_version,
                   requirements_json, shaders_json, updated_at
            FROM mod_check_card_cache
            """
        ).fetchall()
        for row in rows:
            key = str(row[0] or "")
            request = requested.get(key)
            if request is None:
                continue
            _path, file_type, stat = request
            if (
                int(row[2]) != int(stat.st_size)
                or int(row[3]) != int(stat.st_mtime_ns)
                or str(row[4]) != file_type
                or int(row[5]) != MOD_CHECK_CARD_CACHE_VERSION
            ):
                continue
            try:
                requirements = [
                    _requirement_from_dict(item)
                    for item in json.loads(row[6] or "[]")
                ]
                shaders = [
                    _shader_from_dict(item)
                    for item in json.loads(row[7] or "[]")
                ]
            except (TypeError, ValueError, json.JSONDecodeError):
                continue
            cached[key] = ModCheckCardCacheRecord(
                path=str(row[1]),
                path_key=key,
                file_size=int(row[2]),
                mtime_ns=int(row[3]),
                file_type=str(row[4]),
                parser_version=int(row[5]),
                requirements=requirements,
                shader_requirements=shaders,
                updated_at=float(row[8]),
            )
    finally:
        conn.close()
    return cached


def write_mod_check_card_cache(
    records: Sequence[ModCheckCardCacheRecord],
    *,
    cache_path: str | Path | None = None,
) -> None:
    if not records:
        return
    conn = _connect(cache_path)
    try:
        _ensure_schema(conn)
        conn.executemany(
            """
            INSERT OR REPLACE INTO mod_check_card_cache(
                path_key, path, file_size, mtime_ns, file_type, parser_version,
                requirements_json, shaders_json, updated_at
            ) VALUES(?,?,?,?,?,?,?,?,?)
            """,
            [
                (
                    record.path_key,
                    record.path,
                    int(record.file_size),
                    int(record.mtime_ns),
                    record.file_type,
                    int(record.parser_version),
                    json.dumps(
                        [asdict(item) for item in record.requirements],
                        ensure_ascii=False,
                    ),
                    json.dumps(
                        [asdict(item) for item in record.shader_requirements],
                        ensure_ascii=False,
                    ),
                    float(record.updated_at or time.time()),
                )
                for record in records
            ],
        )
        conn.commit()
    finally:
        conn.close()
