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
    if abs(float(inst.controls.get("dwell", 0)) - dwell) > 1e-9:
        inst.set(dwell=dwell)
    img, ro = inst.acquire(tag)
    s, g = ops.sharpness(inst)
    log("answer_frame", sharp=s, sigma=g, sharp_ratio=s / max(g, 1e-12), hist=summary(img))
    return img, ro


# ------------------------------------------------------------------ particle
def _overview_candidates(inst: Instrument, log: Log, img: np.ndarray, ro: dict, k: int = 3) -> list[dict]:
    bs = [b for b in detect.particle_candidates(img) if b.circ >= 0.65]
    px = float(ro["hfw"]) / img.shape[1]
    out = []
    for b in bs[:k]:
        x, y = ops.pix_to_stage(b.u, b.v, ro, img.shape)
        out.append({"x": x, "y": y, "r_m": b.r * px, "blob": b.as_dict()})
    log("overview_candidates", n=len(bs), top=out)
    if inst.out_dir:
        save_annotated(img, inst.out_dir / f"{inst.frames:03d}_cands.png", marks=[(b.u, b.v, b.r) for b in bs[:k]])
    return out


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
    focus_here(inst, log, half=8e-4, n_coarse=7, rounds=0, label="af0")
    img, ro = inst.acquire("overview")
    cands = _overview_candidates(inst, log, img, ro)
    if not cands:
        raise RuntimeError("no particle candidate in overview")
    visited = []
    for i, c in enumerate(cands):
        ops.move_to(inst, c["x"], c["y"])
        mag_mid = min(max(ops.mag_for_size(2 * c["r_m"], 1 / 6), 300), 20000)
        inst.set(mag=mag_mid)
        if i == 0:
            focus_here(inst, log, half=2e-4, n_coarse=5, rounds=1, label="af1")
        img, ro = inst.acquire(f"mid{i}")
        b = _central_blob(img)
        if b is None:
            visited.append({**c, "mid": None})
            continue
        x, y = ops.pix_to_stage(b.u, b.v, ro, img.shape)
        px = float(ro["hfw"]) / img.shape[1]
        visited.append({**c, "x": x, "y": y, "r_m": b.r * px, "mid": b.as_dict()})
        log("mid_check", i=i, blob=b.as_dict())
        if b.circ >= 0.7:
            break
    good = [v for v in visited if v.get("mid") and v["mid"]["circ"] >= 0.7]
    pool = good or [v for v in visited if v.get("mid")]
    if not pool:
        raise RuntimeError("no candidate confirmed at mid mag")
    best = max(pool, key=lambda v: (v["mid"]["circ"] >= 0.7, v["mid"]["circ"] if not good else v["r_m"]))
    alts = [v for v in visited if v is not best and v.get("mid")]
    ops.move_to(inst, best["x"], best["y"])
    mag_ans = min(max(ops.mag_for_size(2 * best["r_m"], 1 / 4), 400), 50000)
    inst.set(mag=mag_ans * 2)
    focus_here(inst, log, half=5e-5, n_coarse=5, rounds=1, stig=True, label="af2")
    inst.set(mag=mag_ans)
    img, ro = answer_frame(inst, log)
    c = _central_blob(img)
    if c is None:
        raise RuntimeError("particle lost in answer frame")
    x, y = ops.pix_to_stage(c.u, c.v, ro, img.shape)
    px = float(ro["hfw"]) / img.shape[1]
    dia = detect.disc_diameter_px(img, c.u, c.v, c.r)
    if inst.out_dir:
        save_annotated(img, inst.out_dir / "answer_annot.png", marks=[(c.u, c.v, dia["diameter_px"] / 2)])
    log("particle", u=c.u, v=c.v, r_px=c.r, x=x, y=y, px=px, **dia)
    return {"x": x, "y": y, "px": px, "blob": c.as_dict(), "dia": dia, "img": img, "ro": ro, "alts": alts}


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
    d = p["dia"]["diameter_px"] * p["px"]
    return {"answer": {"value": d}, "alts": [{"value": 2 * p["blob"]["r"] * p["px"]}]}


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
