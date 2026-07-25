from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path
import zipfile
import xml.etree.ElementTree as ET

import msgpack

from app.i18n import tr

from .character_data import KoiCharacterData
from .models import MaterialShaderRequirement, MaterialShaderResolution, ZipmodInfo, ZipmodScanResult

MATERIAL_EDITOR_PLUGIN_GUID = "com.deathweasel.bepinex.materialeditor"


def _norm(value: object) -> str:
    return str(value or "").strip().lower()


def _path_key(value: object) -> str:
    return str(value or "").replace("\\", "/").rstrip("/").lower()


def _plugin_payload(value):
    if isinstance(value, dict):
        return value
    if isinstance(value, (list, tuple)) and len(value) >= 2 and isinstance(value[1], dict):
        return value[1]
    return {}


def _unpack_msgpack(value):
    if not isinstance(value, (bytes, bytearray)):
        return []
    try:
        data = msgpack.unpackb(value, raw=False, strict_map_key=False)
    except Exception:
        return []
    return data if isinstance(data, list) else []


def extract_material_shader_requirements_from_kkex_data(
    data,
) -> list[MaterialShaderRequirement]:
    if not isinstance(data, dict):
        return []
    payload = _plugin_payload(data.get(MATERIAL_EDITOR_PLUGIN_GUID))
    material_shader_list = payload.get("MaterialShaderList") if isinstance(payload, dict) else None
    records = _unpack_msgpack(material_shader_list)
    counts: Counter[str] = Counter()
    samples: dict[str, list[str]] = defaultdict(list)
    canonical: dict[str, str] = {}
    for record in records:
        if not isinstance(record, dict):
            continue
        shader_name = str(record.get("ShaderName") or "").strip()
        if not shader_name:
            continue
        key = _norm(shader_name)
        canonical.setdefault(key, shader_name)
        counts[key] += 1
        material_name = str(record.get("MaterialName") or "").strip()
        if material_name and material_name not in samples[key] and len(samples[key]) < 6:
            samples[key].append(material_name)
    return [
        MaterialShaderRequirement(
            shader_name=canonical[key],
            material_count=int(counts[key]),
            sample_materials=list(samples.get(key) or []),
        )
        for key in sorted(canonical)
    ]


def extract_material_shader_requirements_from_card(path: str | Path) -> list[MaterialShaderRequirement]:
    try:
        card = KoiCharacterData.load(Path(path))
    except Exception:
        return []
    kkex = getattr(card, "blocks", {}).get("KKEx")
    return extract_material_shader_requirements_from_kkex_data(
        getattr(kkex, "data", None)
    )


def read_material_editor_shaders_from_zipmod(path: str | Path) -> set[str]:
    try:
        with zipfile.ZipFile(Path(path), "r") as zf:
            manifest_name = next((name for name in zf.namelist() if name.lower().endswith("manifest.xml")), "")
            if not manifest_name:
                return set()
            root = ET.fromstring(zf.read(manifest_name))
    except Exception:
        return set()
    names: set[str] = set()
    for elem in root.iter():
        tag = str(elem.tag).split("}")[-1].lower()
        if tag != "shader":
            continue
        for key, value in elem.attrib.items():
            if str(key).lower() == "name" and str(value or "").strip():
                names.add(str(value).strip())
    return names


class MaterialShaderResolver:
    def __init__(self) -> None:
        self._shader_cache: dict[str, set[str]] = {}

    def resolve(
        self,
        scan: ZipmodScanResult | None,
        req: MaterialShaderRequirement,
        *,
        source: str,
        confirmed_status: str,
    ) -> MaterialShaderResolution:
        shader_key = _norm(getattr(req, "shader_name", ""))
        if not shader_key or scan is None:
            return MaterialShaderResolution(
                shader_name=str(getattr(req, "shader_name", "") or ""),
                status="not_found",
                source="none",
                diagnostic_code="index_unavailable",
                diagnostic=tr("modrepo.shader.index_unavailable"),
            )
        infos = self._infos(scan)
        if len(infos) > 80 and not any(getattr(info, "material_editor_shaders", None) for info in infos):
            return MaterialShaderResolution(
                shader_name=req.shader_name,
                status="not_found",
                source="none",
                diagnostic_code="index_metadata_missing",
                diagnostic=tr("modrepo.shader.index_metadata_missing"),
            )
        candidates = self._candidates_from_infos(infos, shader_key, allow_manifest_fallback=len(infos) <= 80)
        if not candidates:
            return MaterialShaderResolution(
                shader_name=req.shader_name,
                status="not_found",
                source="none",
                diagnostic_code="not_found",
                diagnostic=tr("modrepo.shader.not_found"),
            )
        info = candidates[0]
        return MaterialShaderResolution(
            shader_name=req.shader_name,
            status=confirmed_status,
            source=source,
            mod_guid=str(getattr(info, "guid", "") or ""),
            mod_name=str(getattr(info, "name", "") or getattr(info, "file_name", "") or ""),
            relative_path=str(getattr(info, "relative_path", "") or ""),
            path=str(getattr(info, "path", "") or ""),
            candidate_count=len(candidates),
            diagnostic_code="found",
            diagnostic=tr("modrepo.shader.found", shader=req.shader_name),
        )

    def _infos(self, scan: ZipmodScanResult) -> list[ZipmodInfo]:
        seen_paths: set[str] = set()
        result: list[ZipmodInfo] = []
        infos = [*list((getattr(scan, "index", {}) or {}).values()), *list(getattr(scan, "duplicates", []) or [])]
        for info in infos:
            path = str(getattr(info, "path", "") or "").strip()
            if not path:
                continue
            key = _path_key(path)
            if key in seen_paths:
                continue
            seen_paths.add(key)
            result.append(info)
        return result

    def _candidates_from_infos(self, infos: list[ZipmodInfo], shader_key: str, *, allow_manifest_fallback: bool) -> list[ZipmodInfo]:
        result: list[ZipmodInfo] = []
        for info in infos:
            indexed = list(getattr(info, "material_editor_shaders", []) or [])
            if indexed:
                shaders = set(indexed)
            elif allow_manifest_fallback:
                shaders = self._shaders_for(str(getattr(info, "path", "") or ""))
            else:
                shaders = set()
            if shader_key in {_norm(item) for item in shaders}:
                result.append(info)
        return result

    def _shaders_for(self, path: str) -> set[str]:
        if not path:
            return set()
        key = _path_key(path)
        if key not in self._shader_cache:
            self._shader_cache[key] = read_material_editor_shaders_from_zipmod(path)
        return self._shader_cache[key]
