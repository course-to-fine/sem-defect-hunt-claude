"""Human-operator tooling for post-run exploration (ADDENDUM.md).

Practice and sandbox only: every command here resolves a task name to `try-hunt-<task>` and refuses
anything that looks like a scored `hunt-*` id. Practice runs left open by `explore` are resumed by
`client().start(cid)`; end them with `semhunt giveup <task>`.
"""

from __future__ import annotations

import argparse
import csv
import time
from typing import Any

import numpy as np

from semhunt import ops

# per-view keys -> (twin control, converter)
VIEW_KEYS: dict[str, tuple[str, Any]] = {
    "dz": ("focus", float),        # µm offset from the focus in force before the view (relative)
    "spot": ("spot", float),
    "tilt": ("tilt", float),       # RADIANS; the twin clamps at 0.785 (45°) — tilt=10 came back 0.785
    "hv": ("hv", float),
    "det": ("detector", str),
    "dwell": ("dwell", float),
    "stigx": ("stigX", float),
    "stigy": ("stigY", float),
}


def practice_id(task: str) -> str:
    """`particle-find` -> `try-hunt-particle-find`; refuses scored ids."""
    t = task.strip()
    if t.startswith("try-hunt-"):
        t = t[len("try-hunt-"):]
    if t.startswith("hunt-") or "hunt-" in t:
        raise SystemExit(f"refused: '{task}' looks like a scored challenge; operator tools are practice-only")
    return "try-hunt-" + t


def parse_view(spec: str) -> dict:
    """'x_um,y_um,mag[,flags][,key=val...]' -> {x, y, mag, flags, set: {...}, dz_um}.

    flags: 'f' = autofocus here, 'c' = brightness/contrast here. Keys: see VIEW_KEYS.
    """
    parts = [p.strip() for p in spec.split(",") if p.strip()]
    if len(parts) < 3:
        raise ValueError(f"view needs x_um,y_um,mag: {spec!r}")
    v: dict[str, Any] = {"x": float(parts[0]) * 1e-6, "y": float(parts[1]) * 1e-6, "mag": float(parts[2]),
                         "flags": "", "set": {}, "dz_um": None}
    for p in parts[3:]:
        if "=" not in p:
            if set(p) - set("fc"):
                raise ValueError(f"unknown view flag {p!r} (use f, c, or key=val)")
            v["flags"] += p
            continue
        k, val = (s.strip() for s in p.split("=", 1))
        if k not in VIEW_KEYS:
            raise ValueError(f"unknown view key {k!r}; allowed: {sorted(VIEW_KEYS)}")
        name, conv = VIEW_KEYS[k]
        if k == "dz":
            v["dz_um"] = float(val)
        else:
            v["set"][name] = conv(val)
    return v


def parse_views(s: str) -> list[dict]:
    return [parse_view(x) for x in s.split(";") if x.strip()]


def apply_view(inst, v: dict, *, base_focus: float, focus_half: float, i: int) -> dict:
    """Move/set for one view; returns the controls actually in force (as the twin applied them)."""
    inst.set(stageX=v["x"], stageY=v["y"], mag=v["mag"], dwell=1e-6, **{k: val for k, val in v["set"].items()
                                                                       if k != "dwell"})
    if "f" in v["flags"]:
        ops.autofocus_manual(inst, coarse_half=focus_half / 4, n_coarse=5, rounds=1, tag=f"af{i}")
        base_focus = float(inst.controls.get("focus"))
    if v["dz_um"] is not None:
        inst.set(focus=base_focus + v["dz_um"] * 1e-6)
    if "c" in v["flags"]:
        img, _ = inst.acquire(None, save=False)
        ops.set_cb(inst, img, tag=f"cb{i}")
    inst.set(dwell=float(v["set"].get("dwell", 2e-6)))
    return {"base_focus": base_focus,
            "ctl": {k: inst.controls.get(k) for k in ("hv", "detector", "focus", "wd", "dwell", "spot", "tilt",
                                                       "stigX", "stigY", "brightness", "contrast", "mag")}}


# ------------------------------------------------------------------ commands
def _practice_inst(task: str, sub: str, restart: bool = False):
    from semhunt.instrument import PRACTICE, Instrument, Trace
    from semhunt.live import RUNS, client, jdump, stamp

    cid = practice_id(task)
    c = client()
    out = RUNS / "addendum" / f"{sub}-{task}-{stamp()}"
    out.mkdir(parents=True, exist_ok=True)
    if restart:
        c.request("POST", f"/v1/challenges/{cid}/restart")
    try:
        sess = c.start(cid)  # resumes the open practice run if there is one
    except Exception as exc:  # noqa: BLE001
        if "already done" in str(exc) or getattr(exc, "status", None) == 409:
            raise SystemExit(f"{cid} is finished (solved/failed/given up). Add --restart for a FRESH sample "
                             "(coordinates from the old run will not apply).") from exc
        raise
    inst = Instrument(sess, mode="practice", trace=Trace(out / "trace.jsonl"), envelope=PRACTICE, out_dir=out,
                      state_every=5)
    inst.get()
    jdump(out / "challenge.json", getattr(sess, "challenge", None))
    return cid, inst, out


