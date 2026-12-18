"""Live commands against the twin. Only this module opens sessions."""

from __future__ import annotations

import argparse
import json
import math
import os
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
    # SEMHUNT_ENV=.env.human selects another credentials file (e.g. the human operator's key); loaded first,
    # so its SEMTWIN_KEY wins over .env (load_dotenv never overrides a variable that is already set).
    alt = os.environ.get("SEMHUNT_ENV")
    if alt:
        p = Path(alt) if Path(alt).is_absolute() else ROOT / alt
        if not p.is_file():
            raise SystemExit(f"SEMHUNT_ENV file not found: {alt}")
        load_dotenv(p)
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
    s = None
    for attempt in range(4):
        try:
            s = c.session(specimen=specimen, seed=seed)
            break
        except Exception as exc:  # noqa: BLE001
            code = getattr(exc, "code", None)
            if code == "session_limit" or type(exc).__name__ in ("ReadTimeout", "TimeoutError"):
                print(f"open_sandbox: {code or type(exc).__name__}; closing orphans and retrying", flush=True)
                time.sleep(5 * (attempt + 1))
                close_orphan_sandboxes(c)
                continue
            raise
    if s is None:
        raise RuntimeError("could not open a sandbox")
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
    add_run_commands(sub)
    add_look(sub)
    add_explore(sub)
    from semhunt.operator import add_operator_commands
    add_operator_commands(sub)
    from semhunt.probe import add_probe_commands
    add_probe_commands(sub)


# ------------------------------------------------------------------ rehearse (sandbox, challenge-like start)
SPECIMEN_FOR = {
    "particle-find": "mems", "particle-size": "mems", "pad-crack": "soimems", "gap-particle": "soimems",
    "track-crack": "asic", "track-short": "asic", "patch-etched": "metalens", "patch-unetched": "metalens",
    "cone-angle": "metalens",
}


def apply_challenge_start(inst: Instrument, rng: np.random.Generator) -> dict:
    """Challenge-like start in a sandbox: off-centre, tilted, rotated, defocused, misaligned. Not counted."""
    adv = sample_start_adversity(rng, schema=inst.schema())
    ctl = dict(adv.controls)
    ctl["rot"] = float(rng.uniform(0, 2 * np.pi))
    ctl["brightness"] = float(rng.uniform(-10, 10))
    ctl["contrast"] = float(rng.uniform(40, 60))
    for k in ("gtX", "gtY", "gsX", "gsY", "apX", "apY", "scX", "scY"):
        ctl.pop(k, None)
    inst.s.set(**ctl)
    if "misalign" in inst.action_names():
        inst.s.act("misalign")
    inst.get()
    inst.trace.event("adversity", controls=ctl)
    return ctl


def _run_one_pose(c, key: str, specimen: str, seed: int, pose: int, out: Path) -> dict:
    from semhunt.tasks import run_task

    inst = open_sandbox(c, specimen, seed, out, envelope=SCORED)
    try:
        apply_challenge_start(inst, np.random.default_rng(1000 * seed + pose))
        inst.t_open = time.monotonic()  # the scored clock starts after the start pose is set
        inst.local_actions = 0
        res = run_task(inst, key)
    finally:
        try:
            inst.s.close()
        except Exception as exc:  # noqa: BLE001
            print(f"close: {getattr(exc, 'code', type(exc).__name__)}")
    res["pose"] = pose
    jdump(out / "result.json", res)
    return res


