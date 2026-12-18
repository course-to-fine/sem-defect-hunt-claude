# Addendum: post-run exploration of the SEM twin

**Status:** sessions A (sharpness rule: 13 particle-find runs, 4 gap-particle runs), B (asic imaging) and C (cone-angle imaging) ran. B and C collected images only; no answers were submitted for them. Session D (re-checking the postmortem claims) is answered where the A–C data bears on it.

- **When and how:** 2026-12-17, 16:50–17:48 PST. Probes driven by Claude on the **human operator account** (team CoarseToFine, operator "Brent", kind human), selected with `SEMHUNT_ENV=.env.human`. No key was printed or logged.
- **Practice only.** That account's `hunt-*` challenges were never started; they remain unused. An existing practice run on it, idle for about 35 h with no attempts used, was restarted.
- **Every verdict below was returned by the twin.** The ledger lines are in `runs/ledger.jsonl` (`"operator": true`, `"account": "Brent/human"`); the run directories are `runs/addendum/A-*` and `runs/addendum/G-*`.
- **Method:** each run took a fresh practice sample. The agent's own pipeline located the target (no submit), then the same x, y was submitted under different settings, largest change first. A "correct" ends the run.
  - A run is *conclusive* only if at least one verdict is not "not at the target". Otherwise the pipeline picked the wrong object and the run says nothing about sharpness.

## Summary
1. **On particle-find, focus tolerance is wide and shrinks with magnification.** Passed: +40 µm at 4343× and +80 µm at 3933×. Failed as "not sharp": ±200 µm at 5325× and ±80 µm at 16 605×, each with a dz = 0 control that was correct on the same sample. If the tolerance scales as 1/mag (only two magnifications were bracketed, so this is a hypothesis), dz_max·mag lies between about 3.1×10⁵ and 1.07×10⁶ µm.
2. **Stig within the control range does not by itself give "not sharp".** stigX set to +0.02 or −0.03, and the search result (−0.026, −0.026), all passed at dz = 0. This **refutes** the postmortem's reading that the scored particle-find failure came from stig hitting its −0.03 limit.
3. **Our own autofocus is the failure mode.** On 1 of 9 conclusive particle-find samples (A3), even dz = 0 at the pipeline's focus was "not sharp", while ±200 µm on the same sample was also "not sharp". The pipeline's base focus was off by more than the tolerance. That matches the scored failure.
4. **Contamination refuted at the dose tested.** 15 extra frames on the target at about 3400×, then submit: correct (A8).
5. **cone-angle pillars are not resolvable at 30 kx with any setting tried.** The grid covered 1, 2 and 5 kV × ETD and BSE × tilt 0, 0.52 and 0.785 rad, on the confirmed test area. At 5 kV the frames show only scan-line charging streaks, which also fool the profile focus metric. At 1–2 kV they are featureless.
6. **asic: BSE at 15 kV shows buried horizontal wiring that SE at 5 kV hides.** The stepped window has distinct bands: fine vertical wires, sparse vertical lines, dark featureless bands, and bands with fine horizontal lines. That fits alternating routing layers, but which band is M3 or M4 is unconfirmed (no verdict).
7. **gap-particle's "not sharp" is still unexplained.** On 3 conclusive samples, every setting tried was "not sharp": focus −100, 0, +100, +200 µm from the finger tops at 4400×; −35 and 0 µm at 12 000×; spot 1 at 8000× and 12 000×. Given finding 1, that rules out the simple trench-floor focus hypothesis over about −170 to +270 µm. Some other condition governs sharpness for this target.

## Tooling facts (dry runs, 16:27–16:29, agent account)
- `tilt` is in **radians**; the twin clamps it at 0.785 (45°).
- Per-view `dz` and `spot` were applied as requested.
- A practice run that has been given up cannot be resumed (`409: challenge already done`); a restart gives a new sample.
- On an account that has never started a challenge, restart returns `409: challenge not started yet`.

## A. What the twin means by "sharp": particle-find
dz is measured from the focus the pipeline left (`particle_core`: autofocus, stig search, refocus). Spot 3 throughout.

