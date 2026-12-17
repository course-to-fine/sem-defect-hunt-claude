"""Untilted FOV pixel ↔ stage geometry (instrument-usage-guide §2.4).

Refuse conversions when tilt / rot / srot are not near zero — the twin
centring formulas assume an untilted, unscanned-rotated field.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

# Radians: recovery targets exact 0; allow tiny float noise.
DEFAULT_POSE_EPS_RAD = 1.0e-4


@dataclass(frozen=True)
class PoseGuardError(RuntimeError):
    """Raised when pixel→stage is requested with non-zero tilt/rot/srot."""

    message: str
    tilt: float
    rot: float
    srot: float

    def __str__(self) -> str:  # noqa: D105
        return self.message


@dataclass(frozen=True)
class StageLimits:
    """Reachable stage rectangle [m] from the live schema.

    The twin clamps an out-of-range ``stageX`` / ``stageY`` silently, so a
    target outside this rectangle can be neither centred nor answered.
    """

    x_min: float
    x_max: float
    y_min: float
    y_max: float

    def contains(self, x: float, y: float, *, tol_m: float = 1.0e-9) -> bool:
        return (
            self.x_min - tol_m <= float(x) <= self.x_max + tol_m
            and self.y_min - tol_m <= float(y) <= self.y_max + tol_m
        )

    def clamp(self, x: float, y: float) -> tuple[float, float]:
        return (
            min(max(float(x), self.x_min), self.x_max),
            min(max(float(y), self.y_min), self.y_max),
        )

    def as_dict(self) -> dict[str, float]:
        return {
            "x_min": self.x_min,
            "x_max": self.x_max,
            "y_min": self.y_min,
            "y_max": self.y_max,
        }


def schema_control_catalog(schema: Mapping[str, Any] | None) -> dict[str, Mapping[str, Any]]:
    """Normalize ``schema()`` controls into ``{key: meta}``.

    The live twin returns a list of ``{"key", "min", "max", ...}`` entries.
    Older fixtures use a ``{key: {"min", "max"}}`` mapping. Both are accepted.
    """
    if not schema:
        return {}
    raw = schema.get("controls", schema)
    out: dict[str, Mapping[str, Any]] = {}
    if isinstance(raw, Mapping):
        for name, meta in raw.items():
            out[str(name)] = meta if isinstance(meta, Mapping) else {}
    elif isinstance(raw, (list, tuple)):
        for meta in raw:
            if isinstance(meta, Mapping) and meta.get("key") is not None:
                out[str(meta["key"])] = meta
    return out


def _control_range(meta: Mapping[str, Any]) -> tuple[float, float] | None:
    lo = meta.get("min", meta.get("minimum"))
    hi = meta.get("max", meta.get("maximum"))
    if lo is None or hi is None:
        return None
    return float(lo), float(hi)


def stage_limits_from_schema(schema: Mapping[str, Any] | None) -> StageLimits | None:
    """Stage range from the session schema, or ``None`` when it is not stated."""
    catalog = schema_control_catalog(schema)
    rx = _control_range(catalog.get("stageX", {}))
    ry = _control_range(catalog.get("stageY", {}))
    if rx is None or ry is None:
        return None
    return StageLimits(x_min=rx[0], x_max=rx[1], y_min=ry[0], y_max=ry[1])


def stage_xy_from_readouts(readouts: Mapping[str, Any] | None) -> tuple[float, float] | None:
    """Actual stage position from readouts or controls, or ``None`` if absent.

    Twin readouts carry ``stage: {"x", "y"}``; controls and FakeSEM carry
    ``stageX`` / ``stageY``.
    """
    if not readouts:
        return None
    x = readouts.get("stageX")
    y = readouts.get("stageY")
    if x is not None and y is not None:
        return float(x), float(y)
    stage = readouts.get("stage")
    if isinstance(stage, Mapping) and stage.get("x") is not None and stage.get("y") is not None:
        return float(stage["x"]), float(stage["y"])
    return None


def pixel_to_stage(
    u: float,
    v: float,
    *,
    stage_x: float,
    stage_y: float,
    pixel: float,
    width: int,
    height: int,
) -> tuple[float, float]:
    """Twin geometry: image left/top ↔ +stage X/Y (§2.4)."""
    cx, cy = width / 2.0, height / 2.0
    return stage_x - (u - cx) * pixel, stage_y - (v - cy) * pixel


def stage_delta_to_centre(
    u: float,
    v: float,
    *,
    pixel: float,
    width: int,
    height: int,
) -> tuple[float, float]:
    """Δstage to bring pixel (u,v) to image centre (untilted)."""
    cx, cy = width / 2.0, height / 2.0
    return -(u - cx) * pixel, -(v - cy) * pixel


def read_pose_angles(controls_or_readouts: Mapping[str, Any]) -> tuple[float, float, float]:
    """Return (tilt, rot, srot) in radians from controls or readouts."""
    tilt = float(controls_or_readouts.get("tilt", 0.0) or 0.0)
    rot = float(
        controls_or_readouts.get("rot")
        if controls_or_readouts.get("rot") is not None
        else controls_or_readouts.get("rotation", 0.0)
        or 0.0
    )
    srot = float(controls_or_readouts.get("srot", 0.0) or 0.0)
    return tilt, rot, srot


def pose_is_untilted(
    controls_or_readouts: Mapping[str, Any],
    *,
    eps_rad: float = DEFAULT_POSE_EPS_RAD,
) -> bool:
    tilt, rot, srot = read_pose_angles(controls_or_readouts)
    return abs(tilt) <= eps_rad and abs(rot) <= eps_rad and abs(srot) <= eps_rad


def assert_untilted_for_geometry(
    controls_or_readouts: Mapping[str, Any],
    *,
    eps_rad: float = DEFAULT_POSE_EPS_RAD,
) -> None:
    """Raise ``PoseGuardError`` if tilt/rot/srot exceed ``eps_rad``."""
    tilt, rot, srot = read_pose_angles(controls_or_readouts)
    if abs(tilt) > eps_rad or abs(rot) > eps_rad or abs(srot) > eps_rad:
        raise PoseGuardError(
            message=(
                "pixel→stage refused: FOV not untilted "
                f"(tilt={tilt:.6g}, rot={rot:.6g}, srot={srot:.6g}); "
                "run recovery first"
            ),
            tilt=tilt,
            rot=rot,
            srot=srot,
        )


def hit_to_stage(
    u: float,
    v: float,
    *,
    stage_x: float,
    stage_y: float,
    pixel: float,
    width: int,
    height: int,
    pose: Mapping[str, Any] | None = None,
    eps_rad: float = DEFAULT_POSE_EPS_RAD,
) -> dict[str, float]:
    """Convert a pixel hit to stage metres; optionally enforce untilted pose.

    Returns a trace-friendly dict with inputs and outputs.
    """
    if pose is not None:
        assert_untilted_for_geometry(pose, eps_rad=eps_rad)
    sx, sy = pixel_to_stage(
        u,
        v,
        stage_x=stage_x,
        stage_y=stage_y,
        pixel=pixel,
        width=width,
        height=height,
    )
    return {
        "u": float(u),
        "v": float(v),
        "pixel": float(pixel),
        "width": float(width),
        "height": float(height),
        "stage_x0": float(stage_x),
        "stage_y0": float(stage_y),
        "stage_x": float(sx),
        "stage_y": float(sy),
    }
