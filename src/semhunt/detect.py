"""Classical detectors on denoised frames. Pixel outputs only; stage conversion is in ops."""

from __future__ import annotations

import math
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


def largest_bright_disc(img: np.ndarray, sigma: float = 4.0) -> Blob | None:
    """The metalens disc at low magnification: the largest bright Otsu component."""
    a = ndimage.gaussian_filter(norm01(img), sigma)
    m = a > otsu(a)
    m = ndimage.binary_opening(m, iterations=3)
    lab, n = ndimage.label(m)
    if n == 0:
        return None
    sizes = ndimage.sum(m, lab, range(1, n + 1))
    i = int(np.argmax(sizes))
    sub = lab == i + 1
    yy, xx = np.nonzero(sub)
    cy, cx = yy.mean(), xx.mean()
    rmax = float(np.sqrt(((yy - cy) ** 2 + (xx - cx) ** 2).max())) + 0.5
    h, w = a.shape
    edge = bool(yy.min() == 0 or xx.min() == 0 or yy.max() == h - 1 or xx.max() == w - 1)
    return Blob(float(cx), float(cy), float(np.sqrt(sizes[i] / np.pi)), 0.0, int(sizes[i]),
                float(min(1.0, sizes[i] / (np.pi * rmax * rmax))), edge)


def square_objects(img: np.ndarray, *, sigma: float = 2.0, min_side: float = 12.0, polarity: str = "both") -> list[dict]:
    """Axis-aligned square-ish regions that differ in mean level from their surroundings.

    Returns dicts with centre (u, v), side (w, h), fill (area / bbox), level (inside − ring), sorted by |level|·area.
    """
    a = ndimage.gaussian_filter(norm01(img), sigma)
    bg = ndimage.median_filter(a[::4, ::4], size=25)
    bg = ndimage.zoom(bg, (a.shape[0] / bg.shape[0], a.shape[1] / bg.shape[1]), order=1)[: a.shape[0], : a.shape[1]]
    res = a - bg
    mad = float(np.median(np.abs(res - np.median(res))) * 1.4826) + 1e-9
    out = []
    for pol in (("bright", "dark") if polarity == "both" else (polarity,)):
        m = res > 4 * mad if pol == "bright" else res < -4 * mad
        m = ndimage.binary_opening(m, iterations=2)
        m = ndimage.binary_fill_holes(m)
        lab, n = ndimage.label(m)
        h, w = a.shape
        for i, sl in enumerate(ndimage.find_objects(lab)):
            sub = lab[sl] == i + 1
            hh, ww = sl[0].stop - sl[0].start, sl[1].stop - sl[1].start
            if min(hh, ww) < min_side:
                continue
            ar = int(sub.sum())
            fill = ar / float(hh * ww)
            if fill < 0.75 or not (0.6 < ww / hh < 1.6):
                continue
            edge = sl[0].start == 0 or sl[1].start == 0 or sl[0].stop >= h or sl[1].stop >= w
            yy, xx = np.nonzero(sub)
            out.append({"u": float(sl[1].start + xx.mean()), "v": float(sl[0].start + yy.mean()), "w": float(ww),
                        "h": float(hh), "fill": round(fill, 3), "level": round(float(res[sl][sub].mean()), 4),
                        "polarity": pol, "edge": bool(edge), "area": ar})
    out.sort(key=lambda d: abs(d["level"]) * d["area"], reverse=True)
    return out


def edge_positions_1d(prof: np.ndarray, lo: int, hi: int) -> tuple[float, float]:
    """Sub-pixel positions of the strongest rising and falling edges of a smoothed 1-D profile in [lo, hi)."""
    g = np.gradient(prof)
    seg = g[lo:hi]
    out = []
    for sgn in (1, -1):
        i = int(np.argmax(sgn * seg))
        if 0 < i < len(seg) - 1:
            y0, y1, y2 = sgn * seg[i - 1], sgn * seg[i], sgn * seg[i + 1]
            den = y0 - 2 * y1 + y2
            off = 0.5 * (y0 - y2) / den if abs(den) > 1e-12 else 0.0
        else:
            off = 0.0
        out.append(lo + i + off)
    return out[0], out[1]