| Run | Mag | Stig (X, Y) | Submits in order: dz (µm) → verdict | Conclusive |
|---|---|---|---|---|
| A1 | 4343 | (0, 0) | +40 → **correct** | yes |
| A2 | 2693 | (0, 0) | +400, −400, +200 → not at the target ×3 | no (no dz = 0 control) |
| A3 | 3470 | (−0.0196, 0) | +200 → not sharp; −200 → not sharp; **0 → not sharp** | yes (base focus bad) |
| A4 | 6747 | set (+0.02, 0); search gave (−0.03, 0) | 0 → **correct** | yes |
| A5 | 5909 | set (−0.03, 0); search gave (−0.029, −0.028) | 0 → **correct** | yes |
| A6 | 5431 | set (−0.03, 0); search gave (0, −0.016) | 0 → **correct** | yes |
| A7 | 3501 | (0, 0), 15 extra frames on target | 0 ×3 → not at the target | no |
| A8 | 3383 | (−0.0183, 0), 15 extra frames on target | 0 → **correct** | yes |
| A9 | 5325 | (−0.026, −0.026) | +200 → not sharp; −200 → not sharp; 0 → **correct** | yes |
| A10 | 2147 | (0, −0.015) | +120, −120, 0 → not at the target ×3 | no |
| A11 | 3933 | (0, 0) | +80 → **correct** | yes |
| A12 | 4631 | (−0.023, −0.019) | +150, −150, 0 → not at the target ×3 | no |
| A13 | 16 605 (3× the pipeline mag) | (−0.023, −0.019) | +80 → not sharp; −80 → not sharp; 0 → **correct** | yes |

- The pipeline located the real particle on 9 of 13 samples.
- **Not tested:** spot 6 against spot 3; the earlier observation (13:31, agent account) that spot 6 gave "not sharp" and spot 3 "correct" still stands as the only evidence. Also not tested: 2000× and 8000× brackets.

## A5. gap-particle: does the particle sit below the finger tops?
dz is measured from the 2000× tile autofocus on the finger tops (`af1`). The pipeline's own focus is also given.

| Run | Pipeline focus vs finger top | Submits: dz (µm) @ mag / spot → verdict | Conclusive |
|---|---|---|---|
| G1 | −35.7 µm | +100 @4400/3, +200 @4400/3, 0 @4400/3 → not sharp ×3 | yes |
| G2 | +73.7 µm | −100 @4400/3, −35 @12000/3, 0 @12000/3 → not sharp ×3 | yes |
| G3 | −16.3 µm | 0 @8000/1, +100 @8000/1, 0 @12000/1 → not at the target ×3 | no |
| G4 | +34.4 µm | 0 @8000/1, +100 @8000/1, 0 @12000/1 → not sharp ×3 | yes |

- **Locating:** the pipeline reached the particle on 3 of 4 samples, against 3 of 6 the day before.
- **Untested explanations for "not sharp":**
  - accelerating voltage or detector (the task ran at the gap-particle spec settings);
  - dwell and signal-to-noise of the submit frame;
  - focus beyond −100 or +200 µm;
  - a stricter tolerance for sub-µm targets, i.e. a blur limit in nm rather than pixels.

## B. asic stepped window: `semhunt campaign --only B-asic`, 17:42–17:48
- **Setup:** a fresh track-crack practice sample; window found by `tasks._window_box` at 100×.
- **Coverage:** 5 positions across the window (x = −475, −433, −391, −350 and −308 µm; y = 51 µm), each at 800× and 3000×, in two modes: 15 kV BSE and 5 kV ETD. The focus is a profile sweep at each frame.
- **Output:** 20 frames, in `runs/addendum/B-asic-r0-20261217T174155/`.

What I saw in the frames (by eye; pitches are rough estimates from contact sheets):

| x (µm) | 15 kV BSE | 5 kV SE (ETD) |
|---|---|---|
| −475 | Fine vertical wires, about 1–2 µm pitch; a dark flat band beside them | Same wires, similar contrast |
| −433 | Bright sparse vertical lines and grey bands with faint fine **horizontal** lines | Mottled surface texture; horizontal lines not visible |
| −391 | Vertical wire group, then grey bands with horizontal striping | Mottled; wires at the band edges only |
| −350 | Dark band, then grey band with fine horizontal lines | Mottled, low contrast |
| −308 | Dark wide band, then grey band with horizontal lines | Mottled |

- **Reading (unconfirmed):** the window steps through layers whose wires alternate between vertical and horizontal. 15 kV BSE sees the deeper or covered horizontal lines; 5 kV SE mostly sees surface topography or charging.
- **Next:** the band-to-layer (M3/M4) mapping needs a submitted verdict, for example a visible break in a vertical-wire band against one in a horizontal-wire band. **Not done.**

