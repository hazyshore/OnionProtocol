from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Sequence


StatusCallback = Callable[[str], None]


@dataclass
class KoiPreviewContext:
    card_path: Path
    game: str
    game_root: Path
    output_dir: Path | None = None
    project_root: Path = field(default_factory=Path.cwd)
    characustom_index_path: Path | None = None
    chara_asset_index_path: Path | None = None
    material_map_roots: Sequence[Path] = field(default_factory=tuple)
    texture_roots: Sequence[Path] = field(default_factory=tuple)
    base_dump_roots: Sequence[Path] = field(default_factory=tuple)
    status: StatusCallback | None = None

    def __post_init__(self) -> None:
        self.card_path = Path(self.card_path)
        self.game_root = Path(self.game_root)
        self.project_root = Path(self.project_root)
        self.output_dir = Path(self.output_dir) if self.output_dir else default_output_dir(self.card_path)
        self.characustom_index_path = (
            Path(self.characustom_index_path)
            if self.characustom_index_path
            else default_characustom_index_path(self.project_root)
        )
        self.chara_asset_index_path = (
            Path(self.chara_asset_index_path)
            if self.chara_asset_index_path
            else default_chara_asset_index_path(self.project_root)
        )
        if not self.material_map_roots:
            self.material_map_roots = (self.project_root,)
        else:
            self.material_map_roots = tuple(Path(p) for p in self.material_map_roots)
        if not self.texture_roots:
            self.texture_roots = tuple(default_texture_roots(self.project_root))
        else:
            self.texture_roots = tuple(Path(p) for p in self.texture_roots)
        if not self.base_dump_roots:
            self.base_dump_roots = tuple(default_base_dump_roots(self.project_root))
        else:
            self.base_dump_roots = tuple(Path(p) for p in self.base_dump_roots)

    def emit(self, message: str) -> None:
        if self.status is not None:
            self.status(message)


def default_output_dir(card_path: str | Path | None) -> Path:
    if card_path:
        card = Path(card_path)
        if card.name:
            return card.parent / f"{card.stem}_precise_base_preview"
    return Path.cwd() / "koi_precise_base_preview"


def default_characustom_index_path(project_root: str | Path | None = None) -> Path:
    root = Path(project_root) if project_root else Path.cwd()
    return root / "characustom_Upack" / "characustom_full_index.json"


def default_chara_asset_index_path(project_root: str | Path | None = None) -> Path:
    root = Path(project_root) if project_root else Path.cwd()
    return root / "chara_asset_index.json"


def default_material_maps(project_root: str | Path | None = None, extra_roots: Iterable[str | Path] = ()) -> list[Path]:
    root = Path(project_root) if project_root else Path.cwd()
    roots = [root, *[Path(p) for p in extra_roots]]
    subdirs = ["material_map_json", "map json"]
    found: list[Path] = []
    seen: set[str] = set()
    for root_item in roots:
        for directory in [root_item, *(root_item / name for name in subdirs)]:
            if not directory.exists() or not directory.is_dir():
                continue
            combined = directory / "combined_preview_material_map.json"
            if combined.exists() and combined.is_file() and material_map_has_entries(combined):
                key = str(combined.resolve()).lower()
                if key not in seen:
                    found.append(combined)
                    seen.add(key)
                continue
            for path in sorted(directory.glob("*_preview_material_map.json")):
                key = str(path.resolve()).lower()
                if path.exists() and path.is_file() and key not in seen and material_map_has_entries(path):
                    found.append(path)
                    seen.add(key)
    return found


def default_renderer_reports(project_root: str | Path | None = None, extra_roots: Iterable[str | Path] = ()) -> list[Path]:
    root = Path(project_root) if project_root else Path.cwd()
    roots = [root, *[Path(p) for p in extra_roots]]
    subdirs = ["material_map_json", "map json"]
    found: list[Path] = []
    seen: set[str] = set()
    for root_item in roots:
        for directory in [root_item, *(root_item / name for name in subdirs)]:
            if not directory.exists() or not directory.is_dir():
                continue
            combined = directory / "combined_clothes_component_report_with_dump.json"
            if combined.exists() and combined.is_file():
                key = str(combined.resolve()).lower()
                if key not in seen:
                    found.append(combined)
                    seen.add(key)
                continue
            for path in sorted(directory.glob("*_clothes_component_report_with_dump.json")):
                key = str(path.resolve()).lower()
                if path.exists() and path.is_file() and key not in seen:
                    found.append(path)
                    seen.add(key)
    return found


def material_map_has_entries(path: str | Path) -> bool:
    import json

    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return True
    entries = data.get("entries")
    if isinstance(entries, list):
        return bool(entries)
    try:
        return int(data.get("entry_count") or 0) > 0
    except (TypeError, ValueError):
        return False


def default_texture_roots(project_root: str | Path | None = None) -> list[Path]:
    root = Path(project_root) if project_root else Path.cwd()
    names = ["chara upack", "chara_upack"]
    found: list[Path] = []
    seen: set[str] = set()
    for name in names:
        path = root / name
        key = str(path.resolve()).lower() if path.exists() else str(path).lower()
        if path.exists() and path.is_dir() and key not in seen:
            found.append(path)
            seen.add(key)
    return found


def default_base_dump_roots(project_root: str | Path | None = None) -> list[Path]:
    root = Path(project_root) if project_root else Path.cwd()
    candidates = [
        root / "54 dump" / "chara_data_00 dump",
        root / "54 dump" / "chara_data_00",
    ]
    found: list[Path] = []
    seen: set[str] = set()
    for path in candidates:
        key = str(path.resolve()).lower() if path.exists() else str(path).lower()
        if path.exists() and path.is_dir() and (path / "SkinnedMeshRenderer").exists() and key not in seen:
            found.append(path)
            seen.add(key)
    return found
