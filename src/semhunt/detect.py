"""Classical detectors on denoised frames. Pixel outputs only; stage conversion is in ops."""

from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any

import numpy as np
from scipy import ndimage

from semhunt.imaging import norm01


@dataclass
class Blob:
    u: float
    v: float
    r: float  # equivalent radius [px]
    contrast: float  # mean inside minus local background, in normalized units
    area: int
    circ: float  # 4πA/P² proxy (1 = disc)
    edge: bool  # touches the frame border

    def as_dict(self) -> dict[str, Any]:
        return {k: (round(v, 3) if isinstance(v, float) else v) for k, v in asdict(self).items()}


def blobs(img: np.ndarray, *, sigma: float = 2.0, k: float = 4.0, min_area: int = 12,
          polarity: str = "bright") -> list[Blob]:
    """Compact regions that stand out from a smooth local background.

    Background = large median-ish smoothing; threshold at k robust sigma of the residual.
    """
    a = norm01(img)
    sm = ndimage.gaussian_filter(a, sigma)
    bg = ndimage.uniform_filter(ndimage.median_filter(sm[::4, ::4], size=15), size=9)
    bg = ndimage.zoom(bg, (a.shape[0] / bg.shape[0], a.shape[1] / bg.shape[1]), order=1)[: a.shape[0], : a.shape[1]]
    res = sm - bg if polarity == "bright" else bg - sm
    mad = np.median(np.abs(res - np.median(res))) * 1.4826 + 1e-9
    mask = res > k * mad
    mask = ndimage.binary_opening(mask, iterations=1)
    mask = ndimage.binary_fill_holes(mask)
    lab, n = ndimage.label(mask)
    out: list[Blob] = []
    if n == 0:
        return out
    idx = np.arange(1, n + 1)
    areas = ndimage.sum(np.ones_like(a), lab, idx)
    coms = ndimage.center_of_mass(mask, lab, idx)
    means = ndimage.mean(res, lab, idx)
    objs = ndimage.find_objects(lab)
    h, w = a.shape
    for i, (ar, (cv, cu), mn, sl) in enumerate(zip(areas, coms, means, objs)):
        if ar < min_area:
            continue
        sub = lab[sl] == (i + 1)
        yy, xx = np.nonzero(sub)
        cy, cx = yy.mean(), xx.mean()
        rmax = float(np.sqrt(((yy - cy) ** 2 + (xx - cx) ** 2).max())) + 0.5
        circ = float(min(1.0, ar / (np.pi * rmax * rmax)))  # disc 1, square 0.64, line ~0
        edge = sl[0].start == 0 or sl[1].start == 0 or sl[0].stop >= h or sl[1].stop >= w
        out.append(Blob(float(cu), float(cv), float(np.sqrt(ar / np.pi)), float(mn), int(ar), circ, bool(edge)))
    out.sort(key=lambda b: b.area * max(b.contrast, 0), reverse=True)
    return out


def largest_compact(img: np.ndarray, *, min_circ: float = 0.72, **kw: Any) -> list[Blob]:
    """Candidates for 'the large loose particle': big, compact, not touching the edge."""
    bs = [b for b in blobs(img, **kw) if not b.edge and b.circ >= min_circ]
    bs.sort(key=lambda b: b.area, reverse=True)
    return bs


