from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from .document import PreviewDocument


class PreviewCommand:
    label = "Edit"

    def redo(self) -> bool:
        raise NotImplementedError

    def undo(self) -> bool:
        raise NotImplementedError

    def to_dict(self) -> dict:
        return {"kind": self.__class__.__name__, "label": self.label}


class PreviewCommandStack:
    def __init__(self):
        self._undo: list[PreviewCommand] = []
        self._redo: list[PreviewCommand] = []

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    @property
    def undo_label(self) -> str:
        return self._undo[-1].label if self._undo else ""

    @property
    def redo_label(self) -> str:
        return self._redo[-1].label if self._redo else ""

    @property
    def applied_commands(self) -> tuple[PreviewCommand, ...]:
        return tuple(self._undo)

    def clear(self) -> None:
        self._undo.clear()
        self._redo.clear()

    def to_dict(self) -> dict:
        return {
            "undo": [command.to_dict() for command in self._undo],
            "redo": [command.to_dict() for command in self._redo],
        }

    def execute(self, command: PreviewCommand) -> bool:
        if not command.redo():
            return False
        self._undo.append(command)
        self._redo.clear()
        return True

    def undo(self) -> bool:
        if not self._undo:
            return False
        command = self._undo.pop()
        if command.undo():
            self._redo.append(command)
            return True
        self._undo.append(command)
        return False

    def redo(self) -> bool:
        if not self._redo:
            return False
        command = self._redo.pop()
        if command.redo():
            self._undo.append(command)
            return True
        self._redo.append(command)
        return False


def command_stack_from_dict(document: PreviewDocument, data: dict) -> PreviewCommandStack:
    stack = PreviewCommandStack()
    stack._undo = [
        command
        for command in (_command_from_dict(document, item) for item in data.get("undo") or [])
        if command is not None
    ]
    stack._redo = [
        command
        for command in (_command_from_dict(document, item) for item in data.get("redo") or [])
        if command is not None
    ]
    return stack


def _command_from_dict(document: PreviewDocument, data: dict) -> PreviewCommand | None:
    if not isinstance(data, dict):
        return None
    kind = str(data.get("kind") or "")
    if kind == "set_renderer_enabled":
        return SetRendererEnabledCommand(
            document=document,
            renderer_id=str(data.get("renderer_id") or ""),
            old_enabled=bool(data.get("old_enabled")),
            new_enabled=bool(data.get("new_enabled")),
            label=str(data.get("label") or "Set Renderer Enabled"),
        )
    if kind == "set_material_color":
        return SetMaterialColorCommand(
            document=document,
            material_id=str(data.get("material_id") or ""),
            old_color=tuple(data.get("old_color") or ()),
            new_color=tuple(data.get("new_color") or ()),
            label=str(data.get("label") or "Set Material Color"),
        )
    if kind == "set_texture_path":
        return SetTexturePathCommand(
            document=document,
            texture_id=str(data.get("texture_id") or ""),
            old_path=str(data.get("old_path") or ""),
            new_path=str(data.get("new_path") or ""),
            label=str(data.get("label") or "Set Texture Path"),
        )
    if kind == "set_material_texture_path":
        return SetMaterialTexturePathCommand(
            document=document,
            material_id=str(data.get("material_id") or ""),
            old_path=str(data.get("old_path") or ""),
            new_path=str(data.get("new_path") or ""),
            label=str(data.get("label") or "Set Material Texture"),
        )
    if kind == "set_transform":
        return SetNodeTransformCommand(
            document=document,
            node_id=str(data.get("node_id") or ""),
            old_position=tuple(data.get("old_position") or ()),
            old_rotation=tuple(data.get("old_rotation") or ()),
            old_scale=tuple(data.get("old_scale") or ()),
            new_position=tuple(data.get("new_position") or ()),
            new_rotation=tuple(data.get("new_rotation") or ()),
            new_scale=tuple(data.get("new_scale") or ()),
            label=str(data.get("label") or "Set Transform"),
        )
    return None


@dataclass
class SetRendererEnabledCommand(PreviewCommand):
    document: PreviewDocument
    renderer_id: str
    old_enabled: bool
    new_enabled: bool
    label: str = "Set Renderer Enabled"

    def redo(self) -> bool:
        return self.document.set_renderer_enabled(self.renderer_id, self.new_enabled)

    def undo(self) -> bool:
        return self.document.set_renderer_enabled(self.renderer_id, self.old_enabled)

    def to_dict(self) -> dict:
        return {
            "kind": "set_renderer_enabled",
            "label": self.label,
            "renderer_id": self.renderer_id,
            "old_enabled": self.old_enabled,
            "new_enabled": self.new_enabled,
        }


@dataclass
class SetMaterialColorCommand(PreviewCommand):
    document: PreviewDocument
    material_id: str
    old_color: Sequence[float]
    new_color: Sequence[float]
    label: str = "Set Material Color"

    def redo(self) -> bool:
        return self.document.set_material_color(self.material_id, self.new_color)

    def undo(self) -> bool:
        return self.document.set_material_color(self.material_id, self.old_color)

    def to_dict(self) -> dict:
        return {
            "kind": "set_material_color",
            "label": self.label,
            "material_id": self.material_id,
            "old_color": list(self.old_color),
            "new_color": list(self.new_color),
        }


@dataclass
class SetTexturePathCommand(PreviewCommand):
    document: PreviewDocument
    texture_id: str
    old_path: str
    new_path: str
    label: str = "Set Texture Path"

    def redo(self) -> bool:
        return self.document.set_texture_path(self.texture_id, self.new_path)

    def undo(self) -> bool:
        return self.document.set_texture_path(self.texture_id, self.old_path)

    def to_dict(self) -> dict:
        return {
            "kind": "set_texture_path",
            "label": self.label,
            "texture_id": self.texture_id,
            "old_path": self.old_path,
            "new_path": self.new_path,
        }


@dataclass
class SetMaterialTexturePathCommand(PreviewCommand):
    document: PreviewDocument
    material_id: str
    old_path: str
    new_path: str
    label: str = "Set Material Texture"

    def redo(self) -> bool:
        return self.document.set_material_texture_path(self.material_id, self.new_path)

    def undo(self) -> bool:
        return self.document.set_material_texture_path(self.material_id, self.old_path)

    def to_dict(self) -> dict:
        return {
            "kind": "set_material_texture_path",
            "label": self.label,
            "material_id": self.material_id,
            "old_path": self.old_path,
            "new_path": self.new_path,
        }


@dataclass
class SetNodeTransformCommand(PreviewCommand):
    document: PreviewDocument
    node_id: str
    old_position: Sequence[float]
    old_rotation: Sequence[float]
    old_scale: Sequence[float]
    new_position: Sequence[float]
    new_rotation: Sequence[float]
    new_scale: Sequence[float]
    label: str = "Set Transform"

    def redo(self) -> bool:
        return self.document.set_node_transform(
            self.node_id,
            position=self.new_position,
            rotation=self.new_rotation,
            scale=self.new_scale,
        )

    def undo(self) -> bool:
        return self.document.set_node_transform(
            self.node_id,
            position=self.old_position,
            rotation=self.old_rotation,
            scale=self.old_scale,
        )

    def to_dict(self) -> dict:
        return {
            "kind": "set_transform",
            "label": self.label,
            "node_id": self.node_id,
            "old_position": list(self.old_position),
            "old_rotation": list(self.old_rotation),
            "old_scale": list(self.old_scale),
            "new_position": list(self.new_position),
            "new_rotation": list(self.new_rotation),
            "new_scale": list(self.new_scale),
        }
