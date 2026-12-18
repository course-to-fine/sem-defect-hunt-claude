# Postscript: work after the addendum, and where the project stops

Written 2026-12-18. It follows `FINAL_REPORT.md` (the scored run), `POSTMORTEM.md` (why it started early) and `ADDENDUM.md` (practice probes after the scored window). The project is wrapped up here: no further live work is planned.

## Summary
- **The score is final: 3597.12, four of nine.** Nothing after the scored window could change it, and nothing did.
- **One more experiment ran after the addendum**, a wide focus sweep for particle-find. It was refuted on the live twin: 1 correct in 8 samples. The code is kept behind an off-by-default switch.
- **Four practice tasks never passed**, on either account: gap-particle, track-crack, track-short and cone-angle. These are the same four that were lost in the scored runs.
- **The twin stopped opening sessions.** On 2026-12-18 from 06:39 to 06:51 PST, every new sandbox or practice session came back `503: server busy`, with no sessions open on the account. Read-only calls still worked. The last practice attempt therefore never ran.
- **No new key was registered.** Registration needs an invite or team code, a server-wide 503 would not be fixed by another key, and a third team operator would get fresh scored challenges after the event.

## Timeline after the scored window (PST)
| When | What | Account |
|---|---|---|
| 2026-12-17 17:35–17:48 | Addendum sessions B (asic) and C (cone-angle): imaging only | human |
| 18:13–19:29 | Release preparation: README, licence, vendor provenance, credits | — |
| 21:59–22:21 | Wide-ROI particle-find focus on the offline fake SEM (31 runs) | — |
| 22:20–22:30 | The same change on the live twin, practice only (8 samples, 8 submits) | agent |
| 2026-12-18 06:39 | Status check: human account practice state unchanged | human |
| 06:39–06:51 | Attempts to start a sandbox or practice run: all `503: server busy` | human |

## E. particle-find: one wide ROI focus sweep at the answer magnification
**Idea.** The addendum showed that the scored particle-find loss came from the pipeline's own autofocus (A3), and that the twin tolerates about 80 µm of defocus at 4000×. So the narrow ladder at twice the answer magnification and the stig search were replaced with one sweep: ±300 µm in 60 µm steps at the answer magnification, scored by band-pass energy in a window on the particle rim. If the peak landed on the edge of the grid, the sweep was extended once. (`tasks.wide_roi_focus`, enabled with `SEMHUNT_PF_FOCUS=roi`.)

**Results.**
- Offline fake SEM: 12 of 12 correct with the new sweep (35 actions), against 9 of 12 with the ladder (53 actions).
- Live twin, 8 fresh practice samples, primary answer only: 1 correct, 6 "target not sharp", 1 "particle lost in answer frame" (no submit). One further submit at 22:30 was also "not sharp".

**Why it failed.** The live ROI focus curves were nearly flat, with the peak only 1.2–1.5× the floor, so noise in a single frame decided where the peak fell. On 4 of the 6 failures the chosen focus moved 58–177 µm from the base. One failure moved only 8 µm, which suggests the 2000× base focus was already off on that sample.

**Verdict: refuted as implemented.** The default stays on the ladder. The fake SEM's focus curve is much sharper than the twin's, so it rewarded a method that the twin does not. A fake SEM result is not evidence for a focus method unless its noise matches the twin's.

## Practice standing at the end
Ledger counts of correct verdicts over submits; status as the twin last reported it (2026-12-17 22:30 for the agent account, 2026-12-18 06:39 for the human account).

| Task | Agent account | Human account | Ever passed |
|---|---|---|---|
| patch-etched | 2 / 2, solved | not tried | yes |
| patch-unetched | 2 / 5, solved | not tried | yes |
| pad-crack | 2 / 2, solved | not tried | yes |
| particle-size | 2 / 15, solved | not tried | yes |
| particle-find | 3 / 13, abandoned | 8 / 27, solved | yes, unreliably |
| gap-particle | 0 / 28, failed | 0 / 12, failed | **no** |
| track-crack | 0 / 3, failed | abandoned, no submits | **no** |
| track-short | 0 / 3, failed | not tried | **no** |
| cone-angle | 0 / 2, abandoned | abandoned, no submits | **no** |

The human account's nine scored `hunt-*` challenges were never started.

## What we would try next, if the twin opens again
**gap-particle (the most promising).** Two facts from the run point the same way:
- "Target not sharp" tracks the probe as well as the focus: on particle-find, spot 6 failed and spot 3 passed at the same focus (PROGRESS.md, 13:31).
- The focus tolerance on particle-find shrank in proportion to 1/magnification (ADDENDUM.md, finding 1). The pipeline chose the magnification so that the particle filled a fixed fraction of the field. So the same data also fit a tolerance proportional to the target's size.

If the tolerance scales with target size, the sub-µm gap particle needs focus within roughly 5–25 µm, not the 80–200 µm of a several-µm particle. The gap-particle probes stepped in 35–100 µm from the finger-top focus. The pipeline's own fine steps (10 µm, then 4 µm) were scored on single, very noisy frames, which experiment E shows is unreliable. The next test: at spot 1, a 5 µm sweep over about −50 to +250 µm from the finger tops, with long dwell or averaged frames, scored on the particle; then submit at the peak.

**track-crack and track-short.** Survey the stepped window at 15 kV BSE, which shows the buried horizontal wiring that 5 kV SE hides (ADDENDUM.md, B). One verdict per band type would tell M3 from M4. Then look for a break in a M4 wire or a particle bridging two M3 wires in the right band.

**cone-angle.** No path yet. Untried: magnifications above 30 kx, ≤ 0.5 kV, and longer dwell or line averaging. Reject frames with row-to-row charging streaks before any focus or "best frame" choice.

## Lessons from this last stretch
- **Check offline improvements on the twin before believing them.** The fake SEM's 12 of 12 became 1 of 8 live.
- **Noise sets the focus method, not the step size.** Single-frame metrics on the twin's noisy frames mislead at every step size. Average frames, or score a larger structure beside the target.
- **Live access ends without notice.** Experiments that need the instrument should run while it is up. The final gap-particle test was planned a few hours too late.

## Sources
- `runs/ledger.jsonl` (gitignored): every verdict, with `"operator": true` and `"account"` where it applies.
- `runs/practice/particle-find/20261217T2220*` (gitignored): the 8 live samples of experiment E; `runs/fake/particle-find-20261217T2*` the fake SEM runs.
- `runs/addendum/notes.md` (gitignored): the original note for experiment E.
- `runs/status/20261217T223005`, `runs/status/20261218T063927` (gitignored): the twin's last status for each account.
