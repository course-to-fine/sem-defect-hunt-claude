"""Offline SEM with the same method surface as ``semtwin.Session``.

Physics are cartoon-grade on purpose: enough to exercise recovery, focus, stig, navigation,
pixel→stage conversion with clamping, CB and the submit grader.

Scene coordinates are *stage positions that centre the feature* (the locate answer convention):
pixel (u, v) at stage (x0, y0) shows scene point ``x = x0 - (u - uc)*px``, ``y = y0 - (v - vc)*px``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from scipy import ndimage

W, H = 1024, 768
STAGE_LIM = 6.0e-4
BLUR_ANGLE = 6.0e-3  # rad: blur radius [m] per metre of defocus


@dataclass
class Feature:
    kind: str  # disc | square | hole_square | pillars
    x: float
    y: float
    size: float  # radius (disc) or side (square)
    level: float = 1.0
    extra: dict = field(default_factory=dict)


def default_scene(rng: np.random.Generator) -> list[Feature]:
    f: list[Feature] = []
    fx, fy = rng.uniform(-2e-4, 2e-4), rng.uniform(-2e-4, 2e-4)
    # the large loose particle (target of particle-find / particle-size), outside the pillar field
    while True:
        px, py = rng.uniform(-3e-4, 3e-4), rng.uniform(-3e-4, 3e-4)
        if abs(px - fx) > 1.3e-4 or abs(py - fy) > 1.3e-4:
            break
    f.append(Feature("disc", px, py, rng.uniform(4e-6, 8e-6), 0.95, {"role": "particle"}))
    # dust: many small specks
    for _ in range(60):
        f.append(Feature("disc", rng.uniform(-5.5e-4, 5.5e-4), rng.uniform(-5.5e-4, 5.5e-4),
                         rng.uniform(0.3e-6, 1.2e-6), 0.8, {"role": "dust"}))
    # a pillar field with an etched (missing) square and an unetched square
    f.append(Feature("pillars", fx, fy, 2.0e-4, 0.7, {"pitch": 1.2e-6, "r": 0.35e-6}))
    f.append(Feature("hole_square", fx + 4e-5, fy - 3e-5, 2.0e-5, 0.15, {"role": "etched"}))
    f.append(Feature("square", fx - 5e-5, fy + 4e-5, 3.0e-5, 0.55, {"role": "unetched"}))
    return f


class FakeSession:
    def __init__(self, seed: int = 1, *, challenge: dict | None = None, scene: list[Feature] | None = None):
        self.rng = np.random.default_rng(seed)
        self.scene = scene or default_scene(self.rng)
        self.challenge = challenge
        self.focus_offset = self.rng.uniform(-1.2e-4, -0.6e-4)  # true best focus = wd + offset
        self.stig_true = (self.rng.uniform(-0.01, 0.01), self.rng.uniform(-0.01, 0.01))
        self.c: dict[str, Any] = {
            "stageX": 0.0, "stageY": 0.0, "tilt": 0.0, "rot": 0.0, "srot": 0.0,
            "wd": 0.01, "focus": 0.01, "bsX": 0.0, "bsY": 0.0, "stigX": 0.0, "stigY": 0.0,
            "mag": 1000.0, "spot": 5, "hv": 15000, "dwell": 1e-6, "brightness": 0.0,
            "contrast": 50.0, "detector": "etd", "res": "1024x768",
            "gtX": 0.0, "gtY": 0.0, "gsX": 0.0, "gsY": 0.0, "apX": 0.0, "apY": 0.0, "scX": 0.0, "scY": 0.0,
        }
        self.ranges = {
            "stageX": (-STAGE_LIM, STAGE_LIM), "stageY": (-STAGE_LIM, STAGE_LIM),
            "tilt": (-0.2, 1.2), "rot": (-math.pi, math.pi), "srot": (-math.pi, math.pi),
            "wd": (0.002, 0.03), "focus": (0.001, 0.05), "stigX": (-0.1, 0.1), "stigY": (-0.1, 0.1),
            "bsX": (-5e-5, 5e-5), "bsY": (-5e-5, 5e-5), "mag": (20.0, 1e6), "spot": (1, 10),
            "hv": (1000, 30000), "dwell": (1e-7, 1e-4), "brightness": (-50.0, 50.0), "contrast": (0.0, 100.0),
        }
        self.t = 0.0
        self.actions = 0
        self.attempts = 0
        self.closed = False
        self.last_image: np.ndarray | None = None
        self.locked = set(challenge.get("locked", [])) if challenge else set()

    # ---- semtwin surface ----
    def schema(self) -> dict:
        ctrls = [{"key": k, "kind": "number", "unit": "", "min": lo, "max": hi, "value": self.c[k]}
                 for k, (lo, hi) in self.ranges.items()]
        ctrls += [{"key": "detector", "kind": "enum", "options": ["etd", "bse", "inlens", "lvd"]},
                  {"key": "res", "kind": "enum", "options": ["1024x768", "512x384", "256x192"]}]
        acts = ["beamShiftReset", "autoFocus", "autoStig", "autoCB", "misalign", "photo"]
        return {"controls": ctrls, "actions": [a for a in acts if a not in self.locked]}

    def get(self) -> dict:
        return dict(self.c)

    def set(self, **values: Any) -> dict:
        self.actions += 1
        applied = {}
        for k, v in values.items():
            if k in self.ranges:
                lo, hi = self.ranges[k]
                v = float(min(max(float(v), lo), hi))
            self.c[k] = v
            applied[k] = v
        self.t += 0.05
        return {"ok": True, "applied": applied, "errors": {}}

    def act(self, name: str) -> dict:
        if name in self.locked or name not in self.schema()["actions"]:
            raise RuntimeError(f"422 unknown_action {name}")
        self.actions += 1
        if name == "beamShiftReset":
            self.c["bsX"] = self.c["bsY"] = 0.0
        elif name == "autoFocus":
            self.c["focus"] = self.c["wd"] + self.focus_offset
        elif name == "misalign":
            self.stig_true = (self.rng.uniform(-0.03, 0.03), self.rng.uniform(-0.03, 0.03))
        return {"ok": True}

    def _px(self) -> tuple[float, float]:
        hfw = 0.127 / float(self.c["mag"])
        return hfw, hfw / W

    def _frame_time(self) -> float:
        w, h = (int(s) for s in str(self.c["res"]).split("x"))
        return float(self.c["dwell"]) * w * h + 0.01

    def readouts(self) -> dict:
        hfw, px = self._px()
        return {"mag": self.c["mag"], "hfw": hfw, "pixel": px, "frameTime": self._frame_time(),
                "stage": {"x": self.c["stageX"], "y": self.c["stageY"]}, "touchAlarm": False}

    def state(self) -> dict:
        run = None
        if self.challenge is not None:
            run = {"time_used": self.t, "sim_used": self.t, "actions_used": self.actions,
                   "attempts_used": self.attempts, "status": "open"}
        out = {"readouts": self.readouts(), "controls": self.get()}
        if run:
            out["run"] = run
        return out

    def wait(self, seconds: float) -> dict:
        seconds = min(float(seconds), 60.0)
        self.t += seconds
        if seconds + 1e-9 >= self._frame_time():
            self.last_image = self._render()
        return {"ok": True, "t": self.t, "readouts": self.readouts(), "controls": self.get()}

    def image(self) -> np.ndarray:
        if self.last_image is None:
            self.last_image = self._render()
        return self.last_image

    def submit(self, **answer: float) -> dict:
        if self.challenge is None:
            raise RuntimeError("409 not_a_run")
        self.actions += 1
        self.attempts += 1
        ok, reason = self._grade(answer)
        return {"correct": ok, "reason": reason, "score": 1.0 if ok else 0.0,
                "attempts_left": 3 - self.attempts, "status": "done" if ok else "open"}

    def give_up(self) -> dict:
        return {"status": "given_up"}

    def close(self) -> None:
        self.closed = True

    # ---- grading ----
    def target(self) -> Feature:
        role = (self.challenge or {}).get("target_role", "particle")
        return next(f for f in self.scene if f.extra.get("role") == role)

    def _grade(self, answer: dict) -> tuple[bool, str]:
        tgt = self.target()
        kind = (self.challenge or {}).get("answer", "locate")
        if kind == "measure":
            truth = 2 * tgt.size if tgt.kind == "disc" else tgt.size
            rel = abs(float(answer["value"]) - truth) / truth
            return (rel <= self.challenge.get("tol", 0.04)), ("correct" if rel <= self.challenge.get("tol", 0.04) else "value out of tolerance")
        d = math.hypot(float(answer["x"]) - tgt.x, float(answer["y"]) - tgt.y)
        if d > self.challenge.get("tol", 2e-6):
            return False, "not at the target"
        _, px = self._px()
        if 2 * tgt.size / px < 15:
            return False, "target too small"
        if self._blur_px() > 3.0:
            return False, "target not sharp"
        return True, "correct"

    # ---- rendering ----
    def _blur_px(self) -> float:
        _, px = self._px()
        df = abs(float(self.c["focus"]) - (float(self.c["wd"]) + self.focus_offset))
        return BLUR_ANGLE * df / px

    def _render(self) -> np.ndarray:
        hfw, px = self._px()
        u = np.arange(W) - W / 2 + 0.5
        v = np.arange(H) - H / 2 + 0.5
        U, V = np.meshgrid(u, v)
        th = float(self.c["srot"])
        if th:
            U, V = U * math.cos(th) - V * math.sin(th), U * math.sin(th) + V * math.cos(th)
        V = V / max(math.cos(float(self.c["tilt"])), 0.2)
        X = float(self.c["stageX"]) + float(self.c["bsX"]) - U * px
        Y = float(self.c["stageY"]) + float(self.c["bsY"]) - V * px
        rot = float(self.c["rot"])
        if rot:
            X, Y = X * math.cos(rot) - Y * math.sin(rot), X * math.sin(rot) + Y * math.cos(rot)
        img = 0.30 + 0.02 * np.sin(X / 7e-6) * np.cos(Y / 9e-6)
        for f in self.scene:
            dx, dy = X - f.x, Y - f.y
            if f.kind == "disc":
                r = np.hypot(dx, dy)
                m = r <= f.size
                if m.any():
                    img = np.where(m, f.level - 0.25 * (r / f.size) ** 2, img)
            elif f.kind == "pillars":
                inside = (np.abs(dx) <= f.size / 2) & (np.abs(dy) <= f.size / 2)
                if inside.any():
                    p = f.extra["pitch"]
                    gx = dx - p * np.round(dx / p)
                    gy = dy - p * np.round(dy / p)
                    pill = np.hypot(gx, gy) <= f.extra["r"]
                    img = np.where(inside, np.where(pill, f.level, 0.22), img)
            elif f.kind in ("square", "hole_square"):
                m = (np.abs(dx) <= f.size / 2) & (np.abs(dy) <= f.size / 2)
                if m.any():
                    img = np.where(m, f.level, img)
        # blur: defocus + astigmatism
        b = self._blur_px()
        sx_err = float(self.c["stigX"]) - self.stig_true[0]
        sy_err = float(self.c["stigY"]) - self.stig_true[1]
        ast = 120.0 * math.hypot(sx_err, sy_err) * 1e-6 / px
        sig_x = math.sqrt(b**2 + (ast * (1 + np.sign(sx_err) * 0.8)) ** 2) / 2
        sig_y = math.sqrt(b**2 + (ast * (1 - np.sign(sx_err) * 0.8)) ** 2) / 2
        if max(sig_x, sig_y) > 0.3:
            img = ndimage.gaussian_filter(img, (min(sig_y, 80), min(sig_x, 80)))
        # noise: shorter dwell → noisier
        dwell = float(self.c["dwell"])
        sigma = 0.06 * math.sqrt(1e-6 / dwell)
        w_, h_ = (int(q) for q in str(self.c["res"]).split("x"))
        kk = max(1, W // w_)
        if kk > 1:
            noise = self.rng.normal(0, sigma, (H // kk, W // kk))
            img = img + np.repeat(np.repeat(noise, kk, 0), kk, 1)
        else:
            img = img + self.rng.normal(0, sigma, img.shape)
        w_, h_ = (int(q) for q in str(self.c["res"]).split("x"))
        k = max(1, W // w_)
        if k > 1:
            img = img[: H // k * k, : W // k * k].reshape(H // k, k, W // k, k).mean(axis=(1, 3))
            img = np.repeat(np.repeat(img, k, 0), k, 1)
        gain = float(self.c["contrast"]) / 50.0
        off = float(self.c["brightness"]) / 100.0
        out = (img - 0.5) * gain + 0.5 + off
        return (np.clip(out, 0, 1) * 65535).astype(np.uint16)