def square_edges(img: np.ndarray, u: float, v: float, half: float, *, band: float = 0.6, smooth: float = 1.5) -> dict:
    """Side lengths of an axis-aligned square by averaging profiles across a central band, then
    locating both edges (max |gradient|, either polarity) on each side of the centre.

    Averages ``2*band*half`` rows (for width) and columns (for height) to beat noise. Returns
    left/right/top/bottom edge positions [px], width, height, centre.
    """
    a = ndimage.gaussian_filter(np.asarray(img, dtype=np.float64), smooth)
    h, w = a.shape
    r0, r1 = int(max(0, v - band * half)), int(min(h, v + band * half))
    c0, c1 = int(max(0, u - band * half)), int(min(w, u + band * half))
    row = a[r0:r1, :].mean(axis=0)
    col = a[:, c0:c1].mean(axis=1)
    out = {}
    for name, prof, c in (("x", row, u), ("y", col, v)):
        g = np.abs(np.gradient(prof))
        lo = int(max(1, c - 1.7 * half))
        hi = int(min(len(prof) - 1, c + 1.7 * half))
        mid = int(c)
        lseg, rseg = g[lo:mid - int(0.3 * half)], g[mid + int(0.3 * half):hi]
        if len(lseg) < 3 or len(rseg) < 3:
            continue

        def subpix(seg: np.ndarray, base: int) -> float:
            i = int(np.argmax(seg))
            if 0 < i < len(seg) - 1:
                y0, y1, y2 = seg[i - 1], seg[i], seg[i + 1]
                den = y0 - 2 * y1 + y2
                return base + i + (0.5 * (y0 - y2) / den if abs(den) > 1e-12 else 0.0)
            return float(base + i)

        e0 = subpix(lseg, lo)
        e1 = subpix(rseg, mid + int(0.3 * half))
        out[name + "0"], out[name + "1"] = e0, e1
        out["w" if name == "x" else "h"] = e1 - e0
        out["c" + name] = 0.5 * (e0 + e1)
    return out


def silhouette(img: np.ndarray, *, u0: float | None = None, v0: float | None = None, sigma: float = 2.5,
               close_px: int = 6) -> dict | None:
    """Filled outline of the object nearest (u0, v0): edge magnitude → threshold → close → fill.

    Robust to shading: a 3-D particle with dark facets still has a continuous edge rim.
    Returns centroid, equivalent diameter, Feret min/max, area and the bbox.
    """
    a = ndimage.gaussian_filter(norm01(img), sigma)
    g = np.hypot(ndimage.sobel(a, 0), ndimage.sobel(a, 1))
    t = np.percentile(g, 90)
    t = max(t, otsu(g))
    m = g > t
    m = ndimage.binary_closing(m, structure=np.ones((3, 3)), iterations=close_px)
    m = ndimage.binary_fill_holes(m)
    m = ndimage.binary_opening(m, iterations=2)
    lab, n = ndimage.label(m)
    if n == 0:
        return None
    h, w = a.shape
    u0 = w / 2 if u0 is None else u0
    v0 = h / 2 if v0 is None else v0
    i0 = lab[int(np.clip(v0, 0, h - 1)), int(np.clip(u0, 0, w - 1))]
    if i0 == 0:
        coms = ndimage.center_of_mass(m, lab, range(1, n + 1))
        d = [(c[1] - u0) ** 2 + (c[0] - v0) ** 2 for c in coms]
        i0 = int(np.argmin(d)) + 1
    sub = lab == i0
    yy, xx = np.nonzero(sub)
    area = int(sub.sum())
    cu, cv = float(xx.mean()), float(yy.mean())
    # Feret diameters over 36 directions
    ang = np.linspace(0, np.pi, 36, endpoint=False)
    proj = np.outer(np.cos(ang), xx) + np.outer(np.sin(ang), yy)
    fer = proj.max(axis=1) - proj.min(axis=1) + 1
    edge = bool(yy.min() == 0 or xx.min() == 0 or yy.max() == h - 1 or xx.max() == w - 1)
    return {"u": cu, "v": cv, "area": area, "d_eq": float(2 * np.sqrt(area / np.pi)),
            "feret_max": float(fer.max()), "feret_min": float(fer.min()), "feret_mean": float(fer.mean()),
            "bbox": [int(xx.min()), int(yy.min()), int(xx.max()), int(yy.max())], "edge": edge}


