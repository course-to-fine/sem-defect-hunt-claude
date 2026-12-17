"""Noise-robust image metrics, extracted from the reference ``manual_focus.py``."""

from __future__ import annotations

from typing import Sequence

import numpy as np

DEFAULT_BIN_PX = 4
DEFAULT_GAIN_SIGMA = 4.0
SIGMA_INFLATION = 2.0
PEAK_FRACTION = 0.5


def laplacian_variance(gray: np.ndarray, *, roi_frac: float = 0.45) -> float:
    """Sharpness proxy: variance of a discrete Laplacian on a centre ROI."""
    a = np.asarray(gray, dtype=np.float64)
    if a.ndim != 2 or a.size < 16:
        return 0.0
    h, w = a.shape
    rf = min(max(float(roi_frac), 0.1), 1.0)
    rh, rw = max(4, int(h * rf)), max(4, int(w * rf))
    y0 = max(0, (h - rh) // 2)
    x0 = max(0, (w - rw) // 2)
    roi = a[y0 : y0 + rh, x0 : x0 + rw]
    # 3×3 Laplacian kernel via finite differences (no scipy).
    c = roi[1:-1, 1:-1]
    lap = (
        roi[0:-2, 1:-1]
        + roi[2:, 1:-1]
        + roi[1:-1, 0:-2]
        + roi[1:-1, 2:]
        - 4.0 * c
    )
    return float(np.var(lap))


def _centre_roi(a: np.ndarray, roi_frac: float) -> np.ndarray:
    h, w = a.shape
    rf = min(max(float(roi_frac), 0.1), 1.0)
    rh, rw = max(4, int(h * rf)), max(4, int(w * rf))
    y0 = max(0, (h - rh) // 2)
    x0 = max(0, (w - rw) // 2)
    return a[y0 : y0 + rh, x0 : x0 + rw]


def _bin_mean(a: np.ndarray, k: int) -> np.ndarray:
    h, w = a.shape
    k = max(1, min(int(k), h // 3, w // 3))
    if k <= 1:
        return a
    return a[: h // k * k, : w // k * k].reshape(h // k, k, w // k, k).mean(axis=(1, 3))


def cross_gradient_energy(
    frame_a: np.ndarray,
    frame_b: np.ndarray,
    *,
    roi_frac: float = 0.45,
    bin_px: int = DEFAULT_BIN_PX,
) -> tuple[float, float]:
    """Sharpness from two frames of one scene, with shot noise cancelled.

    Returns ``(score, sigma)``. The score is the mean product of the two
    frames' pixel gradients on a binned centre ROI. Scene edges appear in both
    frames and add; noise is independent between frames and averages to zero,
    so a featureless or defocused view scores about $0$ at any dwell.

    ``sigma`` is the acquisition noise of the score, not the spread of edge
    strength over the scene. The scene cancels in the difference of the two
    frames, which gives the gradient noise variance $n$. With mean squared
    scene gradient $g$ over $N$ products, the variance of the mean product is
    $(2 g n + n^2) / N$. The result is scaled by ``SIGMA_INFLATION``.

    Single-frame Laplacian variance has no such property: on a fast frame it
    measures the noise and is flat in focus.
    """
    a = np.asarray(frame_a, dtype=np.float64)
    b = np.asarray(frame_b, dtype=np.float64)
    if a.ndim != 2 or a.shape != b.shape or a.size < 16:
        return 0.0, 0.0
    a = _bin_mean(_centre_roi(a, roi_frac), bin_px)
    b = _bin_mean(_centre_roi(b, roi_frac), bin_px)
    if a.shape[0] < 2 or a.shape[1] < 2:
        return 0.0, 0.0
    ga = np.concatenate([(a[:, 1:] - a[:, :-1]).ravel(), (a[1:, :] - a[:-1, :]).ravel()])
    gb = np.concatenate([(b[:, 1:] - b[:, :-1]).ravel(), (b[1:, :] - b[:-1, :]).ravel()])
    mean_prod = float(np.mean(ga * gb))
    noise_var = 0.5 * float(np.mean((ga - gb) ** 2))
    var_mean = (2.0 * max(mean_prod, 0.0) * noise_var + noise_var**2) / float(ga.size)
    return 2.0 * mean_prod, SIGMA_INFLATION * 2.0 * float(np.sqrt(var_mean))


def is_significant(score: float, sigma: float, *, n_sigma: float = DEFAULT_GAIN_SIGMA) -> bool:
    """True when a cross-gradient score is resolved structure, not noise."""
    return float(score) > float(n_sigma) * float(sigma) and float(score) > 0.0


def focus_peak_centroid(
    points: Sequence[tuple[float, float]],
    *,
    fraction: float = PEAK_FRACTION,
) -> float | None:
    """Focus at the centroid of the score peak, or ``None`` without a peak.

    ``points`` are ``(focus, score)`` ladder samples at any spacing. The peak
    is the run of samples around the top score that stay above ``fraction`` of
    it. Averaging over that run locates the peak more closely than the single
    best sample, whose score differs from its neighbours by less than noise.
    """
    by_focus: dict[float, list[float]] = {}
    for focus, score in points:
        by_focus.setdefault(float(focus), []).append(float(score))
    if len(by_focus) < 3:
        return None
    f = np.array(sorted(by_focus))
    s = np.array([float(np.mean(by_focus[x])) for x in f])
    top = int(np.argmax(s))
    if s[top] <= 0.0:
        return None
    y = s - float(fraction) * s[top]
    lo = top
    while lo > 0 and y[lo - 1] > 0.0:
        lo -= 1
    hi = top
    while hi < len(f) - 1 and y[hi + 1] > 0.0:
        hi += 1
    # One sample past each end of the run, clipped to zero, closes the peak.
    lo, hi = max(0, lo - 1), min(len(f) - 1, hi + 1)
    fx, fy = f[lo : hi + 1], np.clip(y[lo : hi + 1], 0.0, None)
    if len(fx) < 3:
        return None
    df = np.diff(fx)
    area = float(np.sum(0.5 * (fy[1:] + fy[:-1]) * df))
    if area <= 0.0:
        return None
    moment = float(np.sum(0.5 * (fy[1:] * fx[1:] + fy[:-1] * fx[:-1]) * df))
    return moment / area


def gradient_energy(frame: np.ndarray, *, roi_frac: float = 0.6, bin_px: int = DEFAULT_BIN_PX) -> tuple[float, float]:
    """Single-frame sharpness: mean squared gradient of a binned centre ROI, and its standard error.

    Shot noise adds a constant bias at fixed dwell/raster/gain, so within one focus ladder the
    argmax is unbiased; binning keeps the estimate's scatter small. The returned sigma is the
    standard error of the mean, for significance tests between ladder points.
    """
    a = _bin_mean(_centre_roi(np.asarray(frame, dtype=np.float64), roi_frac), bin_px)
    gx = a[:, 1:] - a[:, :-1]
    gy = a[1:, :] - a[:-1, :]
    g2 = np.concatenate([(gx * gx).ravel(), (gy * gy).ravel()])
    return float(g2.mean()), float(g2.std() / np.sqrt(g2.size))
