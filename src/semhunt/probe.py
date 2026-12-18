"""Automated post-run exploration campaign (ADDENDUM.md), practice and sandbox only.

Experiments:
  kind "submit": run a task's locate pipeline on a fresh practice sample (no submit), then submit the same
                 x, y under a list of settings. A run is *conclusive* if any verdict is not "not at the target"
                 (the pipeline found the real target); runs repeat until `need` conclusive runs or `max_runs`.
  kind "practice": scripted `semhunt practice` runs (D: re-check claims), `n` times.
  kind "views":   imaging grid on a practice run (explore-style, no submit), then give up.

Spec grammar for submit settings:  dz[@mag][/spot][~stigx:stigy]
  dz   µm, relative to the experiment's focus base ("pipe" = focus the pipeline left, "tile" = gap-particle
       finger-top focus from the 2000x tile autofocus)
  mag  absolute magnification (default: as the pipeline left it)
  spot spot size (the frame is taken at this spot; otherwise answer_frame uses ANSWER_SPOT)
  stig stigX:stigY absolute
Credentials come from client() (SEMHUNT_ENV selects the file); nothing here prints or logs a key.
"""

from __future__ import annotations

import argparse
import json
import time
from dataclasses import dataclass, field
from typing import Any

from semhunt import ops, tasks
from semhunt.operator import practice_id

NOT_AT = "not at the target"


@dataclass
class Setting:
    dz_um: float
    mag: float | None = None
    spot: float | None = None
    stig: tuple[float, float] | None = None

    def label(self) -> str:
        s = f"{self.dz_um:+g}"
        if self.mag:
            s += f"@{self.mag:g}"
        if self.spot:
            s += f"/{self.spot:g}"
        if self.stig:
            s += f"~{self.stig[0]:g}:{self.stig[1]:g}"
        return s


def parse_setting(spec: str) -> Setting:
    spec = spec.strip()
    stig = None
    if "~" in spec:
        spec, st = spec.split("~", 1)
        a, b = st.split(":")
        stig = (float(a), float(b))
    spot = None
    if "/" in spec:
        spec, sp = spec.split("/", 1)
        spot = float(sp)
    mag = None
    if "@" in spec:
        spec, m = spec.split("@", 1)
        mag = float(m)
    return Setting(float(spec), mag, spot, stig)


def parse_settings(s: str) -> list[Setting]:
    return [parse_setting(x) for x in s.split(",") if x.strip()]


def conclusive(verdicts: list[dict]) -> bool:
    return any(v.get("reason") and v.get("reason") != NOT_AT for v in verdicts)


@dataclass
class Experiment:
    name: str
    kind: str  # submit | practice | views
    task: str
    settings: str = ""
    base: str = "pipe"  # pipe | tile
    need: int = 1
    max_runs: int = 3
    burn: int = 0
    n: int = 1
    views: str = ""
    hv: float = 5000.0
    detector: str = "etd"
    note: str = ""
    extra: dict = field(default_factory=dict)


# Built-in campaign: what ADDENDUM.md needs, in priority order (see docs/OPERATOR_RUNBOOK.md).
BUILTIN: list[Experiment] = [
    # A. sharpness rule -----------------------------------------------------------------------------------
    Experiment("A-gap-spot1", "submit", "gap-particle", "0@8000/1,100@8000/1,0@12000/1", base="tile", need=1,
               max_runs=3, note="spot 1 on the sub-µm particle (spot 3 failed at every focus tried)"),
    Experiment("A-gap-deep", "submit", "gap-particle", "300@4400,-200@4400,400@4400", base="tile", need=1,
               max_runs=3, note="focus beyond the ±200 µm already tried"),
    Experiment("A-pf-mag8k", "submit", "particle-find", "60@8000,-60@8000,0@8000", need=1, max_runs=3,
               note="window at ~8000x (bounds: 4k ok at +80, 16.6k fails at ±80)"),
    Experiment("A-pf-mag2k", "submit", "particle-find", "250@2000,-250@2000,0@2000", need=1, max_runs=3,
               note="window at 2000x"),
    Experiment("A-pf-spot6", "submit", "particle-find", "0/6,0/6,0", need=1, max_runs=3,
               note="spot 6 vs spot 3 control"),
    # D. re-check the postmortem claims -------------------------------------------------------------------
    Experiment("D-pf", "practice", "particle-find", n=5, note="pass rate of the frozen-era pipeline (current code)"),
    Experiment("D-gap", "practice", "gap-particle", n=3, note="target hit rate / not-sharp rate"),
    # C. cone-angle imaging grid (test area found from the 100x overview) ----------------------------------
    Experiment("C-cone", "views", "cone-angle", views="test_area", note="kV x det x tilt grid at 30kx",
               extra={"grid": [(hv, det, tilt) for hv in (1000, 2000, 5000) for det in ("etd", "bse")
                               for tilt in (0.0, 0.52, 0.785)], "mag": 30000.0}),
    # B. asic stepped window imaging ---------------------------------------------------------------------
    Experiment("B-asic", "views", "track-crack", views="window_bands", note="bands at 800x and 3000x, 15kV BSE / 5kV SE",
               extra={"modes": [(15000.0, "bse"), (5000.0, "etd")]}),
]


