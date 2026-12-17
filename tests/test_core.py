import numpy as np

from semhunt import detect, ops
from semhunt.fake import FakeSession, Feature
from semhunt.instrument import SCORED, Envelope, Instrument, BudgetExceeded


def _inst(fs):
    return Instrument(fs, mode="fake", envelope=SCORED)


def test_stage_clamp_and_readback():
    fs = FakeSession(1)
    inst = _inst(fs)
    inst.set(stageX=1e-3, stageY=-1e-3)
    inst.readouts()
    x, y = inst.stage_xy()
    assert abs(x - 6e-4) < 1e-12 and abs(y + 6e-4) < 1e-12
    try:
        ops.move_to(inst, 1e-3, 0)
        raise AssertionError("expected refusal")
    except ValueError:
        pass


def test_centre_on_lands_within_3px():
    scene = [Feature("disc", 1.0e-4, -5.0e-5, 6e-6, 0.95, {"role": "particle"})]
    fs = FakeSession(2, scene=scene)
    fs.c["focus"] = fs.c["wd"] + fs.focus_offset
    fs.c["mag"] = 300
    inst = _inst(fs)
    img, ro = inst.acquire()
    b = detect.largest_compact(img)[0]
    ops.centre_on(inst, b.u, b.v, ro, img.shape)
    img, ro = inst.acquire()
    b = detect.largest_compact(img)[0]
    assert abs(b.u - 511.5) < 3 and abs(b.v - 383.5) < 3


def test_focus_finds_true_focus():
    scene = [Feature("disc", 0.0, 0.0, 6e-6, 0.95, {"role": "particle"})]
    fs = FakeSession(3, scene=scene)
    fs.c["mag"] = 1500
    fs.c["focus"] = fs.c["wd"] + 3e-4
    inst = _inst(fs)
    r = ops.autofocus_manual(inst, coarse_half=6e-4, rounds=2)
    assert abs(r.best - (fs.c["wd"] + fs.focus_offset)) < 4e-5


def test_budget_guard():
    fs = FakeSession(4)
    inst = Instrument(fs, mode="fake", envelope=Envelope(600, 3))
    inst.set(mag=100)
    inst.set(mag=200)
    try:
        inst.set(mag=300)
        raise AssertionError("expected BudgetExceeded")
    except BudgetExceeded:
        pass


def test_trace_redacts_keys(tmp_path):
    from semhunt.instrument import Trace
    t = Trace(tmp_path / "t.jsonl")
    t.event("x", api_key="secret", nested={"X-API-Key": "s2"})
    s = (tmp_path / "t.jsonl").read_text()
    assert "secret" not in s and "s2" not in s
