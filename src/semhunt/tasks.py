"""Task scripts. Each takes an Instrument and returns a result dict with an ``answer``.

Shape of every hunt: recover (1 action) → overview + CB → coarse focus → candidates → zoom/verify
→ centre → fine focus (+ stig) at higher mag → answer frame → answer computed from the answer frame.
Submit is done by the caller (``runner``), never here.
"""

from __future__ import annotations

import math
import os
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
    prior: float | None = None  # measure tasks: last-resort value when nothing was measured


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
    partial: dict | None = None  # running best answer, submitted on a scored run if the task fails later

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
    mag = float(ctl.get("mag", 0) or 0)
    if mag >= 2000:  # a just-commanded stage move may not have settled: the first frame can show the old spot
        inst.acquire(None, save=False)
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


def wide_roi_focus(inst: Instrument, log: Log, *, d_px: float, half: float = 3e-4, step: float = 6e-5,
                   label: str = "wf") -> dict:
    """One wide focus sweep at the answer magnification, scored on the target itself; then stop.

    Addendum A3: a narrow ladder at 2x the answer mag found no peak, kept a base focus outside the
    twin's tolerance, and the answer was "not sharp". The twin tolerates ~80 um at 4000x, so a
    60 um grid over +-300 um, scored by band-pass energy in a window on the particle rim, finds the
    peak without noisy high-mag refinement or a stig search. If the peak sits on the grid's edge,
    sweep once more past it.
    """
    inst.acquire(None, save=False)  # a just-commanded stage move may not have settled
    r = int(min(max(0.65 * d_px, 24), 360))
    f0 = float(inst.controls.get("focus", inst.controls.get("wd")))
    fs = np.arange(f0 - half, f0 + half + step / 2, step)
    res = ops.focus_roi(inst, fs, r=r, tag=f"{label}0")
    log("focus_roi", label=f"{label}0", r=r, f0=f0, **res)
    k, n = res["k"], len(fs)
    if k in (0, n - 1):
        sgn = -1 if k == 0 else 1
        fs2 = fs[k] + sgn * np.arange(step, 2 * half + step / 2, step)
        res2 = ops.focus_roi(inst, np.sort(np.concatenate([[fs[k]], fs2])), r=r, tag=f"{label}1")
        log("focus_roi", label=f"{label}1", r=r, **res2)
        res = res2
    return res


def particle_core(inst: Instrument, log: Log, *, hv: float, detector: str, focus_mode: str = "ladder") -> dict:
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
    sane = [v for v in visited if v.get("mid") and v["d_m"] <= 50e-6]  # 79 µm "discs" are device features
    pool = [v for v in sane if v["round"] >= 0.75] or sane
    if not pool:
        pool = [{**cands[0], "d_m": 2 * cands[0]["r_m"]}]  # never withhold: overview position of the top candidate
        log("mid_fallback", x=pool[0]["x"], y=pool[0]["y"])
    pool.sort(key=lambda v: v["d_m"], reverse=True)
    best = pool[0]
    rest = [v for v in visited if v is not best and v.get("mid")]
    alts = pool[1:] + [v for v in rest if v not in pool]
    log("choice", x=best["x"], y=best["y"], d_um=best["d_m"] * 1e6, n_pool=len(pool))
    log.partial = {"x": best["x"], "y": best["y"], "value": best["d_m"]}
    mag_ans = min(max(ops.mag_for_size(2 * best["r_m"], 1 / 4), 400), 50000)
    bx, by = ops.clamp_stage(best["x"], best["y"])
    if focus_mode == "roi":
        inst.set(stageX=bx, stageY=by, mag=mag_ans)
        px_ans = 0.127 / mag_ans / 1024
        wide_roi_focus(inst, log, d_px=best["d_m"] / px_ans)
    else:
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
    # SEMHUNT_PF_FOCUS=roi tries the wide target-scored sweep; it failed live (1 correct of 8 samples, 2026-12-17 practice; see POSTSCRIPT.md), so ladder stays the default
    mode = os.environ.get("SEMHUNT_PF_FOCUS", "ladder")
    log("focus_mode", mode=mode)
    p = particle_core(inst, log, hv=spec.hv, detector=spec.detector, focus_mode=mode)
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
    if not out.get("ok") or not out.get("answer"):
        p = log.partial
        if p is None:
            if spec.kind == "locate":
                try:
                    x, y = inst.stage_xy()
                    p = {"x": x, "y": y}
                except Exception:  # noqa: BLE001
                    p = None
            elif spec.prior is not None:
                p = {"value": spec.prior}
        out["partial"] = p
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
    log.partial = {"x": best["x"], "y": best["y"], "value": side}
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
    log.partial = {"x": best["x"], "y": best["y"]}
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


