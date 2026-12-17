"""Challenge-like start adversity for sandbox rehearsal.

Ranges are seeded from scraped ``start.controls`` on particle-find
(``.local/scrape-2026-12-14/try-hunt-particle-find.json`` and
``hunt-particle-find.json``). Gap-particle list entries had ``start: null``
until a run is opened; magnitudes are shared across Defect Hunt briefings.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

import numpy as np

from typing import Any as SemSession

# Stage [m] — scrapes ~±0.4 mm; twin schema allows ±0.6 mm.
_STAGE_X_ABS = 4.0e-4
_STAGE_Y_ABS = 1.0e-4

# Tilt / rotation [rad] — scrapes tilt ≈ 0.42, rot/srot order-1.
_TILT_MIN = 0.30
_TILT_MAX = 0.45
_ROT_ABS = 3.0
_SROT_ABS = 1.2

# Working distance / focus [m] — scrapes wd ≈ 9–10 mm, focus offset ≈ 0.3 mm.
_WD_MIN = 9.0e-3
_WD_MAX = 1.05e-2
_FOCUS_DELTA_ABS = 3.5e-4

# Column cosmetics present in challenge start (align knobs stay 0).
_STIG_ABS = 0.04
_BS_ABS = 1.5e-5

# Beam neighbourhood from the same scrapes.
_MAG_CHOICES = (800, 850, 900, 950, 1000)
_SPOT_CHOICES = (5, 6)
_HV_CHOICES = (4000, 4500, 5000, 5500)
_DWELL_CHOICES = (6.0e-7, 8.0e-7, 1.0e-6)
_BRIGHTNESS_CHOICES = (10, 11)
_CONTRAST_CHOICES = (48, 52, 55, 59)
_DETECTOR_CHOICES = ("bse", "etd")
_RES_CHOICES = ("1024x768", "512x384")

_ALIGN_ZERO_KEYS = (
    "gtX",
    "gtY",
    "gsX",
    "gsY",
    "apX",
    "apY",
    "scX",
    "scY",
)


@dataclass(frozen=True)
class StartAdversity:
    """One batched ``set`` payload that mimics challenge start adversity."""

    controls: Mapping[str, Any]
    note: str = "challenge-like start adversity"
    source: str = "particle-find scrape neighbourhood"

    def as_dict(self) -> dict[str, Any]:
        return {
            "controls": dict(self.controls),
            "note": self.note,
            "source": self.source,
        }


@dataclass
class AdversityBounds:
    """Optional overrides; defaults match scrape neighbourhood."""

    stage_x_abs: float = _STAGE_X_ABS
    stage_y_abs: float = _STAGE_Y_ABS
    tilt_min: float = _TILT_MIN
    tilt_max: float = _TILT_MAX
    rot_abs: float = _ROT_ABS
    srot_abs: float = _SROT_ABS
    wd_min: float = _WD_MIN
    wd_max: float = _WD_MAX
    focus_delta_abs: float = _FOCUS_DELTA_ABS
    stig_abs: float = _STIG_ABS
    bs_abs: float = _BS_ABS


def sample_start_adversity(
    rng: np.random.Generator,
    *,
    schema: Mapping[str, Any] | None = None,
    bounds: AdversityBounds | None = None,
    mag_choices: tuple[int, ...] | None = None,
    mag_range: tuple[float, float] | None = None,
) -> StartAdversity:
    """Draw challenge-like start controls; clamp to ``schema`` when provided."""
    b = bounds or AdversityBounds()
    wd = float(rng.uniform(b.wd_min, b.wd_max))
    focus_delta = float(rng.uniform(-b.focus_delta_abs, b.focus_delta_abs))
    # Prefer a non-zero defocus so "out of focus" is visible.
    if abs(focus_delta) < 0.15e-3:
        focus_delta = 0.25e-3 if rng.random() < 0.5 else -0.25e-3

    controls: dict[str, Any] = {
        "stageX": float(rng.uniform(-b.stage_x_abs, b.stage_x_abs)),
        "stageY": float(rng.uniform(-b.stage_y_abs, b.stage_y_abs)),
        "tilt": float(rng.uniform(b.tilt_min, b.tilt_max)),
        "rot": float(rng.uniform(-b.rot_abs, b.rot_abs)),
        "srot": float(rng.uniform(-b.srot_abs, b.srot_abs)),
        "wd": wd,
        "focus": wd + focus_delta,
        "bsX": float(rng.uniform(-b.bs_abs, b.bs_abs)),
        "bsY": float(rng.uniform(-b.bs_abs, b.bs_abs)),
        "stigX": float(rng.uniform(-b.stig_abs, b.stig_abs)),
        "stigY": float(rng.uniform(-b.stig_abs, b.stig_abs)),
        "mag": (
            float(rng.uniform(float(mag_range[0]), float(mag_range[1])))
            if mag_range is not None
            else int(rng.choice(_MAG_CHOICES if mag_choices is None else mag_choices))
        ),
        "spot": int(rng.choice(_SPOT_CHOICES)),
        "hv": int(rng.choice(_HV_CHOICES)),
        "dwell": float(rng.choice(_DWELL_CHOICES)),
        "brightness": int(rng.choice(_BRIGHTNESS_CHOICES)),
        "contrast": int(rng.choice(_CONTRAST_CHOICES)),
        "detector": str(rng.choice(_DETECTOR_CHOICES)),
        "res": str(rng.choice(_RES_CHOICES)),
    }
    for key in _ALIGN_ZERO_KEYS:
        controls[key] = 0.0

    return StartAdversity(controls=clamp_controls(controls, schema))


def clamp_controls(
    controls: Mapping[str, Any],
    schema: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Clamp numeric controls to schema min/max when present; drop unknowns."""
    out = dict(controls)
    if not schema:
        return out

    catalog = _schema_control_catalog(schema)
    if not catalog:
        return out

    clamped: dict[str, Any] = {}
    for key, value in out.items():
        meta = catalog.get(key)
        if meta is None:
            # Keep keys not listed — sandbox may accept them; twin returns 422 if not.
            clamped[key] = value
            continue
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            lo = meta.get("min", meta.get("minimum"))
            hi = meta.get("max", meta.get("maximum"))
            v = float(value)
            if lo is not None:
                v = max(float(lo), v)
            if hi is not None:
                v = min(float(hi), v)
            # Keep the original value (and its int type) unless a bound moved it.
            clamped[key] = v if v != float(value) else value
        else:
            clamped[key] = value
    return clamped


def apply_adversity(session: SemSession, adversity: StartAdversity) -> None:
    """Apply adversity as a single batched ``set`` (one write / action)."""
    session.set(**dict(adversity.controls))


def _schema_control_catalog(schema: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    """Normalize twin ``schema()`` shapes into ``{name: {min,max,...}}``."""
    from semhunt.geometry import schema_control_catalog

    return schema_control_catalog(schema)
