from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any

from .project import (
    AssetEditOperation,
    BoneEditOperation,
    EditorTransaction,
    FrameEditOperation,
    MacroDocument,
    ModProject,
    MorphEditOperation,
    RendererEditOperation,
    save_mod_project,
)


MACRO_COMMAND_TYPES = {
    "renderer",
    "frame",
    "bone",
    "morph",
    "asset",
}


def _operation_groups(project: ModProject) -> dict[str, list[Any]]:
    return {
        "renderer": project.renderer_operations,
        "frame": project.frame_operations,
        "bone": project.bone_operations,
        "morph": project.morph_operations,
        "asset": project.asset_operations,
    }


def editor_input_fingerprint(project: ModProject) -> str:
    payload = {
        "schema": project.schema_version,
        "template": asdict(project.builtin_template),
        "donor": asdict(project.component_donor),
        "scenes": [asdict(item) for item in project.imported_scenes],
        "operations": {
            name: [asdict(item) for item in values]
            for name, values in _operation_groups(project).items()
        },
    }
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def begin_editor_transaction(project: ModProject, name: str = "") -> EditorTransaction:
    operation_ids = [
        item.operation_id
        for values in _operation_groups(project).values()
        for item in values
        if item.enabled
    ]
    transaction = EditorTransaction(
        name=name.strip() or f"编辑事务 {len(project.editor_transactions) + 1}",
        baseline_sha256=(
            project.builtin_template.bundle_sha256
            or project.component_donor.bundle_sha256
            or project.source_sha256
        ),
        input_fingerprint=editor_input_fingerprint(project),
        operation_ids=operation_ids,
    )
    project.editor_transactions.append(transaction)
    save_mod_project(project)
    return transaction


def create_macro_document(project: ModProject, name: str) -> MacroDocument:
    commands = []
    for kind, values in _operation_groups(project).items():
        for operation in values:
            if operation.enabled:
                commands.append(
                    {
                        "kind": kind,
                        "operation": asdict(operation),
                    }
                )
    macro = MacroDocument(
        name=name.strip() or "未命名宏",
        baseline_sha256=(
            project.builtin_template.bundle_sha256
            or project.component_donor.bundle_sha256
            or project.source_sha256
        ),
        commands=commands,
        created_at=datetime.now(timezone.utc).isoformat(),
    )
    project.macro_documents.append(macro)
    save_mod_project(project)
    return macro


def replay_macro_document(
    project: ModProject,
    macro: MacroDocument,
    *,
    require_baseline_match: bool = True,
) -> list[str]:
    current_baseline = (
        project.builtin_template.bundle_sha256
        or project.component_donor.bundle_sha256
        or project.source_sha256
    )
    if (
        require_baseline_match
        and macro.baseline_sha256
        and macro.baseline_sha256.casefold() != current_baseline.casefold()
    ):
        raise ValueError("宏的 Bundle Baseline 哈希与当前项目不一致。")
    constructors = {
        "renderer": RendererEditOperation.from_dict,
        "frame": FrameEditOperation.from_dict,
        "bone": BoneEditOperation.from_dict,
        "morph": MorphEditOperation.from_dict,
        "asset": AssetEditOperation.from_dict,
    }
    groups = _operation_groups(project)
    pending: list[tuple[str, Any]] = []
    known_scene_ids = {item.resource_id for item in project.imported_scenes}
    known_path_ids = {item.path_id for item in project.bundle_documents}
    for command in macro.commands:
        kind = str(command.get("kind") or "")
        if kind not in MACRO_COMMAND_TYPES:
            raise ValueError(f"宏包含非白名单命令：{kind}")
        operation = constructors[kind](dict(command.get("operation") or {}))
        # A replay always receives a new operation ID while keeping stable
        # resource/path targets.  Missing exact targets are never guessed.
        operation.operation_id = __import__("uuid").uuid4().hex
        scene_id = str(getattr(operation, "source_scene_id", ""))
        if scene_id and scene_id not in known_scene_ids:
            raise ValueError(f"宏来源场景不存在：{scene_id}")
        target_path_id = int(getattr(operation, "target_path_id", 0) or 0)
        if target_path_id and known_path_ids and target_path_id not in known_path_ids:
            raise ValueError(f"宏目标 PathID 不存在：{target_path_id}")
        pending.append((kind, operation))
    inserted: list[str] = []
    for kind, operation in pending:
        groups[kind].append(operation)
        inserted.append(operation.operation_id)
    project.bundle_patch_artifact.stale = True
    project.build_options.pop("bundle_outputs", None)
    save_mod_project(project)
    return inserted


def set_transaction_enabled(
    project: ModProject, transaction_id: str, enabled: bool
) -> bool:
    """Undo or redo one transaction without mutating its operation definitions."""

    transaction = next(
        (
            item
            for item in project.editor_transactions
            if item.transaction_id == transaction_id
        ),
        None,
    )
    if transaction is None:
        return False
    operation_ids = set(transaction.operation_ids)
    changed = False
    for values in _operation_groups(project).values():
        for operation in values:
            if operation.operation_id in operation_ids:
                operation.enabled = bool(enabled)
                changed = True
    if not changed and operation_ids:
        return False
    transaction.status = "pending" if enabled else "undone"
    project.bundle_patch_artifact.stale = True
    project.build_options.pop("bundle_outputs", None)
    save_mod_project(project)
    return True


def undo_editor_transaction(project: ModProject, transaction_id: str) -> bool:
    return set_transaction_enabled(project, transaction_id, False)


def redo_editor_transaction(project: ModProject, transaction_id: str) -> bool:
    return set_transaction_enabled(project, transaction_id, True)


def set_operation_enabled(
    project: ModProject, operation_id: str, enabled: bool
) -> bool:
    for values in _operation_groups(project).values():
        for operation in values:
            if operation.operation_id == operation_id:
                operation.enabled = bool(enabled)
                project.bundle_patch_artifact.stale = True
                project.build_options.pop("bundle_outputs", None)
                save_mod_project(project)
                return True
    return False
