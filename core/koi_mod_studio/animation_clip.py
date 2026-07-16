from __future__ import annotations

import copy
import math
from typing import Any


def _linear_value(keys: list[dict[str, Any]], time: float) -> float:
    if not keys:
        return 0.0
    ordered = sorted(keys, key=lambda item: float(item.get("time", 0.0)))
    if time <= float(ordered[0].get("time", 0.0)):
        return float(ordered[0].get("value", 0.0))
    if time >= float(ordered[-1].get("time", 0.0)):
        return float(ordered[-1].get("value", 0.0))
    for left, right in zip(ordered, ordered[1:]):
        left_time = float(left.get("time", 0.0))
        right_time = float(right.get("time", 0.0))
        if left_time <= time <= right_time:
            span = max(right_time - left_time, 1e-12)
            amount = (time - left_time) / span
            return float(left.get("value", 0.0)) * (1.0 - amount) + float(
                right.get("value", 0.0)
            ) * amount
    return 0.0


def _times(curves: list[list[dict[str, Any]]]) -> list[float]:
    values = {
        round(float(key.get("time", 0.0)), 9)
        for curve in curves
        for key in curve
    }
    return sorted(values or {0.0})


def _unwrap_degrees(values: list[float]) -> list[float]:
    if not values:
        return []
    output = [values[0]]
    for value in values[1:]:
        candidate = value
        while candidate - output[-1] > 180.0:
            candidate -= 360.0
        while candidate - output[-1] < -180.0:
            candidate += 360.0
        output.append(candidate)
    return output


def _slope(values: list[float], times: list[float], index: int) -> float:
    if len(values) < 2:
        return 0.0
    left = max(0, index - 1)
    right = min(len(values) - 1, index + 1)
    span = times[right] - times[left]
    return (values[right] - values[left]) / span if abs(span) > 1e-12 else 0.0


def _vec3(value: tuple[float, float, float]) -> dict[str, float]:
    return {"x": value[0], "y": value[1], "z": value[2]}


def _quat(value: tuple[float, float, float, float]) -> dict[str, float]:
    return {"x": value[0], "y": value[1], "z": value[2], "w": value[3]}


def _euler_quaternion(x: float, y: float, z: float) -> tuple[float, float, float, float]:
    rx, ry, rz = (math.radians(value) * 0.5 for value in (x, y, z))
    sx, cx = math.sin(rx), math.cos(rx)
    sy, cy = math.sin(ry), math.cos(ry)
    sz, cz = math.sin(rz), math.cos(rz)
    qx = sx * cy * cz - cx * sy * sz
    qy = cx * sy * cz + sx * cy * sz
    qz = cx * cy * sz - sx * sy * cz
    qw = cx * cy * cz + sx * sy * sz
    # Right-handed FBX scene -> left-handed Unity transform convention used
    # by the Mesh/Frame writer in bundle_patch.py.
    return (-qx, -qy, qz, qw)


def _curve_dict(keys: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "m_Curve": keys,
        "m_PreInfinity": 2,
        "m_PostInfinity": 2,
        "m_RotationOrder": 4,
    }


def _vector_curve(
    curves: list[list[dict[str, Any]]],
    *,
    coordinate_kind: str,
    euler_filter: bool,
    precision: int,
) -> dict[str, Any]:
    axes = [list(curves[index]) if index < len(curves) else [] for index in range(3)]
    times = _times(axes)
    values = [[_linear_value(axis, time) for time in times] for axis in axes]
    if coordinate_kind == "rotation" and euler_filter:
        values = [_unwrap_degrees(axis) for axis in values]
    rows = []
    for index, time in enumerate(times):
        vector = (values[0][index], values[1][index], values[2][index])
        slopes = tuple(_slope(axis, times, index) for axis in values)
        if coordinate_kind == "translation":
            vector = (vector[0], vector[1], -vector[2])
            slopes = (slopes[0], slopes[1], -slopes[2])
        rows.append(
            {
                "time": round(time, precision),
                "value": _vec3(tuple(round(value, precision) for value in vector)),
                "inSlope": _vec3(tuple(round(value, precision) for value in slopes)),
                "outSlope": _vec3(tuple(round(value, precision) for value in slopes)),
            }
        )
    return _curve_dict(rows)