# ------------------------------------------------------------------ particle in a comb gap
def _comb_boxes(img: np.ndarray, ro: dict) -> list[tuple[float, float, float, float]]:
    """Comb-finger regions at low mag: strong horizontal-stripe texture (|d/dy| ≫ |d/dx|). Stage boxes (x0,x1,y0,y1)."""
    from scipy import ndimage
    from semhunt.imaging import norm01
    s = ndimage.gaussian_filter(norm01(img), 1.0)
    gy = np.abs(ndimage.sobel(s, 0))
    gx = np.abs(ndimage.sobel(s, 1))
    t = ndimage.uniform_filter(gy, 25) - ndimage.uniform_filter(gx, 25)
    m = ndimage.binary_opening(t > np.percentile(t, 97), iterations=2)
    lab, n = ndimage.label(m)
    comps = []
    for i, sl in enumerate(ndimage.find_objects(lab), start=1):
        ar = int((lab[sl] == i).sum())
        hh = sl[0].stop - sl[0].start
        if ar > 2000 and hh > 0.6 * (sl[1].stop - sl[1].start):
            comps.append((ar, sl))
    comps.sort(key=lambda c: -c[0])
    boxes = []
    for ar, sl in comps[:2]:
        xa, ya = ops.pix_to_stage(sl[1].start, sl[0].start, ro, img.shape)
        xb, yb = ops.pix_to_stage(sl[1].stop, sl[0].stop, ro, img.shape)
        boxes.append((min(xa, xb), max(xa, xb), min(ya, yb), max(ya, yb)))
    return boxes


def _tiles(box: tuple[float, float, float, float], hfw: float, margin: float = 4e-6) -> list[tuple[float, float]]:
    x0, x1, y0, y1 = box
    vfw = hfw * 0.75
    w, h = x1 - x0 + 2 * margin, y1 - y0 + 2 * margin
    nx, ny = max(1, math.ceil(w / (0.95 * hfw))), max(1, math.ceil(h / (0.95 * vfw)))
    xs = [x0 - margin + (i + 0.5) * w / nx for i in range(nx)]
    ys = [y1 + margin - (j + 0.5) * h / ny for j in range(ny)]
    return [(x, y) for y in ys for x in xs]