def cmd_rehearse(args: argparse.Namespace) -> int:
    from semhunt.tasks import TASKS

    key = args.task
    spec = TASKS[key]
    specimen = args.specimen or SPECIMEN_FOR.get(key, "mems")
    c = client()
    base = RUNS / "rehearse" / key / f"{stamp()}-s{args.seed}"
    results = []
    for pose in range(args.poses):
        r = _run_one_pose(c, key, specimen, args.seed, pose, base / f"pose{pose}")
        results.append(r)
        print(f"pose {pose}: ok={r.get('ok')} answer={r.get('answer')} actions={r['actions']} "
              f"time={r['time_used']} err={r.get('error')}")
    ok_runs = [r for r in results if r.get("ok")]
    fits = all(r["actions"] <= 149 and r["time_used"] <= 600 for r in results)
    agree = False
    if len(ok_runs) >= 2:
        a, b = ok_runs[0]["answer"], ok_runs[1]["answer"]
        if spec.kind == "locate":
            d = float(np.hypot(a["x"] - b["x"], a["y"] - b["y"]))
            agree = d <= spec.tol
            print(f"agreement: {d * 1e6:.2f} µm (tol {spec.tol * 1e6:.2f} µm)")
        else:
            rel = abs(a["value"] - b["value"]) / max(abs(a["value"]), 1e-30)
            agree = rel <= spec.tol
            print(f"agreement: {rel * 100:.2f}% (tol {spec.tol * 100:.1f}%)")
    passed = agree and fits and len(ok_runs) == len(results)
    jdump(base / "gate.json", {"passed": passed, "agree": agree, "fits": fits, "results": results})
    print(f"GATE rehearse {key}: {'PASS (machine part; now look at answer PNGs)' if passed else 'FAIL'}  {base}")
    return 0 if passed else 1


# ------------------------------------------------------------------ challenge runs
def _ledger(row: dict) -> None:
    p = RUNS / "ledger.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a") as f:
        f.write(json.dumps(row, default=str) + "\n")


def _submit_alt_locate(inst: Instrument, alt: dict) -> dict:
    """Bring an alternative target into view (centred, same mag) before submitting it."""
    ops.move_to(inst, alt["x"], alt["y"])
    if "focus" in alt:  # same target, different focus hypothesis
        inst.set(focus=float(alt["focus"]))
    inst.acquire("alt")
    return inst.submit(x=alt["x"], y=alt["y"])


def run_challenge(task_key: str, *, scored: bool, restart: bool, alts: int) -> int:
    from semhunt.tasks import TASKS, run_task

    cid = ("hunt-" if scored else "try-hunt-") + task_key
    c = client()  # one sandbox + one challenge fit in the 2-session limit: never close a running sandbox here
    out = RUNS / ("scored" if scored else "practice") / task_key / stamp()
    out.mkdir(parents=True, exist_ok=True)
    if restart and not scored:
        try:
            c.request("POST", f"/v1/challenges/{cid}/restart")
        except Exception as exc:  # noqa: BLE001
            print(f"restart refused ({getattr(exc, 'code', type(exc).__name__)}); starting instead")
    t_start = time.monotonic()
    sess = c.start(cid)
    inst = Instrument(sess, mode="scored" if scored else "practice", trace=Trace(out / "trace.jsonl"),
                      envelope=SCORED, out_dir=out, state_every=4)
    inst.t_open = t_start
    inst.trace.event("start", challenge=cid, sid=sess.id, entry={k: v for k, v in (sess.challenge or {}).items()
                                                                  if k in ("budget", "locked", "start", "answer_format", "timing")})
    inst.refresh_state()
    srv = inst.server
    if srv.get("time_used"):
        inst.wall_offset = float(srv["time_used"])
    jdump(out / "start_state.json", {"server": srv, "challenge": sess.challenge})
    res = run_task(inst, task_key)
    verdicts = []
    if res.get("ok") and res.get("answer"):
        try:
            v = inst.submit(**res["answer"])
        except Exception as exc:  # noqa: BLE001
            v = {"error": f"{type(exc).__name__}: {exc}", "code": getattr(exc, "code", None)}
        verdicts.append({"answer": res["answer"], **v})
        print("verdict 1:", v)
        if not scored and not v.get("correct") and alts > 0:
            for alt in (res.get("alts") or [])[:alts]:
                if v.get("status") not in (None, "open") or not v.get("attempts_left"):
                    break
                try:
                    v = _submit_alt_locate(inst, alt) if "x" in alt else inst.submit(**alt)
                except Exception as exc:  # noqa: BLE001
                    v = {"error": f"{type(exc).__name__}: {exc}"}
                verdicts.append({"answer": alt, **v})
                print("verdict alt:", v)
                if v.get("correct"):
                    break
    elif scored:
        # never withhold on a scored run: submit the best partial estimate if any
        best = res.get("partial")
        kind = TASKS[task_key].kind
        if best:
            best = {k: best[k] for k in (("x", "y") if kind == "locate" else ("value",)) if k in best}
        if best:
            try:
                v = inst.submit(**best)
            except Exception as exc:  # noqa: BLE001
                v = {"error": f"{type(exc).__name__}: {exc}"}
            verdicts.append({"answer": best, "partial": True, **v})
            print("verdict (partial):", v)
    inst.refresh_state()
    res["verdicts"] = verdicts
    res["server_end"] = inst.server
    res["wall_s"] = round(time.monotonic() - t_start, 1)
    jdump(out / "result.json", res)
    _ledger({"when": stamp(), "challenge": cid, "ok": res.get("ok"), "error": res.get("error"),
             "verdicts": verdicts, "server_end": inst.server, "wall_s": res["wall_s"], "dir": str(out)})
    print(f"{cid}: ok={res.get('ok')} err={res.get('error')} wall={res['wall_s']} s server={inst.server}")
    print(out)
    return 0 if any(v.get("correct") for v in verdicts) else 1


