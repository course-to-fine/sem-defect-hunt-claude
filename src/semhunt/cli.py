"""semhunt CLI. Every command exits non-zero when its gate fails."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

from semhunt.adversity import sample_start_adversity
from semhunt.instrument import PRACTICE, SCORED, Envelope, Instrument, Trace

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "runs"


def stamp() -> str:
    return time.strftime("%Y%m%dT%H%M%S")


def _clean(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items() if k not in ("img",)}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, (np.floating, np.integer)):
        return obj.item()
    if isinstance(obj, np.ndarray):
        return None
    return obj


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_clean(obj), indent=1, default=str))


# ------------------------------------------------------------------ fake
def fake_hunt(key: str, seed: int, out: Path, *, adversity: bool = True, submit: bool = True) -> dict:
    from semhunt.fake import FakeSession
    from semhunt.tasks import TASKS, run_task

    spec = TASKS[key]
    ch = {"answer": spec.kind, "tol": spec.tol, "locked": ["autoFocus", "autoStig", "autoCB", "misalign"],
          "target_role": "particle"}
    fs = FakeSession(seed, challenge=ch)
    inst = Instrument(fs, mode="fake", trace=Trace(out / "trace.jsonl"), envelope=SCORED, out_dir=out)
    if adversity:
        adv = sample_start_adversity(np.random.default_rng(seed), schema=fs.schema())
        fs.set(**dict(adv.controls))
        fs.actions = 0
    res = run_task(inst, key)
    if submit and res.get("ok"):
        res["verdict"] = inst.submit(**res["answer"])
    res["truth"] = {"x": fs.target().x, "y": fs.target().y, "size": fs.target().size}
    write_json(out / "result.json", res)
    return res


def cmd_gate_stage0(args: argparse.Namespace) -> int:
    rc = subprocess.call([sys.executable, "-m", "pytest", "-q", str(ROOT / "tests")], cwd=ROOT)
    if rc != 0:
        print("GATE stage0: FAIL (pytest)")
        return 1
    ok = 0
    seeds = [1, 2, 3]
    for s in seeds:
        out = RUNS / "fake" / f"stage0-{stamp()}-s{s}"
        r = fake_hunt("particle-find", s, out)
        v = r.get("verdict", {})
        print(f"fake particle-find seed {s}: ok={r.get('ok')} verdict={v.get('reason')} "
              f"actions={r['actions']} err={r.get('error')}")
        ok += bool(v.get("correct")) and r["actions"] <= 149
    passed = ok >= 2
    print(f"GATE stage0: {'PASS' if passed else 'FAIL'} ({ok}/{len(seeds)} fake hunts correct within 149 actions)")
    return 0 if passed else 1


def cmd_fake(args: argparse.Namespace) -> int:
    out = RUNS / "fake" / f"{args.task}-{stamp()}-s{args.seed}"
    r = fake_hunt(args.task, args.seed, out)
    print(json.dumps(_clean({k: r.get(k) for k in ("ok", "answer", "truth", "verdict", "actions", "error")}), indent=1))
    print(out)
    return 0 if r.get("verdict", {}).get("correct") else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="semhunt")
    sub = p.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gate")
    g.add_argument("which")
    g.add_argument("rest", nargs="*")
    f = sub.add_parser("fake")
    f.add_argument("task")
    f.add_argument("--seed", type=int, default=1)
    try:
        from semhunt import live  # noqa: F401

        live.add_commands(sub)
    except ImportError:
        pass
    args = p.parse_args(argv)
    if args.cmd == "gate" and args.which == "stage0":
        return cmd_gate_stage0(args)
    if args.cmd == "fake":
        return cmd_fake(args)
    if hasattr(args, "func"):
        return int(args.func(args) or 0)
    p.error("unknown command")
    return 2


if __name__ == "__main__":
    sys.exit(main())
