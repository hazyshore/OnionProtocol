from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .commands import PreviewCommand, PreviewCommandStack
from .document import PreviewDocument, PreviewSourceRef


PATCH_PLAN_SCHEMA = "onion-preview-patch-plan-v1"


@dataclass
class PreviewPatchOperation:
    kind: str
    label: str
    target_kind: str
    target_id: str
    field_path: str
    old_value: Any = None
    new_value: Any = None
    source_ref: PreviewSourceRef = field(default_factory=PreviewSourceRef)
    writeback_status: str = "planned_only"
    risk: str = "medium"
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["source_ref"] = asdict(self.source_ref)
        return data


@dataclass
class PreviewPatchPlan:
    schema: str = PATCH_PLAN_SCHEMA
    title: str = ""
    created_at: str = ""
    operation_count: int = 0
    writeback_enabled: bool = False
    operations: list[PreviewPatchOperation] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "title": self.title,
            "created_at": self.created_at,
            "operation_count": len(self.operations),
            "writeback_enabled": self.writeback_enabled,
            "operations": [operation.to_dict() for operation in self.operations],
            "warnings": list(self.warnings),
        }


def build_preview_patch_plan(
    document: PreviewDocument,
    command_stack: PreviewCommandStack | None = None,
    *,
    commands: Iterable[PreviewCommand | dict[str, Any]] | None = None,
) -> PreviewPatchPlan:
    plan = PreviewPatchPlan(
        title=document.title,
        created_at=datetime.now(timezone.utc).isoformat(),
        warnings=[
            "PatchPlan is review-only. AssetBundle writeback is not implemented.",
            "Operations without PathID/source refs need manual binding before writeback.",
        ],
    )
    command_items: Iterable[PreviewCommand | dict[str, Any]]
    if commands is not None:
        command_items = commands
    elif command_stack is not None:
        command_items = command_stack.applied_commands
    else:
        command_items = []
    for command in command_items:
        data = command.to_dict() if hasattr(command, "to_dict") else dict(command)
        operation = _operation_from_command(document, data)
        if operation is not None:
            plan.operations.append(operation)
    plan.operation_count = len(plan.operations)
    if not plan.operations:
        plan.warnings.append("No applied preview edits were found.")
    return plan