@task("gap-particle", "locate", 2e-6, "soimems", hv=5000.0, detector="etd")
def gap_particle(inst: Instrument, log: Log, spec: TaskSpec) -> dict:
    img, ro = start(inst, log, mag=100, hv=spec.hv, detector=spec.detector, stage=(0.0, 0.0))
    focus_here(inst, log, half=8e-4, n_coarse=5, rounds=0, label="af0")
    inst.set(dwell=3e-6)
    img, ro = inst.acquire("overview")
    boxes = _comb_boxes(img, ro)
    log("combs", boxes=boxes)
    if not boxes:
        raise RuntimeError("no comb regions found")
    mag_s = 2000.0
    tiles = [t for b in boxes for t in _tiles(b, 0.127 / mag_s)]
    log("tiles", n=len(tiles))
    cands: list[dict] = []
    f_tile = float(inst.controls.get("focus"))
    for i, (tx, ty) in enumerate(tiles):
        if not inst.can_spend(45, 200):
            break
        tx, ty = ops.clamp_stage(tx, ty)
        inst.set(stageX=tx, stageY=ty, mag=mag_s, dwell=1e-6)
        if i == 0:
            focus_here(inst, log, half=1.5e-4, n_coarse=5, rounds=0, label="af1")
            f_tile = float(inst.controls.get("focus"))
        inst.set(dwell=10e-6)
        img, ro = inst.acquire(f"comb{i}")
        px = float(ro["hfw"]) / img.shape[1]
        for g in detect.gap_particles(img, k=5.0, min_area=max(12, int(0.06e-12 / px**2)), max_area=int(4e-12 / px**2)):
            ext = max(g["w"], g["h"])
            if ext * px > 1.3e-6 or ext / max(min(g["w"], g["h"]), 1) > 1.7:
                continue  # elongated or > 1 µm: a stringer/residue, not the sub-µm particle
            x, y = ops.pix_to_stage(g["u"], g["v"], ro, img.shape)
            cands.append({**g, "x": x, "y": y, "tile": i, "score": g["zmax"] * math.sqrt(g["area"]),
                          "d_m": 2 * math.sqrt(g["area"] / math.pi) * px})
        for g in detect.gap_line_peaks(img, edge=40)[:3]:
            x, y = ops.pix_to_stage(g["u"], g["v"], ro, img.shape)
            cands.append({"u": g["u"], "v": g["v"], "x": x, "y": y, "tile": i, "zmax": g["z"], "area": 9,
                          "score": 2.0 * g["z"], "d_m": 0.5e-6, "line": True})
        log("tile_hits", i=i, top=[{k: c[k] for k in ("x", "y", "zmax", "area", "score")} for c in cands if c["tile"] == i][:3])
    # Structural rejection across tiles: finger tips / spine edges line up in x at many y.
    def _col_rep(c):
        return sum(1 for e in cands if abs(e["x"] - c["x"]) < 1.0e-6 and abs(e["y"] - c["y"]) > 3e-6)
    n0 = len(cands)
    cands = [c for c in cands if _col_rep(c) == 0]
    log("column_reject", before=n0, after=len(cands))
    dedup: list[dict] = []
    for c in sorted(cands, key=lambda c: -c["score"]):
        if all(math.hypot(c["x"] - d["x"], c["y"] - d["y"]) > 2e-6 for d in dedup):
            dedup.append(c)
    if not dedup:
        raise RuntimeError("no gap particle found")
    log.partial = {"x": dedup[0]["x"], "y": dedup[0]["y"]}
    # Confirm the top candidates at 5000x: a real sub-µm particle is a compact bright blob there.
    mag_c = 5000.0
    conf: list[dict] = []
    for j, c in enumerate(dedup[:3]):
        if not inst.can_spend(35, 150):
            break
        cx, cy = ops.clamp_stage(c["x"], c["y"])
        inst.set(stageX=cx, stageY=cy, mag=mag_c, dwell=2e-6)
        img, ro = inst.acquire(f"conf{j}")
        px = float(ro["hfw"]) / img.shape[1]
        h, w = img.shape
        g2 = [g for g in detect.gap_particles(img, sigma=2.0, run_px=61, k=4.5, min_area=max(8, int(0.03e-12 / px**2)),
                                              max_area=int(1.5e-12 / px**2))
              if math.hypot(g["u"] - w / 2, g["v"] - h / 2) < 0.3 * w
              and max(g["w"], g["h"]) / max(min(g["w"], g["h"]), 1) <= 2.0]
        if g2:
            g = max(g2, key=lambda g: g["zmax"] * math.sqrt(g["area"]))
            x, y = ops.pix_to_stage(g["u"], g["v"], ro, img.shape)
            conf.append({**c, "x": x, "y": y, "cscore": g["zmax"] * math.sqrt(g["area"]),
                         "d_m": 2 * math.sqrt(g["area"] / math.pi) * px})
        log("confirm", j=j, x=c["x"], y=c["y"], ok=bool(g2), cscore=conf[-1]["cscore"] if g2 else None)
    pool = sorted(conf, key=lambda c: -c["cscore"]) or dedup[:1]
    best = pool[0]
    others = [c for c in pool[1:]] + [c for c in dedup if all(math.hypot(c["x"] - q["x"], c["y"] - q["y"]) > 2e-6 for q in pool)]
    log.partial = {"x": best["x"], "y": best["y"]}
    log("choice", **{k: best[k] for k in ("x", "y", "zmax", "area", "score", "d_m")}, n=len(dedup), n_conf=len(conf))
    d = min(max(best["d_m"], 0.4e-6), 1.5e-6)
    mag_ans = min(max(ops.mag_for_size(d, 1 / 20), 4000), 12000)
    bx, by = ops.clamp_stage(best["x"], best["y"])
    # Focus chain anchored at the sharp 2000x tile focus; profile metric only (2-D gradient chased noise).
    inst.set(stageX=bx + 6e-6, stageY=by, mag=3000.0, dwell=2e-6, focus=f_tile)
    fp1 = ops.focus_profile(inst, half=60e-6, n=9, tag="fpa")
    log("focus_profile", stage="3000x", **fp1)
    inst.set(stageX=bx, stageY=by, mag=mag_ans / 2)
    img, ro = inst.acquire("mid")
    px = float(ro["hfw"]) / img.shape[1]
    g2 = detect.gap_particles(img, sigma=2.0, run_px=max(41, int(6 * d / px)), min_area=int(0.1 * (d / px) ** 2),
                              max_area=int(4 * (d / px) ** 2))
    h, w = img.shape
    g2 = [g for g in g2 if math.hypot(g["u"] - w / 2, g["v"] - h / 2) < 0.35 * w]
    if g2:
        g = max(g2, key=lambda g: g["zmax"] * math.sqrt(g["area"]))
        bx, by = ops.pix_to_stage(g["u"], g["v"], ro, img.shape)
        d = min(max(2 * math.sqrt(g["area"] / math.pi) * px, 0.3e-6), 1.5e-6)
        log("recentre_mid", u=g["u"], v=g["v"], x=bx, y=by, d_um=d * 1e6)
    # The particle sits on the trench floor, below the finger tops: focus on the particle itself.
    inst.set(stageX=bx, stageY=by, mag=mag_ans / 2, dwell=4e-6)
    fc = float(inst.controls.get("focus"))
    r_mid = int(min(120, max(30, 2.5 * d / (0.127 / (mag_ans / 2) / 1024))))
    fr1 = ops.focus_roi(inst, np.arange(fc - 30e-6, fc + 91e-6, 10e-6), r=r_mid, tag="fr")
    log("focus_roi", stage="mid", r=r_mid, **fr1)
    inst.set(mag=mag_ans)
    fr2 = ops.focus_roi(inst, np.arange(fr1["best"] - 8e-6, fr1["best"] + 8.1e-6, 4e-6), r=min(200, 2 * r_mid), tag="fr2")
    log("focus_roi", stage="ans", **fr2)
    inst.set(stageX=bx, stageY=by)
    img, ro = answer_frame(inst, log)
    px = float(ro["hfw"]) / img.shape[1]
    g3 = detect.gap_particles(img, sigma=3.0, run_px=max(61, int(6 * d / px)), min_area=int(0.1 * (d / px) ** 2),
                              max_area=int(4 * (d / px) ** 2))
    g3 = [g for g in g3 if math.hypot(g["u"] - w / 2, g["v"] - h / 2) < 0.4 * w]
    x, y = bx, by
    if g3:
        g = max(g3, key=lambda g: g["zmax"] * math.sqrt(g["area"]))
        x, y = ops.pix_to_stage(g["u"], g["v"], ro, img.shape)
        log("particle", u=g["u"], v=g["v"], x=x, y=y, area=g["area"])
        if inst.out_dir:
            save_annotated(img, inst.out_dir / "answer_annot.png", marks=[(g["u"], g["v"], math.sqrt(g["area"] / math.pi))])
        if math.hypot(x - bx, y - by) > 0.15e-6:
            inst.set(stageX=x, stageY=y)
            answer_frame(inst, log, tag="final")
    # Practice 14:45: the target verdict was "not sharp" at finger-top focus; the particle may sit deeper in the
    # trench. Alternatives: same spot, focus ±25 µm (WD larger = deeper).
    f = float(inst.controls.get("focus"))
    alts = [{"x": x, "y": y, "focus": f + 10e-6}, {"x": x, "y": y, "focus": f - 10e-6}]
    return {"answer": {"x": x, "y": y}, "alts": alts}