# ------------------------------------------------------------------ probes
def _restart_or_start(c, cid: str):
    try:
        c.request("POST", f"/v1/challenges/{cid}/restart")
    except Exception as exc:  # noqa: BLE001 - never started on this account
        print("restart skipped:", str(exc)[:60], flush=True)
    return c.start(cid)


def _open(task: str, tag: str):
    from semhunt.instrument import PRACTICE, Instrument, Trace
    from semhunt.live import RUNS, client, stamp

    cid = practice_id(task)
    c = client()
    sess = _restart_or_start(c, cid)
    out = RUNS / "addendum" / f"{tag}-{stamp()}"
    out.mkdir(parents=True, exist_ok=True)
    inst = Instrument(sess, mode="practice", trace=Trace(out / "trace.jsonl"), envelope=PRACTICE, out_dir=out,
                      state_every=5)
    return c, cid, sess, inst, out


def _giveup(c, cid: str) -> None:
    for s in c.sessions():
        if getattr(s, "challenge", None) == cid:
            try:
                s.give_up()
            except Exception:  # noqa: BLE001
                pass


def run_submit_probe(ex: Experiment, run_i: int) -> dict:
    """One fresh sample: locate (no submit), then submit under each setting until correct/failed."""
    from semhunt.live import _ledger, jdump, stamp

    c, cid, sess, inst, out = _open(ex.task, f"{ex.name}-r{run_i}")
    log = tasks.Log()
    if ex.task == "particle-find":
        p = tasks.particle_core(inst, log, hv=5000.0, detector="etd")
        x, y = p["x"], p["y"]
        ops.move_to(inst, x, y)
    elif ex.task == "gap-particle":
        res = tasks.gap_particle(inst, log, tasks.TASKS["gap-particle"])
        x, y = res["answer"]["x"], res["answer"]["y"]
        inst.set(stageX=x, stageY=y)
    else:
        raise ValueError(f"no locate probe for {ex.task}")
    f_pipe = float(inst.controls.get("focus"))
    f_tile = next((s["best"] for s in log.steps if s.get("step") == "focus" and s.get("label") == "af1"), f_pipe)
    f0 = f_tile if ex.base == "tile" else f_pipe
    for _ in range(ex.burn):
        inst.acquire(None, save=False)
    rows = []
    for st in parse_settings(ex.settings):
        if st.mag:
            inst.set(mag=st.mag)
        inst.set(focus=f0 + st.dz_um * 1e-6)
        if st.stig:
            inst.set(stigX=st.stig[0], stigY=st.stig[1])
        if st.spot:
            inst.set(spot=st.spot, dwell=2e-6)
            img, _ = inst.acquire(None, save=False)
            ops.set_cb(inst, img, tag="cb")
            img, _ = inst.acquire(f"sub{st.label()}")
            sharp_ratio = None
        else:
            tasks.answer_frame(inst, log, tag=f"sub{st.label()}")
            sharp_ratio = [s for s in log.steps if s.get("step") == "answer_frame"][-1]["sharp_ratio"]
        ctl = {k: inst.controls.get(k) for k in ("mag", "spot", "stigX", "stigY", "focus", "dwell", "hv", "detector")}
        v = inst.submit(x=x, y=y)
        row = {"setting": st.label(), "dz_um": st.dz_um, "controls": ctl, "sharp_ratio": sharp_ratio, "verdict": v}
        rows.append(row)
        print(f"  [{ex.name} r{run_i}] {st.label():>18} mag {float(ctl['mag']):.0f} spot {ctl['spot']} "
              f"-> {v.get('reason')}", flush=True)
        _ledger({"when": stamp(), "challenge": cid, "operator": True, "campaign": ex.name, "run": run_i,
                 "answer": {"x": x, "y": y}, "setting": st.label(), "dz_um": st.dz_um, "focus_base": ex.base,
                 "f0": f0, "controls": ctl, "verdicts": [v], "dir": str(out)})
        if v.get("correct") or v.get("status") in ("failed", "solved"):
            break
    inst.refresh_state()
    _giveup(c, cid)
    res = {"experiment": ex.name, "run": run_i, "x": x, "y": y, "f_pipe": f_pipe, "f_tile": f_tile, "f0": f0,
           "rows": rows, "conclusive": conclusive([r["verdict"] for r in rows]), "server": inst.server,
           "dir": str(out)}
    jdump(out / "probe.json", {**res, "log": log.steps})
    return res