def best_silhouette(img: np.ndarray, **kw: Any) -> dict | None:
    """Roundest silhouette over several closing sizes (a large closing can merge shadows/lines)."""
    outs = []
    for cp in (2, 3, 4, 6):
        s = silhouette(img, close_px=cp, **kw)
        if s is not None and not s["edge"]:
            s["round"] = s["d_eq"] / max(s["feret_max"], 1e-9)
            s["close_px"] = cp
            outs.append(s)
    if not outs:
        return silhouette(img, **kw)
    big = max(o["d_eq"] for o in outs if o["round"] >= 0.7) if any(o["round"] >= 0.7 for o in outs) else max(o["d_eq"] for o in outs)
    pool = [o for o in outs if o["d_eq"] >= 0.6 * big and o["d_eq"] <= 1.3 * big] or outs
    return max(pool, key=lambda o: o["round"])


def find_silhouette(img: np.ndarray, min_d: float = 8.0) -> dict | None:
    """best_silhouette seeded at the frame centre; if that fails, seeded at the largest bright disc."""
    s = best_silhouette(img)
    if s is not None and not s["edge"] and s["d_eq"] >= min_d:
        return s
    b = largest_bright_disc(img)
    if b is None or b.edge:
        return s
    s2 = best_silhouette(img, u0=b.u, v0=b.v)
    if s2 is not None and not s2["edge"] and s2["d_eq"] >= min_d:
        s2["seed"] = "disc"
        return s2
    return s


def disc_contrast(img: np.ndarray, s: dict, sigma: float = 2.0) -> float:
    """(mean inside silhouette − mean in a ring around it) / robust background std of the smoothed frame."""
    a = ndimage.gaussian_filter(img.astype(float), sigma)
    h, w = a.shape
    yy, xx = np.ogrid[:h, :w]
    r = 0.5 * s["d_eq"]
    d = np.hypot(xx - s["u"], yy - s["v"])
    inner = d < 0.7 * r
    ring = (d > 1.3 * r) & (d < 2.0 * r)
    if inner.sum() < 10 or ring.sum() < 10:
        return 0.0
    bg = a[ring]
    sd = 1.4826 * np.median(np.abs(bg - np.median(bg))) + 1e-9
    return float((a[inner].mean() - np.median(bg)) / sd)


def radial_edge(img: np.ndarray, u: float, v: float, r0: float, n_ang: int = 72, sigma: float = 1.5) -> dict:
    """Particle edge from radial profiles: per ray, the bright-rim peak radius and the outward 50 % crossing
    between that peak and the local background. Returns median diameters (px) for both, and their midpoint."""
    a = ndimage.gaussian_filter(img.astype(float), sigma)
    rr = np.arange(0.4 * r0, 1.8 * r0, 0.5)
    pk, half = [], []
    for th in np.linspace(0, 2 * np.pi, n_ang, endpoint=False):
        prof = np.zeros_like(rr)
        for dth in (-0.03, 0.0, 0.03):
            xs = u + rr * np.cos(th + dth)
            ys = v + rr * np.sin(th + dth)
            prof += ndimage.map_coordinates(a, [ys, xs], order=1, mode="nearest")
        prof /= 3
        bg = np.median(prof[rr > 1.4 * r0])
        win = (rr > 0.6 * r0) & (rr < 1.3 * r0)
        i_pk = int(np.argmax(np.where(win, prof, -np.inf)))
        if prof[i_pk] - bg < 3 * np.std(prof[rr > 1.4 * r0]) + 1e-9:
            continue
        lvl = bg + 0.5 * (prof[i_pk] - bg)
        out = np.where(prof[i_pk:] < lvl)[0]
        if not len(out):
            continue
        j = i_pk + out[0]
        f = (prof[j - 1] - lvl) / max(prof[j - 1] - prof[j], 1e-9)
        pk.append(rr[i_pk])
        half.append(rr[j - 1] + f * (rr[j] - rr[j - 1]))
    if len(half) < n_ang // 4:
        return {"n": len(half)}
    d_pk, d_half = 2 * float(np.median(pk)), 2 * float(np.median(half))
    return {"n": len(half), "d_peak_px": d_pk, "d_half_px": d_half, "d_mid_px": 0.5 * (d_pk + d_half),
            "half_spread_px": float(np.std(half))}


