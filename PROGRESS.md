# PROGRESS — resume point

T0: 2026-12-17T11:50:19-08:00 (19:50:19Z). Cutoffs (PST): S1 12:15–12:55 · S2 –14:20 · S3 practice until 16:05 · S4 scored 16:05–17:35 · S5 close-out until 17:50.

Plan: /home/plastic/.claude/plans/pasted-content-id-05e6-we-are-shimmying-dewdrop-of-d951434f-7c9c-4bd9-91fb-134a87a0cebb.md

## Current stage

Stage 1 done 12:47 (report runs/stage1/report.md: mems/asic/metalens PASS, soimems clip-only FAIL, CB fixed). Stage 2 ended 14:20; Stage 3 (practice) runs until 16:05.
Server 14:35: practice solved 5/9 (particle-find, particle-size, patch-etched, patch-unetched, pad-crack). gap-particle FAILED (0 attempts left). track-crack (1 attempt left), track-short and cone-angle are abandoned (parked). All 9 scored hunt-* untouched.
14:35 running: `practice particle-find --restart` (re-check before scored; restart reset it to open, tries=5, 3 attempts left), runs/practice/particle-find/20261217T143532. cone-angle explore at 14:33–14:34 (runs/explore/cone-angle-*).
Speed facts: acquire ≈1.8 s median regardless of frame time (2 requests), set ≈0.6 s; focus ladders now 1 frame/point.
particle-find design: overview mag100 3µs → top-3 particle_candidates → visit all at mid mag (silhouette d_eq, roundness) → largest round → 2× mag focus+stig → answer frame → silhouette centroid.

## Per-task status

| Task | Specimen | Sandbox gate | Practice verdict (reason) | Scored result | Notes |
| --- | --- | --- | --- | --- | --- |
| patch-etched | metalens | n/a (sandbox has no target; explore on practice sample) | **correct** 13:04 (1st submit; run total 142 s / 48 actions incl. an aborted pass) | correct 843.97 | runs/practice/patch-etched/20261217T130107 |
| particle-find | varies | FAIL agreement (seed 11 has 3 near-equal particles 21–26 µm; same 3 candidates both poses) | **correct** 13:33 scripted fresh sample, 1st submit, 52 actions / 47 s. Earlier failures: no overview candidate; none confirmed at mid mag; "not at the target" (picked a false blob); "target not sharp" (spot 6). Re-run started 14:35 | wrong (target not sharp) 0 | the answer frame needs spot 3 |
| particle-size | varies | (shares particle core) | **correct** 13:52 fresh sample, 1st submit, 52 actions / 48 s; earlier 10.56/8.51/11.09 µm out of tol | correct 895.77 | diameter = 50 % fall-off of rim profile (radial_edge) |
| patch-unetched | metalens | n/a (no target in sandbox) | 13:05 wrong ×3 (measured dark central Fresnel zone); **correct** 13:10 fresh sample, 1st submit, 28 actions / 33 s (46.98 µm) | correct 943.48 | unetched = BRIGHT square in lens; prior 59.9 µm was the pillar test area |
| pad-crack | soimems | n/a (explore on practice) | **correct** 14:03 fresh sample, 1st submit, 52 actions / 46 s | correct 913.9 | crack = thin dark line inside a left-column pad; 500x pad survey |
| track-crack | asic | n/a | PARKED; generic anomaly fallback smoke 14:56: runs, "not at the target" ×3 | wrong (not at the target) 0 | best-estimate only |
| track-short | asic | n/a | PARKED; generic anomaly fallback smoke 14:56: runs, "not at the target" ×3 | wrong (not at the target) 0 | best-estimate only |
| gap-particle | soimems | n/a (explore) | PARKED 14:41: run1 reached target but "target not sharp" ×3 (high-mag focus/contamination); run2 sharp (ratio 3.9) but top hit was a false blob → "not at the target" ×3 | wrong (not at the target) 0 | comb boxes by stripe texture, 1200x tiles, gap_particles z·√area; settle frame + MID_SCAN ladders at ≥3000x now in focus_here |
| cone-angle | metalens | n/a | PARKED: pillars unresolved (3 kV charging; 1 kV, 30–60kx nothing); prior 0.1 rad → out of tolerance | wrong (value out of tolerance) 0 | prior-only submit |

## Facts learned live

