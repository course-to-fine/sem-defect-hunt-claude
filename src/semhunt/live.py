"""Live commands against the twin. Only this module opens sessions."""

from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path
from typing import Any

import numpy as np

from semhunt import detect, ops
from semhunt.adversity import sample_start_adversity
from semhunt.imaging import is_clipped, save_png, summary
from semhunt.instrument import PRACTICE, SCORED, Envelope, Instrument, Trace
from semhunt.twin import load_dotenv, make_client

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "runs"
UNLIMITED = Envelope(1e9, 10**9)


def stamp() -> str:
    return time.strftime("%Y%m%dT%H%M%S")


def client():
    load_dotenv(ROOT / ".env")
    return make_client()


def jdump(path: Path, obj: Any) -> None:
    from semhunt.cli import write_json

    write_json(path, obj)


def close_orphan_sandboxes(c) -> list[str]:
    closed = []
    for s in c.sessions():
        if not s.challenge:
            try:
                s.close()
                closed.append(s.id)
            except Exception as exc:  # noqa: BLE001
                print(f"close {s.id}: {type(exc).__name__}")
    return closed


def open_sandbox(c, specimen: str | None, seed: int | None, out: Path, envelope: Envelope = UNLIMITED) -> Instrument:
    close_orphan_sandboxes(c)
    s = c.session(specimen=specimen, seed=seed)
    inst = Instrument(s, mode="sandbox", trace=Trace(out / "trace.jsonl"), envelope=envelope, out_dir=out,
                      state_every=10**6)  # sandbox state has no run counters
    inst.trace.event("open", kind="sandbox", specimen=specimen, seed=seed, sid=s.id)
    return inst


# ------------------------------------------------------------------ status
def cmd_status(args: argparse.Namespace) -> int:
    c = client()
    out = RUNS / "status" / stamp()
    me = c.me()
    chs = c.challenges()
    scores = c.scores()
    sessions = [{"id": s.id, "challenge": (s.challenge if isinstance(s.challenge, str) else (s.challenge or {}).get("id") if isinstance(s.challenge, dict) else s.challenge)} for s in c.sessions()]
    jdump(out / "me.json", me)
    jdump(out / "challenges.json", chs)
    jdump(out / "scores.json", scores)
    jdump(out / "sessions.json", sessions)
    print("operator:", {k: me.get(k) for k in ("operator", "team", "kind")} if isinstance(me, dict) else me)
    print("open sessions:", sessions)
    lst = chs if isinstance(chs, list) else chs.get("challenges", [])
    for ch in lst:
        print(f"  {ch.get('id'):28s} {str(ch.get('specimen')):9s} {ch.get('status')!s:10s} "
              f"tries={ch.get('tries')} att_left={ch.get('attempts_left')} best={ch.get('best')} "
              f"budget={ch.get('budget', {}).get('time')}/{ch.get('budget', {}).get('actions')}")
    print("runs:")
    for r in scores if isinstance(scores, list) else []:
        print("  ", json.dumps(r, default=str)[:300])
    print(out)
    return 0


# ------------------------------------------------------------------ smoke
def cmd_smoke_live(args: argparse.Namespace) -> int:
    c = client()
    out = RUNS / "smoke" / stamp()
    checks: dict[str, Any] = {}
    me = c.me()
    checks["auth"] = bool(me)
    jdump(out / "challenges.json", c.challenges())
    checks["closed_orphans"] = close_orphan_sandboxes(c)
    inst = open_sandbox(c, args.specimen, args.seed, out)
    try:
        sc = inst.schema()
        jdump(out / "schema.json", sc)
        checks["schema_controls"] = sorted(inst.control_names())
        checks["schema_actions"] = sorted(a for a in inst.action_names() if a)
        st = inst.s.state()
        jdump(out / "state0.json", st)
        ctl = inst.get()
        # set → applied
        t = time.monotonic()
        applied = inst.set(mag=500.0, dwell=1e-6)
        checks["set_latency_s"] = round(time.monotonic() - t, 3)
        checks["set_applied_ok"] = abs(float(applied.get("mag", -1)) - 500.0) < 1e-6
        # deliberate out of range
        applied = inst.set(stageX=1.0e-3, stageY=-1.0e-3)
        ro = inst.readouts()
        x, y = inst.stage_xy()
        checks["clamp_applied"] = applied
        checks["clamp_readback"] = [x, y]
        checks["clamp_ok"] = abs(abs(x) - 6e-4) < 2e-6 and abs(abs(y) - 6e-4) < 2e-6
        ops.move_to(inst, 0.0, 0.0)
        t = time.monotonic()
        img, ro = inst.acquire("first")
        checks["acquire_latency_s"] = round(time.monotonic() - t, 3)
        checks["frame_shape"] = list(img.shape)
        checks["readout_keys"] = sorted(ro.keys())
        jdump(out / "readouts.json", ro)
        # geometry: recover, focus a bit, pick a blob, centre it
        ops.recover(inst, hv=args.hv, detector=args.detector, mag=args.mag, dwell=1e-6)
        img, ro = inst.acquire("geo0")
        img, ro = ops.set_cb(inst, img)
        r = ops.autofocus_manual(inst, coarse_half=6e-4, rounds=1)
        checks["focus"] = {"best": r.best, "moved": r.moved}
        img, ro = inst.acquire("geo1")
        bs = [b for b in detect.blobs(img) if not b.edge and 4 < b.r < 60]
        checks["n_blobs"] = len(bs)
        if bs:
            # pick a blob away from centre
            b = max(bs[:20], key=lambda b: math.hypot(b.u - 512, b.v - 384) * (b.area > 30))
            ops.centre_on(inst, b.u, b.v, ro, img.shape)
            img2, ro2 = inst.acquire("geo2")
            bs2 = [q for q in detect.blobs(img2) if not q.edge]
            near = min(bs2, key=lambda q: math.hypot(q.u - 511.5, q.v - 383.5)) if bs2 else None
            checks["geo_from"] = [b.u, b.v, b.r]
            checks["geo_to"] = [near.u, near.v, near.r] if near else None
            err = math.hypot(near.u - 511.5, near.v - 383.5) if near else 1e9
            checks["geo_err_px"] = round(err, 2)
            checks["geo_ok"] = err <= 3.0
        checks["state_after"] = inst.refresh_state()
    finally:
        inst.s.close()
        checks["closed"] = True
    jdump(out / "checks.json", checks)
    ok = all(checks.get(k) for k in ("auth", "set_applied_ok", "clamp_ok", "closed")) and checks.get("geo_ok", False)
    print(json.dumps({k: v for k, v in checks.items() if k not in ("schema_controls", "schema_actions", "state_after")}, default=str, indent=1))
    print(f"GATE smoke-live: {'PASS' if ok else 'FAIL'}  ({out})")
    return 0 if ok else 1