def _rotation_curve(
    curves: list[list[dict[str, Any]]], *, euler_filter: bool, precision: int
) -> dict[str, Any]:
    axes = [list(curves[index]) if index < len(curves) else [] for index in range(3)]
    times = _times(axes)
    values = [[_linear_value(axis, time) for time in times] for axis in axes]
    if euler_filter:
        values = [_unwrap_degrees(axis) for axis in values]
    rows = []
    for index, time in enumerate(times):
        value = _euler_quaternion(
            values[0][index], values[1][index], values[2][index]
        )
        zero = (0.0, 0.0, 0.0, 0.0)
        rows.append(
            {
                "time": round(time, precision),
                "value": _quat(tuple(round(item, precision) for item in value)),
                "inSlope": _quat(zero),
                "outSlope": _quat(zero),
            }
        )
    return _curve_dict(rows)


def _quaternion_curve(
    curves: list[list[dict[str, Any]]], *, precision: int
) -> dict[str, Any]:
    axes = [list(curves[index]) if index < len(curves) else [] for index in range(4)]
    times = _times(axes)
    values = [[_linear_value(axis, time) for time in times] for axis in axes]
    rows = []
    previous: tuple[float, float, float, float] | None = None
    for index, time in enumerate(times):
        source = tuple(values[axis][index] for axis in range(4))
        length = math.sqrt(sum(value * value for value in source))
        if length <= 1e-12:
            source = (0.0, 0.0, 0.0, 1.0)
        else:
            source = tuple(value / length for value in source)
        # Right-handed glTF -> the left-handed Unity convention shared by the
        # frame and mesh writers. Keep adjacent quaternion signs continuous.
        converted = (-source[0], -source[1], source[2], source[3])
        if previous is not None and sum(
            left * right for left, right in zip(previous, converted)
        ) < 0.0:
            converted = tuple(-value for value in converted)
        previous = converted
        zero = (0.0, 0.0, 0.0, 0.0)
        rows.append(
            {
                "time": round(time, precision),
                "value": _quat(
                    tuple(round(value, precision) for value in converted)
                ),
                "inSlope": _quat(zero),
                "outSlope": _quat(zero),
            }
        )
    return _curve_dict(rows)


def _float_curve(
    keys: list[dict[str, Any]], *, precision: int
) -> dict[str, Any]:
    times = _times([keys])
    values = [_linear_value(keys, time) for time in times]
    rows = []
    for index, time in enumerate(times):
        slope = _slope(values, times, index)
        rows.append(
            {
                "time": round(time, precision),
                "value": round(values[index], precision),
                "inSlope": round(slope, precision),
                "outSlope": round(slope, precision),
            }
        )
    return _curve_dict(rows)


def _node_paths(scene: Any) -> dict[int, str]:
    nodes = scene.get("nodes", []) if isinstance(scene, dict) else scene.nodes
    return {
        int(item.get("id", -1)): str(item.get("path") or item.get("name") or "")
        for item in nodes
    }


def _morph_renderer_paths(scene: Any) -> dict[int, tuple[str, str]]:
    renderers = (
        scene.get("renderers", []) if isinstance(scene, dict) else scene.renderers
    )
    morph_groups = scene.get("morphs", []) if isinstance(scene, dict) else scene.morphs
    renderer_paths = {
        str(item.get("id") or ""): str(item.get("path") or item.get("name") or "")
        for item in renderers
    }
    output: dict[int, tuple[str, str]] = {}
    for group in morph_groups:
        renderer_path = renderer_paths.get(str(group.get("renderer_id") or ""), "")
        for channel in group.get("channels", []):
            try:
                channel_id = int(str(channel.get("id") or "").split(":")[-1])
            except ValueError:
                continue
            output[channel_id] = (
                renderer_path,
                str(channel.get("name") or f"BlendShape_{channel_id}"),
            )
    return output