# ------------------------------------------------------------------ asic fallbacks (not practice-validated)
def _window_box(img: np.ndarray, ro: dict) -> tuple[float, float, float, float] | None:
    """The stepped window at low mag: the largest region of high local texture (stage box x0,x1,y0,y1)."""
    from scipy import ndimage
    from semhunt.imaging import norm01
    a = norm01(img)
    g = np.hypot(ndimage.sobel(ndimage.gaussian_filter(a, 1.0), 0), ndimage.sobel(ndimage.gaussian_filter(a, 1.0), 1))
    t = ndimage.uniform_filter(g, 21)
    m = ndimage.binary_opening(t > np.percentile(t, 90), iterations=3)
    lab, n = ndimage.label(m)
    if n == 0:
        return None
    sizes = ndimage.sum(m, lab, range(1, n + 1))
    i = int(np.argmax(sizes)) + 1
    sl = ndimage.find_objects(lab)[i - 1]
    xa, ya = ops.pix_to_stage(sl[1].start, sl[0].start, ro, img.shape)
    xb, yb = ops.pix_to_stage(sl[1].stop, sl[0].stop, ro, img.shape)
    return (min(xa, xb), max(xa, xb), min(ya, yb), max(ya, yb))


def _line_anomalies(img: np.ndarray, sign: int) -> list[dict]:
    """Compact blobs that break a line pattern: residual vs row and column medians, the smaller |residual| kept."""
    from scipy import ndimage
    a = ndimage.gaussian_filter(img.astype(float), 2.0)
    rr = a - np.median(a, axis=1, keepdims=True)
    rc = a - np.median(a, axis=0, keepdims=True)
    r = np.where(np.abs(rr) < np.abs(rc), rr, rc) * sign
    r = ndimage.gaussian_filter(r, 2.0)
    sd = 1.4826 * np.median(np.abs(r - np.median(r))) + 1e-9
    z = r / sd
    z[:24] = 0
    z[-24:] = 0
    z[:, :24] = 0
    z[:, -24:] = 0
    lab, n = ndimage.label(z > 6)
    out = []
    for i, sl in enumerate(ndimage.find_objects(lab), start=1):
        ys, xs = np.nonzero(lab[sl] == i)
        if len(xs) < 8:
            continue
        ext = max(int(np.ptp(xs)), int(np.ptp(ys))) + 1
        if ext > 4 * math.sqrt(len(xs)) + 3:
            continue
        out.append({"u": float(xs.mean() + sl[1].start), "v": float(ys.mean() + sl[0].start), "area": int(len(xs)),
                    "zmax": float(z[sl][lab[sl] == i].max())})
    out.sort(key=lambda d: -d["zmax"] * math.sqrt(d["area"]))
    return out