# ------------------------------------------------------------------ image a specimen
def cmd_image(args: argparse.Namespace) -> int:
    c = client()
    out = RUNS / "stage1" / args.specimen
    inst = open_sandbox(c, args.specimen, args.seed, out)
    rows = []
    try:
        ops.recover(inst, hv=args.hv, detector=args.detector, mag=args.mag_low, dwell=1e-6)
        ops.move_to(inst, args.x, args.y)
        img, ro = inst.acquire("low_raw")
        img, ro = ops.set_cb(inst, img, tag="low_cb")
        ops.autofocus_manual(inst, coarse_half=8e-4, rounds=0, tag="lowaf")
        inst.set(dwell=args.dwell)
        img, ro = inst.acquire(None)
        save_png(img, out / "overview.png", raw16=True)
        s, g = ops.sharpness(inst)
        rows.append(("overview", dict(inst.controls), ro, summary(img), s, g))
        # detail: zoom on the centre (or given offset), focus coarse→fine at 2x, stig, image at 1x
        if args.dx or args.dy:
            ops.move_to(inst, args.x + args.dx, args.y + args.dy)
        inst.set(mag=args.mag_hi * 2, dwell=1e-6)
        ops.autofocus_manual(inst, coarse_half=2e-4, rounds=2, tag="hiaf")
        ops.stig_correct(inst)
        ops.focus_ladder(inst, float(inst.controls["focus"]), 3e-5, 5, tag="hipf")
        inst.set(mag=args.mag_hi)
        img, ro = inst.acquire(None)
        img, ro = ops.set_cb(inst, img, tag="hi_cb")
        inst.set(dwell=args.dwell)
        img, ro = inst.acquire(None)
        save_png(img, out / "detail.png", raw16=True)
        s2, g2 = ops.sharpness(inst)
        rows.append(("detail", dict(inst.controls), ro, summary(img), s2, g2))
    finally:
        inst.s.close()
    lines = [f"# {args.specimen} (seed {args.seed})", ""]
    ok = True
    for name, ctl, ro, hs, s, g in rows:
        clipped = hs["clip_lo"] > 0.005 or hs["clip_hi"] > 0.005
        sharp = s > 6 * g
        ok &= (not clipped) and sharp
        lines += [f"## {name}", "", f"![{name}]({name}.png)", "",
                  f"- hv {ctl.get('hv')} V, detector {ctl.get('detector')}, mag {ro.get('mag')}, hfw {ro.get('hfw')} m, "
                  f"dwell {ctl.get('dwell')} s, spot {ctl.get('spot')}, focus {ctl.get('focus')}, wd {ctl.get('wd')}, "
                  f"stig ({ctl.get('stigX')}, {ctl.get('stigY')}), b/c {ctl.get('brightness')}/{ctl.get('contrast')}",
                  f"- stage {ro.get('stageX')}, {ro.get('stageY')}",
                  f"- hist {hs}", f"- sharpness {s:.3g} vs sigma {g:.3g} (ratio {s / max(g, 1e-12):.1f}); clipped={clipped}", ""]
    (out / "report.md").write_text("\n".join(lines))
    print("\n".join(lines))
    print(f"GATE image {args.specimen}: {'PASS' if ok else 'FAIL'} (machine part; look at the PNGs)")
    return 0 if ok else 1


def add_commands(sub) -> None:
    s = sub.add_parser("status")
    s.set_defaults(func=cmd_status)
    s = sub.add_parser("smoke-live")
    s.add_argument("--specimen", default="mems")
    s.add_argument("--seed", type=int, default=1)
    s.add_argument("--hv", type=float, default=5000.0)
    s.add_argument("--detector", default="etd")
    s.add_argument("--mag", type=float, default=800.0)
    s.set_defaults(func=cmd_smoke_live)
    s = sub.add_parser("image")
    s.add_argument("specimen")
    s.add_argument("--seed", type=int, default=1)
    s.add_argument("--hv", type=float, default=5000.0)
    s.add_argument("--detector", default="etd")
    s.add_argument("--mag-low", type=float, default=150.0)
    s.add_argument("--mag-hi", type=float, default=3000.0)
    s.add_argument("--dwell", type=float, default=3e-6)
    s.add_argument("--x", type=float, default=0.0)
    s.add_argument("--y", type=float, default=0.0)
    s.add_argument("--dx", type=float, default=0.0)
    s.add_argument("--dy", type=float, default=0.0)
    s.set_defaults(func=cmd_image)