def save_preview_patch_plan(plan: PreviewPatchPlan, path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(plan.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    target.with_suffix(".md").write_text(preview_patch_plan_to_text(plan), encoding="utf-8")
    return target


def preview_patch_plan_to_text(plan: PreviewPatchPlan) -> str:
    lines = [
        "# Preview Patch Plan",
        "",
        f"Title: {plan.title or '-'}",
        f"Created: {plan.created_at or '-'}",
        f"Operations: {len(plan.operations)}",
        f"Writeback enabled: {'yes' if plan.writeback_enabled else 'no'}",
        "",
        "## Operations",
    ]
    if not plan.operations:
        lines.append("- none")
    for index, operation in enumerate(plan.operations, start=1):
        ref = operation.source_ref
        target = f"{operation.target_kind} {operation.target_id}"
        if ref.path_id:
            target += f" | PathID={ref.path_id}"
        if ref.object_name:
            target += f" | {ref.object_name}"
        lines.extend(
            [
                f"{index}. {operation.label}",
                f"   - Target: {target}",
                f"   - Field: {operation.field_path}",
                f"   - Old: {_short_value(operation.old_value)}",
                f"   - New: {_short_value(operation.new_value)}",
                f"   - Status: {operation.writeback_status} | Risk: {operation.risk}",
            ]
        )
        if ref.source_path:
            lines.append(f"   - Source: {ref.source_path}")
        if operation.notes:
            lines.append("   - Notes: " + " | ".join(operation.notes))
    if plan.warnings:
        lines.extend(["", "## Warnings"])
        lines.extend(f"- {item}" for item in plan.warnings)
    return "\n".join(lines) + "\n"


def _operation_from_command(document: PreviewDocument, data: dict[str, Any]) -> PreviewPatchOperation | None:
    kind = str(data.get("kind") or "")
    label = str(data.get("label") or kind or "Edit")
    if kind == "set_renderer_enabled":
        renderer_id = str(data.get("renderer_id") or "")
        renderer = document.renderers.get(renderer_id)
        return PreviewPatchOperation(
            kind=kind,
            label=label,
            target_kind="SkinnedMeshRenderer" if renderer and renderer.renderer_type == "SkinnedMeshRenderer" else "Renderer",
            target_id=renderer_id,
            field_path="m_Enabled",
            old_value=bool(data.get("old_enabled")),
            new_value=bool(data.get("new_enabled")),
            source_ref=renderer.source_ref if renderer else PreviewSourceRef(),
            risk=_risk_for_ref(renderer.source_ref if renderer else PreviewSourceRef(), "low"),
            notes=_notes_for_ref(renderer.source_ref if renderer else PreviewSourceRef()),
        )
    if kind == "set_material_color":
        material_id = str(data.get("material_id") or "")
        material = document.materials.get(material_id)
        return PreviewPatchOperation(
            kind=kind,
            label=label,
            target_kind="Material",
            target_id=material_id,
            field_path="m_SavedProperties.m_Colors",
            old_value=list(data.get("old_color") or []),
            new_value=list(data.get("new_color") or []),
            source_ref=material.source_ref if material else PreviewSourceRef(),
            risk=_risk_for_ref(material.source_ref if material else PreviewSourceRef(), "medium"),
            notes=["Exact shader color slot still needs mapping before writeback.", *_notes_for_ref(material.source_ref if material else PreviewSourceRef())],
        )
    if kind == "set_texture_path":
        texture_id = str(data.get("texture_id") or "")
        texture = document.textures.get(texture_id)
        return PreviewPatchOperation(
            kind=kind,
            label=label,
            target_kind="Texture2D",
            target_id=texture_id,
            field_path="Texture2D image payload / material texture reference",
            old_value=str(data.get("old_path") or ""),
            new_value=str(data.get("new_path") or ""),
            source_ref=texture.source_ref if texture else PreviewSourceRef(),
            risk=_risk_for_ref(texture.source_ref if texture else PreviewSourceRef(), "high"),
            notes=["Texture import/compression format is not implemented yet.", *_notes_for_ref(texture.source_ref if texture else PreviewSourceRef())],
        )
    if kind == "set_material_texture_path":
        material_id = str(data.get("material_id") or "")
        material = document.materials.get(material_id)
        return PreviewPatchOperation(
            kind=kind,
            label=label,
            target_kind="Material",
            target_id=material_id,
            field_path="m_SavedProperties.m_TexEnvs",
            old_value=str(data.get("old_path") or ""),
            new_value=str(data.get("new_path") or ""),
            source_ref=material.source_ref if material else PreviewSourceRef(),
            risk=_risk_for_ref(material.source_ref if material else PreviewSourceRef(), "high"),
            notes=["Texture slot selection still needs explicit shader-property binding.", *_notes_for_ref(material.source_ref if material else PreviewSourceRef())],
        )
    if kind == "set_transform":
        node_id = str(data.get("node_id") or "")
        node = document.nodes.get(node_id)
        source_ref = _transform_ref_for_node(node_id, node.source_ref if node else PreviewSourceRef())
        return PreviewPatchOperation(
            kind=kind,
            label=label,
            target_kind="Transform",
            target_id=node_id,
            field_path="m_LocalPosition / m_LocalRotation / m_LocalScale",
            old_value={
                "position": list(data.get("old_position") or []),
                "rotation": list(data.get("old_rotation") or []),
                "scale": list(data.get("old_scale") or []),
            },
            new_value={
                "position": list(data.get("new_position") or []),
                "rotation": list(data.get("new_rotation") or []),
                "scale": list(data.get("new_scale") or []),
            },
            source_ref=source_ref,
            risk=_risk_for_ref(source_ref, "medium"),
            notes=["Current preview transform may be geometry-baked; Unity Transform writeback needs exact target transform.", *_notes_for_ref(source_ref)],
        )
    return None


def _risk_for_ref(ref: PreviewSourceRef, fallback: str) -> str:
    if not ref.path_id:
        return "blocked"
    return fallback


def _notes_for_ref(ref: PreviewSourceRef) -> list[str]:
    notes: list[str] = []
    if not ref.path_id:
        notes.append("No PathID is bound for this target.")
    if not ref.source_path and not ref.bundle_path:
        notes.append("No source file or bundle path is bound for this target.")
    return notes


def _transform_ref_for_node(node_id: str, ref: PreviewSourceRef) -> PreviewSourceRef:
    prefix = "unity:transform:"
    if node_id.startswith(prefix):
        path_id = node_id[len(prefix) :].strip()
        if path_id:
            return replace(ref, type_name="Transform", path_id=path_id)
    return ref


def _short_value(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False)
    if len(text) > 180:
        return text[:177] + "..."
    return text
