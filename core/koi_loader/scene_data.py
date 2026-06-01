from __future__ import annotations

import json
import struct
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .dependency_reader import extract_requirements_from_bytes, filter_zipmod_requirements
from .models import DependencyCheckResult, DependencyResolution, ModRequirement, ZipmodInfo
from .png_reader import read_png_payload
from .zipmod_cache import load_global_zipmod_scan, lookup_zipmod_hit, lookup_zipmod_info, scan_zipmods_result_cached

try:
    import msgpack  # type: ignore
    HAS_MSGPACK = True
except Exception:  # pragma: no cover - optional runtime dependency
    msgpack = None  # type: ignore
    HAS_MSGPACK = False


_SCENE_VERSION_CHARS = set("0123456789.")
_CHAR_MARKERS = (b"KoiKatuCharaSun", b"KoiKatuCharaSP", b"KoiKatuCharaS", b"KoiKatuChara")
_BRACKET_PREFIX = "【".encode("utf-8")
_BRACKET_SUFFIX = "】".encode("utf-8")


@dataclass
class SceneHeaderInfo:
    version: str = ""
    object_count: int = -1
    first_object_key: int = 0
    first_object_type: int = -1
    first_object_type_label: str = ""
    header_size: int = 0
    parse_error: str = ""


@dataclass
class EmbeddedSceneCharacter:
    index: int
    offset: int
    end_offset: int
    product_no: int
    header: str
    version: str
    face_image_size: int
    block_names: List[str] = field(default_factory=list)
    lastname: str = ""
    firstname: str = ""
    nickname: str = ""
    required_mod_count: int = 0
    required_mod_guids: List[str] = field(default_factory=list)
    parse_error: str = ""

    @property
    def display_name(self) -> str:
        name = " ".join(part for part in (self.lastname, self.firstname) if part).strip()
        return name or self.nickname or f"内嵌角色 {self.index + 1}"


@dataclass
class KoiSceneInfo:
    path: str
    file_name: str
    is_png: bool
    is_scene: bool
    file_size: int = 0
    png_size: int = 0
    extra_size: int = 0
    version: str = ""
    object_count: int = -1
    first_object_type: int = -1
    first_object_type_label: str = ""
    game_hint: str = ""
    embedded_character_count: int = 0
    required_mod_count: int = 0
    object_type_counts: Dict[str, int] = field(default_factory=dict)
    dependency_source_counts: Dict[str, int] = field(default_factory=dict)
    required_mod_guids: List[str] = field(default_factory=list)
    embedded_characters: List[EmbeddedSceneCharacter] = field(default_factory=list)
    analysis_notes: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    parser: str = "OnionKoiLoader.Scene"


OBJECT_TYPE_LABELS = {
    0: "Character / 角色",
    1: "Item / 物件",
    2: "Light / 灯光",
    3: "Folder / 文件夹",
    4: "Route / 路径",
    5: "Camera / 相机",
    7: "Text / 文本",
}

DEPENDENCY_SOURCE_LABELS = {
    "clothes_modid": "ModID / Slot 记录",
    "scene_extra": "场景附加数据扫描",
    "scene_extra:utf16": "场景 UTF-16 文本扫描",
    "scene_embedded_kkex": "内嵌角色 KKEx",
}


def _read_7bit_string(data: bytes, pos: int = 0) -> Tuple[str, int]:
    length = 0
    shift = 0
    start = pos
    for _ in range(5):
        if pos >= len(data):
            raise ValueError("字符串长度读取越界")
        b = data[pos]
        pos += 1
        length |= (b & 0x7F) << shift
        if not (b & 0x80):
            break
        shift += 7
    else:
        raise ValueError("字符串长度 VarInt 异常")
    if length < 0 or length > 32 or pos + length > len(data):
        raise ValueError(f"场景版本字符串长度异常：{length}")
    raw = data[pos:pos + length]
    pos += length
    text = raw.decode("utf-8", errors="replace")
    return text, pos


def _read_i32(data: bytes, pos: int) -> Tuple[int, int]:
    if pos + 4 > len(data):
        raise ValueError("int32 越界")
    return struct.unpack_from("<i", data, pos)[0], pos + 4