def _asic_hunt(inst: Instrument, log: Log, spec: TaskSpec, sign: int) -> dict:
    img, ro = start(inst, log, mag=100, hv=spec.hv, detector=spec.detector, stage=(0.0, 0.0))
    focus_here(inst, log, half=8e-4, n_coarse=5, rounds=0, label="af0")
    inst.set(dwell=3e-6)
    img, ro = inst.acquire("overview")
    box = _window_box(img, ro)
    log("window", box=box)
    if box is None:
        raise RuntimeError("no window")
    cx, cy = 0.5 * (box[0] + box[1]), 0.5 * (box[2] + box[3])
    log.partial = {"x": cx, "y": cy}
    mag_s = 800.0
    tiles = _tiles(box, 0.127 / mag_s, margin=0.0)[:12]
    cands: list[dict] = []
    for i, (tx, ty) in enumerate(tiles):
        if not inst.can_spend(30, 150):
            break
        tx, ty = ops.clamp_stage(tx, ty)
        inst.set(stageX=tx, stageY=ty, mag=mag_s, dwell=3e-6)
        if i == 0:
            focus_here(inst, log, half=2e-4, n_coarse=5, rounds=0, label="af1")
        img, ro = inst.acquire(f"win{i}")
        for a in _line_anomalies(img, sign)[:3]:
            x, y = ops.pix_to_stage(a["u"], a["v"], ro, img.shape)
            cands.append({**a, "x": x, "y": y, "score": a["zmax"] * math.sqrt(a["area"])})
    cands.sort(key=lambda c: -c["score"])
    log("anomalies", top=cands[:5])
    if not cands:
        raise RuntimeError("no anomaly")
    best = cands[0]
    log.partial = {"x": best["x"], "y": best["y"]}
    bx, by = ops.clamp_stage(best["x"], best["y"])
    for mag in (2500.0, 6000.0):
        inst.set(stageX=bx, stageY=by, mag=mag, dwell=1e-6)
        focus_here(inst, log, half=max(1.5e-5, 830 * 0.127 / mag / 1024), n_coarse=7, rounds=1, label=f"af{int(mag)}")
        img, ro = inst.acquire(f"z{int(mag)}")
        h, w = img.shape
        an = [a for a in _line_anomalies(img, sign) if math.hypot(a["u"] - w / 2, a["v"] - h / 2) < 0.4 * w]
        if an:
            bx, by = ops.pix_to_stage(an[0]["u"], an[0]["v"], ro, img.shape)
            log.partial = {"x": bx, "y": by}
            log("recentre", mag=mag, x=bx, y=by, zmax=an[0]["zmax"])
    inst.set(stageX=bx, stageY=by)
    answer_frame(inst, log)
    return {"answer": {"x": bx, "y": by}, "alts": [{"x": c["x"], "y": c["y"]} for c in cands[1:3]]}


@task("track-crack", "locate", 0.6e-6, "asic", hv=15000.0, detector="bse")
def track_crack(inst: Instrument, log: Log, spec: TaskSpec) -> dict:
    return _asic_hunt(inst, log, spec, sign=+1)  # a break shows dielectric where a (dark) wire was


@task("track-short", "locate", 0.6e-6, "asic", hv=15000.0, detector="bse")
def track_short(inst: Instrument, log: Log, spec: TaskSpec) -> dict:
    return _asic_hunt(inst, log, spec, sign=-1)  # a metal particle bridging two (dark) wires


@task("cone-angle", "measure", 0.10, "metalens", hv=3000.0, detector="etd", prior=0.1)
def cone_angle(inst: Instrument, log: Log, spec: TaskSpec) -> dict:
    # Unmeasured: pillars were not resolved in practice (charging at 3 kV, nothing at 1 kV). Submit the prior.
    log("prior_only", value=spec.prior)
    return {"answer": {"value": spec.prior}, "alts": []}
