# PROGRESS — resume point

T0: 2026-12-17T11:50:19-08:00 (19:50:19Z). Cutoffs (PST): S1 12:15–12:55 · S2 –14:20 · S3 practice until 16:05 · S4 scored 16:05–17:35 · S5 close-out until 17:50.

Plan: /home/plastic/.claude/plans/pasted-content-id-05e6-we-are-shimmying-dewdrop-of-d951434f-7c9c-4bd9-91fb-134a87a0cebb.md

## Current stage

Stage 1 done 12:47 (report runs/stage1/report.md: mems/asic/metalens PASS, soimems clip-only FAIL, CB fixed). Stage 2 started.
Running: `look metalens quad` then `rehearse particle-find --seed 11` (q2 script in scratchpad).
Speed facts: acquire ≈1.8 s median regardless of frame time (2 requests), set ≈0.6 s; focus ladders now 1 frame/point.
particle-find design: overview mag100 3µs → top-3 particle_candidates → visit all at mid mag (silhouette d_eq, roundness) → largest round → 2× mag focus+stig → answer frame → silhouette centroid.

## Per-task status

| Task | Specimen | Sandbox gate | Practice verdict (reason) | Scored result | Notes |
| --- | --- | --- | --- | --- | --- |
| patch-etched | metalens | – | – | – | |
| particle-find | varies | – | – | – | |
| particle-size | varies | – | – | – | |
| patch-unetched | metalens | – | – | – | prior 59.9 µm out of tolerance |
| pad-crack | soimems | – | – | – | |
| track-crack | asic | – | – | – | |
| track-short | asic | – | – | – | |
| gap-particle | soimems | – | – | – | |
| cone-angle | metalens | – | – | – | coat locked |

## Facts learned live

- Server state at 11:58: no open sessions; all try-hunt-* fresh (tries=0) except try-hunt-patch-unetched (budget-time, tries 3). All hunt-* available, 600 s / 150 actions, 1 attempt.
- Schema: brightness −50..50, contrast 0..100, rot 0..2π, tilt 0..π/4, stig ±1, bs ±25 µm, mag 100..500k, dwell 0.1–10 µs, res down to 16x12, `zeroStig`, `beamShiftReset`, `misalign` (sandbox).
- hfw = 0.127/mag, pixel = hfw/1024 (readouts). Stage clamp ±0.6 mm confirmed (applied and readback both 0.6 mm). Centring from readback: 1.28 px error.
- Sandbox `state` has readouts+controls, no `run`.
- Latency: set 0.6–1.8 s, acquire (1.3 s frame) 1.3–2.3 s; occasional 28–30 s engine stalls; one POST /sessions read-timeout (90 s) that still created the sandbox → next open hit session_limit (now retried).
- Beam dose leaves a dark footprint where we focused at high mag.
- mems seed1 overview (mag 100, 5 kV ETD): ~10 round particles r≈7–11 px (9–14 µm), a fibre, gears, comb drive, bond pads.
- metalens seed1 overview (mag 100, 3 kV ETD): lens disc ≈ 370 px (≈460 µm) centred ≈ (+17, +10) µm; ~60 µm bright square beside it at ≈ (−283, −107) µm. Hypothesis: that square is the cone-angle "test area" and the prior 59.9 µm unetched answer measured it, not the unetched film.

## Runs

Traces: `runs/<kind>/<stamp>/trace.jsonl` (gitignored).