def _read_i64(data: bytes, pos: int) -> Tuple[int, int]:
    if pos + 8 > len(data):
        raise ValueError("int64 越界")
    return struct.unpack_from("<q", data, pos)[0], pos + 8


def _read_len_i32(data: bytes, pos: int, label: str) -> Tuple[bytes, int]:
    length, pos = _read_i32(data, pos)
    if length < 0 or pos + length > len(data):
        raise ValueError(f"{label} 长度异常：{length}")
    return data[pos:pos + length], pos + length


def _read_len_i64(data: bytes, pos: int, label: str) -> Tuple[bytes, int]:
    length, pos = _read_i64(data, pos)
    if length < 0 or pos + length > len(data):
        raise ValueError(f"{label} 长度异常：{length}")
    return data[pos:pos + length], pos + length


def _safe_text(value: Any, max_len: int = 120) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        try:
            value = value.decode("utf-8", errors="strict")
        except Exception:
            return ""
    if not isinstance(value, (str, int, float)):
        return ""
    text = str(value).strip()
    if not text or len(text) > max_len:
        return ""
    if any(ch in text for ch in "\x00\r\n\t") or "�" in text:
        return ""
    return text


def _pick(data: Dict[str, Any], *keys: str) -> str:
    lower = {str(k).lower(): v for k, v in data.items()}
    for key in keys:
        if key.lower() in lower:
            text = _safe_text(lower[key.lower()])
            if text:
                return text
    return ""


def parse_scene_header(extra: bytes) -> SceneHeaderInfo:
    info = SceneHeaderInfo()
    try:
        version, pos = _read_7bit_string(extra, 0)
        if not version or any(ch not in _SCENE_VERSION_CHARS for ch in version) or "." not in version:
            raise ValueError("不像场景版本号")
        object_count, pos = _read_i32(extra, pos)
        if object_count < 0 or object_count > 200000:
            raise ValueError(f"对象数量异常：{object_count}")
        info.version = version
        info.object_count = object_count
        info.header_size = pos
        if object_count > 0 and pos + 8 <= len(extra):
            key, pos2 = _read_i32(extra, pos)
            obj_type, _ = _read_i32(extra, pos2)
            info.first_object_key = key
            info.first_object_type = obj_type
            info.first_object_type_label = OBJECT_TYPE_LABELS.get(obj_type, f"未知类型 {obj_type}")
    except Exception as exc:
        info.parse_error = str(exc)
    return info


def _unique_requirement_guids(requirements: List[ModRequirement]) -> List[str]:
    by_key: Dict[str, str] = {}
    for req in requirements:
        guid = (req.guid or "").strip()
        key = guid.lower()
        if key:
            by_key.setdefault(key, guid)
    return [by_key[key] for key in sorted(by_key)]