def run_practice(ex: Experiment, run_i: int) -> dict:
    from semhunt.live import RUNS, run_challenge

    rc = run_challenge(ex.task, scored=False, restart=True, alts=2)
    # the newest ledger line is this run's
    last = (RUNS / "ledger.jsonl").read_text().strip().splitlines()[-1]
    row = json.loads(last)
    return {"experiment": ex.name, "run": run_i, "rc": rc, "verdicts": row.get("verdicts"), "dir": row.get("dir")}


def run_views(ex: Experiment, run_i: int) -> dict:
    from semhunt import detect
    from semhunt.imaging import save_png
    from semhunt.live import jdump

    c, cid, sess, inst, out = _open(ex.task, f"{ex.name}-r{run_i}")
    log = tasks.Log()
    frames = []
    try:
        img, ro = tasks.start(inst, log, mag=100, hv=ex.hv, detector=ex.detector, stage=(0.0, 0.0))
        tasks.focus_here(inst, log, half=8e-4, n_coarse=5, rounds=0, label="af0")
        inst.set(dwell=3e-6)
        img, ro = inst.acquire("overview")
        if ex.views == "test_area":
            import math
            px0 = float(ro["hfw"]) / img.shape[1]
            lens = detect.largest_bright_disc(img)
            sq = [p for p in detect.pad_masks(img, min_side=30e-6 / px0, max_side=90e-6 / px0) if not p["edge"]
                  and (lens is None or math.hypot(p["u"] - lens.u, p["v"] - lens.v) > lens.r)]
            if not sq:
                raise RuntimeError("test area not found")
            tx, ty = ops.pix_to_stage(sq[0]["u"], sq[0]["v"], ro, img.shape)
            spots = [(tx, ty)]
            mags = [ex.extra.get("mag", 30000.0)]
            modes = ex.extra["grid"]
        else:  # window_bands: the asic stepped window, sampled across its width
            box = tasks._window_box(img, ro) if hasattr(tasks, "_window_box") else None
            if not box:
                raise RuntimeError("window not found")
            x0, x1, y0, y1 = box
            ym = 0.5 * (y0 + y1)
            spots = [(x0 + f * (x1 - x0), ym) for f in (0.1, 0.3, 0.5, 0.7, 0.9)]
            mags = [800.0, 3000.0]
            modes = [(hv, det, 0.0) for hv, det in ex.extra["modes"]]
        for hv, det, tilt in modes:
            inst.set(hv=hv, detector=det, tilt=tilt)
            for (sx, sy) in spots:
                for m in mags:
                    inst.set(stageX=sx, stageY=sy, mag=m, dwell=1e-6)
                    ops.focus_profile(inst, half=max(10e-6, 3e5 / m * 1e-6), n=7, tag="fp")
                    inst.set(dwell=4e-6)
                    im, _ = inst.acquire(None, save=False)
                    ops.set_cb(inst, im, tag="cb")
                    im, r2 = inst.acquire(None, save=False)
                    name = f"hv{hv / 1000:g}k_{det}_t{tilt:g}_x{sx * 1e6:.0f}_y{sy * 1e6:.0f}_m{m:g}"
                    save_png(im, out / f"{name}.png", raw16=True)
                    frames.append({"name": name, "hv": hv, "det": det, "tilt": float(inst.controls.get("tilt", tilt)),
                                   "x": sx, "y": sy, "mag": m, "profile": ops.profile_sharpness(im),
                                   "focus": inst.controls.get("focus")})
                    print(f"  [{ex.name}] {name} profile {frames[-1]['profile']:.3g}", flush=True)
                    if not inst.can_spend(20, 40):
                        raise RuntimeError("practice budget nearly used")
    except Exception as exc:  # noqa: BLE001
        print(f"  [{ex.name}] stopped: {type(exc).__name__}: {exc}", flush=True)
    finally:
        _giveup(c, cid)
    jdump(out / "frames.json", frames)
    return {"experiment": ex.name, "run": run_i, "frames": len(frames), "dir": str(out)}