def apply_imported_animation_to_clip_tree(
    tree: dict[str, Any],
    scene: Any,
    animation: dict[str, Any],
    *,
    path_mapping: dict[str, str] | None = None,
    sample_rate: float = 30.0,
    euler_filter: bool = True,
    precision: int = 6,
    clip_name: str = "",
) -> dict[str, Any]:
    """Encode FBX Transform/BlendShape curves into a Unity clip Typetree.

    Only the selected clip is rewritten. Other AnimationClip objects retain
    their original serialized bytes, including compressed curves.
    """

    result = copy.deepcopy(tree)
    nodes = _node_paths(scene)
    morphs = _morph_renderer_paths(scene)
    mappings = {key.casefold(): value for key, value in (path_mapping or {}).items()}
    position_curves: dict[str, dict[str, Any]] = {}
    rotation_curves: dict[str, dict[str, Any]] = {}
    scale_curves: dict[str, dict[str, Any]] = {}
    float_curves: dict[tuple[str, str], dict[str, Any]] = {}
    for layer in animation.get("layers", []):
        for prop in layer.get("properties", []):
            element_id = int(prop.get("element_id", -1))
            property_name = str(prop.get("property") or "")
            curves = [list(item or []) for item in prop.get("curves", [])]
            source_path = nodes.get(element_id, str(prop.get("element_name") or ""))
            target_path = mappings.get(source_path.casefold(), source_path)
            if property_name == "Lcl Translation":
                position_curves[target_path] = _vector_curve(
                    curves,
                    coordinate_kind="translation",
                    euler_filter=False,
                    precision=precision,
                )
            elif property_name == "Lcl Rotation":
                rotation_curves[target_path] = _rotation_curve(
                    curves, euler_filter=euler_filter, precision=precision
                )
            elif property_name == "Lcl Quaternion":
                rotation_curves[target_path] = _quaternion_curve(
                    curves, precision=precision
                )
            elif property_name == "Lcl Scaling":
                scale_curves[target_path] = _vector_curve(
                    curves,
                    coordinate_kind="scale",
                    euler_filter=False,
                    precision=precision,
                )
            elif property_name == "DeformPercent" and curves:
                renderer_path, channel_name = morphs.get(
                    element_id,
                    (target_path, str(prop.get("element_name") or "BlendShape")),
                )
                renderer_path = mappings.get(renderer_path.casefold(), renderer_path)
                float_curves[(renderer_path, channel_name)] = _float_curve(
                    curves[0], precision=precision
                )
    if not any((position_curves, rotation_curves, scale_curves, float_curves)):
        raise ValueError("选定 FBX 动画不包含可写入的 Transform 或 BlendShape 曲线。")
    result["m_Name"] = clip_name.strip() or str(
        animation.get("name") or result.get("m_Name") or "Animation"
    )
    result["m_SampleRate"] = float(sample_rate)
    result["m_Compressed"] = False
    result["m_CompressedRotationCurves"] = []
    result["m_PositionCurves"] = [
        {"curve": curve, "path": path}
        for path, curve in sorted(position_curves.items(), key=lambda item: item[0].casefold())
    ]
    result["m_RotationCurves"] = [
        {"curve": curve, "path": path}
        for path, curve in sorted(rotation_curves.items(), key=lambda item: item[0].casefold())
    ]
    result["m_ScaleCurves"] = [
        {"curve": curve, "path": path}
        for path, curve in sorted(scale_curves.items(), key=lambda item: item[0].casefold())
    ]
    result["m_EulerCurves"] = []
    result["m_FloatCurves"] = [
        {
            "curve": curve,
            "attribute": f"blendShape.{channel}",
            "path": path,
            "classID": 137,
            "script": {"m_FileID": 0, "m_PathID": 0},
            "flags": 0,
        }
        for (path, channel), curve in sorted(
            float_curves.items(), key=lambda item: (item[0][0].casefold(), item[0][1].casefold())
        )
    ]
    return result
