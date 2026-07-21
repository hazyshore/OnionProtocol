from __future__ import annotations


from app.i18n import tr
import json
import math
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable, List, Sequence

from .component_locator import (
    COMPONENT_ACCESSORY,
    COMPONENT_BODY_SKIN,
    COMPONENT_FACE_EYES,
    COMPONENT_FOOTWEAR,
    COMPONENT_HAIR,
    COMPONENT_LOWER_CLOTHES,
    COMPONENT_UPPER_CLOTHES,
    CardComponentCandidate,
    CardComponentPreviewReport,
)
from .asset_exporter import export_zipmod_unity_previews


@dataclass
class GameBaseResourceCandidate:
    kind: str
    path: str
    score: int = 0
    reason: str = ""
    file_size: int = 0

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class GameBaseResourceIndex:
    game: str
    root: str
    scanned_files: int = 0
    body_candidates: List[GameBaseResourceCandidate] = field(default_factory=list)
    head_candidates: List[GameBaseResourceCandidate] = field(default_factory=list)
    eye_candidates: List[GameBaseResourceCandidate] = field(default_factory=list)
    material_candidates: List[GameBaseResourceCandidate] = field(default_factory=list)
    texture_candidates: List[GameBaseResourceCandidate] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    @property
    def candidate_count(self) -> int:
        return (
            len(self.body_candidates)
            + len(self.head_candidates)
            + len(self.eye_candidates)
            + len(self.material_candidates)
            + len(self.texture_candidates)
        )

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ProceduralBodyReport:
    output_dir: str
    obj_paths: List[str] = field(default_factory=list)
    part_names: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ApproximateAssemblyReport:
    card_path: str = ""
    game: str = "kk"
    output_dir: str = ""
    base_body_paths: List[str] = field(default_factory=list)
    component_obj_paths: List[str] = field(default_factory=list)
    component_count: int = 0
    skipped_count: int = 0
    failed_count: int = 0
    base_resource_index: GameBaseResourceIndex | None = None
    warnings: List[str] = field(default_factory=list)

    @property
    def all_obj_paths(self) -> List[str]:
        return list(self.base_body_paths) + list(self.component_obj_paths)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["base_resource_index"] = self.base_resource_index.to_dict() if self.base_resource_index else None
        data["all_obj_paths"] = self.all_obj_paths
        return data


RESOURCE_EXTS = {
    ".unity3d",
    ".bundle",
    ".assetbundle",
    ".assets",
    ".resS",
    ".resource",
    ".png",
    ".jpg",
    ".jpeg",
    ".tga",
    ".tex",
}

BODY_HINTS = ("body", "cf_body", "cm_body", "n_body", "skin", "torso", tr("report.module.text_a4bada062e"), tr("report.module.text_720c230fe9"))
HEAD_HINTS = ("head", "face", "cf_head", "cm_head", "kao", tr("report.module.text_367e94cdaa"), tr("report.module.text_925cf69369"), tr("report.module.text_e349ae1338"), tr("report.module.text_f366635ad2"))
EYE_HINTS = ("eye", "eyes", "hitomi", "pupil", "eyeline", "eyehi", tr("report.module.text_6191d800ec"))
MATERIAL_HINTS = ("mat", "material", "shader", "mtoon", tr("report.module.text_4e6cca9cf4"))
TEXTURE_HINTS = ("tex", "texture", "diffuse", "albedo", "maintex", "normal", "mask", tr("report.module.text_0e11b3c084"))


def _score_path(path: Path, hints: Sequence[str]) -> tuple[int, str]:
    text = path.as_posix().lower()
    score = 0
    hits: list[str] = []
    for hint in hints:
        if hint.lower() in text:
            score += 10
            hits.append(hint)
    # Prefer abdata/chara-ish paths when present.
    if "abdata" in text:
        score += 4
    if "chara" in text or "character" in text:
        score += 3
    if "custom" in text:
        score += 2
    return score, ", ".join(hits)


def _append_candidate(bucket: List[GameBaseResourceCandidate], kind: str, path: Path, score: int, reason: str) -> None:
    try:
        size = path.stat().st_size
    except Exception:
        size = 0
    bucket.append(GameBaseResourceCandidate(kind=kind, path=str(path), score=score, reason=reason, file_size=size))


