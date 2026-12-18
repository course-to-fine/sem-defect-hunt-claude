# Addendum: human exploration of the SEM twin

**Status: PENDING.** The operator sessions have not run yet. This file will hold their results; the procedure is in `docs/OPERATOR_RUNBOOK.md`. Nothing below counts as a finding until it cites a twin verdict or a run directory.

Date: _tbd_ · Operator: _tbd_ · Code: commit _tbd_ (operator tools added after `freeze-v1`; they did not affect any scored result)

## Summary
_tbd: five bullets on what changed in our understanding._

## Already established while building the tools (2026-12-17, 16:27–16:29)
- `tilt` is in **radians**, and the twin clamps it at 0.785 (45°). A request of `tilt=10` came back as 0.785 (`runs/look/metalens-dryrun/views.json`).
- Per-view `dz` and `spot` were applied as requested: −30 µm became a focus of 9.8587 mm against 9.8887 mm, and spot 6 became spot 3.
- A practice run that is given up cannot be resumed: the twin returns `409: challenge already done`. A restart is required, and it gives a new sample.

## A. What the twin means by "sharp"

| Mag | dz (µm) | Spot | Stig | Verdict (twin) | Run dir |
|---|---|---|---|---|---|
| | | | | | |

Inferred rule: _tbd_. gap-particle depth offset (particle focus against finger-top focus): _tbd_.

## B. asic bands

| Band | Position | Appearance (15 kV BSE / 5 kV SE) | Layer guess | Verdict evidence |
|---|---|---|---|---|

## C. cone-angle imaging

| hv | det | tilt (rad) | mag | Edges resolved? | Frame |
|---|---|---|---|---|---|

Value submitted / verdict: _tbd_ (or "not resolved").

## D. Postmortem claims re-checked

| Claim (POSTMORTEM.md) | Evidence | Status |
|---|---|---|
| particle-find's scored loss came from a known, marginal focus/stig step | _tbd_ | untested |
| gap-particle was about one focus fix away from passing | _tbd_ | untested |
| asic tasks and cone-angle had no credible path in the time left | _tbd_ | untested |
| ~68 extra minutes of practice could plausibly have changed the score | _tbd_ | untested |

## Implications for the next run
_tbd_

## Sources
- Ledger lines with `"operator": true` in `runs/ledger.jsonl`.
- `runs/addendum/`, `runs/explore/`, `runs/look/`.
- `runs/addendum/notes.md`.