def cmd_practice(args: argparse.Namespace) -> int:
    return run_challenge(args.task, scored=False, restart=args.restart, alts=args.alts)


def cmd_scored(args: argparse.Namespace) -> int:
    if args.confirm != f"hunt-{args.task}":
        print("refusing: pass --confirm hunt-<task> to start a one-shot scored run")
        return 2
    return run_challenge(args.task, scored=True, restart=False, alts=0)


def add_run_commands(sub) -> None:
    s = sub.add_parser("rehearse")
    s.add_argument("task")
    s.add_argument("--seed", type=int, default=7)
    s.add_argument("--poses", type=int, default=2)
    s.add_argument("--specimen", default=None)
    s.set_defaults(func=cmd_rehearse)
    s = sub.add_parser("practice")
    s.add_argument("task")
    s.add_argument("--restart", action="store_true")
    s.add_argument("--alts", type=int, default=2)
    s.set_defaults(func=cmd_practice)
    s = sub.add_parser("scored")
    s.add_argument("task")
    s.add_argument("--confirm", default="")
    s.set_defaults(func=cmd_scored)


def cmd_look(args: argparse.Namespace) -> int:
    """Explore: one focus, then a list of views 'x_um,y_um,mag[,f]' (f = refocus there). Saves PNG + json."""
    c = client()
    out = RUNS / "look" / f"{args.specimen}-{args.name}"
    inst = open_sandbox(c, args.specimen, args.seed, out)
    rows = []
    try:
        from semhunt.operator import apply_view, parse_views
        views = parse_views(args.views)
        ops.recover(inst, hv=args.hv, detector=args.detector, mag=views[0]["mag"], dwell=1e-6,
                    extra={"stageX": views[0]["x"], "stageY": views[0]["y"], **({"spot": args.spot} if args.spot else {})})
        img, ro = inst.acquire(None)
        img, ro = ops.set_cb(inst, img, tag="cb")
        ops.autofocus_manual(inst, coarse_half=args.focus_half, rounds=1, tag="af")
        base_f = float(inst.controls.get("focus"))
        for i, v in enumerate(views):
            v.setdefault("set", {}).setdefault("dwell", args.dwell)
            a = apply_view(inst, v, base_focus=base_f, focus_half=args.focus_half, i=i)
            base_f = a["base_focus"]
            img, ro = inst.acquire(None)
            name = f"v{i:02d}_{v['x'] * 1e6:.0f}_{v['y'] * 1e6:.0f}_m{int(v['mag'])}"
            save_png(img, out / f"{name}.png", raw16=True)
            rows.append({"name": name, "view": v, "ro": {k: ro.get(k) for k in ("hfw", "pixel", "stageX", "stageY", "mag")},
                         "ctl": a["ctl"], "hist": summary(img)})
            print(name, rows[-1]["ctl"], rows[-1]["hist"], flush=True)
    finally:
        inst.s.close()
    jdump(out / "views.json", rows)
    print(out)
    return 0