def scan_game_base_resources(game_root: str | Path, *, game: str = "kk", max_files: int = 20000) -> GameBaseResourceIndex:
    """Build a lightweight index of possible base body/head/eye resources.

    This is intentionally a path-level index.  It does not unpack game assets or
    reverse-engineer runtime resources.  Stage 5 uses it to tell the user which
    game-body candidates exist and to prepare the later body-loader work.
    """
    root = Path(game_root or "")
    index = GameBaseResourceIndex(game=game, root=str(root))
    if not root.exists() or not root.is_dir():
        index.warnings.append(tr("report.scan_game_base_resources.text_75693bafae", value1=root))
        return index
    count = 0
    try:
        iterator = root.rglob("*")
        for path in iterator:
            if count >= max_files:
                index.warnings.append(tr("report.scan_game_base_resources.text_031ed58202", value1=max_files))
                break
            if not path.is_file():
                continue
            # Many Unity bundle files have no extension.  Keep small heuristic.
            suffix = path.suffix.lower()
            name = path.name.lower()
            if suffix and suffix not in RESOURCE_EXTS:
                continue
            if not suffix and not any(key in name or key in path.as_posix().lower() for key in ("body", "head", "eye", "face", "chara", "abdata")):
                continue
            count += 1
            body_score, body_reason = _score_path(path, BODY_HINTS)
            head_score, head_reason = _score_path(path, HEAD_HINTS)
            eye_score, eye_reason = _score_path(path, EYE_HINTS)
            mat_score, mat_reason = _score_path(path, MATERIAL_HINTS)
            tex_score, tex_reason = _score_path(path, TEXTURE_HINTS)
            if body_score >= 10:
                _append_candidate(index.body_candidates, tr("report.module.text_720c230fe9"), path, body_score, body_reason)
            if head_score >= 10:
                _append_candidate(index.head_candidates, tr("report.scan_game_base_resources.text_b79f50e0b1"), path, head_score, head_reason)
            if eye_score >= 10:
                _append_candidate(index.eye_candidates, tr("report.scan_game_base_resources.text_f3a75d548d"), path, eye_score, eye_reason)
            if mat_score >= 10:
                _append_candidate(index.material_candidates, tr("report.module.text_4e6cca9cf4"), path, mat_score, mat_reason)
            if tex_score >= 10 or suffix in {".png", ".jpg", ".jpeg", ".tga", ".tex"}:
                if tex_score >= 6 or any(k in path.as_posix().lower() for k in ("body", "face", "eye", "skin", "tex")):
                    _append_candidate(index.texture_candidates, tr("report.module.text_0e11b3c084"), path, max(tex_score, 6), tex_reason or tr("report.scan_game_base_resources.text_ad5a71066f"))
    except Exception as exc:
        index.warnings.append(tr("report.scan_game_base_resources.text_6f9a9985de", value1=exc))
    index.scanned_files = count
    for bucket in (index.body_candidates, index.head_candidates, index.eye_candidates, index.material_candidates, index.texture_candidates):
        bucket.sort(key=lambda c: (-c.score, c.path))
        del bucket[80:]
    if index.candidate_count == 0:
        index.warnings.append(tr("report.scan_game_base_resources.text_2501e615cd"))
    return index


def _safe_name(value: str, fallback: str = "part") -> str:
    text = str(value or "").strip() or fallback
    text = re.sub(r"[\\/:*?\"<>|\x00-\x1f]+", "_", text)
    text = re.sub(r"\s+", "_", text).strip("._ ") or fallback
    return text[:80]