def run_experiment(ex: Experiment, deadline: float) -> list[dict]:
    results = []
    if ex.kind == "submit":
        n_conc = 0
        for i in range(ex.max_runs):
            if time.time() > deadline or n_conc >= ex.need:
                break
            try:
                r = run_submit_probe(ex, i)
            except Exception as exc:  # noqa: BLE001
                r = {"experiment": ex.name, "run": i, "error": f"{type(exc).__name__}: {exc}"}
                print(f"  [{ex.name} r{i}] error {r['error']}", flush=True)
            results.append(r)
            n_conc += bool(r.get("conclusive"))
    elif ex.kind == "practice":
        for i in range(ex.n):
            if time.time() > deadline:
                break
            results.append(run_practice(ex, i))
    elif ex.kind == "views":
        results.append(run_views(ex, 0))
    return results


def cmd_campaign(args: argparse.Namespace) -> int:
    from semhunt.live import RUNS, client

    names = [s.strip() for s in args.only.split(",")] if args.only else None
    plan = [e for e in BUILTIN if names is None or e.name in names]
    deadline = time.time() + args.minutes * 60
    me = client().request("GET", "/v1/me")
    me = me.json() if hasattr(me, "json") else me
    who = {k: me.get(k) for k in ("team", "operator", "kind")}
    print("campaign as", who, "| experiments:", [e.name for e in plan], flush=True)
    log_p = RUNS / "addendum" / "campaign.jsonl"
    log_p.parent.mkdir(parents=True, exist_ok=True)
    for ex in plan:
        if time.time() > deadline:
            print("deadline reached; stopping before", ex.name)
            break
        print(f"== {ex.name} ({ex.kind}, {ex.task}) {time.strftime('%H:%M:%S')} — {ex.note}", flush=True)
        for r in run_experiment(ex, deadline):
            with log_p.open("a") as f:
                f.write(json.dumps({"when": time.strftime("%Y%m%dT%H%M%S"), "who": who, **r}, default=str) + "\n")
    c = client()
    open_s = [(s.id, s.challenge) for s in c.sessions()]
    print("campaign done", time.strftime("%H:%M:%S"), "| open sessions:", open_s)
    return 0


# ------------------------------------------------------------------ tables for ADDENDUM.md
def cmd_tables(args: argparse.Namespace) -> int:
    from semhunt.live import RUNS

    rows = [json.loads(l) for l in (RUNS / "ledger.jsonl").read_text().splitlines() if l.strip()]
    rows = [r for r in rows if r.get("operator") and (r.get("campaign") or r.get("session"))]
    md = ["| Experiment | Run | Setting / dz (µm) | Mag | Spot | Stig | Verdict (twin) |", "|---|---|---|---|---|---|---|"]
    for r in rows:
        c = r.get("controls", {})
        v = (r.get("verdicts") or [{}])[0]
        md.append(f"| {r.get('campaign') or r.get('session') + ' ' + str(r.get('tag', ''))} | {r.get('run', '')} | "
                  f"{r.get('setting', r.get('dz_um'))} | {float(c.get('mag', 0)):.0f} | {c.get('spot')} | "
                  f"({float(c.get('stigX') or 0):.3f}, {float(c.get('stigY') or 0):.3f}) | {v.get('reason')} |")
    camp = RUNS / "addendum" / "campaign.jsonl"
    if camp.exists():
        md += ["", "| Practice re-check | Run | Verdicts (twin) |", "|---|---|---|"]
        for l in camp.read_text().splitlines():
            r = json.loads(l)
            if "verdicts" in r and r.get("rc") is not None:
                md.append(f"| {r['experiment']} | {r['run']} | {', '.join(str(v.get('reason')) for v in r['verdicts'] or [])} |")
    text = "\n".join(md) + "\n"
    out = RUNS / "addendum" / "tables.md"
    out.write_text(text)
    print(text)
    print(out)
    return 0


def add_probe_commands(sub) -> None:
    s = sub.add_parser("campaign", help="automated exploration campaign (practice only)")
    s.add_argument("--minutes", type=float, default=90.0)
    s.add_argument("--only", default="", help="comma-separated experiment names")
    s.set_defaults(func=cmd_campaign)
    s = sub.add_parser("addendum-tables", help="ledger -> markdown tables for ADDENDUM.md")
    s.set_defaults(func=cmd_tables)