## C. cone-angle imaging: `semhunt campaign --only C-cone`, 17:35–17:41
- **Target:** the test-area square beside the lens, found automatically at 100× and confirmed on the overview: x = −247 µm, y = 125 µm.
- **Grid:** hv 1, 2 and 5 kV × detector ETD and BSE × tilt 0, 0.52 and 0.785 rad, all at 30 kx. Each frame had a profile focus sweep and a 4 µs dwell.
- **Output:** 18 frames, in `runs/addendum/C-cone-r0-20261217T173456/`.

| hv | ETD | BSE |
|---|---|---|
| 1 kV | Featureless at every tilt | Featureless |
| 2 kV | Featureless; faint horizontal banding | Featureless; one frame dark |
| 5 kV | **Horizontal scan-line charging streaks**, no pillars | Charging streaks, weaker |

- **Result:** pillars were not resolved at any setting, so no angle was measured and none was submitted.
- **Side finding:** the profile metric scored the charged 5 kV frames 100–1000× higher than the others. A focus or "best frame" selection on that metric alone will prefer charging artefacts.
- **Untested:** magnifications above 30 kx, very low kV (≤ 0.5 kV), and longer dwell or line averaging.

## D. Postmortem claims re-checked

| Claim (POSTMORTEM.md) | Evidence | Status |
|---|---|---|
| The scored particle-find loss came from a known, marginal focus/stig step | Focus part: A3 reproduces "not sharp" at the pipeline's own focus (1 of 9 conclusive). Stig part: stigX ±0.03 passes (A4–A6), so the stig limit was not the cause | **Focus: supported. Stig: not supported.** |
| gap-particle was about one focus fix away from passing | No focus from −100 to +200 µm (4400×), nor 12 000×, nor spot 1, made the found particle "sharp" (G1, G2, G4) | **Not supported** |
| asic tasks and cone-angle had no credible path in the time left | cone-angle: pillars unresolved over a 1–5 kV × ETD/BSE × 0–45° tilt grid at 30 kx (C). asic: bands are distinguishable (15 kV BSE shows buried horizontal wires) but the layer identity needs verdicts (B) | **cone-angle: supported. asic: partly supported** (a clue exists, path unproven) |
| About 68 extra minutes of practice could plausibly have changed the score | particle-find: plausible. A focus step that passes at dz = 0 on 8 of 9 samples, plus focusing on a beside-target structure, was within reach. gap-particle: unlikely, given G1–G4 | **Partly supported (particle-find only)** |

## Implications for the next run
- **Focus precision needed is modest:** within about 80 µm at 4000× and under 80 µm at 16 600×. The risk is a *wrong* autofocus, not a slightly soft one. Prefer one robust coarse sweep at moderate magnification (profile metric on a structure beside the target) and then **stop**; don't refine with noisy high-magnification steps.
- **Don't spend actions on stig search.** It didn't matter within ±0.03 in these tests.
- **Answer at the lowest magnification** that still puts the target at 15 px or more. The focus tolerance is larger there.
- **Don't trust the profile metric on charging samples.** On metalens at 5 kV it rewarded charging streaks. Reject frames with strong row-to-row banding before scoring.
- **asic: survey at 15 kV BSE.** It shows the buried, perpendicular wiring that 5 kV SE hides. The M3/M4 mapping still needs one verdict per band type.
- **gap-particle needs a different hypothesis.** Next: hv and detector; longer dwell on the submit frame; and a test of whether "sharp" depends on the particle's absolute size (blur limit in nm).

## Automation
`semhunt campaign` (`src/semhunt/probe.py`) packages these probes as experiment definitions. A wrong-location sample is retried until each experiment has a conclusive run. It also covers session D practice re-checks and the B and C image grids. `semhunt addendum-tables` renders the ledger as tables. The campaign's parsing is unit-tested. The imaging steps (B, C) ran end to end on 17:35–17:48 and left no sessions open. Session A's results came from the equivalent scratch drivers; the campaign's submit experiments and its session D practice re-checks have not been run yet.

## Sources
- `runs/ledger.jsonl`: rows with `"operator": true`.
- `runs/addendum/A-A1…A13-*`, `runs/addendum/G-G1…G4-*`. Each has `probe.json` (settings, controls, verdicts, pipeline log), `trace.jsonl` and the submit frames.
- `runs/addendum/C-cone-r0-*`, `runs/addendum/B-asic-r0-*`: `frames.json` plus PNGs. Campaign log: `runs/addendum/campaign.jsonl`.
- Dry runs: `runs/look/metalens-dryrun`, `runs/addendum/{submit,sweep}-cone-angle-*`.