def _write_obj(path: Path, name: str, vertices: list[tuple[float, float, float]], faces: list[tuple[int, ...]], color=(0.72, 0.74, 0.80)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    mtl_name = path.with_suffix(".mtl").name
    mat = _safe_name(name, "material")
    lines = [f"# OnionKoi procedural preview body part: {name}", f"mtllib {mtl_name}", f"o {name}", f"usemtl {mat}"]
    for x, y, z in vertices:
        lines.append(f"v {x:.6f} {y:.6f} {z:.6f}")
    for face in faces:
        # OBJ faces are 1-based.
        lines.append("f " + " ".join(str(i + 1) for i in face))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    mtl_lines = [
        "# OnionKoi procedural material",
        f"newmtl {mat}",
        f"Kd {float(color[0]):.6f} {float(color[1]):.6f} {float(color[2]):.6f}",
        "Ka 0.000000 0.000000 0.000000",
        "Ks 0.080000 0.080000 0.080000",
        "Ns 12.000000",
        "d 1.000000",
        "illum 2",
    ]
    path.with_suffix(".mtl").write_text("\n".join(mtl_lines) + "\n", encoding="utf-8")
    return path


def _ellipsoid_mesh(rx: float, ry: float, rz: float, cx=0.0, cy=0.0, cz=0.0, lat=12, lon=18) -> tuple[list[tuple[float, float, float]], list[tuple[int, ...]]]:
    verts: list[tuple[float, float, float]] = []
    faces: list[tuple[int, ...]] = []
    for i in range(lat + 1):
        theta = math.pi * i / lat
        y = math.cos(theta)
        r = math.sin(theta)
        for j in range(lon):
            phi = 2.0 * math.pi * j / lon
            verts.append((cx + rx * r * math.cos(phi), cy + ry * y, cz + rz * r * math.sin(phi)))
    for i in range(lat):
        for j in range(lon):
            a = i * lon + j
            b = i * lon + (j + 1) % lon
            c = (i + 1) * lon + (j + 1) % lon
            d = (i + 1) * lon + j
            faces.append((a, b, c, d))
    return verts, faces


def _cylinder_mesh(radius: float, height: float, cx=0.0, cy=0.0, cz=0.0, segments=16, axis="y") -> tuple[list[tuple[float, float, float]], list[tuple[int, ...]]]:
    verts: list[tuple[float, float, float]] = []
    faces: list[tuple[int, ...]] = []
    for k, half in enumerate((-height / 2.0, height / 2.0)):
        for j in range(segments):
            phi = 2.0 * math.pi * j / segments
            x = radius * math.cos(phi)
            z = radius * math.sin(phi)
            if axis == "x":
                verts.append((cx + half, cy + x, cz + z))
            elif axis == "z":
                verts.append((cx + x, cy + z, cz + half))
            else:
                verts.append((cx + x, cy + half, cz + z))
    for j in range(segments):
        a = j
        b = (j + 1) % segments
        c = segments + (j + 1) % segments
        d = segments + j
        faces.append((a, b, c, d))
    faces.append(tuple(range(segments - 1, -1, -1)))
    faces.append(tuple(range(segments, segments * 2)))
    return verts, faces


def generate_procedural_base_body(output_dir: str | Path, *, gender: str = "female") -> ProceduralBodyReport:
    """Generate a simple non-game mannequin as a safe base preview body.

    This is a temporary stage-5 placeholder.  It deliberately avoids extracting
    or redistributing game body assets.  Later stages can swap these OBJ files
    for real game-base resources when a reliable index is available.
    """
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    report = ProceduralBodyReport(output_dir=str(out))
    scale = 1.0 if str(gender).lower() != "male" else 1.08
    specs = [
        ("body_torso", _ellipsoid_mesh(0.34 * scale, 0.72, 0.20 * scale, cy=0.82), (0.67, 0.72, 0.86)),
        ("body_hip", _ellipsoid_mesh(0.38 * scale, 0.26, 0.22 * scale, cy=0.06), (0.62, 0.69, 0.84)),
        ("head", _ellipsoid_mesh(0.23 * scale, 0.27, 0.22 * scale, cy=1.74), (0.88, 0.78, 0.68)),
        ("neck", _cylinder_mesh(0.105 * scale, 0.22, cy=1.43), (0.80, 0.72, 0.64)),
        ("left_upper_arm", _cylinder_mesh(0.075 * scale, 0.62, cx=-0.50 * scale, cy=0.90, axis="y"), (0.64, 0.70, 0.86)),
        ("right_upper_arm", _cylinder_mesh(0.075 * scale, 0.62, cx=0.50 * scale, cy=0.90, axis="y"), (0.64, 0.70, 0.86)),
        ("left_leg", _cylinder_mesh(0.105 * scale, 0.92, cx=-0.16 * scale, cy=-0.50, axis="y"), (0.60, 0.66, 0.82)),
        ("right_leg", _cylinder_mesh(0.105 * scale, 0.92, cx=0.16 * scale, cy=-0.50, axis="y"), (0.60, 0.66, 0.82)),
        ("left_eye", _ellipsoid_mesh(0.035 * scale, 0.025, 0.020, cx=-0.075 * scale, cy=1.78, cz=-0.205, lat=8, lon=12), (0.08, 0.10, 0.14)),
        ("right_eye", _ellipsoid_mesh(0.035 * scale, 0.025, 0.020, cx=0.075 * scale, cy=1.78, cz=-0.205, lat=8, lon=12), (0.08, 0.10, 0.14)),
    ]
    for name, mesh, color in specs:
        vertices, faces = mesh
        path = _write_obj(out / f"{name}.obj", name, vertices, faces, color)
        report.obj_paths.append(str(path))
        report.part_names.append(name)
    report.warnings.append(tr("report.generate_procedural_base_body.text_8a34b37ead"))
    return report


def _find_obj_files(directory: Path) -> list[Path]:
    if not directory.exists():
        return []
    return sorted(directory.rglob("*.obj"), key=lambda p: (p.stat().st_size if p.exists() else 0), reverse=True)


def _norm_key(value: object) -> str:
    return "".join(ch.lower() for ch in str(value or "") if ch.isalnum())


def _find_obj_for_candidate(directory: Path, cand: CardComponentCandidate) -> Path | None:
    objs = _find_obj_files(directory)
    if not objs:
        return None
    keys = [_norm_key(cand.object_name), _norm_key(cand.path_id)]
    keys = [k for k in keys if k]
    if not keys:
        return objs[0]
    for obj in objs:
        name = _norm_key(obj.stem)
        if any(k in name for k in keys):
            return obj
    return objs[0]


def _candidate_priority(c: CardComponentCandidate) -> tuple[int, int, str]:
    order = {
        COMPONENT_BODY_SKIN: 0,
        COMPONENT_FACE_EYES: 1,
        COMPONENT_HAIR: 2,
        COMPONENT_UPPER_CLOTHES: 3,
        COMPONENT_LOWER_CLOTHES: 4,
        COMPONENT_FOOTWEAR: 5,
        COMPONENT_ACCESSORY: 6,
    }
    return (order.get(c.component_kind, 99), 0 if c.preview_ready else 1, c.object_name or c.resource_path)


def build_approximate_assembly(
    component_report: CardComponentPreviewReport,
    output_dir: str | Path,
    *,
    game_root: str | Path = "",
    game: str = "kk",
    include_body: bool = True,
    max_components: int = 12,
) -> ApproximateAssemblyReport:
    """Generate a stage-5 approximate assembly asset set.

    The function writes a procedural base body and exports a small, prioritized
    set of linked Mesh OBJ files from the component report.  It does not bind
    bones, apply skins, modify zipmods, or claim game-accurate output.
    """
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    report = ApproximateAssemblyReport(
        card_path=component_report.card_path,
        game=game,
        output_dir=str(out),
    )
    if game_root:
        report.base_resource_index = scan_game_base_resources(game_root, game=game)
    if include_body:
        body = generate_procedural_base_body(out / "base_body", gender="female")
        report.base_body_paths.extend(body.obj_paths)
        report.warnings.extend(body.warnings)

    candidates = [c for c in component_report.candidates if c.zipmod_path and c.preview_ready and c.object_type == "Mesh"]
    candidates.sort(key=_candidate_priority)
    used: set[tuple[str, str]] = set()
    for cand in candidates:
        if len(report.component_obj_paths) >= max_components:
            break
        key = (cand.zipmod_path, cand.path_id or cand.object_name)
        if key in used:
            continue
        used.add(key)
        try:
            zpath = Path(cand.zipmod_path)
            cache_dir = out / "components" / _safe_name(zpath.stem, "zipmod")
            export = export_zipmod_unity_previews(
                zpath,
                cache_dir,
                export_textures=False,
                export_sprites=False,
                export_meshes=True,
                max_meshes=80,
            )
            obj = _find_obj_for_candidate(Path(export.output_dir), cand)
            if obj:
                report.component_obj_paths.append(str(obj))
                report.component_count += 1
            else:
                report.skipped_count += 1
        except Exception as exc:
            report.failed_count += 1
            report.warnings.append(tr("report.build_approximate_assembly.text_8763c58f00", value1=cand.zipmod_file_name or cand.zipmod_path, value2=cand.object_name or cand.path_id, value3=exc))
    if not candidates:
        report.warnings.append(tr("report.build_approximate_assembly.text_94cd051d01"))
    return report


def assembly_report_to_json(report: ApproximateAssemblyReport) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2)