def thin_dark_lines(img: np.ndarray, mask: np.ndarray | None = None, *, sigma: float = 1.2, width_px: int = 9,
                    k_sigma: float = 4.0, min_len: float = 12.0, min_aspect: float = 3.0) -> list[dict]:
    """Thin dark elongated features (cracks, breaks): black top-hat of the smoothed frame, thresholded at
    k robust sigmas, components with length ≥ min_len px and aspect ≥ min_aspect. Sorted by strength."""
    a = ndimage.gaussian_filter(img.astype(float), sigma)
    th = ndimage.grey_closing(a, size=(width_px, width_px)) - a
    ref = th[mask] if mask is not None and mask.any() else th.ravel()
    med = np.median(ref)
    sd = 1.4826 * np.median(np.abs(ref - med)) + 1e-9
    m = th > med + k_sigma * sd
    if mask is not None:
        m &= mask
    m = ndimage.binary_opening(m, structure=np.ones((2, 2)))
    lab, n = ndimage.label(m)
    out = []
    for i, sl in enumerate(ndimage.find_objects(lab), start=1):
        if sl is None:
            continue
        ys, xs = np.nonzero(lab[sl] == i)
        if len(xs) < 6:
            continue
        ys = ys + sl[0].start
        xs = xs + sl[1].start
        cov = np.cov(np.vstack([xs, ys])) if len(xs) > 2 else np.eye(2)
        ev, evec = np.linalg.eigh(cov)
        length = 4 * math.sqrt(max(ev[1], 0))
        width = 4 * math.sqrt(max(ev[0], 0)) + 1
        if length < min_len or length / width < min_aspect:
            continue
        strength = float(th[ys, xs].mean() / sd)
        ang = math.atan2(evec[1, 1], evec[0, 1])
        out.append({"u": float(xs.mean()), "v": float(ys.mean()), "length": length, "width": width,
                    "angle": ang, "strength": strength, "n": int(len(xs)),
                    "score": strength * length})
    out.sort(key=lambda d: d["score"], reverse=True)
    return out


def pad_masks(img: np.ndarray, *, min_side: float, max_side: float, erode: int = 4) -> list[dict]:
    """Bright square pads (side in px within [min_side, max_side]) with an eroded interior mask each (Otsu)."""
    a = ndimage.gaussian_filter(norm01(img), 3.0)
    m = a > otsu(a)
    m = ndimage.binary_fill_holes(m)
    m = ndimage.binary_opening(m, iterations=max(3, int(min_side / 6)))  # cuts traces off their pads
    lab, n = ndimage.label(m)
    h, w = img.shape
    out = []
    for i, sl in enumerate(ndimage.find_objects(lab), start=1):
        sub = lab[sl] == i
        hh, ww = sl[0].stop - sl[0].start, sl[1].stop - sl[1].start
        edge = sl[0].start == 0 or sl[1].start == 0 or sl[0].stop >= h or sl[1].stop >= w
        side = 0.5 * (hh + ww)
        if not edge and (side < min_side or side > max_side or not (0.7 < ww / hh < 1.4)):
            continue
        if edge and max(hh, ww) < min_side:
            continue
        fill = sub.sum() / float(hh * ww)
        if fill < 0.8:
            continue
        mm = np.zeros((h, w), bool)
        mm[sl] = ndimage.binary_erosion(sub, iterations=erode)
        out.append({"u": float(sl[1].start + ww / 2), "v": float(sl[0].start + hh / 2), "w": float(ww), "h": float(hh),
                    "side": side, "fill": round(float(fill), 3), "edge": bool(edge), "mask": mm})
    return out