def cmd_submit(args: argparse.Namespace) -> int:
    from semhunt.live import _ledger, jdump, stamp

    if (args.value is None) == (args.x is None or args.y is None):
        raise SystemExit("give either --x and --y (µm) or --value")
    cid, inst, out = _practice_inst(args.task, "submit", args.restart)
    want: dict[str, Any] = {}
    if args.mag:
        want["mag"] = args.mag
    if args.spot is not None:
        want["spot"] = args.spot
    if args.x is not None and args.move:
        want.update(stageX=args.x * 1e-6, stageY=args.y * 1e-6)
    if want:
        inst.set(**want)
    if args.focus is not None:
        inst.set(focus=args.focus)
    elif args.dz is not None:
        inst.set(focus=float(inst.controls.get("focus")) + args.dz * 1e-6)
    if args.cb:
        img, _ = inst.acquire(None, save=False)
        ops.set_cb(inst, img, tag="cb")
    inst.set(dwell=args.dwell)
    inst.acquire("submit_frame")
    answer = {"value": args.value} if args.value is not None else {"x": args.x * 1e-6, "y": args.y * 1e-6}
    ctl = {k: inst.controls.get(k) for k in ("focus", "mag", "spot", "stigX", "stigY", "dwell", "hv", "detector")}
    v = inst.submit(**answer)
    inst.refresh_state()
    print("verdict:", v)
    row = {"when": stamp(), "challenge": cid, "operator": True, "answer": answer, "controls": ctl,
           "verdicts": [{"answer": answer, **v}], "server_end": inst.server, "dir": str(out), "note": args.note}
    jdump(out / "result.json", row)
    _ledger(row)
    print(out)
    return 0 if v.get("correct") else 1


def _dz_range(s: str) -> np.ndarray:
    a, b, step = (float(t) for t in s.split(":"))
    return np.arange(a, b + step / 2, step)


def cmd_sweep(args: argparse.Namespace) -> int:
    from semhunt.imaging import save_png
    from semhunt.live import jdump

    cid, inst, out = _practice_inst(args.task, "sweep", args.restart)
    x, y = (float(t) * 1e-6 for t in args.at.split(","))
    inst.set(stageX=x, stageY=y, mag=args.mag, dwell=args.dwell, **({"spot": args.spot} if args.spot else {}))
    f0 = float(args.focus) if args.focus is not None else float(inst.controls.get("focus"))
    rows = []
    for i, dz in enumerate(_dz_range(args.dz)):
        inst.set(focus=f0 + dz * 1e-6)
        img, _ = inst.acquire(None, save=False)
        save_png(img, out / f"sw{i:02d}_dz{dz:+.0f}.png", raw16=True)
        rows.append({"i": i, "dz_um": float(dz), "focus": f0 + dz * 1e-6,
                     "profile": ops.profile_sharpness(img), "roi": ops.roi_sharpness(img, args.roi)})
        print(f"dz {dz:+6.1f} µm  profile {rows[-1]['profile']:.4g}  roi {rows[-1]['roi']:.4g}", flush=True)
    best = {m: max(rows, key=lambda r: r[m])["dz_um"] for m in ("profile", "roi")}
    inst.set(focus=f0 + best[args.metric] * 1e-6 if args.set_best else f0)
    with (out / "scores.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    jdump(out / "sweep.json", {"challenge": cid, "x": x, "y": y, "mag": args.mag, "f0": f0, "best_dz_um": best,
                               "focus_left_at": float(inst.controls.get("focus")), "rows": rows})
    print("best dz (µm):", best, "| focus left at", inst.controls.get("focus"))
    print("run left OPEN for `semhunt submit`; end it with `semhunt giveup`", args.task)
    print(out)
    return 0


def cmd_giveup(args: argparse.Namespace) -> int:
    from semhunt.live import client

    cid = practice_id(args.task)
    c = client()
    n = 0
    for s in c.sessions():
        if getattr(s, "challenge", None) == cid:
            print("give_up", cid, s.give_up())
            n += 1
    if not n:
        print("no open session for", cid)
    time.sleep(0.5)
    print("open sessions:", [(s.id, s.challenge) for s in c.sessions()])
    return 0


def add_operator_commands(sub) -> None:
    s = sub.add_parser("submit", help="practice-only manual submit (try-hunt-*)")
    s.add_argument("task")
    s.add_argument("--x", type=float, help="µm")
    s.add_argument("--y", type=float, help="µm")
    s.add_argument("--value", type=float, help="SI units (m or rad)")
    s.add_argument("--move", action="store_true", help="move the stage to x,y before the frame")
    s.add_argument("--mag", type=float)
    s.add_argument("--focus", type=float, help="absolute focus (m)")
    s.add_argument("--dz", type=float, help="focus offset in µm from the current focus")
    s.add_argument("--spot", type=float)
    s.add_argument("--dwell", type=float, default=2e-6)
    s.add_argument("--cb", action="store_true", help="re-set brightness/contrast before the frame")
    s.add_argument("--note", default="")
    s.add_argument("--restart", action="store_true", help="restart the practice run first (fresh sample)")
    s.set_defaults(func=cmd_submit)
    s = sub.add_parser("sweep", help="practice-only focus sweep at one spot; saves every frame + scores.csv")
    s.add_argument("task")
    s.add_argument("--at", required=True, help="x_um,y_um")
    s.add_argument("--mag", type=float, required=True)
    s.add_argument("--dz", default="-40:80:10", help="start:stop:step in µm; write --dz=-40:80:10 (with '=') when start is negative")
    s.add_argument("--focus", type=float, help="absolute base focus (m); default = current")
    s.add_argument("--dwell", type=float, default=4e-6)
    s.add_argument("--spot", type=float)
    s.add_argument("--roi", type=int, default=64, help="half-size (px) of the central ROI metric window")
    s.add_argument("--metric", choices=("profile", "roi"), default="roi")
    s.add_argument("--set-best", action="store_true", help="leave focus at the best dz instead of the base")
    s.add_argument("--restart", action="store_true", help="restart the practice run first (fresh sample)")
    s.set_defaults(func=cmd_sweep)
    s = sub.add_parser("giveup", help="end the open practice run try-hunt-<task>")
    s.add_argument("task")
    s.set_defaults(func=cmd_giveup)
