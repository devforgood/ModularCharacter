"""Conservative landmark-based rigid registration for body templates.

This module computes an initialization transform only. It does not deform meshes,
infer hidden anatomy, or claim that any body region is complete.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence


Vector3 = tuple[float, float, float]


def _finite_threshold(name: str, value: float, *, minimum: float,
                      maximum: float | None = None) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a finite number in range")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{name} must be a finite number in range") from exc
    if not math.isfinite(number) or number < minimum or (
        maximum is not None and number > maximum
    ):
        raise ValueError(f"{name} must be a finite number in range")
    return number


def _vector3(name: str, value: Sequence[float]) -> Vector3:
    if (isinstance(value, (str, bytes))
            or not isinstance(value, Sequence) or len(value) != 3):
        raise ValueError(f"{name} must contain exactly three coordinates")
    if any(isinstance(component, bool) for component in value):
        raise ValueError(f"{name} coordinates must be numeric, not boolean")
    try:
        result = tuple(float(component) for component in value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{name} coordinates must be numeric") from exc
    if not all(math.isfinite(component) for component in result):
        raise ValueError(f"{name} must contain only finite coordinates")
    return result  # type: ignore[return-value]


def _dot(a: Vector3, b: Vector3) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def _cross(a: Vector3, b: Vector3) -> Vector3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _norm(a: Vector3) -> float:
    return math.sqrt(_dot(a, a))


def _centroid(points: Sequence[Vector3], weights: Sequence[float]) -> Vector3:
    total = sum(weights)
    return tuple(
        sum(point[axis] * weight for point, weight in zip(points, weights, strict=True)) / total
        for axis in range(3)
    )  # type: ignore[return-value]


def _rotate(quaternion: tuple[float, float, float, float], point: Vector3) -> Vector3:
    w, x, y, z = quaternion
    xx, yy, zz = x * x, y * y, z * z
    xy, xz, yz = x * y, x * z, y * z
    wx, wy, wz = w * x, w * y, w * z
    return (
        (1 - 2 * (yy + zz)) * point[0] + 2 * (xy - wz) * point[1] + 2 * (xz + wy) * point[2],
        2 * (xy + wz) * point[0] + (1 - 2 * (xx + zz)) * point[1] + 2 * (yz - wx) * point[2],
        2 * (xz - wy) * point[0] + 2 * (yz + wx) * point[1] + (1 - 2 * (xx + yy)) * point[2],
    )


def _largest_eigenvector_symmetric4(matrix: Sequence[Sequence[float]]) -> tuple[float, ...]:
    """Jacobi diagonalization; deterministic for a real symmetric 4x4 matrix."""
    values = [list(row) for row in matrix]
    vectors = [[1.0 if row == col else 0.0 for col in range(4)] for row in range(4)]
    for _ in range(80):
        p, q = max(
            ((i, j) for i in range(4) for j in range(i + 1, 4)),
            key=lambda pair: abs(values[pair[0]][pair[1]]),
        )
        if abs(values[p][q]) < 1e-14:
            break
        tau = (values[q][q] - values[p][p]) / (2.0 * values[p][q])
        tangent = math.copysign(1.0, tau) / (abs(tau) + math.sqrt(1.0 + tau * tau))
        cosine = 1.0 / math.sqrt(1.0 + tangent * tangent)
        sine = tangent * cosine
        app, aqq, apq = values[p][p], values[q][q], values[p][q]
        values[p][p] = app - tangent * apq
        values[q][q] = aqq + tangent * apq
        values[p][q] = values[q][p] = 0.0
        for index in range(4):
            if index not in (p, q):
                aip, aiq = values[index][p], values[index][q]
                values[index][p] = values[p][index] = cosine * aip - sine * aiq
                values[index][q] = values[q][index] = sine * aip + cosine * aiq
            vip, viq = vectors[index][p], vectors[index][q]
            vectors[index][p] = cosine * vip - sine * viq
            vectors[index][q] = sine * vip + cosine * viq
    selected = max(range(4), key=lambda index: values[index][index])
    vector = tuple(vectors[row][selected] for row in range(4))
    length = math.sqrt(sum(component * component for component in vector))
    normalized = tuple(component / length for component in vector)
    return normalized if normalized[0] >= 0 else tuple(-v for v in normalized)


def _fit_rotation(source: Sequence[Vector3], target: Sequence[Vector3],
                  weights: Sequence[float]) -> tuple[float, float, float, float]:
    covariance = [[0.0] * 3 for _ in range(3)]
    for p, q, weight in zip(source, target, weights, strict=True):
        for row in range(3):
            for col in range(3):
                covariance[row][col] += weight * p[row] * q[col]
    s = covariance
    xx, xy, xz = s[0]
    yx, yy, yz = s[1]
    zx, zy, zz = s[2]
    trace = xx + yy + zz
    horn = [
        [trace, yz - zy, zx - xz, xy - yx],
        [yz - zy, xx - yy - zz, xy + yx, zx + xz],
        [zx - xz, xy + yx, -xx + yy - zz, yz + zy],
        [xy - yx, zx + xz, yz + zy, -xx - yy + zz],
    ]
    return _largest_eigenvector_symmetric4(horn)  # type: ignore[return-value]


def register_template_landmarks(
    template_landmarks: Sequence[Mapping],
    source_landmarks: Sequence[Mapping],
    *,
    min_confidence: float = 0.5,
    max_rms_error: float | None = None,
    fit_landmark_ids: Sequence[str] | None = None,
) -> dict:
    """Fit a rigid source-to-template transform from named paired landmarks.

    Each landmark has landmark_id, position (x,y,z), and confidence. Pairing is by
    landmark_id. Confidence weights the fit; low-confidence points are rejected.
    Collinear configurations fail closed because they cannot constrain 3D rotation.

    fit_landmark_ids limits the landmarks that decide the transform and its RMS error; the
    others only get a residual. Name those of trusted regions: a region that is off the
    template otherwise tilts the whole fit and hides part of its own residual.
    """
    min_confidence = _finite_threshold(
        "min_confidence", min_confidence, minimum=0.0, maximum=1.0
    )
    if max_rms_error is not None:
        max_rms_error = _finite_threshold(
            "max_rms_error", max_rms_error, minimum=0.0
        )
    for items, label in (
        (template_landmarks, "template"),
        (source_landmarks, "source"),
    ):
        if (isinstance(items, (str, bytes))
                or not isinstance(items, Sequence)):
            raise ValueError(f"{label}_landmarks must be a sequence")

    def index(items: Sequence[Mapping], label: str) -> dict[str, Mapping]:
        result = {}
        for item in items:
            if not isinstance(item, Mapping):
                raise ValueError(f"{label} landmarks must contain mappings")
            identifier = item.get("landmark_id")
            if not isinstance(identifier, str) or not identifier.strip():
                raise ValueError(f"{label} landmark_id must be a non-empty string")
            if identifier in result:
                raise ValueError(f"duplicate {label} landmark_id: {identifier}")
            confidence = item.get("confidence")
            if (isinstance(confidence, bool)
                    or not isinstance(confidence, (int, float))
                    or not math.isfinite(confidence)
                    or not 0.0 <= confidence <= 1.0):
                raise ValueError(f"{label} landmark {identifier} has invalid confidence")
            result[identifier] = item
        return result

    template_by_id = index(template_landmarks, "template")
    source_by_id = index(source_landmarks, "source")
    if set(template_by_id) != set(source_by_id):
        missing_in_source = sorted(set(template_by_id) - set(source_by_id))
        missing_in_template = sorted(set(source_by_id) - set(template_by_id))
        raise ValueError(
            "template and source landmark IDs must match exactly "
            f"(missing_in_source={missing_in_source}, "
            f"missing_in_template={missing_in_template})"
        )
    common = sorted(template_by_id)
    if len(common) < 3:
        raise ValueError("at least three paired landmarks are required")

    pairs = []
    for identifier in common:
        template = template_by_id[identifier]
        source = source_by_id[identifier]
        confidence = min(float(template["confidence"]), float(source["confidence"]))
        if confidence < min_confidence:
            raise ValueError(f"landmark {identifier} is below min_confidence")
        pairs.append((identifier, _vector3(f"template {identifier}", template["position"]),
                      _vector3(f"source {identifier}", source["position"]), confidence))

    if fit_landmark_ids is None:
        fit_ids = set(common)
    else:
        if (isinstance(fit_landmark_ids, (str, bytes))
                or not isinstance(fit_landmark_ids, Sequence)
                or any(not isinstance(identifier, str) for identifier in fit_landmark_ids)):
            raise ValueError("fit_landmark_ids must be a sequence of strings")
        fit_ids = set(fit_landmark_ids)
        if fit_ids - set(common):
            raise ValueError(f"fit_landmark_ids are unknown: {sorted(fit_ids - set(common))}")
        if len(fit_ids) < 3:
            raise ValueError("at least three landmarks are required to fit")
    fitting = [item for item in pairs if item[0] in fit_ids]
    template_points = [item[1] for item in fitting]
    source_points = [item[2] for item in fitting]
    weights = [item[3] for item in fitting]
    template_center = _centroid(template_points, weights)
    source_center = _centroid(source_points, weights)
    centered_template = [tuple(p[i] - template_center[i] for i in range(3))
                         for p in template_points]
    centered_source = [tuple(p[i] - source_center[i] for i in range(3))
                       for p in source_points]

    def non_collinear(points: Sequence[Vector3]) -> bool:
        longest = max((_norm(p) for p in points), default=0.0)
        if longest <= 1e-10:
            return False
        return any(
            _norm(_cross(points[i], points[j])) > longest * longest * 1e-8
            for i in range(len(points)) for j in range(i + 1, len(points))
        )

    if not non_collinear(centered_source) or not non_collinear(centered_template):
        raise ValueError("paired landmarks are collinear or spatially degenerate")

    quaternion = _fit_rotation(centered_source, centered_template, weights)
    rotated_center = _rotate(quaternion, source_center)
    translation = tuple(template_center[i] - rotated_center[i] for i in range(3))
    residuals = []
    weighted_squared = 0.0
    total_weight = sum(weights)
    for (identifier, target, source, weight) in pairs:
        rotated = _rotate(quaternion, source)
        fitted = tuple(rotated[i] + translation[i] for i in range(3))
        residual_vector = tuple(target[i] - fitted[i] for i in range(3))
        error = _norm(residual_vector)
        residuals.append({
            "landmark_id": identifier, "error": error, "weight": weight,
            "residual_vector": list(residual_vector),
        })
        if identifier in fit_ids:
            weighted_squared += weight * error * error
    rms_error = math.sqrt(weighted_squared / total_weight)
    status = "needs_review" if max_rms_error is not None and rms_error > max_rms_error else "registered"
    w, x, y, z = quaternion
    rotation = [
        [1 - 2 * (y*y + z*z), 2 * (x*y - z*w), 2 * (x*z + y*w)],
        [2 * (x*y + z*w), 1 - 2 * (x*x + z*z), 2 * (y*z - x*w)],
        [2 * (x*z - y*w), 2 * (y*z + x*w), 1 - 2 * (x*x + y*y)],
    ]
    transform = [
        [rotation[0][0], rotation[0][1], rotation[0][2], translation[0]],
        [rotation[1][0], rotation[1][1], rotation[1][2], translation[1]],
        [rotation[2][0], rotation[2][1], rotation[2][2], translation[2]],
        [0.0, 0.0, 0.0, 1.0],
    ]
    return {
        "status": status, "method": "weighted_rigid_landmark_fit_v1",
        "landmark_count": len(pairs), "fit_landmark_count": len(fitting),
        "transform_source_to_template": transform,
        "rms_error": rms_error, "residuals": residuals,
        "scale_applied": 1.0,
        "limitations": ["rigid_alignment_only", "no_mesh_deformation",
                        "no_missing_geometry_reconstruction"],
    }