def save_assembly_report(path: str | Path, report: ApproximateAssemblyReport) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(assembly_report_to_json(report), encoding="utf-8")


def base_resource_index_to_text(index: GameBaseResourceIndex) -> str:
    lines = [
        tr("report.base_resource_index_to_text.text_7f1a1282d3"),
        tr("report.character_smart_preview_report_to_text.text_7500f8aa9d", value1=index.game.upper()),
        tr("report.base_resource_index_to_text.text_a91318cc33", value1=index.root),
        tr("report.base_resource_index_to_text.text_76dcb6d09a", value1=index.scanned_files),
        tr("report.base_resource_index_to_text.text_85ae3e6d32", value1=index.candidate_count),
        "",
    ]
    sections = [
        (tr("report.base_resource_index_to_text.text_3766205a85"), index.body_candidates),
        (tr("report.base_resource_index_to_text.text_c38b2c094a"), index.head_candidates),
        (tr("report.base_resource_index_to_text.text_1885eadf3b"), index.eye_candidates),
        (tr("report.base_resource_index_to_text.text_0fa667c4c0"), index.material_candidates),
        (tr("report.base_resource_index_to_text.text_471e671cf6"), index.texture_candidates),
    ]
    for title, items in sections:
        lines.append(f"{title}：{len(items)}")
        for item in items[:12]:
            lines.append(f"- score={item.score} | {Path(item.path).name} | {item.path}")
        if len(items) > 12:
            lines.append(tr("report.add_section.text_3e828976c2", value1=len(items) - 12))
        lines.append("")
    if index.warnings:
        lines.append(tr("report.character_smart_preview_report_to_text.text_3857afe0ca"))
        lines.extend(f"- {w}" for w in index.warnings)
    return "\n".join(lines)


