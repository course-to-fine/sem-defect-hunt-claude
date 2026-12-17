"""Frame utilities: PNG save, histogram checks, denoise for detection."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image
from scipy import ndimage


def to8(img: np.ndarray, lo_pct: float = 0.5, hi_pct: float = 99.5) -> np.ndarray:
    a = np.asarray(img, dtype=np.float64)
    lo, hi = np.percentile(a, [lo_pct, hi_pct])
    if hi <= lo:
        hi = lo + 1
    return (np.clip((a - lo) / (hi - lo), 0, 1) * 255).astype(np.uint8)


def save_png(img: np.ndarray, path: Path | str, *, raw16: bool = False) -> Path:
    """Save a display-stretched 8-bit PNG (and optionally the raw 16-bit next to it)."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(to8(img)).save(p)
    if raw16:
        Image.fromarray(np.asarray(img, dtype=np.uint16)).save(p.with_suffix(".raw16.png"))
    return p


def save_annotated(img: np.ndarray, path: Path | str, marks: list[tuple[float, float, float]] | None = None,
                   boxes: list[tuple[float, float, float, float]] | None = None) -> Path:
    """8-bit RGB with circles (u, v, r) and boxes (u0, v0, u1, v1) drawn in red."""
    from PIL import ImageDraw

    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    rgb = Image.fromarray(to8(img)).convert("RGB")
    d = ImageDraw.Draw(rgb)
    for u, v, r in marks or []:
        r = max(r, 4)
        d.ellipse([u - r, v - r, u + r, v + r], outline=(255, 0, 0), width=2)
    for u0, v0, u1, v1 in boxes or []:
        d.rectangle([u0, v0, u1, v1], outline=(255, 64, 0), width=2)
    w, h = rgb.size
    d.line([w / 2 - 10, h / 2, w / 2 + 10, h / 2], fill=(0, 255, 0))
    d.line([w / 2, h / 2 - 10, w / 2, h / 2 + 10], fill=(0, 255, 0))
    rgb.save(p)
    return p


def hist_stats(img: np.ndarray) -> dict[str, float]:
    a = np.asarray(img, dtype=np.float64)
    full = 65535.0
    p1, p50, p99 = np.percentile(a, [1, 50, 99])
    return {
        "p1": p1 / full,
        "p50": p50 / full,
        "p99": p99 / full,
        "clip_lo": float(np.mean(a <= 0)),
        "clip_hi": float(np.mean(a >= full)),
    }


def is_clipped(img: np.ndarray, frac: float = 0.005) -> bool:
    s = hist_stats(img)
    return s["clip_lo"] > frac or s["clip_hi"] > frac


def denoise(img: np.ndarray, sigma: float = 1.5) -> np.ndarray:
    return ndimage.gaussian_filter(np.asarray(img, dtype=np.float64), sigma)


def norm01(img: np.ndarray) -> np.ndarray:
    a = np.asarray(img, dtype=np.float64)
    lo, hi = np.percentile(a, [0.5, 99.5])
    return np.clip((a - lo) / max(hi - lo, 1e-9), 0, 1)


def summary(img: np.ndarray) -> dict[str, Any]:
    s = hist_stats(img)
    return {k: round(v, 4) for k, v in s.items()}
