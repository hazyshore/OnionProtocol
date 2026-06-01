from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .context import default_base_dump_roots
from .patch_plan import PATCH_PLAN_SCHEMA, PreviewPatchOperation, PreviewPatchPlan


PATCH_VALIDATION_SCHEMA = "onion-preview-patch-validation-v1"


@dataclass
class PreviewPatchValidationItem:
    operation_index: int
    kind: str
    label: str
    target_kind: str
    path_id: str
    field_path: str
    status: str
    dump_path: str = ""
    details: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PreviewPatchValidationReport:
    schema: str = PATCH_VALIDATION_SCHEMA
    patch_schema: str = PATCH_PLAN_SCHEMA
    title: str = ""
    created_at: str = ""
    dump_roots: list[str] = field(default_factory=list)
    ok_count: int = 0
    warning_count: int = 0
    blocked_count: int = 0
    items: list[PreviewPatchValidationItem] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        self._refresh_counts()
        return {
            "schema": self.schema,
            "patch_schema": self.patch_schema,
            "title": self.title,
            "created_at": self.created_at,
            "dump_roots": list(self.dump_roots),
            "ok_count": self.ok_count,
            "warning_count": self.warning_count,
            "blocked_count": self.blocked_count,
            "items": [item.to_dict() for item in self.items],
            "warnings": list(self.warnings),
        }

    def _refresh_counts(self) -> None:
        self.ok_count = sum(1 for item in self.items if item.status == "ok")
        self.warning_count = sum(1 for item in self.items if item.status == "warning")
        self.blocked_count = sum(1 for item in self.items if item.status == "blocked")


def validate_preview_patch_plan(
    plan: PreviewPatchPlan | dict[str, Any],
    *,
    project_root: str | Path | None = None,
    dump_roots: Iterable[str | Path] | None = None,
) -> PreviewPatchValidationReport:
    plan_data = plan.to_dict() if isinstance(plan, PreviewPatchPlan) else plan
    root = Path(project_root) if project_root else Path.cwd()
    roots = [Path(path) for path in dump_roots] if dump_roots is not None else _default_validation_dump_roots(root)
    report = PreviewPatchValidationReport(
        patch_schema=str(plan_data.get("schema") or ""),
        title=str(plan_data.get("title") or ""),
        created_at=datetime.now(timezone.utc).isoformat(),
        dump_roots=[str(path) for path in roots],
        warnings=[
            "Validation is read-only. It does not modify AssetBundle files.",
            "Warnings must be resolved before enabling writeback.",
        ],
    )
    if plan_data.get("schema") != PATCH_PLAN_SCHEMA:
        report.warnings.append(f"Unexpected patch plan schema: {plan_data.get('schema')}")
    for index, raw in enumerate(plan_data.get("operations") or [], start=1):
        if isinstance(raw, PreviewPatchOperation):
            operation = raw.to_dict()
        elif isinstance(raw, dict):
            operation = raw
        else:
            continue
        report.items.append(_validate_operation(index, operation, roots))
    report._refresh_counts()
    return report


def load_preview_patch_plan(path: str | Path) -> dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Patch plan must be a JSON object: {path}")
    return data


