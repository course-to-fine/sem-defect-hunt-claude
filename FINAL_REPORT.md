# FINAL REPORT: Universal SEM Defect Hunt (Bracara virtual SEM v1.15.0)

Operator `murder-bot`, team CoarseToFine. Run date: 2026-12-17.
- Freeze: tag `freeze-v1` (commit 0615e54) at 14:57 PST.
- Scored runs: 14:57–15:10 PST, each `hunt-*` once.
- Scores below are only the values the twin returned (submit response and `/v1/scores/me`).

**Scored total: 3597.12. Four of nine challenges solved.**

See `ADDENDUM.md` for post-run instrument exploration by a human operator (procedure in `docs/OPERATOR_RUNBOOK.md`).

**Schedule deviation:** the scored runs started at 14:57, 68 minutes before the scored window opened at 16:05. About an hour of practice that could have improved particle-find (lost to marginal focus) and gap-particle went unused. See `POSTMORTEM.md`.

## Per-task table

Practice runs use a fresh sample each. Scored runs ran in the scored envelope (600 s / 150 actions, 1 attempt). Wall time is local wall clock; t is the server's `time_used`.

| Task | Sandbox gate | Practice verdict (reason) | Scored result (twin) | Wall / server t | Actions |
|---|---|---|---|---|---|
| patch-etched | n/a (sandbox sample has no planted patches) | correct ×2 (13:04, 14:38) | **correct, 843.97** | 64.9 s / 29.2 s | 28 |
| patch-unetched | n/a (same) | wrong ×3 at 13:05 ("value out of tolerance": measured the dark central Fresnel zone); then correct ×2 (13:10, 14:43) | **correct, 943.48** | 53.2 s / 22.1 s | 24 |
| pad-crack | n/a (explored on practice) | correct ×2 (14:03, 14:39) | **correct, 913.9** | 95.4 s / 48.2 s | 52 |
| particle-find | FAIL: two-pose agreement on sandbox seed 11 (3 near-equal particles) | correct ×2 (13:33, 14:35). Earlier: "not at the target" (false blob), "target not sharp" (spot 6) | **wrong: "target not sharp", 0** | 125.2 s / 64.5 s | 56 |
| particle-size | shares particle core | correct ×2 (13:52, 14:48). Earlier: "value out of tolerance" (edge definition; a 79 µm device disc; a defocused answer frame) | **correct, 895.77** | 114.4 s / 56.7 s | 56 |
| gap-particle | n/a | never correct. Reached the target twice but "target not sharp"; other runs "not at the target" | **wrong: "not at the target", 0** (the task failed to find a particle, so the partial estimate was submitted) | 73.2 s / 41.3 s | 28 |
| track-crack | n/a | never correct (parked); generic fallback "not at the target" | **wrong: "not at the target", 0** | 102.5 s / 54.3 s | 56 |
| track-short | n/a | never correct (parked); generic fallback "not at the target" | **wrong: "not at the target", 0** | 103.4 s / 53.8 s | 56 |
| cone-angle | n/a | never measured; the prior of 0.1 rad was "value out of tolerance" | **wrong: "value out of tolerance", 0** (prior only) | 3.9 s / 0.4 s | 0 (+ submit) |

## What worked
- **Practice submits as ground truth, using all three answers.** Each failed verdict narrowed the hypothesis. For particle diameter, 10.56, 8.51 and 11.09 µm were all out of tolerance; the next value tried, the 50 % fall-off of the rim profile (`detect.radial_edge`), was correct.
- **Probe size decides "target not sharp".** The same frame and focus failed at spot 6 and was correct at spot 3. The tasks now survey at spot 6 (signal) and take the answer frame at spot 3, with brightness/contrast reset.
- **A scripted, small action budget.** The solved scored runs used 24–56 actions and 22–57 s of server time, which is why the time-decayed scores are 844–943.
- **Pixel coordinates from readbacks.** Converting pixels with the readback stage position and `hfw/1024` gave 1.3 px centring error in the smoke test. Locate answers landed inside the 1.5–3 µm tolerances.
- **Metalens semantics, settled by verdicts.** The etched patch is a dark square inside the lens. The unetched patch is a bright square inside the lens. The square beside the lens is the pillar test area; that explains the earlier 59.9 µm error.

