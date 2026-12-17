"""Task scripts. Each takes an Instrument and returns a result dict with an ``answer``.

Shape of every hunt: recover (1 action) → overview + CB → coarse focus → candidates → zoom/verify
→ centre → fine focus (+ stig) at higher mag → answer frame → answer computed from the answer frame.
Submit is done by the caller (``runner``), never here.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np

from semhunt import detect, ops
from semhunt.imaging import save_annotated, summary
from semhunt.instrument import BudgetExceeded, Instrument


@dataclass
class TaskSpec:
    key: str  # e.g. particle-find
    kind: str  # locate | measure
    tol: float  # m (locate) or relative (measure)
    specimen: str
    fn: Callable[..., dict]
    hv: float = 5000.0
    detector: str = "etd"


TASKS: dict[str, TaskSpec] = {}


def task(key: str, kind: str, tol: float, specimen: str, **kw: Any):
    def deco(fn: Callable[..., dict]) -> Callable[..., dict]:
        TASKS[key] = TaskSpec(key, kind, tol, specimen, fn, **kw)
        return fn

    return deco


def task_key(challenge_id: str) -> str:
    k = challenge_id
    for p in ("try-hunt-", "hunt-"):
        if k.startswith(p):
            k = k[len(p):]
    return k


@dataclass
class Log:
    steps: list[dict] = field(default_factory=list)

    def __call__(self, step: str, **kw: Any) -> None:
        self.steps.append({"step": step, **kw})


# ------------------------------------------------------------------ shared phases
def start(inst: Instrument, log: Log, *, mag: float, hv: float, detector: str, dwell: float = 1e-6,
          stage: tuple[float, float] | None = None) -> tuple[np.ndarray, dict]:
    extra = {"stageX": stage[0], "stageY": stage[1]} if stage is not None else None
    ops.recover(inst, hv=hv, detector=detector, mag=mag, dwell=dwell, extra=extra)
    img, ro = inst.acquire("start")
    img, ro = ops.set_cb(inst, img)
    log("start", hist=summary(img), mag=ro.get("mag"), hfw=ro.get("hfw"))
    return img, ro


def focus_here(inst: Instrument, log: Log, *, half: float, n_coarse: int = 7, rounds: int = 1,
               dwell_focus: float | None = None, stig: bool = False, label: str = "af") -> None:
    ctl = inst.controls
    dwell0 = ctl.get("dwell")
    if dwell_focus is not None:
        inst.set(dwell=dwell_focus)
    r = ops.autofocus_manual(inst, coarse_half=half, n_coarse=n_coarse, rounds=rounds, tag=label,
                             wd=float(ctl.get("focus", ctl.get("wd"))))
    log("focus", label=label, best=r.best, moved=r.moved, n=len(r.points))
    if stig:
        s = ops.stig_correct(inst, half=0.03, n=5)
        log("stig", **{k: v["best"] for k, v in s.items()})
        r2 = ops.focus_ladder(inst, r.best, half / 10, 5, tag=f"{label}p")
        log("refocus", best=r2.best, moved=r2.moved)
    if dwell_focus is not None and dwell0 is not None:
        inst.set(dwell=float(dwell0))


def answer_frame(inst: Instrument, log: Log, *, dwell: float = 2e-6, tag: str = "answer") -> tuple[np.ndarray, dict]:
    want: dict = {}
    if abs(float(inst.controls.get("dwell", 0) or 0) - dwell) > 1e-9:
        want["dwell"] = dwell
    if "spot" in inst.control_names() and float(inst.controls.get("spot", 0) or 0) != ops.ANSWER_SPOT:
        want["spot"] = ops.ANSWER_SPOT
    if want:
        inst.set(**want)
    if "spot" in want:  # less current: re-level brightness/contrast before the graded frame
        img, ro = inst.acquire(None, save=False)
        ops.set_cb(inst, img, tag="cbA")
    img, ro = inst.acquire(tag)
    s, g = ops.sharpness(inst)
    log("answer_frame", sharp=s, sigma=g, sharp_ratio=s / max(g, 1e-12), hist=summary(img))
    return img, ro


# ------------------------------------------------------------------ particle
def _overview_candidates(inst: Instrument, log: Log, img: np.ndarray, ro: dict, k: int = 3,
                         tag: str = "") -> list[dict]:
    """Particle candidates in one 100x frame: regular (r ≥ 3 px, round) first, then small strong dots."""
    seen: list = []
    big = [b for b in detect.particle_candidates(img) if b.circ >= 0.65]
    small = [b for b in detect.particle_candidates(img, r_min=2) if b.circ >= 0.6 and b.contrast >= 0.15]
    for b in big + small:
        if all(math.hypot(b.u - o.u, b.v - o.v) > 6 for o in seen):
            seen.append(b)
    bs = [b for b in seen if b.u > 8 and b.u < img.shape[1] - 8 and b.v > 8 and b.v < img.shape[0] - 8]
    px = float(ro["hfw"]) / img.shape[1]
    out = []
    for rank, b in enumerate(bs[:k]):
        x, y = ops.pix_to_stage(b.u, b.v, ro, img.shape)
        out.append({"x": x, "y": y, "r_m": b.r * px, "blob": b.as_dict(), "big": b in big, "rank": rank})
    log("overview_candidates", tag=tag, n=len(bs), top=out)
    if inst.out_dir:
        save_annotated(img, inst.out_dir / f"{inst.frames:03d}_cands{tag}.png", marks=[(b.u, b.v, b.r) for b in bs[:k]])
    return out


def _survey_particles(inst: Instrument, log: Log, k: int = 4) -> list[dict]:
    """Two 100x frames at y = ±0.28 mm cover the whole ±0.6 mm stage; merged, de-duplicated candidates."""
    cands: list[dict] = []
    for j, ys in enumerate((2.8e-4, -2.8e-4)):
        inst.set(stageX=0.0, stageY=ys, dwell=6e-6)
        img, ro = inst.acquire(f"overview{j}")
        for c in _overview_candidates(inst, log, img, ro, k=k, tag=str(j)):
            if all(math.hypot(c["x"] - o["x"], c["y"] - o["y"]) > 15e-6 for o in cands):
                cands.append(c)
    cands.sort(key=lambda c: (not c["big"], -c["blob"]["contrast"] * min(c["blob"]["r"], 6.0)))
    log("survey_candidates", n=len(cands), top=cands[:k])
    return cands[:k]


def _central_blob(img: np.ndarray, *, min_circ: float = 0.0) -> detect.Blob | None:
    seg = detect.segment_central(img)
    if seg is not None and not seg.edge:
        return seg
    cands = [b for b in detect.blobs(img) if not b.edge and b.circ >= min_circ]
    if not cands:
        return None
    h, w = img.shape
    # the largest blob within the central half of the frame
    central = [b for b in cands if abs(b.u - w / 2) < w / 4 and abs(b.v - h / 2) < h / 4]
    pool = central or cands
    return max(pool, key=lambda b: b.area)


def particle_core(inst: Instrument, log: Log, *, hv: float, detector: str) -> dict:
    img, ro = start(inst, log, mag=100, hv=hv, detector=detector, stage=(0.0, 0.0))
    focus_here(inst, log, half=8e-4, n_coarse=5, rounds=0, label="af0")
    cands = _survey_particles(inst, log)
    if not cands:
        raise RuntimeError("no particle candidate in overview")
    visited = []
    for i, c in enumerate(cands):
        mag_mid = min(max(ops.mag_for_size(2 * c["r_m"], 1 / 6), 300), 20000)
        cx, cy = ops.clamp_stage(c["x"], c["y"])
        inst.set(stageX=cx, stageY=cy, mag=mag_mid, dwell=1e-6)
        if i == 0:
            focus_here(inst, log, half=2e-4, n_coarse=5, rounds=0, label="af1")
        img, ro = inst.acquire(f"mid{i}")
        px = float(ro["hfw"]) / img.shape[1]
        exp_px = max(2 * c["r_m"] / px, 1e-9)
        meas = []  # (u, v, d_px, round, method)
        disc = detect.largest_bright_disc(img)
        if disc is not None and not disc.edge:
            meas.append((disc.u, disc.v, 2 * disc.r, 1.0, "disc"))
        sil = detect.find_silhouette(img)
        if sil is not None and not sil["edge"] and sil["d_eq"] >= 8:
            meas.append((sil["u"], sil["v"], sil["d_eq"], sil["d_eq"] / max(sil["feret_max"], 1e-9), "sil"))
        ok = [m for m in meas if 0.4 <= m[2] / exp_px <= 2.5]
        if not ok:
            visited.append({**c, "mid": None})
            log("mid_check", i=i, valid=False, meas=[(round(m[2] / exp_px, 2), m[4]) for m in meas])
            continue
        u, v, d_px, roundness, how = ok[0]
        x, y = ops.pix_to_stage(u, v, ro, img.shape)
        visited.append({**c, "x": x, "y": y, "r_m": d_px / 2 * px, "d_m": d_px * px, "round": roundness,
                        "size_ratio": d_px / exp_px, "mid": {"u": u, "v": v, "d_px": d_px, "how": how}})
        log("mid_check", i=i, valid=True, x=x, y=y, d_um=d_px * px * 1e6, round=roundness, size_ratio=d_px / exp_px, how=how)
    pool = [v for v in visited if v.get("mid") and v["round"] >= 0.75] or [v for v in visited if v.get("mid")]
    if not pool:
        pool = [{**cands[0], "d_m": 2 * cands[0]["r_m"]}]  # never withhold: overview position of the top candidate
        log("mid_fallback", x=pool[0]["x"], y=pool[0]["y"])
    pool.sort(key=lambda v: v["d_m"], reverse=True)
    best = pool[0]
    rest = [v for v in visited if v is not best and v.get("mid")]
    alts = pool[1:] + [v for v in rest if v not in pool]
    log("choice", x=best["x"], y=best["y"], d_um=best["d_m"] * 1e6, n_pool=len(pool))
    mag_ans = min(max(ops.mag_for_size(2 * best["r_m"], 1 / 4), 400), 50000)
    bx, by = ops.clamp_stage(best["x"], best["y"])
    inst.set(stageX=bx, stageY=by, mag=mag_ans * 2)
    focus_here(inst, log, half=5e-5, n_coarse=5, rounds=1, stig=True, label="af2")
    inst.set(mag=mag_ans)
    img, ro = answer_frame(inst, log)
    px = float(ro["hfw"]) / img.shape[1]
    sil = detect.find_silhouette(img)
    if sil is not None and not sil["edge"] and sil["d_eq"] > 20:
        u, v = sil["u"], sil["v"]
        dia = {"diameter_px": sil["d_eq"], "feret_max_px": sil["feret_max"], "feret_mean_px": sil["feret_mean"],
               "feret_min_px": sil["feret_min"], "method": "silhouette"}
        blob = {"u": u, "v": v, "r": sil["d_eq"] / 2}
    else:
        c = _central_blob(img)
        if c is None:
            raise RuntimeError("particle lost in answer frame")
        u, v = c.u, c.v
        dia = {**detect.disc_diameter_px(img, c.u, c.v, c.r), "method": "rays"}
        blob = c.as_dict()
    disc = detect.largest_bright_disc(img)
    if disc is not None and not disc.edge and math.hypot(disc.u - u, disc.v - v) < 0.5 * dia["diameter_px"]:
        dia["disc_px"] = 2 * disc.r
    dia.update(detect.radial_edge(img, u, v, 0.5 * dia["diameter_px"]))
    x, y = ops.pix_to_stage(u, v, ro, img.shape)
    if inst.out_dir:
        save_annotated(img, inst.out_dir / "answer_annot.png", marks=[(u, v, dia["diameter_px"] / 2)])
    log("particle", u=u, v=v, x=x, y=y, px=px, **dia)
    return {"x": x, "y": y, "px": px, "blob": blob, "dia": dia, "img": img, "ro": ro, "alts": alts}


@task("particle-find", "locate", 2e-6, "varies", hv=5000.0, detector="etd")
def particle_find(inst: Instrument, log: Log, spec: TaskSpec) -> dict:
    p = particle_core(inst, log, hv=spec.hv, detector=spec.detector)
    # centre on the particle so the answer frame holds it at the middle
    ops.move_to(inst, p["x"], p["y"])
    img, ro = answer_frame(inst, log, tag="final")
    alts = [{"x": a["x"], "y": a["y"]} for a in p["alts"]]
    return {"answer": {"x": p["x"], "y": p["y"]}, "alts": alts}


@task("particle-size", "measure", 0.04, "varies", hv=5000.0, detector="etd")
def particle_size(inst: Instrument, log: Log, spec: TaskSpec) -> dict:
    p = particle_core(inst, log, hv=spec.hv, detector=spec.detector)
    # Twin verdicts 13:48 (one particle, px 35 nm): silhouette 10.56, disc 8.51, Feret-max 11.09 µm all out of 4 %.
    # Radial rim profile: 50 % fall-off 9.95, rim peak 9.22 µm → try those first.
    keys = [k for k in ("d_half_px", "d_mid_px", "d_peak_px", "diameter_px") if k in p["dia"]]
    vals = [p["dia"][k] * p["px"] for k in keys]
    log("size_answers", keys=keys, um=[v * 1e6 for v in vals])
    d, alts = vals[0], [{"value": v} for v in vals[1:3]]
    return {"answer": {"value": d}, "alts": alts}


def run_task(inst: Instrument, key: str) -> dict:
    spec = TASKS[key]
    log = Log()
    out: dict[str, Any] = {"task": key}
    try:
        out.update(spec.fn(inst, log, spec))
        out["ok"] = True
    except BudgetExceeded as exc:
        out["ok"] = False
        out["error"] = f"budget: {exc}"
    except Exception as exc:  # noqa: BLE001
        out["ok"] = False
        out["error"] = f"{type(exc).__name__}: {exc}"
    out["log"] = log.steps
    out["actions"] = inst.actions_used
    out["time_used"] = round(inst.time_used, 1)
    return out


# ------------------------------------------------------------------ survey helpers
def tile_centres(cx: float, cy: float, half_w: float, half_h: float, mag: float, overlap: float = 0.1) -> list[tuple[float, float]]:
    """Stage centres of tiles at ``mag`` covering [cx±half_w] × [cy±half_h] (m)."""
    hfw = 0.127 / mag
    vfw = hfw * 0.75
    sx, sy = hfw * (1 - overlap), vfw * (1 - overlap)
    nx = max(1, int(math.ceil((2 * half_w - hfw) / sx)) + 1) if 2 * half_w > hfw else 1
    ny = max(1, int(math.ceil((2 * half_h - vfw) / sy)) + 1) if 2 * half_h > vfw else 1
    xs = [cx] if nx == 1 else list(np.linspace(cx - half_w + hfw / 2, cx + half_w - hfw / 2, nx))
    ys = [cy] if ny == 1 else list(np.linspace(cy + half_h - vfw / 2, cy - half_h + vfw / 2, ny))
    out = []
    for j, y in enumerate(ys):  # serpentine
        row = xs if j % 2 == 0 else xs[::-1]
        out += [ops.clamp_stage(x, y) for x in row]
    return out


def survey(inst: Instrument, centres: list[tuple[float, float]], mag: float, *, tag: str = "tile",
           first_set: dict | None = None) -> list[tuple[np.ndarray, dict]]:
    tiles = []
    for i, (x, y) in enumerate(centres):
        w = {"stageX": x, "stageY": y}
        if i == 0:
            w["mag"] = mag
            if first_set:
                w.update(first_set)
        inst.set(**w)
        img, ro = inst.acquire(f"{tag}{i:02d}")
        tiles.append((img, ro))
    return tiles


def lens_geometry(inst: Instrument, log: Log, img: np.ndarray, ro: dict) -> tuple[float, float, float]:
    d = detect.largest_bright_disc(img)
    if d is None:
        raise RuntimeError("metalens disc not found")
    x, y = ops.pix_to_stage(d.u, d.v, ro, img.shape)
    px = float(ro["hfw"]) / img.shape[1]
    r = d.r * px
    log("lens", x=x, y=y, r=r, circ=d.circ)
    return x, y, r


# ------------------------------------------------------------------ metalens patches
def _squares_in_lens(img: np.ndarray, ro: dict, lens: tuple[float, float, float], polarity: str,
                     min_side_m: float = 5e-6) -> list[dict]:
    px = float(ro["hfw"]) / img.shape[1]
    lx, ly, lr = lens
    out = []
    found = []
    for sg in (2.0, 4.0):
        for sq in detect.square_objects(img, polarity=polarity, sigma=sg, min_side=max(6.0, min_side_m / px)):
            if any(math.hypot(sq["u"] - f["u"], sq["v"] - f["v"]) < 0.5 * max(sq["w"], f["w"]) for f in found):
                continue
            found.append(sq)
    for sq in found:
        if sq["edge"]:
            continue
        x, y = ops.pix_to_stage(sq["u"], sq["v"], ro, img.shape)
        if math.hypot(x - lx, y - ly) > lr - 0.5 * max(sq["w"], sq["h"]) * px:
            continue  # must lie inside the lens
        if math.hypot(x - lx, y - ly) < 0.15 * lr:
            continue  # the central Fresnel zone is a dark disc at the lens centre
        out.append({**sq, "x": x, "y": y, "side_m": 0.5 * (sq["w"] + sq["h"]) * px})
    return out


def patch_core(inst: Instrument, log: Log, *, polarity: str, hv: float = 3000.0, detector: str = "etd") -> dict:
    img, ro = start(inst, log, mag=100, hv=hv, detector=detector, stage=(0.0, 0.0))
    focus_here(inst, log, half=8e-4, n_coarse=5, rounds=0, label="af0")
    inst.set(dwell=3e-6)
    img, ro = inst.acquire("overview")
    lens = lens_geometry(inst, log, img, ro)
    cands = _squares_in_lens(img, ro, lens, polarity)
    log("overview_squares", n=len(cands), top=cands[:3])
    if not cands:
        # tile the lens at 400x and look again
        lx, ly, lr = lens
        tiles = survey(inst, tile_centres(lx, ly, lr, lr, 400), 400, tag="lens", first_set={"dwell": 3e-6})
        for timg, tro in tiles:
            cands += _squares_in_lens(timg, tro, lens, polarity)
        log("tile_squares", n=len(cands), top=cands[:3])
    if not cands:
        raise RuntimeError(f"no {polarity} square inside the lens")
    cands.sort(key=lambda d: abs(d["level"]) * d["area"], reverse=True)
    best = cands[0]
    side = best["side_m"]
    mag = min(max(ops.mag_for_size(side, 0.4), 300), 20000)
    bx, by = ops.clamp_stage(best["x"], best["y"])
    inst.set(stageX=bx, stageY=by, mag=mag, dwell=1e-6)
    focus_here(inst, log, half=1.5e-4, n_coarse=5, rounds=1, label="af1")
    img, ro = inst.acquire(None, save=False)
    img, ro = ops.set_cb(inst, img, tag="cb1")
    img, ro = answer_frame(inst, log, dwell=3e-6)
    px = float(ro["hfw"]) / img.shape[1]
    exp_half = 0.5 * side / px
    e = detect.square_edges(img, img.shape[1] / 2, img.shape[0] / 2, exp_half, band=0.6, smooth=3.0)
    ok = ("w" in e and "h" in e and 0.6 * 2 * exp_half < e["w"] < 1.6 * 2 * exp_half
          and abs(e["w"] - e["h"]) < 0.12 * max(e["w"], e["h"]))
    s0 = {"u": e.get("cx"), "v": e.get("cy"), "area": float(e.get("w", 0) * e.get("h", 0)), "method": "edges"}
    if not ok:
        seg = detect.segment_central(img, sigma=6.0, polarity="dark" if polarity == "dark" else "bright")
        if seg is None or seg.edge:
            raise RuntimeError(f"square lost in answer frame (edges {e})")
        s0 = {**seg.as_dict(), "method": "otsu"}
        e = detect.square_edges(img, seg.u, seg.v, 0.5 * math.sqrt(seg.area), smooth=3.0)
    u = e.get("cx", s0["u"])
    v = e.get("cy", s0["v"])
    x, y = ops.pix_to_stage(u, v, ro, img.shape)
    if inst.out_dir:
        boxes = [(e["x0"], e["y0"], e["x1"], e["y1"])] if all(k in e for k in ("x0", "y0", "x1", "y1")) else []
        save_annotated(img, inst.out_dir / "answer_annot.png", marks=[(u, v, 4)], boxes=boxes)
    log("square", u=u, v=v, x=x, y=y, px=px, edges=e, blob=s0)
    return {"x": x, "y": y, "px": px, "edges": e, "blob": s0, "alts": cands[1:3]}


@task("patch-etched", "locate", 3e-6, "metalens", hv=3000.0, detector="etd")
def patch_etched(inst: Instrument, log: Log, spec: TaskSpec) -> dict:
    p = patch_core(inst, log, polarity="dark", hv=spec.hv, detector=spec.detector)
    bx, by = ops.clamp_stage(p["x"], p["y"])
    inst.set(stageX=bx, stageY=by)
    answer_frame(inst, log, tag="final")
    return {"answer": {"x": p["x"], "y": p["y"]}, "alts": [{"x": a["x"], "y": a["y"]} for a in p["alts"]]}


@task("patch-unetched", "measure", 0.03, "metalens", hv=3000.0, detector="etd")
def patch_unetched(inst: Instrument, log: Log, spec: TaskSpec) -> dict:
    p = patch_core(inst, log, polarity="bright", hv=spec.hv, detector=spec.detector)
    e, px = p["edges"], p["px"]
    if "w" not in e or "h" not in e:
        raise RuntimeError(f"edge fit incomplete: {e}")
    side = 0.5 * (e["w"] + e["h"]) * px
    area_side = math.sqrt(p["blob"]["area"]) * px
    alts = [{"value": area_side}, {"value": max(e["w"], e["h"]) * px}]
    log("side", w_um=e["w"] * px * 1e6, h_um=e["h"] * px * 1e6, side_um=side * 1e6, area_side_um=area_side * 1e6)
    return {"answer": {"value": side}, "alts": alts}


# ------------------------------------------------------------------ cracks in pads
def _frames_for(points: list[tuple[float, float]], span_y: float, tol_x: float) -> list[tuple[float, float]]:
    """Greedy pairing of nearby points into frame centres (two pads per frame when they fit)."""
    left = sorted(points, key=lambda p: (round(p[0] / tol_x), -p[1]))
    used = [False] * len(left)
    frames = []
    for i, p in enumerate(left):
        if used[i]:
            continue
        used[i] = True
        mate = None
        for j in range(i + 1, len(left)):
            q = left[j]
            if not used[j] and abs(q[0] - p[0]) < tol_x and abs(q[1] - p[1]) <= span_y:
                mate = j
                break
        if mate is None:
            frames.append(p)
        else:
            used[mate] = True
            q = left[mate]
            frames.append((0.5 * (p[0] + q[0]), 0.5 * (p[1] + q[1])))
    return frames


def _cracks_in_frame(img: np.ndarray, ro: dict, pad_side_m: float) -> list[dict]:
    px = float(ro["hfw"]) / img.shape[1]
    side = pad_side_m / px
    out = []
    for p in detect.pad_masks(img, min_side=0.5 * side, max_side=1.6 * side):
        for ln in detect.thin_dark_lines(img, p["mask"], min_len=max(12.0, 2e-6 / px)):
            x, y = ops.pix_to_stage(ln["u"], ln["v"], ro, img.shape)
            out.append({**ln, "x": x, "y": y, "len_m": ln["length"] * px})
    out.sort(key=lambda d: d["score"], reverse=True)
    return out


@task("pad-crack", "locate", 2e-6, "soimems", hv=5000.0, detector="etd")
def pad_crack(inst: Instrument, log: Log, spec: TaskSpec) -> dict:
    img, ro = start(inst, log, mag=100, hv=spec.hv, detector=spec.detector, stage=(0.0, 0.0))
    focus_here(inst, log, half=8e-4, n_coarse=5, rounds=0, label="af0")
    inst.set(dwell=3e-6)
    img, ro = inst.acquire("overview")
    px0 = float(ro["hfw"]) / img.shape[1]
    pads = detect.pad_masks(img, min_side=30e-6 / px0, max_side=110e-6 / px0)
    pts = [ops.pix_to_stage(p["u"], p["v"], ro, img.shape) for p in pads if not p["edge"]]
    side_m = float(np.median([p["side"] for p in pads])) * px0 if pads else 62e-6
    log("pads", n=len(pts), side_um=side_m * 1e6, pts=pts)
    if not pts:
        raise RuntimeError("no pads in overview")
    mag_s = 500.0
    hfw_s = 0.127 / mag_s
    frames = _frames_for(pts, span_y=0.75 * hfw_s - side_m - 10e-6, tol_x=20e-6)
    log("survey_frames", n=len(frames), frames=frames)
    cands: list[dict] = []
    for i, (fx, fy) in enumerate(frames):
        if not inst.can_spend(14, 60):
            break
        fx, fy = ops.clamp_stage(fx, fy)
        inst.set(stageX=fx, stageY=fy, mag=mag_s, dwell=2e-6)
        if i == 0:
            focus_here(inst, log, half=1.5e-4, n_coarse=5, rounds=0, label="af1")
        img, ro = inst.acquire(f"pads{i}")
        found = _cracks_in_frame(img, ro, side_m)
        log("frame_cracks", i=i, n=len(found), top=[{k: f[k] for k in ("x", "y", "length", "strength", "score")} for f in found[:3]])
        cands += found
        if found and found[0]["strength"] >= 6 and found[0]["len_m"] >= 6e-6:
            break
    if not cands:
        raise RuntimeError("no crack in any pad")
    cands.sort(key=lambda d: d["score"], reverse=True)
    best = cands[0]
    L = max(best["len_m"], 5e-6)
    mag_ans = min(max(0.127 / (3.0 * L), 600), 20000)
    bx, by = ops.clamp_stage(best["x"], best["y"])
    inst.set(stageX=bx, stageY=by, mag=mag_ans * 2)
    focus_here(inst, log, half=6e-5, n_coarse=5, rounds=1, stig=True, label="af2")
    inst.set(mag=mag_ans)
    img, ro = answer_frame(inst, log)
    px = float(ro["hfw"]) / img.shape[1]
    lines = detect.thin_dark_lines(img, None, min_len=0.3 * L / px, width_px=max(9, int(1.5e-6 / px)))
    h, w = img.shape
    lines = [ln for ln in lines if math.hypot(ln["u"] - w / 2, ln["v"] - h / 2) < 0.4 * w]
    if lines:
        ln = max(lines, key=lambda d: d["score"])
        x, y = ops.pix_to_stage(ln["u"], ln["v"], ro, img.shape)
        log("crack", u=ln["u"], v=ln["v"], x=x, y=y, length_um=ln["length"] * px * 1e6, strength=ln["strength"])
        if inst.out_dir:
            save_annotated(img, inst.out_dir / "answer_annot.png", marks=[(ln["u"], ln["v"], 6)])
        if math.hypot(x - bx, y - by) > 0.3e-6:
            inst.set(stageX=x, stageY=y)
            answer_frame(inst, log, tag="final")
    else:
        x, y = best["x"], best["y"]
        log("crack_lost_at_answer", x=x, y=y)
    alts = [{"x": best["x"], "y": best["y"]}] + [{"x": c["x"], "y": c["y"]} for c in cands[1:2]]
    return {"answer": {"x": x, "y": y}, "alts": alts}
