from __future__ import annotations

import math

try:
    import numpy as _np  # type: ignore
except Exception:  # pragma: no cover - optional runtime dependency.
    _np = None  # type: ignore


def rotate_vector(vector, axis, angle: float):
    if _np is None:
        return vector
    axis = _np.asarray(axis, dtype="float64")
    norm = float(_np.linalg.norm(axis))
    if norm <= 1e-8:
        return vector
    axis = axis / norm
    value = _np.asarray(vector, dtype="float64")
    cos_a = math.cos(float(angle))
    sin_a = math.sin(float(angle))
    return value * cos_a + _np.cross(axis, value) * sin_a + axis * _np.dot(axis, value) * (1.0 - cos_a)