## What did not work
- **High-magnification focus (> 5000×)** on noisy, flat targets. The fast 256×192 ladders and 2-D gradient energy return noise. Repeated scans contaminated the target (contrast loss). This blocked gap-particle (twice at the target but "not sharp") and likely caused the scored particle-find miss (stig ran to its ±0.03 bound, answer-frame sharpness ratio about 2 against about 4 in passing runs). A profile metric (average along the line direction, then 1-D derivative energy; `ops.profile_sharpness`) gave clean focus curves late in the day, but it was not validated in time.
- **asic layer identification.** The band layout differs between samples, and two practice submits at a wire gap returned "not at the target". M3/M4 were never identified. The scored runs used a generic, unvalidated anomaly fallback.
- **cone-angle.** The pillars were not resolved: charging at 3 kV, and nothing visible at 1 kV or at 30–60 kx. Only a prior was submitted. I chose not to brute-force the value through practice verdicts without a measurement.
- **The sandbox two-pose gate** could not validate the defect tasks. The sandbox sample lacks the planted defects, so the stage was adapted: practice runs were used as the validation gate (documented in PROGRESS.md).

## Traces and artefacts
- Scored runs: `runs/scored/<task>/<stamp>/` (`trace.jsonl` with request, applied values and server counters per write; PNG frames; `answer_annot.png`; `result.json`).
- Practice runs: `runs/practice/<task>/<stamp>/`. Explore and probe sessions: `runs/explore/`, `runs/probe/`. Ledger: `runs/ledger.jsonl`.
- Stage 1: `runs/stage1/report.md`. Smoke: `runs/smoke/20261217T120753/`.
- Resume state and live facts: `PROGRESS.md`.

## Post-scored practice (15:55–16:15 PST, gap-particle)
The scored results above are final. All `hunt-*` attempts are used. The remaining time went into practice on gap-particle, the closest of the parked tasks.

The twin's verdicts by run:

| Run | Change | Twin verdicts |
|---|---|---|
| 155656 | 1-D gap-line detector plus a 5000× confirm stage | not at target ×3 (picked a finger-tip/spine column) |
| 160022 | tile dwell 3 µs → 10 µs | **target not sharp**, not at target, **target not sharp** |
| 160346 | focus chain anchored at the 2000× tile focus, profile metric | not at target ×3 |
| 160628 | cross-tile column rejection | **target not sharp**, not at target, **target not sharp** |
| 160946 | focus on the particle itself: ROI sweep from −30 to +90 µm | **target not sharp** ×3 |
| 161335 | band-pass (DoG) ROI metric, 4 µs sweep frames | not at target ×3 (wrong candidate, so the new focus metric was not tested on the particle) |

What was learned:
- **Detection now reaches the target on 3 of 6 fresh samples.** Three changes did it:
  - `detect.gap_line_peaks`, which averages across a gap's width and searches along its length;
  - a 10 µs tile dwell;
  - rejection of columns that repeat in x, since finger tips line up across tiles.
- **Sharpness is still the blocker.** Two observations:
  - At 4400× the particle spans about 45 px but stays soft even when the finger edges are in focus. My hypothesis is that the particle sits on the trench floor, below the finger tops.
  - The profile metric gives a clean focus peak at 3000× on the fingers. Gradient metrics on a central window at 1–4 µs dwell return noise and run to the end of the sweep.
- **Next step, untested:** a longer-dwell, band-pass (DoG) window sweep on the particle, possibly answering at about 4400×, where the particle is already ≥ 15 px. Development was paused at the user's request at about 16:15.

This code is after `freeze-v1`, so it did not affect any scored result.

## Final assessment
- **Solid:** patch-etched, patch-unetched, pad-crack and particle-size. Each passed practice twice on fresh samples and then the scored run, with 24–56 actions.
- **Fragile:** particle-find. It locates reliably, but the answer-frame focus/stig is marginal at its magnification. That failure mode is known and was not fixed before scoring.
- **Close:** gap-particle. It now reaches the target on about half of fresh samples (3 of 6). Focusing on a particle that likely sits below the finger tops is unsolved.
- **Not started in earnest:**
  - track-crack and track-short: asic layer identification (M3/M4) was never established.
  - cone-angle: the pillars were never resolved.
- **Process:** the harness (traces, ledger, PROGRESS resume state, twin-only verdicts) worked. The main failure was the early start of the irreversible scored block. `POSTMORTEM.md` lists the fixes, including a clock gate on `semhunt scored` and "not before" rules in the brief.