def save_preview_patch_validation(report: PreviewPatchValidationReport, path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    target.with_suffix(".md").write_text(preview_patch_validation_to_text(report), encoding="utf-8")
    return target


def preview_patch_validation_to_text(report: PreviewPatchValidationReport) -> str:
    report._refresh_counts()
    lines = [
        "# Preview Patch Validation",
        "",
        f"Title: {report.title or '-'}",
        f"Created: {report.created_at or '-'}",
        f"OK: {report.ok_count}",
        f"Warning: {report.warning_count}",
        f"Blocked: {report.blocked_count}",
        "",
        "## Items",
    ]
    if not report.items:
        lines.append("- none")
    for item in report.items:
        lines.extend(
            [
                f"{item.operation_index}. [{item.status}] {item.label}",
                f"   - Target: {item.target_kind} PathID={item.path_id or '-'}",
                f"   - Field: {item.field_path}",
            ]
        )
        if item.dump_path:
            lines.append(f"   - Dump: {item.dump_path}")
        if item.details:
            lines.append("   - Details: " + " | ".join(item.details))
    if report.dump_roots:
        lines.extend(["", "## Dump Roots"])
        lines.extend(f"- {path}" for path in report.dump_roots)
    if report.warnings:
        lines.extend(["", "## Warnings"])
        lines.extend(f"- {item}" for item in report.warnings)
    return "\n".join(lines) + "\n"


def _validate_operation(index: int, operation: dict[str, Any], roots: list[Path]) -> PreviewPatchValidationItem:
    source_ref = operation.get("source_ref") if isinstance(operation.get("source_ref"), dict) else {}
    path_id = str(source_ref.get("path_id") or "").strip()
    target_kind = str(operation.get("target_kind") or "")
    field_path = str(operation.get("field_path") or "")
    item = PreviewPatchValidationItem(
        operation_index=index,
        kind=str(operation.get("kind") or ""),
        label=str(operation.get("label") or ""),
        target_kind=target_kind,
        path_id=path_id,
        field_path=field_path,
        status="blocked",
    )
    if not path_id:
        item.details.append("No PathID is bound for this operation.")
        return item

    dump_path = _resolve_dump_file(source_ref, target_kind, roots)
    if dump_path is None:
        item.details.append("No matching text dump object was found for this PathID.")
        return item
    item.dump_path = str(dump_path)

    text = _read_text_dump(dump_path)
    if text is None:
        item.details.append("Matched object is not a readable text dump.")
        return item

    status, details = _validate_field(item.kind, target_kind, field_path, text, operation)
    item.status = status
    item.details.extend(details)
    return item


def _resolve_dump_file(source_ref: dict[str, Any], target_kind: str, roots: list[Path]) -> Path | None:
    source_path = Path(str(source_ref.get("source_path") or ""))
    if source_path.exists() and source_path.is_file() and _looks_text_dump(source_path):
        return source_path
    path_id = str(source_ref.get("path_id") or "").strip()
    if not path_id:
        return None
    type_names = _candidate_type_dirs(target_kind, str(source_ref.get("type_name") or ""))
    for root in roots:
        for type_name in type_names:
            directory = root / type_name
            if not directory.exists() or not directory.is_dir():
                continue
            candidates = sorted(directory.glob(f"*#{path_id}.*"))
            candidates.extend(sorted(directory.glob(f"*# {path_id}.*")))
            candidates = [path for path in candidates if path.is_file()]
            text_candidates = [path for path in candidates if _looks_text_dump(path)]
            if text_candidates:
                return text_candidates[0]
            if candidates:
                return candidates[0]
    return None


def _candidate_type_dirs(target_kind: str, source_type: str) -> list[str]:
    values: list[str] = []
    for value in (target_kind, source_type):
        value = value.strip()
        if value and value not in values:
            values.append(value)
    if target_kind == "Renderer":
        values.extend(["SkinnedMeshRenderer", "MeshRenderer"])
    elif target_kind == "Material":
        values.append("Material")
    elif target_kind == "Texture2D":
        values.append("Texture2D")
    elif target_kind == "Transform":
        values.extend(["Transform", "GameObject"])
    out: list[str] = []
    for value in values:
        if value and value not in out:
            out.append(value)
    return out


def _default_validation_dump_roots(project_root: Path) -> list[Path]:
    found: list[Path] = []
    seen: set[str] = set()

    def add(path: Path) -> None:
        key = str(path.resolve()).lower() if path.exists() else str(path).lower()
        if path.exists() and path.is_dir() and key not in seen:
            found.append(path)
            seen.add(key)

    for path in default_base_dump_roots(project_root):
        add(path)
    dump_root = project_root / "54 dump"
    if dump_root.exists() and dump_root.is_dir():
        for child in sorted(dump_root.iterdir(), key=lambda item: item.name.lower()):
            if not child.is_dir():
                continue
            if any((child / name).exists() for name in ("SkinnedMeshRenderer", "MeshRenderer", "Transform", "GameObject", "Material", "Texture2D")):
                add(child)
    return found


def _validate_field(
    kind: str,
    target_kind: str,
    field_path: str,
    text: str,
    operation: dict[str, Any],
) -> tuple[str, list[str]]:
    if kind == "set_renderer_enabled" or field_path == "m_Enabled":
        if "bool m_Enabled" in text:
            return "ok", ["Renderer enabled field found."]
        return "blocked", ["Renderer enabled field was not found."]
    if kind == "set_transform":
        missing = [
            marker
            for marker in ("Vector3f m_LocalPosition", "Quaternionf m_LocalRotation", "Vector3f m_LocalScale")
            if marker not in text
        ]
        if missing:
            return "blocked", ["Missing transform fields: " + ", ".join(missing)]
        return "ok", ["Transform position/rotation/scale fields found."]
    if kind == "set_material_color":
        if "m_SavedProperties" not in text:
            return "blocked", ["Material saved properties block was not found."]
        if "m_Colors" not in text:
            return "blocked", ["Material color property list was not found."]
        slot_names = _string_first_values(text)
        if any(name in slot_names for name in ("_Color", "_MainColor", "_TintColor")):
            return "ok", ["Material color list found with a common color slot."]
        return "warning", ["Material color list found, but exact shader color slot is unresolved."]
    if kind in {"set_texture_path", "set_material_texture_path"}:
        details: list[str] = []
        if target_kind == "Texture2D":
            if "Texture2D Base" not in text and "Texture2D" not in text[:80]:
                return "blocked", ["Texture2D dump header was not found."]
            new_path = Path(str(operation.get("new_value") or ""))
            if new_path and str(new_path) and not new_path.exists():
                return "blocked", [f"New texture file does not exist: {new_path}"]
            return "warning", ["Texture2D object exists, but image format/compression writeback is not implemented."]
        if "m_SavedProperties" not in text:
            return "blocked", ["Material saved properties block was not found."]
        if "m_TexEnvs" not in text:
            return "blocked", ["Material texture environment list was not found."]
        new_path = Path(str(operation.get("new_value") or ""))
        if new_path and str(new_path):
            details.append("New texture file exists." if new_path.exists() else f"New texture file does not exist: {new_path}")
        details.append("Material texture list found, but exact shader texture slot is unresolved.")
        return ("warning" if all("does not exist" not in item for item in details) else "blocked"), details
    return "warning", ["No specialized field validator exists for this operation kind."]


def _string_first_values(text: str) -> set[str]:
    import re

    return set(re.findall(r'string\s+first\s*=\s*"([^"]+)"', text))


def _looks_text_dump(path: Path) -> bool:
    if path.suffix.lower() in {".txt", ".json", ".xml", ".yaml", ".yml"}:
        return True
    try:
        data = path.read_bytes()[:512]
    except Exception:
        return False
    if b"\x00" in data:
        return False
    try:
        data.decode("utf-8")
        return True
    except Exception:
        return False


def _read_text_dump(path: Path) -> str | None:
    if not _looks_text_dump(path):
        return None
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return None