def gap_particles(img: np.ndarray, *, sigma: float = 1.5, run_px: int = 41, k: float = 6.0,
                  min_area: int = 6, max_area: int = 400) -> list[dict]:
    """Small bright blobs inside dark gaps of a line/finger pattern: residual against a median along the
    pattern direction (both axes tried), restricted to the dark (gap) phase. Sorted by peak z."""
    a = ndimage.gaussian_filter(img.astype(float), sigma)
    dark = a < otsu(a)
    dark = ndimage.binary_opening(dark, iterations=1)
    out = []
    for size in ((1, run_px), (run_px, 1)):
        bg = ndimage.median_filter(a, size=size)
        r = a - bg
        ref = r[dark]
        if ref.size < 100:
            continue
        sd = 1.4826 * np.median(np.abs(ref - np.median(ref))) + 1e-9
        z = r / sd
        gapz = ndimage.binary_dilation(dark, iterations=2)
        m = (z > k) & gapz
        lab, n = ndimage.label(m)
        h, w = img.shape
        for i, sl in enumerate(ndimage.find_objects(lab), start=1):
            ys, xs = np.nonzero(lab[sl] == i)
            if not (min_area <= len(xs) <= max_area):
                continue
            ys = ys + sl[0].start
            xs = xs + sl[1].start
            u, v = float(xs.mean()), float(ys.mean())
            if u < 10 or v < 10 or u > w - 10 or v > h - 10:
                continue
            ext = max(xs.max() - xs.min(), ys.max() - ys.min()) + 1
            if ext > 3 * math.sqrt(len(xs)) + 2:   # elongated: an edge, not a particle
                continue
            out.append({"u": u, "v": v, "area": int(len(xs)), "zmax": float(z[ys, xs].max()), "dir": size,
                        "w": int(np.ptp(xs)) + 1, "h": int(np.ptp(ys)) + 1})
    dedup = []
    for o in sorted(out, key=lambda d: -d["zmax"]):
        if all(math.hypot(o["u"] - d["u"], o["v"] - d["v"]) > 8 for d in dedup):
            dedup.append(o)
    return dedup


def gap_line_peaks(img, *, max_gap_px=200, min_gap_px=3, smooth=2.0, bg_px=41, k=5.0, edge=12, dark_frac=0.5, col_tol=6):
    """Bright specks inside horizontal dark gaps.

    Finds dark row bands (gaps between horizontal comb fingers) from the row
    profile, averages the central rows of each band into a 1-D signal along x,
    removes a running-median background and reports peaks above k*MAD.
    Returns dicts u, v, z, gap_w (px), sorted by z descending.
    """
    from scipy import ndimage as ndi
    a = np.asarray(img, dtype=float)
    h, w = a.shape
    sm = ndi.gaussian_filter(a, 1.0)
    rows = np.median(sm, axis=1)
    lo, hi = np.percentile(rows, 5), np.percentile(rows, 95)
    dark = rows < lo + dark_frac * (hi - lo)
    lab, n = ndi.label(dark)
    out = []
    for i in range(1, n + 1):
        ys = np.flatnonzero(lab == i)
        gw = ys[-1] - ys[0] + 1
        if gw < min_gap_px or gw > max_gap_px or ys[0] < 2 or ys[-1] > h - 3:
            continue
        c0, c1 = ys[0] + max(1, gw // 4), ys[-1] - max(1, gw // 4)
        if c1 < c0:
            c0 = c1 = (ys[0] + ys[-1]) // 2
        # local column-wise dark mask: only keep x where this band is actually a gap
        band = sm[c0:c1 + 1]
        sig = band.mean(axis=0)
        sig = ndi.gaussian_filter1d(sig, smooth)
        bg = ndi.median_filter(sig, size=bg_px, mode="nearest")
        r = sig - bg
        mad = np.median(np.abs(r - np.median(r))) * 1.4826 + 1e-9
        z = r / mad
        # gap must be dark here (not crossing a finger end/spine)
        ok = bg < lo + 0.5 * (hi - lo)
        pk, _ = _peaks1d(z, k)
        for p in pk:
            if p < edge or p > w - edge or not ok[p]:
                continue
            # vertical position of the speck: brightest row inside the band at p
            col = sm[ys[0]:ys[-1] + 1, max(0, p - 2):p + 3].mean(axis=1)
            vv = ys[0] + int(np.argmax(col))
            out.append({"u": float(p), "v": float(vv), "z": float(z[p]), "gap_w": int(gw)})
    # structural rejection: finger tips line up in x across gaps
    keep = []
    for d in out:
        rep = sum(1 for e in out if e is not d and abs(e["u"] - d["u"]) <= col_tol and abs(e["v"] - d["v"]) > 3)
        if rep == 0:
            keep.append(d)
    keep.sort(key=lambda d: -d["z"])
    return keep


def _peaks1d(z, k):
    idx = [i for i in range(1, len(z) - 1) if z[i] >= k and z[i] >= z[i - 1] and z[i] >= z[i + 1]]
    return idx, None