def add_look(sub) -> None:
    s = sub.add_parser("look")
    s.add_argument("specimen")
    s.add_argument("name")
    s.add_argument("--views", required=True, help="'x_um,y_um,mag[,f][,c][,dz=µm,spot=,tilt=,hv=,det=,dwell=,stigx=,stigy=];...'")
    s.add_argument("--seed", type=int, default=1)
    s.add_argument("--hv", type=float, default=5000.0)
    s.add_argument("--detector", default="etd")
    s.add_argument("--dwell", type=float, default=2e-6)
    s.add_argument("--spot", type=float, default=None)
    s.add_argument("--focus-half", type=float, default=6e-4)
    s.set_defaults(func=cmd_look)


def cmd_explore(args: argparse.Namespace) -> int:
    """Practice run used as a microscope: recover, then grab views. Never submits; leaves the run open."""
    from semhunt.operator import apply_view, parse_views, practice_id
    cid = practice_id(args.task)
    views = parse_views(args.views)  # validate before opening anything
    c = client()
    out = RUNS / "explore" / f"{args.task}-{stamp()}"
    out.mkdir(parents=True, exist_ok=True)
    if args.restart:
        try:
            c.request("POST", f"/v1/challenges/{cid}/restart")
        except Exception as exc:  # noqa: BLE001
            print(f"restart refused ({getattr(exc, 'code', type(exc).__name__)}); starting instead")
    sess = c.start(cid)
    inst = Instrument(sess, mode="practice", trace=Trace(out / "trace.jsonl"), envelope=PRACTICE, out_dir=out, state_every=5)
    jdump(out / "challenge.json", sess.challenge)
    inst.refresh_state()
    print("server run:", inst.server, flush=True)
    rows = []
    ops.recover(inst, hv=args.hv, detector=args.detector, mag=views[0]["mag"], dwell=1e-6,
                extra={"stageX": views[0]["x"], "stageY": views[0]["y"]})
    img, ro = inst.acquire("start")
    img, ro = ops.set_cb(inst, img, tag="cb")
    ops.autofocus_manual(inst, coarse_half=args.focus_half, rounds=1, tag="af")
    base_f = float(inst.controls.get("focus"))
    for i, v in enumerate(views):
        v.setdefault("set", {}).setdefault("dwell", args.dwell)
        a = apply_view(inst, v, base_focus=base_f, focus_half=args.focus_half, i=i)
        base_f = a["base_focus"]
        img, ro = inst.acquire(None)
        name = f"v{i:02d}_{v['x'] * 1e6:.0f}_{v['y'] * 1e6:.0f}_m{int(v['mag'])}"
        save_png(img, out / f"{name}.png", raw16=True)
        rows.append({"name": name, "view": v, "ro": {k: ro.get(k) for k in ("hfw", "pixel", "stageX", "stageY", "mag")},
                     "ctl": a["ctl"]})
        print(name, a["ctl"], flush=True)
    print("run left OPEN for `semhunt submit` / `sweep`; end it with `semhunt giveup`", args.task)
    inst.refresh_state()
    jdump(out / "views.json", {"views": rows, "server": inst.server})
    print("server run:", inst.server)
    print(out)
    return 0


def add_explore(sub) -> None:
    s = sub.add_parser("explore")
    s.add_argument("task")
    s.add_argument("--views", required=True)
    s.add_argument("--restart", action="store_true")
    s.add_argument("--hv", type=float, default=3000.0)
    s.add_argument("--detector", default="etd")
    s.add_argument("--dwell", type=float, default=3e-6)
    s.add_argument("--focus-half", type=float, default=6e-4)
    s.set_defaults(func=cmd_explore)
