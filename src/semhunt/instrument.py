"""Instrument layer: one object that every task drives.

Wraps a semtwin-shaped ``Session`` (live ``semtwin.Session`` or :class:`semhunt.fake.FakeSession`).

* Every write (``set`` / ``act`` / ``submit``) appends one JSONL row with the request, the applied
  values, the stage readback and the server's run counters.
* The budget is the server's: ``run.time_used`` / ``run.actions_used`` when the server reports them,
  local wall time and a local action count otherwise.
* ``acquire`` skips the ``readouts`` round trip when the frame time is already known.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

import numpy as np

from semhunt.geometry import stage_xy_from_readouts

SCAN_KEYS = {"dwell", "res", "reduced", "rsize", "mag", "scan", "tv", "lineInt", "frameInt"}


class BudgetExceeded(RuntimeError):
    """The governor refuses further writes: hand control to the submit path."""


@dataclass
class Envelope:
    time_s: float = 600.0
    actions: int = 150
    reserve_actions: int = 1  # the submit
    soft_frac: float = 0.85

    @property
    def action_cap(self) -> int:
        return self.actions - self.reserve_actions


SCORED = Envelope(600.0, 150)
PRACTICE = Envelope(1200.0, 420)


def _redact(obj: Any) -> Any:
    if isinstance(obj, Mapping):
        return {k: ("<redacted>" if "key" in str(k).lower() else _redact(v)) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_redact(v) for v in obj]
    if isinstance(obj, float):
        return float(f"{obj:.9g}")
    if isinstance(obj, (np.floating, np.integer)):
        return obj.item()
    return obj


class Trace:
    def __init__(self, path: Path | str | None):
        self.path = Path(path) if path else None
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.t0 = time.monotonic()

    def event(self, _ev: str, **payload: Any) -> None:
        row = {"t": round(time.monotonic() - self.t0, 3), "ts": time.strftime("%H:%M:%S"), "ev": _ev}
        row.update(_redact(payload))
        if self.path:
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, default=str) + "\n")


class Instrument:
    def __init__(
        self,
        session: Any,
        *,
        mode: str,
        trace: Trace | None = None,
        envelope: Envelope = SCORED,
        out_dir: Path | str | None = None,
        state_every: int = 1,
    ):
        self.s = session
        self.mode = mode  # sandbox | practice | scored | fake
        self.trace = trace or Trace(None)
        self.env = envelope
        self.out_dir = Path(out_dir) if out_dir else None
        if self.out_dir:
            self.out_dir.mkdir(parents=True, exist_ok=True)
        self.t_open = time.monotonic()
        self.local_actions = 0
        self.server: dict[str, Any] = {}
        self.state_every = max(1, state_every)
        self._writes_since_state = 0
        self.frame_time: float | None = None
        self.last_readouts: dict[str, Any] = {}
        self.controls: dict[str, Any] = {}
        self._schema: Mapping[str, Any] | None = None
        self.frames = 0
        self.wall_offset = 0.0  # server wall already used when we attached (resume)

    # ---------- budget ----------
    def refresh_state(self) -> dict[str, Any]:
        try:
            st = self.s.state()
        except Exception as exc:  # noqa: BLE001
            self.trace.event("state_error", err=type(exc).__name__)
            return self.server
        run = st.get("run") if isinstance(st, Mapping) else None
        if isinstance(run, Mapping):
            self.server = dict(run)
        ro = st.get("readouts") if isinstance(st, Mapping) else None
        if isinstance(ro, Mapping):
            self.last_readouts = dict(ro)
            if ro.get("frameTime"):
                self.frame_time = float(ro["frameTime"])
        ctl = st.get("controls") if isinstance(st, Mapping) else None
        if isinstance(ctl, Mapping):
            self.controls = dict(ctl)
        self._writes_since_state = 0
        return self.server

    @property
    def actions_used(self) -> int:
        srv = self.server.get("actions_used")
        return max(int(srv), self.local_actions) if srv is not None else self.local_actions

    @property
    def time_used(self) -> float:
        local = time.monotonic() - self.t_open + self.wall_offset
        srv = self.server.get("time_used", self.server.get("wall_used"))
        return max(float(srv), local) if srv is not None else local

    def budget_left(self) -> tuple[float, int]:
        return self.env.time_s - self.time_used, self.env.action_cap - self.actions_used

    def can_spend(self, actions: int = 1, seconds: float = 0.0, *, frac: float | None = None) -> bool:
        f = self.env.soft_frac if frac is None else frac
        return (self.actions_used + actions <= int(self.env.action_cap * f)) and (
            self.time_used + seconds <= self.env.time_s * f
        )

    def _guard(self, n: int = 1) -> None:
        if self.actions_used + n > self.env.action_cap:
            raise BudgetExceeded(f"actions {self.actions_used}/{self.env.action_cap}")
        if self.time_used > self.env.time_s * 0.97:
            raise BudgetExceeded(f"time {self.time_used:.0f}/{self.env.time_s:.0f}")

    def _after_write(self) -> None:
        self.local_actions += 1
        self._writes_since_state += 1
        if self._writes_since_state >= self.state_every:
            self.refresh_state()

    # ---------- reads ----------
    def schema(self) -> Mapping[str, Any]:
        if self._schema is None:
            self._schema = self.s.schema()
        return self._schema

    def control_names(self) -> set[str]:
        sc = self.schema()
        return {c.get("key") for c in sc.get("controls", []) if isinstance(c, Mapping)}

    def action_names(self) -> set[str]:
        out = set()
        for a in self.schema().get("actions", []):
            out.add(a if isinstance(a, str) else a.get("name") or a.get("key"))
        return out

    def crange(self, key: str, default: tuple[float, float]) -> tuple[float, float]:
        for c in self.schema().get("controls", []):
            if isinstance(c, Mapping) and c.get("key") == key and c.get("min") is not None:
                return float(c["min"]), float(c["max"])
        return default

    def get(self) -> dict[str, Any]:
        self.controls = dict(self.s.get())
        return self.controls

    def readouts(self) -> dict[str, Any]:
        self.last_readouts = dict(self.s.readouts())
        if self.last_readouts.get("frameTime"):
            self.frame_time = float(self.last_readouts["frameTime"])
        return self.last_readouts

    def stage_xy(self) -> tuple[float, float]:
        xy = stage_xy_from_readouts(self.last_readouts)
        if xy is None:
            xy = stage_xy_from_readouts(self.readouts())
        if xy is None:
            raise RuntimeError("no stage readback")
        return xy

    def pixel_m(self) -> float:
        """Pixel size of the next full-res frame from the readouts (m/px at 1024 width)."""
        ro = self.last_readouts or self.readouts()
        px = ro.get("pixel")
        if px:
            return float(px)
        return float(ro["hfw"]) / 1024.0

    # ---------- writes ----------
    def set(self, **controls: Any) -> dict[str, Any]:
        self._guard()
        t = time.monotonic()
        reply = self.s.set(**controls)
        applied = dict(reply.get("applied") or {}) if isinstance(reply, Mapping) else {}
        errors = dict(reply.get("errors") or {}) if isinstance(reply, Mapping) else {}
        self.controls.update(applied or controls)
        if SCAN_KEYS & set(controls):
            self.frame_time = None
        self._after_write()
        self.trace.event(
            "set", req=controls, applied=applied, errors=errors or None,
            dt=round(time.monotonic() - t, 3), run=self._run_brief(),
        )
        return applied

    def act(self, name: str) -> Any:
        self._guard()
        t = time.monotonic()
        reply = self.s.act(name)
        self.frame_time = None
        self._after_write()
        self.trace.event("act", name=name, dt=round(time.monotonic() - t, 3), run=self._run_brief())
        return reply

    def submit(self, **answer: float) -> dict[str, Any]:
        t = time.monotonic()
        reply = self.s.submit(**answer)
        self.local_actions += 1
        reply = dict(reply) if isinstance(reply, Mapping) else {"reply": reply}
        self.refresh_state()
        self.trace.event("submit", answer=answer, reply=reply, dt=round(time.monotonic() - t, 3), run=self._run_brief())
        return reply

    def wait(self, seconds: float) -> dict[str, Any]:
        r = self.s.wait(min(float(seconds), 60.0))
        if isinstance(r, Mapping) and isinstance(r.get("readouts"), Mapping):
            self.last_readouts = dict(r["readouts"])
            if self.last_readouts.get("frameTime"):
                self.frame_time = float(self.last_readouts["frameTime"])
        return r

    def acquire(self, tag: str | None = None, *, save: bool = True) -> tuple[np.ndarray, dict[str, Any]]:
        """One full frame with the current settings. 0 actions."""
        t = time.monotonic()
        if self.frame_time is None:
            self.readouts()
        dt = min((self.frame_time or 0.5) + 0.05, 60.0)
        self.wait(dt)
        img = np.asarray(self.s.image())
        ro = dict(self.last_readouts)
        xy = stage_xy_from_readouts(ro)
        if xy is not None:
            ro["stageX"], ro["stageY"] = xy
        self.frames += 1
        if save and tag and self.out_dir:
            from semhunt.imaging import save_png

            save_png(img, self.out_dir / f"{self.frames:03d}_{tag}.png")
        self.trace.event(
            "acquire", tag=tag, frame=self.frames, dt=round(time.monotonic() - t, 3), frame_time=self.frame_time,
            mag=ro.get("mag"), hfw=ro.get("hfw"), pixel=ro.get("pixel"), stage=xy,
            shape=list(img.shape),
        )
        return img, ro

    def _run_brief(self) -> dict[str, Any]:
        keys = ("time_used", "wall_used", "sim_used", "actions_used", "attempts_used", "status")
        b = {k: self.server[k] for k in keys if k in self.server}
        b["local_actions"] = self.local_actions
        b["local_wall"] = round(time.monotonic() - self.t_open, 2)
        return b