- Server state at 11:58: no open sessions; all try-hunt-* fresh (tries=0) except try-hunt-patch-unetched (budget-time, tries 3). All hunt-* available, 600 s / 150 actions, 1 attempt.
- Schema: brightness −50..50, contrast 0..100, rot 0..2π, tilt 0..π/4, stig ±1, bs ±25 µm, mag 100..500k, dwell 0.1–10 µs, res down to 16x12, `zeroStig`, `beamShiftReset`, `misalign` (sandbox).
- hfw = 0.127/mag, pixel = hfw/1024 (readouts). Stage clamp ±0.6 mm confirmed (applied and readback both 0.6 mm). Centring from readback: 1.28 px error.
- Sandbox `state` has readouts+controls, no `run`.
- Latency: set 0.6–1.8 s, acquire (1.3 s frame) 1.3–2.3 s; occasional 28–30 s engine stalls; one POST /sessions read-timeout (90 s) that still created the sandbox → next open hit session_limit (now retried).
- Beam dose leaves a dark footprint where we focused at high mag.
- mems seed1 overview (mag 100, 5 kV ETD): ~10 round particles r≈7–11 px (9–14 µm), a fibre, gears, comb drive, bond pads.
- metalens seed1 overview (mag 100, 3 kV ETD): lens disc ≈ 370 px (≈460 µm) centred ≈ (+17, +10) µm; ~60 µm bright square beside it at ≈ (−283, −107) µm. Hypothesis: that square is the cone-angle "test area" and the prior 59.9 µm unetched answer measured it, not the unetched film.

- metalens seed1 look (runs/look/metalens-quad): lens interior at 400× has only zone rings + specks, NO etched/unetched square → sandbox lacks the planted patch defects; use practice `explore` to see them (documented deviation: sandbox gate for patch tasks covers navigation/timing only).
- Side square at (−283,−107) µm is a ≈60 µm PILLAR field (texture at 1500×) → the "test area"; prior 59.9 µm unetched answer very likely measured this wrong square.
- 20000× on metalens at 3 kV ETD: heavy charging streaks + dose band, pillars unresolved → cone-angle needs ≈1 kV / short dwell / maybe BSE. Parked (rank 9).

- Challenge `state` has `run` {time_used, wall_used, sim_used, actions_used, attempts_used}; time_used excludes most engine wait (27 s charged for ~240 s real in explore).
- Do NOT close sandboxes from challenge runners (killed a rehearsal once). 1 sandbox + 1 challenge run concurrently is fine.
- Verdict reasons seen: "not at the target" (wrong position), "target not sharp" (right place, focus/stig fails the sharpness check), "value out of tolerance".
- patch-etched practice sample: lens position/size varies per sample; etched square is DARK inside the lens (≈21–31 µm), zone rings also dark-banded at 1400× → answer uses edge fit seeded by the expected size.

- "target not sharp" = probe too big: challenge start leaves spot 5–6. Survey at spot 6, answer frame at spot 3 (+CB). Same frame/focus, spot 3 → correct.
- Column alignment knobs (gt/gs/ap/sc) are 0 at challenge start.

- asic window (15 kV BSE) at 100x stage(0,0): u 753–946, v 182–505 → x −300…−540 µm, y −150…+250 µm. 400x bands L→R: A horiz-fine (x≈−300…−348), B thick vertical bars, C horizontal (x −396…−444), D vertical-fine (x −444…−487), then blank.
- Focus at 15000x: ladders with half ≤ 6e-5 landed 9.19–9.23 mm and looked soft; explore focus 9.363 mm gave a crisp 15000x frame. Repeated high-mag scans contaminate a spot (contrast loss).

- 14:35–14:48 confirmations on fresh samples: particle-find, patch-etched, pad-crack, patch-unetched, particle-size all **correct** (2nd each). particle-size needed a 50 µm cap (picked a 79 µm device disc) and reverting mid-res ladders (defocused answer).
- Profile focus (mean along lines → 1-D derivative energy) gives a clean focus curve at 6000x on comb fingers.

- 14:58 FREEZE (tag freeze-v1). Stage 4 order: patch-etched, patch-unetched, pad-crack, particle-find, particle-size, then gap-particle, track-crack, track-short, cone-angle (best estimate, never withhold).

- 15:10 Stage 4 done: scored total 3597.12 (4/9). Stage 5: FINAL_REPORT.md.

- 15:55–16:15 post-scored gap-particle practice: detection reaches target 3/6 samples (gap_line_peaks, 10 µs tiles, column rejection); still "target not sharp". PAUSED by user ~16:15 (development stopped; docs final: FINAL_REPORT.md, POSTMORTEM.md) — next: particle-ROI DoG focus sweep at 4 µs, answer near 4400x.

- 16:30 operator tooling added (`semhunt submit/sweep/giveup`, per-view dz/spot/tilt/hv/det/stig in look/explore; practice-only guard). Next: human sessions A–D per docs/OPERATOR_RUNBOOK.md → ADDENDUM.md.

- 16:50–17:30 session A on the human account (SEMHUNT_ENV=.env.human, practice only): focus window ~80–200 µm at 4–5 kx, <80 µm at 16.6 kx; stig ±0.03 harmless; contamination (15 frames) harmless; gap-particle not sharp at every focus/mag/spot tried. Recorded in ADDENDUM.md. B/C not run. `semhunt campaign` written, not run end to end.

- 17:35–17:48 campaign B/C on the human account: cone pillars unresolved at 30 kx (1–5 kV, ETD/BSE, 0–45°; 5 kV = charging streaks); asic 15 kV BSE shows buried horizontal wires, 5 kV SE does not; M3/M4 unconfirmed. Recorded in ADDENDUM.md.

## Runs

Traces: `runs/<kind>/<stamp>/trace.jsonl` (gitignored).