def disc_diameter_px(img: np.ndarray, u: float, v: float, r_guess: float) -> dict[str, float]:
    """Diameter of a disc-like object from radial edge profiles (max gradient along 32 rays).

    Returns median diameter and the robust spread of per-ray radii.
    """
    a = ndimage.gaussian_filter(np.asarray(img, dtype=np.float64), 1.2)
    rays = 32
    rmax = r_guess * 2.2
    rs = np.linspace(0.2 * r_guess, rmax, int(max(40, rmax * 2)))
    radii = []
    for t in np.linspace(0, 2 * np.pi, rays, endpoint=False):
        xs = u + rs * np.cos(t)
        ys = v + rs * np.sin(t)
        prof = ndimage.map_coordinates(a, [ys, xs], order=1, mode="nearest")
        d = np.diff(prof)
        i = int(np.argmax(np.abs(d)))
        # sub-pixel parabola
        if 0 < i < len(d) - 1:
            y0, y1, y2 = abs(d[i - 1]), abs(d[i]), abs(d[i + 1])
            den = y0 - 2 * y1 + y2
            off = 0.5 * (y0 - y2) / den if abs(den) > 1e-12 else 0.0
        else:
            off = 0.0
        radii.append(0.5 * (rs[i] + rs[i + 1]) + off * (rs[1] - rs[0]))
    radii = np.array(radii)
    # opposite rays → diameters
    diam = radii[: rays // 2] + radii[rays // 2 :]
    med = float(np.median(diam))
    mad = float(np.median(np.abs(diam - med)) * 1.4826)
    return {"diameter_px": med, "spread_px": mad, "r_mean": float(np.mean(radii))}


def local_texture(img: np.ndarray, win: int = 31) -> np.ndarray:
    """Local std of a band-passed image: high on pillar lattices, low on flat film or etched floor."""
    a = norm01(img)
    hp = ndimage.gaussian_filter(a, 1.0) - ndimage.gaussian_filter(a, 6.0)
    m = ndimage.uniform_filter(hp, win)
    m2 = ndimage.uniform_filter(hp * hp, win)
    return np.sqrt(np.clip(m2 - m * m, 0, None))


@dataclass
class Patch:
    u: float
    v: float
    w: float
    h: float
    mean: float  # mean normalized intensity inside
    flatness: float  # texture inside / texture around (low = flat)
    area: int

    def as_dict(self) -> dict[str, Any]:
        return {k: (round(v, 3) if isinstance(v, float) else v) for k, v in asdict(self).items()}


def flat_patches(img: np.ndarray, *, win: int = 31, frac: float = 0.35, min_area: int = 400) -> list[Patch]:
    """Square-ish flat regions inside a textured (pillar) field."""
    a = norm01(img)
    tex = local_texture(img, win)
    hi = np.percentile(tex, 90)
    if hi <= 0:
        return []
    flat = tex < frac * hi
    flat = ndimage.binary_opening(flat, iterations=2)
    lab, n = ndimage.label(flat)
    h, w = a.shape
    out = []
    for i, sl in enumerate(ndimage.find_objects(lab)):
        sub = lab[sl] == i + 1
        ar = int(sub.sum())
        if ar < min_area:
            continue
        if sl[0].start == 0 or sl[1].start == 0 or sl[0].stop >= h or sl[1].stop >= w:
            continue  # unbounded region (outside the field)
        hh, ww = sl[0].stop - sl[0].start, sl[1].stop - sl[1].start
        fill = ar / float(hh * ww)
        if fill < 0.6 or not (0.5 < ww / max(hh, 1) < 2.0):
            continue
        cv, cu = ndimage.center_of_mass(sub)
        ring = ndimage.binary_dilation(sub, iterations=8) & ~sub
        tin = float(tex[sl][sub].mean())
        tout = float(tex[sl][ring].mean()) if ring.any() else hi
        out.append(Patch(float(sl[1].start + cu), float(sl[0].start + cv), float(ww), float(hh),
                         float(a[sl][sub].mean()), tin / max(tout, 1e-9), ar))
    out.sort(key=lambda p: p.area, reverse=True)
    return out


def square_side_px(img: np.ndarray, u: float, v: float, half_guess: float, *, axis_band: float = 0.5) -> dict[str, float]:
    """Side lengths of an axis-aligned square from edge positions on many row/column profiles.

    For each of N rows through the middle band, find the two strongest opposite-sign edges
    either side of u; same for columns. Returns medians and spreads (px).
    """
    a = ndimage.gaussian_filter(np.asarray(img, dtype=np.float64), 1.5)
    h, w = a.shape
    res: dict[str, float] = {}
    for name, arr, c_along, c_across in (("w", a, u, v), ("h", a.T, v, u)):
        n_lines = 21
        offs = np.linspace(-axis_band * half_guess, axis_band * half_guess, n_lines)
        widths = []
        for o in offs:
            row_i = int(round(c_across + o))
            if not (0 <= row_i < arr.shape[0]):
                continue
            prof = arr[row_i]
            g = np.gradient(prof)
            lo = int(max(1, c_along - 1.8 * half_guess))
            hi = int(min(len(prof) - 2, c_along + 1.8 * half_guess))
            mid = int(c_along)
            if not (lo < mid < hi):
                continue
            left = lo + int(np.argmax(np.abs(g[lo:mid])))
            right = mid + int(np.argmax(np.abs(g[mid:hi])))
            widths.append(right - left)
        if widths:
            ws = np.array(widths, dtype=float)
            med = float(np.median(ws))
            res[name] = med
            res[name + "_spread"] = float(np.median(np.abs(ws - med)) * 1.4826)
    return res


def otsu(a: np.ndarray, bins: int = 256) -> float:
    hist, edges = np.histogram(a, bins=bins)
    c = (edges[:-1] + edges[1:]) / 2
    w0 = np.cumsum(hist)
    w1 = w0[-1] - w0
    m0 = np.cumsum(hist * c) / np.maximum(w0, 1)
    m1 = (np.sum(hist * c) - np.cumsum(hist * c)) / np.maximum(w1, 1)
    var = w0 * w1 * (m0 - m1) ** 2
    return float(c[int(np.argmax(var))])


def segment_central(img: np.ndarray, *, sigma: float = 2.0, polarity: str = "bright") -> Blob | None:
    """Object nearest the frame centre from a global Otsu split (for objects that fill much of the frame)."""
    a = ndimage.gaussian_filter(norm01(img), sigma)
    t = otsu(a)
    mask = a > t if polarity == "bright" else a < t
    mask = ndimage.binary_opening(mask, iterations=2)
    mask = ndimage.binary_fill_holes(mask)
    lab, n = ndimage.label(mask)
    if n == 0:
        return None
    h, w = a.shape
    best = None
    bestd = 1e18
    for i, sl in enumerate(ndimage.find_objects(lab)):
        sub = lab[sl] == i + 1
        ar = int(sub.sum())
        if ar < 30:
            continue
        yy, xx = np.nonzero(sub)
        cy, cx = yy.mean() + sl[0].start, xx.mean() + sl[1].start
        d = (cx - w / 2) ** 2 + (cy - h / 2) ** 2
        if lab[int(h / 2), int(w / 2)] == i + 1:
            d = -1
        if d < bestd:
            rmax = float(np.sqrt(((yy + sl[0].start - cy) ** 2 + (xx + sl[1].start - cx) ** 2).max())) + 0.5
            edge = sl[0].start == 0 or sl[1].start == 0 or sl[0].stop >= h or sl[1].stop >= w
            inside = a[sl][sub].mean()
            outside = a[~mask].mean() if (~mask).any() else 0.0
            best = Blob(float(cx), float(cy), float(np.sqrt(ar / np.pi)), float(inside - outside), ar,
                        float(min(1.0, ar / (np.pi * rmax * rmax))), bool(edge))
            bestd = d
    return best


@dataclass
class Particle:
    u: float
    v: float
    r: float  # px, edge radius estimate
    contrast: float  # core mean - surround mean (normalized units)
    iso: float  # surround uniformity: contrast / (angular std of the outer ring + noise)
    round_: float  # 1 - angular std of edge radius / r
    score: float

    def as_dict(self) -> dict[str, Any]:
        return {k: (round(v, 3) if isinstance(v, float) else v) for k, v in asdict(self).items()}


def _ring(a: np.ndarray, u: float, v: float, r: float, n: int = 32) -> np.ndarray:
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    return ndimage.map_coordinates(a, [v + r * np.sin(t), u + r * np.cos(t)], order=1, mode="nearest")


def edge_radii(a: np.ndarray, u: float, v: float, r0: float, n: int = 32) -> np.ndarray:
    """Per-ray radius of the strongest falling edge between 0.4 r0 and 2 r0."""
    rs = np.linspace(0.4 * r0, 2.0 * r0, max(24, int(3 * r0)))
    out = []
    for t in np.linspace(0, 2 * np.pi, n, endpoint=False):
        prof = ndimage.map_coordinates(a, [v + rs * np.sin(t), u + rs * np.cos(t)], order=1, mode="nearest")
        d = np.diff(prof)
        i = int(np.argmin(d))  # bright inside → darker outside
        out.append(0.5 * (rs[i] + rs[i + 1]))
    return np.array(out)


def particles(img: np.ndarray, *, r_min: float = 3.0, r_max: float = 60.0, k: float = 6.0,
              max_n: int = 40) -> list[Particle]:
    """Isolated bright compact objects (loose particles), multi-scale LoG + ring tests."""
    a = norm01(img)
    a1 = ndimage.gaussian_filter(a, 1.0)
    noise = float(np.median(np.abs(a - a1)) * 1.4826) + 1e-6
    sigmas = [s for s in (1.5, 2.2, 3.2, 4.6, 6.6, 9.5, 13.6, 19.5, 28.0, 40.0) if r_min / 1.6 <= s <= r_max / 1.2]
    stack = np.stack([-(s * s) * ndimage.gaussian_laplace(a, s) for s in sigmas])
    mx = ndimage.maximum_filter(stack, size=(3, 5, 5))
    peaks = np.argwhere((stack == mx) & (stack > k * noise * 0.25))
    h, w = a.shape
    cands: list[Particle] = []
    seen: list[tuple[float, float, float]] = []
    order = np.argsort(-stack[tuple(peaks.T)])
    for idx in order[:400]:
        si, vv, uu = peaks[idx]
        s = sigmas[si]
        r = s * 1.414
        if uu < r or vv < r or uu > w - 1 - r or vv > h - 1 - r:
            continue
        if any((uu - pu) ** 2 + (vv - pv) ** 2 < (0.8 * max(r, pr)) ** 2 for pu, pv, pr in seen):
            continue
        core = _ring(a1, uu, vv, 0.45 * r).mean() * 0.5 + a1[vv, uu] * 0.5
        outer = _ring(a1, uu, vv, 1.8 * r + 2)
        outer2 = _ring(a1, uu, vv, 2.6 * r + 3)
        surround = float(np.median(np.concatenate([outer, outer2])))
        contrast = float(core - surround)
        if contrast < k * noise / max(1.0, r / 2):
            continue
        ostd = float(np.std(np.concatenate([outer, outer2])))
        iso = contrast / (ostd + noise / 3)
        er = edge_radii(a1, uu, vv, r)
        rmed = float(np.median(er))
        round_ = float(1.0 - np.std(er) / max(rmed, 1e-6))
        seen.append((float(uu), float(vv), r))
        cands.append(Particle(float(uu), float(vv), rmed, contrast, iso, round_, 0.0))
    for c in cands:
        c.score = c.contrast * min(c.iso, 4.0) * max(c.round_, 0.0) ** 2
    cands = [c for c in cands if c.iso >= 1.2 and c.round_ >= 0.6 and r_min <= c.r <= r_max]
    # reject periodic structures: >=2 similar-size neighbours on a common row or column
    keep = []
    for c in cands:
        n_al = sum(1 for d in cands if d is not c and abs(d.r - c.r) < 0.35 * c.r
                   and (abs(d.v - c.v) < 2 + 0.2 * c.r or abs(d.u - c.u) < 2 + 0.2 * c.r)
                   and np.hypot(d.u - c.u, d.v - c.v) < 12 * c.r)
        if n_al < 2:
            keep.append(c)
    keep.sort(key=lambda c: c.r * (c.score > 0), reverse=True)
    return keep[:max_n]


def particle_candidates(img: np.ndarray, *, r_min: float = 3.0, min_circ: float = 0.5, iso_min: float = 1.0,
                        k: float = 4.0) -> list[Blob]:
    """Loose-particle candidates: compact bright blobs, isolated, not part of a periodic row."""
    a1 = ndimage.gaussian_filter(norm01(img), 1.0)
    bs = [b for b in blobs(img, k=k) if not b.edge and b.r >= r_min and b.circ >= min_circ]
    keep = []
    for b in bs:
        n_al = sum(1 for d in bs if d is not b and abs(d.r - b.r) < 0.35 * b.r
                   and (abs(d.v - b.v) < 2 + 0.25 * b.r or abs(d.u - b.u) < 2 + 0.25 * b.r)
                   and np.hypot(d.u - b.u, d.v - b.v) < 12 * b.r)
        if n_al >= 2:
            continue
        ring = np.concatenate([_ring(a1, b.u, b.v, 1.9 * b.r + 2, 48), _ring(a1, b.u, b.v, 2.6 * b.r + 3, 48)])
        core = float(a1[int(round(b.v)), int(round(b.u))])
        iso = (core - float(np.median(ring))) / (float(np.std(ring)) + 0.02)
        b.contrast = round(float(core - np.median(ring)), 4)
        setattr(b, "iso", float(iso))
        if iso >= iso_min:
            keep.append(b)
    keep.sort(key=lambda b: b.area, reverse=True)
    return keep
