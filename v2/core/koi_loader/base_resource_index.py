from __future__ import annotations


from app.i18n import tr
import json
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .chalist_parser import ChaListData, ChaListEntry, parse_chalist_bytes, parse_chalist_file
from .errors import KoiLoaderError

_CHALIST_EXTS = {".bytes", ".dat", ".txt", ""}


@dataclass
class BaseResourceIndex:
    """Index over KK/KKS ChaListData entries.

    It is a precise telephone book: list_name/id and MainData lookups should be
    used before falling back to broad bundle scans.
    """

    game: str = "kk"
    source: str = ""
    lists: Dict[str, ChaListData] = field(default_factory=dict)
    entries: List[ChaListEntry] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._rebuild_lookup()

    def _rebuild_lookup(self) -> None:
        self.by_list_id: Dict[Tuple[str, int], ChaListEntry] = {}
        self.by_category_id: Dict[Tuple[int, int], List[ChaListEntry]] = {}
        self.by_main_data: Dict[str, List[ChaListEntry]] = {}
        self.by_main_ab: Dict[str, List[ChaListEntry]] = {}
        for entry in self.entries:
            list_key = _norm_list_name(entry.list_name)
            self.by_list_id[(list_key, int(entry.id))] = entry
            if entry.category_no >= 0:
                self.by_category_id.setdefault((int(entry.category_no), int(entry.id)), []).append(entry)
            if entry.main_data:
                self.by_main_data.setdefault(entry.main_data.lower(), []).append(entry)
            if entry.main_ab:
                self.by_main_ab.setdefault(_norm_path(entry.main_ab), []).append(entry)

    def add_list(self, data: ChaListData) -> None:
        key = _norm_list_name(data.list_name)
        self.lists[key] = data
        self.entries.extend(data.entries)
        self.warnings.extend(data.warnings)
        self._rebuild_lookup()

    def find_by_list_id(self, list_name: str, item_id: int) -> Optional[ChaListEntry]:
        return self.by_list_id.get((_norm_list_name(list_name), int(item_id)))

    def find_first_by_lists(self, list_names: Sequence[str], item_id: int) -> Optional[ChaListEntry]:
        for list_name in list_names:
            found = self.find_by_list_id(list_name, item_id)
            if found is not None:
                return found
        return None

    def find_all_by_category_id(self, category_no: int, item_id: int) -> List[ChaListEntry]:
        return list(self.by_category_id.get((int(category_no), int(item_id)), []))

    def find_by_main_data(self, main_data: str) -> List[ChaListEntry]:
        return list(self.by_main_data.get(str(main_data or "").lower(), []))

    def find_by_main_ab(self, main_ab: str) -> List[ChaListEntry]:
        return list(self.by_main_ab.get(_norm_path(main_ab), []))

    def list_names(self) -> List[str]:
        return sorted(self.lists.keys())

    def to_dict(self) -> dict:
        return {
            "game": self.game,
            "source": self.source,
            "list_count": len(self.lists),
            "entry_count": len(self.entries),
            "warnings": list(self.warnings),
            "lists": {name: data.to_dict() for name, data in sorted(self.lists.items())},
        }


@dataclass
class BaseResourceIndexBuildResult:
    index: BaseResourceIndex
    parsed_files: int = 0
    failed_files: int = 0
    skipped_files: int = 0
    errors: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["index"] = self.index.to_dict()
        return data


def _norm_list_name(value: str) -> str:
    text = str(value or "").replace("\\", "/").split("/")[-1].strip()
    if text.lower().endswith(".bytes"):
        text = text[:-6]
    return text.lower()


def _norm_path(value: str) -> str:
    return str(value or "").replace("\\", "/").strip().lower()


def _looks_like_chalist_path(path: Path) -> bool:
    if path.name.startswith("."):
        return False
    suffix = path.suffix.lower()
    if suffix not in _CHALIST_EXTS:
        return False
    text = path.as_posix().lower()
    return any(key in text for key in ("hair", "co_", "bo_", "chara", "custom", "list", "cha")) or suffix == ".bytes"


def iter_chalist_files(source: str | Path) -> Iterable[Path]:
    source = Path(source)
    if source.is_file():
        yield source
        return
    for path in source.rglob("*"):
        if path.is_file() and _looks_like_chalist_path(path):
            yield path


def build_base_resource_index(source: str | Path, *, game: str = "kk", max_files: int = 0) -> BaseResourceIndexBuildResult:
    """Build an index from a directory, a single .bytes file, or a TextAsset zip."""

    source_path = Path(source)
    index = BaseResourceIndex(game=game, source=str(source_path))
    result = BaseResourceIndexBuildResult(index=index)
    if not source_path.exists():
        raise KoiLoaderError(tr("report.build_base_resource_index.text_e0bf378577", value1=source_path))

    if source_path.is_file() and source_path.suffix.lower() == ".zip":
        _build_from_zip(source_path, result, max_files=max_files)
    else:
        for path in iter_chalist_files(source_path):
            if max_files and result.parsed_files + result.failed_files >= max_files:
                break
            try:
                data = parse_chalist_file(path)
                index.add_list(data)
                result.parsed_files += 1
            except Exception as exc:
                result.failed_files += 1
                result.errors.append(f"{path}: {exc}")
    return result


def _build_from_zip(path: Path, result: BaseResourceIndexBuildResult, *, max_files: int = 0) -> None:
    with zipfile.ZipFile(path, "r") as zf:
        for name in zf.namelist():
            if name.endswith("/"):
                continue
            zip_path = Path(name)
            if not _looks_like_chalist_path(zip_path):
                result.skipped_files += 1
                continue
            if max_files and result.parsed_files + result.failed_files >= max_files:
                break
            try:
                data = zf.read(name)
                parsed = parse_chalist_bytes(data, list_name=zip_path.stem, source_path=f"{path}!{name}")
                result.index.add_list(parsed)
                result.parsed_files += 1
            except Exception as exc:
                result.failed_files += 1
                result.errors.append(f"{name}: {exc}")


def save_base_resource_index(index: BaseResourceIndex, target: str | Path) -> None:
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(index.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")


def base_resource_index_to_text(index: BaseResourceIndex, *, limit: int = 120) -> str:
    lines: list[str] = []
    lines.append(tr("report.base_resource_index_to_text.text_bfdbf41ab7", value1=index.game))
    lines.append(tr("report.base_resource_index_to_text.text_9e56d01671", value1=index.source))
    lines.append(tr("report.base_resource_index_to_text.text_c10ded5441", value1=len(index.lists)))
    lines.append(tr("report.base_resource_index_to_text.text_2beb10aefe", value1=len(index.entries)))
    if index.warnings:
        lines.append("")
        lines.append(tr("report.batch_report_to_text.text_b4ac534977"))
        for warning in index.warnings[:20]:
            lines.append(f"- {warning}")
    lines.append("")
    lines.append(tr("report.base_resource_index_to_text.text_37afa4ff1a"))
    for name, data in sorted(index.lists.items())[:limit]:
        lines.append(f"- {name}: categoryNo={data.category_no}, entries={len(data.entries)}")
    return "\n".join(lines)
