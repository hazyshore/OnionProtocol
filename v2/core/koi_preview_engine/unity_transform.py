from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable


_PATH_ID_RE = re.compile(r"SInt64\s+m_PathID\s*=\s*(-?\d+)")
_FLOAT_RE = re.compile(r"float\s+([xyzw])\s*=\s*([-+0-9.Ee]+)")
_NAME_RE = re.compile(r'string\s+m_Name\s*=\s*"([^"]*)"')
_OBJECT_ID_RE = re.compile(r"#(-?\d+)\.txt$")


@dataclass
class UnityPPtr:
    path_id: int = 0


@dataclass
class UnityTransform:
    path_id: int
    game_object_path_id: int = 0
    local_position: tuple[float, float, float] = (0.0, 0.0, 0.0)
    local_rotation: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 1.0)
    local_scale: tuple[float, float, float] = (1.0, 1.0, 1.0)
    children: list[int] = field(default_factory=list)
    father_path_id: int = 0
    source_path: str = ""


@dataclass
class UnityGameObject:
    path_id: int
    name: str = ""
    component_path_ids: list[int] = field(default_factory=list)
    active: bool = True
    source_path: str = ""


@dataclass
class UnityDumpIndex:
    root: Path
    transforms: dict[int, UnityTransform] = field(default_factory=dict)
    game_objects: dict[int, UnityGameObject] = field(default_factory=dict)

    def game_object_for_transform(self, transform_id: int) -> UnityGameObject | None:
        transform = self.transforms.get(int(transform_id))
        if transform is None:
            return None
        return self.game_objects.get(transform.game_object_path_id)

    def name_for_transform(self, transform_id: int) -> str:
        game_object = self.game_object_for_transform(transform_id)
        return game_object.name if game_object else ""


def parse_dump_object_id(path: str | Path) -> int:
    name = Path(path).name
    match = _OBJECT_ID_RE.search(name)
    if match:
        return int(match.group(1))
    return 0


def parse_path_ids(text: str) -> list[int]:
    return [int(item) for item in _PATH_ID_RE.findall(text)]


def parse_vector_block(text: str, block_name: str, axes: str = "xyz") -> tuple[float, ...]:
    block = extract_indented_block(text, block_name)
    if not block:
        return tuple(0.0 for _ in axes)
    values = {axis: 0.0 for axis in axes}
    for axis, value in _FLOAT_RE.findall(block):
        if axis in values:
            try:
                values[axis] = float(value)
            except ValueError:
                pass
    return tuple(values[axis] for axis in axes)


def parse_quaternion_block(text: str, block_name: str) -> tuple[float, float, float, float]:
    values = parse_vector_block(text, block_name, axes="xyzw")
    if len(values) != 4:
        return (0.0, 0.0, 0.0, 1.0)
    return values  # type: ignore[return-value]


def _next_top_level_block(text: str, start: int) -> int:
    match = re.search(r"\n\S", text[start:])
    return start + match.start() if match else len(text)


def extract_indented_block(text: str, marker: str) -> str:
    """Return marker line plus child lines from an AssetStudio text dump."""
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if marker not in line:
            continue
        marker_indent = _line_indent_width(line)
        block = [line]
        for child in lines[index + 1:]:
            if child.strip() and _line_indent_width(child) <= marker_indent:
                break
            block.append(child)
        return "\n".join(block)
    return ""


def parse_transform_file(path: str | Path) -> UnityTransform:
    file_path = Path(path)
    text = file_path.read_text(encoding="utf-8", errors="replace")
    path_ids = parse_path_ids(text)
    children = _path_ids_in_section(text, "vector m_Children")
    transform = UnityTransform(
        path_id=parse_dump_object_id(file_path),
        game_object_path_id=path_ids[0] if path_ids else 0,
        local_rotation=parse_quaternion_block(text, "Quaternionf m_LocalRotation"),
        local_position=parse_vector_block(text, "Vector3f m_LocalPosition", axes="xyz"),  # type: ignore[arg-type]
        local_scale=parse_vector_block(text, "Vector3f m_LocalScale", axes="xyz"),  # type: ignore[arg-type]
        children=children,
        father_path_id=path_ids[-1] if path_ids else 0,
        source_path=str(file_path),
    )
    return transform


def parse_game_object_file(path: str | Path) -> UnityGameObject:
    file_path = Path(path)
    text = file_path.read_text(encoding="utf-8", errors="replace")
    name_match = _NAME_RE.search(text)
    return UnityGameObject(
        path_id=parse_dump_object_id(file_path),
        name=name_match.group(1) if name_match else file_path.stem,
        component_path_ids=parse_path_ids(text),
        active="bool m_IsActive = False" not in text,
        source_path=str(file_path),
    )


def _path_ids_in_section(text: str, section_name: str) -> list[int]:
    return parse_path_ids(extract_indented_block(text, section_name))


def _line_indent_width(line: str) -> int:
    width = 0
    for char in line:
        if char == "\t":
            width += 4
        elif char == " ":
            width += 1
        else:
            break
    return width


def load_unity_dump_index(root: str | Path) -> UnityDumpIndex:
    dump_root = Path(root)
    index = UnityDumpIndex(root=dump_root)
    for path in _iter_files(dump_root / "Transform", "*.txt"):
        item = parse_transform_file(path)
        index.transforms[item.path_id] = item
    for path in _iter_files(dump_root / "GameObject", "*.txt"):
        item = parse_game_object_file(path)
        index.game_objects[item.path_id] = item
    return index


def _iter_files(root: Path, pattern: str) -> Iterable[Path]:
    if not root.exists() or not root.is_dir():
        return []
    return sorted(root.glob(pattern))