def assembly_report_to_text(report: ApproximateAssemblyReport) -> str:
    lines = [
        tr("report.assembly_report_to_text.text_15353bcd6b"),
        tr("report.character_smart_preview_report_to_text.text_fc889159aa", value1=report.card_path or '-'),
        tr("report.character_smart_preview_report_to_text.text_7500f8aa9d", value1=report.game.upper()),
        tr("report.character_auto_preview_report_to_text.text_4f432b2f12", value1=report.output_dir),
        tr("report.assembly_report_to_text.text_635ed67ca0", value1=len(report.base_body_paths)),
        tr("report.assembly_report_to_text.text_aba1b33fcc", value1=len(report.component_obj_paths)),
        tr("report.assembly_report_to_text.text_3fd09959f8", value1=report.component_count),
        tr("report.assembly_report_to_text.text_562ed623b7", value1=report.skipped_count),
        tr("report.assembly_report_to_text.text_c8b00ba32c", value1=report.failed_count),
        "",
    ]
    if report.base_resource_index:
        lines.append(
            tr("report.assembly_report_to_text.text_55d13f9f5d", value1=report.base_resource_index.candidate_count, value2=report.base_resource_index.scanned_files)
        )
        lines.append("")
    if report.base_body_paths:
        lines.append(tr("report.assembly_report_to_text.text_cf0cef0f7f"))
        for path in report.base_body_paths:
            lines.append(f"- {path}")
        lines.append("")
    if report.component_obj_paths:
        lines.append(tr("report.assembly_report_to_text.text_4949f6a0b2"))
        for path in report.component_obj_paths[:40]:
            lines.append(f"- {path}")
        if len(report.component_obj_paths) > 40:
            lines.append(tr("report.character_smart_preview_report_to_text.text_d018e8db19", value1=len(report.component_obj_paths) - 40))
        lines.append("")
    if report.warnings:
        lines.append(tr("report.character_smart_preview_report_to_text.text_3857afe0ca"))
        lines.extend(f"- {w}" for w in report.warnings)
    return "\n".join(lines)
