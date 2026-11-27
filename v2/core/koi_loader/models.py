from __future__ import annotations


from app.i18n import tr

from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional


@dataclass(frozen=True)
class PngChunk:
    type: str
    offset: int
    length: int
    data_offset: int
    crc_offset: int


@dataclass
class PngPayload:
    path: str
    is_png: bool
    png_size: int = 0
    extra_size: int = 0
    iend_offset: int = -1
    chunks: List[PngChunk] = field(default_factory=list)
    png_bytes: bytes = b""
    extra_bytes: bytes = b""
    error: str = ""


@dataclass
class KoiCardInfo:
    path: str
    file_name: str
    is_png: bool
    is_card: bool
    card_type: str = "unknown"
    card_label: str = field(default_factory=lambda: tr("report.koicardinfo.text_9aba7b5e82"))
    marker: str = ""
    file_size: int = 0
    png_size: int = 0
    extra_size: int = 0
    sha256: str = ""
    character_name: str = ""
    nickname: str = ""
    personality: str = ""
    personality_id: Optional[int] = None
    personality_name: str = ""
    gender: str = ""
    version: str = ""
    product_no: str = ""
    has_kkex: bool = False
    has_about: bool = False
    required_mod_count: int = 0
    note: str = ""
    parser: str = "OnionKoiLoader"


@dataclass(frozen=True)
class ModRequirement:
    guid: str
    source: str = "heuristic"
    raw_key: str = ""
    slot: str = ""
    local_slot: str = ""
    category: str = ""
    property_name: str = ""
    ext_id: str = ""


@dataclass(frozen=True)
class MaterialShaderRequirement:
    shader_name: str
    source: str = "materialeditor"
    material_count: int = 0
    sample_materials: List[str] = field(default_factory=list)


@dataclass
class ZipmodInfo:
    guid: str
    name: str
    version: str
    author: str
    description: str
    game: str
    schema_ver: str
    path: str
    relative_path: str
    file_name: str
    file_size: int
    enabled: bool
    source_root: str
    migration_guids: List[str] = field(default_factory=list)
    migration_pairs: List[Dict[str, str]] = field(default_factory=list)
    manifest_path: str = ""
    assetbundle_count: int = 0
    texture_file_count: int = 0
    thumbnail_count: int = 0
    text_file_count: int = 0
    list_file_count: int = 0
    bundle_candidate_count: int = 0
    total_entries: int = 0
    total_uncompressed_size: int = 0
    sha256: str = ""
    material_editor_shaders: List[str] = field(default_factory=list)
    material_editor_shader_runtime_names: List[str] = field(default_factory=list)
    content_flags: List[str] = field(default_factory=list)
    content_evidence: List[str] = field(default_factory=list)
    content_profile_version: int = 0
    studio_csv_issues: List[Dict[str, object]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


@dataclass
class ZipmodScanResult:
    root: str
    index: Dict[str, ZipmodInfo] = field(default_factory=dict)
    duplicates: List[ZipmodInfo] = field(default_factory=list)
    bad_files: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    @property
    def total_valid(self) -> int:
        return len(self.index)


@dataclass
class DependencyResolution:
    guid: str
    status: str = "not_found"  # installed / available / guid_only / mismatch / not_found
    source: str = ""  # game / repository / none
    matched_guid: str = ""
    primary_guid: str = ""
    match_method: str = ""
    mod_name: str = ""
    relative_path: str = ""
    path: str = ""
    confidence: str = ""
    validation_status: str = ""
    candidate_count: int = 0
    confirmed_category: str = ""
    confirmed_slot: str = ""
    diagnostic: str = ""

    @property
    def used_fallback(self) -> bool:
        method = (self.match_method or "").lower()
        return bool(self.matched_guid and (self.matched_guid != self.guid or method not in {"", "exact"}))


@dataclass
class MaterialShaderResolution:
    shader_name: str
    status: str = "not_found"  # builtin / installed / available / not_found
    source: str = ""  # builtin / game / repository / none
    mod_guid: str = ""
    mod_name: str = ""
    relative_path: str = ""
    path: str = ""
    candidate_count: int = 0
    diagnostic_code: str = ""
    diagnostic: str = ""


@dataclass
class DependencyCheckResult:
    card_path: str
    game: str
    game_mods_path: str
    repository_path: str = ""
    card_type: str = ""
    required: List[ModRequirement] = field(default_factory=list)
    installed: List[ModRequirement] = field(default_factory=list)
    missing: List[ModRequirement] = field(default_factory=list)
    available: List[ModRequirement] = field(default_factory=list)
    not_found: List[ModRequirement] = field(default_factory=list)
    game_duplicates: List[ZipmodInfo] = field(default_factory=list)
    repo_duplicates: List[ZipmodInfo] = field(default_factory=list)
    game_bad_files: List[str] = field(default_factory=list)
    repo_bad_files: List[str] = field(default_factory=list)
    repo_index: Dict[str, ZipmodInfo] = field(default_factory=dict)
    game_index: Dict[str, ZipmodInfo] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    resolutions: Dict[str, DependencyResolution] = field(default_factory=dict)
    shader_required: List[MaterialShaderRequirement] = field(default_factory=list)
    shader_resolutions: Dict[str, MaterialShaderResolution] = field(default_factory=dict)

    def resolution_for(self, guid: str) -> Optional[DependencyResolution]:
        key = str(guid or "").strip().lower()
        return self.resolutions.get(key)

    def shader_resolution_for(self, shader_name: str) -> Optional[MaterialShaderResolution]:
        key = str(shader_name or "").strip().lower()
        return self.shader_resolutions.get(key)

    @property
    def required_guids(self) -> List[str]:
        return [item.guid for item in self.required]

    @property
    def available_guids(self) -> List[str]:
        return [item.guid for item in self.available]


@dataclass
class GamePaths:
    root: str = ""
    mods: str = ""
    bepinex: str = ""
    female: str = ""
    male: str = ""
    coordinate: str = ""
    scene: str = ""

    def as_config(self, prefix: str) -> Dict[str, str]:
        return {
            f"{prefix}_root": self.root,
            f"{prefix}_mods": self.mods,
            f"{prefix}_bepinex": self.bepinex,
            f"{prefix}_female": self.female,
            f"{prefix}_male": self.male,
            f"{prefix}_coordinate": self.coordinate,
            f"{prefix}_scene": self.scene,
        }