def _dependency_source_counts(requirements: List[ModRequirement]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    seen: set[tuple[str, str]] = set()
    for req in requirements:
        guid = (req.guid or "").strip().lower()
        if not guid:
            continue
        source = (req.source or "unknown").strip() or "unknown"
        marker = (guid, source)
        if marker in seen:
            continue
        seen.add(marker)
        counts[source] = counts.get(source, 0) + 1
    return dict(sorted(counts.items(), key=lambda item: item[0].lower()))


def _dependency_source_label(source: str) -> str:
    return DEPENDENCY_SOURCE_LABELS.get(source, source or "unknown")


def _scene_game_hint(embedded: List[EmbeddedSceneCharacter]) -> str:
    headers = " ".join(item.header for item in embedded)
    if "KoiKatuCharaSun" in headers:
        return "KKS / Sunshine 场景倾向（来自内嵌角色头）"
    if "KoiKatuCharaSP" in headers:
        return "KK Special Patch 场景倾向（来自内嵌角色头）"
    if "KoiKatuCharaS" in headers:
        return "KK Steam 场景倾向（来自内嵌角色头）"
    if "KoiKatuChara" in headers:
        return "KK 场景倾向（来自内嵌角色头）"
    return "未知（场景头本身不直接标明 KK/KKS）"


def _scene_object_line_counts(header: SceneHeaderInfo, embedded: List[EmbeddedSceneCharacter]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    if header.first_object_type_label:
        counts[f"首个对象：{header.first_object_type_label}"] = 1
    if header.object_count > 1:
        counts["未展开对象"] = header.object_count - 1
    return counts


def _scene_analysis_notes(header: SceneHeaderInfo, embedded: List[EmbeddedSceneCharacter], requirements: List[ModRequirement]) -> List[str]:
    notes: list[str] = []
    if header.object_count > 0:
        notes.append("当前为轻量场景解析：稳定读取场景头、首个对象类型、内嵌角色线索和依赖 GUID。")
        notes.append("完整对象树、地图、灯光、镜头与后处理参数需要完整 Studio 对象解析器，暂未在主流程中强制展开。")
    if embedded:
        notes.append("内嵌角色数量来自场景二进制中的角色卡结构扫描，可能包含文件夹/子对象中的角色。")
    if requirements:
        notes.append("疑似 Mod 依赖来自场景附加数据扫描，报告用于排查线索；最终补齐仍以依赖检查结果为准。")
    return notes


def _try_unpack_msgpack(blob: bytes) -> Any:
    global msgpack, HAS_MSGPACK
    if not HAS_MSGPACK:
        try:
            import msgpack as _msgpack  # type: ignore
        except Exception:
            _msgpack = None  # type: ignore
        if _msgpack is None:
            return None
        msgpack = _msgpack  # type: ignore
        HAS_MSGPACK = True
    try:
        return msgpack.unpackb(blob, raw=False, strict_map_key=False)  # type: ignore[union-attr]
    except Exception:
        return None


def _character_block_names(index_bytes: bytes) -> List[str]:
    index = _try_unpack_msgpack(index_bytes)
    if not isinstance(index, dict):
        return []
    lst = index.get("lstInfo")
    if not isinstance(lst, list):
        return []
    names: list[str] = []
    for item in lst:
        if isinstance(item, dict) and item.get("name"):
            names.append(str(item.get("name")))
    return names


def _character_name_from_blocks(index_bytes: bytes, block_payload: bytes) -> tuple[str, str, str, list[str], list[str]]:
    block_names: list[str] = []
    lastname = firstname = nickname = ""
    dep_guids: list[str] = []
    index = _try_unpack_msgpack(index_bytes)
    if not isinstance(index, dict):
        return lastname, firstname, nickname, block_names, dep_guids
    lst = index.get("lstInfo")
    if not isinstance(lst, list):
        return lastname, firstname, nickname, block_names, dep_guids
    for item in lst:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", ""))
        block_names.append(name)
        try:
            pos = int(item.get("pos", 0))
            size = int(item.get("size", 0))
        except Exception:
            continue
        raw = block_payload[pos:pos + size]
        if name == "Parameter":
            param = _try_unpack_msgpack(raw)
            if isinstance(param, dict):
                lastname = _pick(param, "lastname", "lastName", "familyName")
                firstname = _pick(param, "firstname", "firstName", "givenName")
                nickname = _pick(param, "nickname", "nickName")
        if name == "KKEx":
            dep_guids.extend(_unique_requirement_guids(extract_requirements_from_bytes(raw, source="scene_embedded_kkex")))
    return lastname, firstname, nickname, block_names, _unique_requirement_guids([ModRequirement(guid=guid) for guid in dep_guids])


def _parse_embedded_character(data: bytes, product_start: int, index: int) -> Optional[tuple[EmbeddedSceneCharacter, bytes]]:
    try:
        pos = product_start
        product_no, pos = _read_i32(data, pos)
        if product_no < 0 or product_no > 10000:
            return None
        if pos >= len(data):
            return None
        header_len = data[pos]
        pos += 1
        if header_len <= 0 or pos + header_len > len(data):
            return None
        header_bytes = data[pos:pos + header_len]
        pos += header_len
        if not any(marker in header_bytes for marker in _CHAR_MARKERS):
            return None
        header = header_bytes.decode("utf-8", errors="replace")
        if pos >= len(data):
            return None
        version_len = data[pos]
        pos += 1
        if version_len <= 0 or pos + version_len > len(data):
            return None
        version_bytes = data[pos:pos + version_len]
        pos += version_len
        version = version_bytes.decode("utf-8", errors="replace")
        face_image, pos = _read_len_i32(data, pos, "face_image")
        if not face_image.startswith(b"\x89PNG\r\n\x1a\n"):
            return None
        index_bytes, pos = _read_len_i32(data, pos, "block index")
        block_payload, pos = _read_len_i64(data, pos, "block payload")
        binary = data[product_start:pos]
        lastname, firstname, nickname, block_names, dep_guids = _character_name_from_blocks(index_bytes, block_payload)
        standalone_card = face_image + binary
        item = EmbeddedSceneCharacter(
            index=index,
            offset=product_start,
            end_offset=pos,
            product_no=product_no,
            header=header,
            version=version,
            face_image_size=len(face_image),
            block_names=block_names,
            lastname=lastname,
            firstname=firstname,
            nickname=nickname,
            required_mod_count=len(dep_guids),
            required_mod_guids=dep_guids,
        )
        return item, standalone_card
    except Exception:
        return None


def find_embedded_scene_characters(extra: bytes) -> List[tuple[EmbeddedSceneCharacter, bytes]]:
    results: list[tuple[EmbeddedSceneCharacter, bytes]] = []
    seen_starts: set[int] = set()
    index = 0
    # Search the ASCII part of the header marker.  The full header is usually
    # UTF-8 brackets + KoiKatuChara* + UTF-8 bracket, preceded by one byte length.
    for marker in _CHAR_MARKERS:
        start = 0
        while True:
            found = extra.find(marker, start)
            if found < 0:
                break
            header_start = found
            if found >= len(_BRACKET_PREFIX) and extra[found - len(_BRACKET_PREFIX):found] == _BRACKET_PREFIX:
                header_start = found - len(_BRACKET_PREFIX)
            header_len_pos = header_start - 1
            product_start = header_len_pos - 4
            if product_start >= 0 and product_start not in seen_starts:
                try:
                    declared_len = extra[header_len_pos]
                    header_end = header_start + declared_len
                    if header_end <= len(extra) and extra[header_end - len(_BRACKET_SUFFIX):header_end] == _BRACKET_SUFFIX:
                        parsed = _parse_embedded_character(extra, product_start, index)
                        if parsed:
                            results.append(parsed)
                            seen_starts.add(product_start)
                            index += 1
                except Exception:
                    pass
            start = found + len(marker)
    results.sort(key=lambda pair: pair[0].offset)
    for idx, (item, card_bytes) in enumerate(results):
        item.index = idx
    return results


def inspect_scene_card(path: str | Path) -> KoiSceneInfo:
    path = Path(path)
    payload = read_png_payload(path)
    warnings: list[str] = []
    if not payload.is_png:
        return KoiSceneInfo(path=str(path), file_name=path.name, is_png=False, is_scene=False, file_size=path.stat().st_size if path.exists() else 0, warnings=[payload.error or "不是 PNG 文件"])
    extra = payload.extra_bytes or b""
    header = parse_scene_header(extra)
    is_scene = not bool(header.parse_error)
    if header.parse_error:
        warnings.append(f"场景头解析失败：{header.parse_error}")
    embedded_pairs = find_embedded_scene_characters(extra) if is_scene else []
    embedded = [item for item, _ in embedded_pairs]
    requirements = filter_zipmod_requirements(extract_requirements_from_bytes(extra, source="scene_extra")) if is_scene else []
    embedded_requirements = [
        ModRequirement(guid=guid, source="scene_embedded_kkex")
        for item in embedded
        for guid in item.required_mod_guids
    ]
    all_requirements = requirements + embedded_requirements
    required_mod_guids = _unique_requirement_guids(all_requirements)
    if is_scene and header.object_count >= 0 and not embedded:
        warnings.append("未发现可提取的内嵌角色卡。该场景可能没有角色，或当前解析器暂不支持该结构。")
    return KoiSceneInfo(
        path=str(path),
        file_name=path.name,
        is_png=True,
        is_scene=is_scene,
        file_size=path.stat().st_size if path.exists() else 0,
        png_size=payload.png_size,
        extra_size=payload.extra_size,
        version=header.version,
        object_count=header.object_count,
        first_object_type=header.first_object_type,
        first_object_type_label=header.first_object_type_label,
        game_hint=_scene_game_hint(embedded) if is_scene else "",
        embedded_character_count=len(embedded),
        required_mod_count=len(required_mod_guids),
        object_type_counts=_scene_object_line_counts(header, embedded) if is_scene else {},
        dependency_source_counts=_dependency_source_counts(all_requirements) if is_scene else {},
        required_mod_guids=required_mod_guids,
        embedded_characters=embedded,
        analysis_notes=_scene_analysis_notes(header, embedded, all_requirements) if is_scene else [],
        warnings=warnings,
    )


def _scene_info_dict(info: KoiSceneInfo) -> Dict[str, Any]:
    return asdict(info)


def scene_info_json(info: KoiSceneInfo) -> str:
    return json.dumps(_scene_info_dict(info), ensure_ascii=False, indent=2)


def export_scene_info_json(info: KoiSceneInfo, target: str | Path) -> str:
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(scene_info_json(info), encoding="utf-8")
    return str(target)


def scene_info_to_text(info: KoiSceneInfo) -> str:
    lines: list[str] = []
    lines.append("场景卡分析结果")
    lines.append("")
    lines.append("基础信息：")
    lines.append(f"  文件：{info.path}")
    lines.append(f"  PNG：{'是' if info.is_png else '否'}")
    lines.append(f"  场景卡：{'是' if info.is_scene else '否'}")
    lines.append(f"  游戏倾向：{info.game_hint or '-'}")
    lines.append(f"  版本：{info.version or '-'}")
    lines.append(f"  PNG 图像段：{info.png_size} bytes")
    lines.append(f"  附加数据段：{info.extra_size} bytes")
    lines.append("")
    lines.append("场景结构线索：")
    lines.append(f"  声明对象数：{info.object_count if info.object_count >= 0 else '-'}")
    lines.append(f"  首个对象类型：{info.first_object_type_label or '-'}")
    if info.object_type_counts:
        for key, value in info.object_type_counts.items():
            lines.append(f"  {key}：{value}")
    lines.append(f"  内嵌角色线索：{info.embedded_character_count}")
    lines.append(f"  疑似 Mod 依赖：{info.required_mod_count}")
    if info.embedded_characters:
        lines.append("")
        lines.append("内嵌角色：")
        for item in info.embedded_characters:
            blocks = ", ".join(item.block_names[:8]) if item.block_names else "-"
            if len(item.block_names) > 8:
                blocks += f" ... +{len(item.block_names) - 8}"
            lines.append(f"  #{item.index + 1} {item.display_name}")
            lines.append(f"     头信息：{item.header} | version={item.version}")
            lines.append(f"     偏移：{item.offset} - {item.end_offset} | 脸图：{item.face_image_size} bytes")
            lines.append(f"     块：{blocks}")
            lines.append(f"     角色 KKEx 依赖线索：{item.required_mod_count}")
            if item.required_mod_guids:
                sample = ", ".join(item.required_mod_guids[:8])
                if len(item.required_mod_guids) > 8:
                    sample += f" ... +{len(item.required_mod_guids) - 8}"
                lines.append(f"     角色依赖 GUID：{sample}")
    if info.dependency_source_counts:
        lines.append("")
        lines.append("依赖来源统计：")
        for source, count in info.dependency_source_counts.items():
            lines.append(f"  {_dependency_source_label(source)}：{count}")
    if info.required_mod_guids:
        lines.append("")
        lines.append("疑似依赖 GUID：")
        max_items = 80
        for guid in info.required_mod_guids[:max_items]:
            lines.append(f"  - {guid}")
        if len(info.required_mod_guids) > max_items:
            lines.append(f"  ... 另有 {len(info.required_mod_guids) - max_items} 个未显示，可导出 JSON 查看完整列表。")
    if info.analysis_notes:
        lines.append("")
        lines.append("解析说明：")
        for item in info.analysis_notes:
            lines.append(f"  - {item}")
    if info.warnings:
        lines.append("")
        lines.append("提示 / 警告：")
        for item in info.warnings:
            lines.append(f"  - {item}")
    return "\n".join(lines)


def extract_scene_characters(scene_path: str | Path, output_dir: str | Path) -> List[str]:
    scene_path = Path(scene_path)
    output_dir = Path(output_dir)
    payload = read_png_payload(scene_path)
    if not payload.is_png or not payload.extra_bytes:
        raise ValueError("不是有效的 PNG 场景卡。")
    header = parse_scene_header(payload.extra_bytes)
    if header.parse_error:
        raise ValueError(f"当前文件未识别为 KK/KKS Studio 场景卡：{header.parse_error}")
    pairs = find_embedded_scene_characters(payload.extra_bytes)
    if not pairs:
        return []
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    stem = scene_path.stem
    for item, card_bytes in pairs:
        safe_name = item.display_name.replace("/", "_").replace("\\", "_").strip() or f"character_{item.index + 1}"
        target = output_dir / f"{stem}_scene_chara_{item.index + 1:02d}_{safe_name}.png"
        if target.exists():
            base = target.with_suffix("")
            suffix = target.suffix
            i = 1
            while target.exists():
                target = Path(f"{base}_{i}{suffix}")
                i += 1
        target.write_bytes(card_bytes)
        written.append(str(target))
    return written


def _dedupe_requirements(requirements: List[ModRequirement]) -> List[ModRequirement]:
    by_guid: Dict[str, ModRequirement] = {}
    for req in requirements:
        guid = req.guid.strip().lower()
        if guid:
            by_guid.setdefault(guid, req)
    return [by_guid[g] for g in sorted(by_guid)]


def _scan_scene_index(root: str | Path | None, source_key: str | None):
    if not root or not str(root).strip():
        return None
    path = Path(root)
    if not path.is_dir():
        return scan_zipmods_result_cached(path)
    if source_key:
        scan = load_global_zipmod_scan(source_key, path)
        if scan is not None:
            return scan
    scan = scan_zipmods_result_cached(path)
    scan.warnings.append("未找到匹配的全局 Zipmod 索引，已回退为实时目录扫描。")
    return scan


def analyze_scene_mod_dependencies(
    scene_path: str | Path,
    game_mods_path: str | Path,
    repository_path: str | Path | None = None,
    *,
    game: str = "kk",
) -> DependencyCheckResult:
    scene = Path(scene_path)
    payload = read_png_payload(scene)
    blob = payload.extra_bytes if payload.is_png else scene.read_bytes()
    header = parse_scene_header(blob if payload.is_png else b"")
    if payload.is_png and header.parse_error:
        required = []
    else:
        required = _dedupe_requirements(filter_zipmod_requirements(extract_requirements_from_bytes(blob, source="scene_extra")))
    game_key = f"{(game or 'kk').lower()}_mods"
    game_scan = _scan_scene_index(game_mods_path, game_key)
    repo = Path(repository_path) if repository_path else None
    repo_scan = _scan_scene_index(repo, "mod_repository") if repo and str(repo).strip() else None
    repo_index: Dict[str, ZipmodInfo] = repo_scan.index if repo_scan else {}

    installed: list[ModRequirement] = []
    missing: list[ModRequirement] = []
    available: list[ModRequirement] = []
    not_found: list[ModRequirement] = []
    resolutions: dict[str, DependencyResolution] = {}
    for req in required:
        req_key = str(req.guid or "").strip().lower()
        game_hit = lookup_zipmod_hit(game_scan.index, req.guid)
        if game_hit is not None:
            installed.append(req)
            info = game_hit.info
            resolutions[req_key] = DependencyResolution(
                guid=req_key,
                status="installed",
                source="game",
                matched_guid=game_hit.matched_guid,
                primary_guid=game_hit.primary_guid,
                match_method=game_hit.match_method,
                mod_name=info.name or info.file_name or game_hit.primary_guid,
                relative_path=info.relative_path or "",
                path=info.path or "",
            )
        else:
            missing.append(req)
            repo_hit = lookup_zipmod_hit(repo_index, req.guid)
            if repo_hit is not None:
                available.append(req)
                info = repo_hit.info
                resolutions[req_key] = DependencyResolution(
                    guid=req_key,
                    status="available",
                    source="repository",
                    matched_guid=repo_hit.matched_guid,
                    primary_guid=repo_hit.primary_guid,
                    match_method=repo_hit.match_method,
                    mod_name=info.name or info.file_name or repo_hit.primary_guid,
                    relative_path=info.relative_path or "",
                    path=info.path or "",
                )
            else:
                not_found.append(req)
                resolutions[req_key] = DependencyResolution(guid=req_key, status="not_found", source="none")

    warnings: list[str] = []
    if not required:
        warnings.append("未从场景附加数据中提取到 Mod GUID。场景可能不含 Sideloader 依赖，或当前解析器暂不支持该数据格式。")
    warnings.append("场景卡依赖检查为只读启发式分析，不会修改场景卡。")
    if not repo or not str(repo).strip():
        warnings.append("未设置 Mod 仓库目录，只能判断游戏 Mods 是否已安装。")
    for item in getattr(game_scan, "warnings", []) or []:
        warnings.append(f"游戏 Mods：{item}")
    if repo_scan:
        for item in getattr(repo_scan, "warnings", []) or []:
            warnings.append(f"Mod 仓库：{item}")

    return DependencyCheckResult(
        card_path=str(scene),
        game=game,
        game_mods_path=str(game_mods_path),
        repository_path=str(repo) if repo else "",
        required=required,
        installed=installed,
        missing=missing,
        available=available,
        not_found=not_found,
        game_duplicates=game_scan.duplicates,
        repo_duplicates=repo_scan.duplicates if repo_scan else [],
        game_bad_files=game_scan.bad_files,
        repo_bad_files=repo_scan.bad_files if repo_scan else [],
        repo_index=repo_index,
        game_index=game_scan.index,
        warnings=warnings,
    )


def scene_dependency_report_to_text(result: DependencyCheckResult) -> str:
    lines = [
        "场景卡 Mod 依赖检查",
        f"场景卡：{result.card_path}",
        f"目标游戏：{result.game.upper()}",
        f"游戏 Mods：{result.game_mods_path or '未设置'}",
        f"Mod 仓库：{result.repository_path or '未设置'}",
        "",
        f"疑似所需 Mod：{len(result.required)}",
        f"游戏已安装：{len(result.installed)}",
        f"游戏缺失：{len(result.missing)}",
        f"仓库可补齐：{len(result.available)}",
        f"仓库未找到：{len(result.not_found)}",
    ]
    def add_section(title: str, items: List[ModRequirement]) -> None:
        lines.append("")
        lines.append(title)
        if not items:
            lines.append("  - 无")
            return
        for item in items[:200]:
            suffix = f" | {item.source}" if item.source else ""
            resolution = result.resolution_for(item.guid) if hasattr(result, "resolution_for") else None
            note_parts: list[str] = []
            if resolution is not None:
                if resolution.matched_guid and resolution.matched_guid != resolution.guid:
                    note_parts.append(f"匹配 GUID：{resolution.matched_guid}")
                if resolution.primary_guid and resolution.primary_guid not in {resolution.guid, resolution.matched_guid}:
                    note_parts.append(f"实际 zipmod：{resolution.primary_guid}")
                if resolution.match_method and resolution.match_method != "exact":
                    note_parts.append(f"命中方式：{resolution.match_method}")
            note = f" | {' | '.join(note_parts)}" if note_parts else ""
            lines.append(f"  - {item.guid}{suffix}{note}")
        if len(items) > 200:
            lines.append(f"  ... 还有 {len(items) - 200} 项")
    add_section("游戏缺失", result.missing)
    add_section("仓库可补齐", result.available)
    add_section("仓库未找到", result.not_found)
    if result.warnings:
        lines.append("")
        lines.append("提示 / 警告")
        for item in result.warnings:
            lines.append(f"  - {item}")
    if result.game_bad_files or result.repo_bad_files:
        lines.append("")
        lines.append("无法读取的 zipmod")
        for item in (result.game_bad_files + result.repo_bad_files)[:100]:
            lines.append(f"  - {item}")
    return "\n".join(lines)
