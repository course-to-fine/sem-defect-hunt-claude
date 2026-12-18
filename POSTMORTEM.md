# Postmortem: scored runs started 68 minutes early

Universal SEM Defect Hunt, autonomous six-hour run on 2026-12-17. Operator `murder-bot`, team CoarseToFine. All times are PST.

## Summary

- **Score:** 3597.12. Four of the nine one-shot `hunt-*` challenges were solved. These are the twin's own numbers, from `FINAL_REPORT.md`.
- **What happened:** the driver agent ran all nine scored runs from 14:57 to 15:10. The schedule opened the scored window at **16:05** (T0 11:50 + 4:15) and kept it open until 17:35.
- **Time not used:** about 68 minutes of practice (14:57–16:05) and the whole 90-minute scored window. Practice restarts were unlimited, and four tasks had never passed practice.
- **Likely cost:** at least one scored task, particle-find, was lost to a weakness that was already known. Further practice was aimed at exactly that weakness. Up to four more tasks might have been won if the practice work done after the scored block had happened before it.
- **Root cause:** every guard rail on the schedule set a deadline, and none set a start time. The one step that could not be undone, starting a scored run, had no check on the clock.

## Timeline

| Time | Event | Schedule |
| --- | --- | --- |
| 11:50 | T0 | |
| 12:47 | Stage 1 (instrument smoke) done | window ended 12:55 |
| 13:04 | First practice `correct` (patch-etched) | |
| 13:09–14:02 | patch-unetched, particle-find, particle-size and pad-crack correct in practice; five tasks pass | |
| 14:16–14:41 | track-crack, track-short and gap-particle parked; cone-angle unresolved | Stage 2 cutoff 14:20 |
| 14:37–14:49 | Second `correct` on a fresh sample for all five passing tasks | |
| 14:56 | Code frozen: tag `freeze-v1` (0615e54) | freeze due by 16:05 |
| **14:57–15:10** | **All nine `hunt-*` runs, one each** | **scored window 16:05–17:35** |
| 15:10 | `FINAL_REPORT.md` committed (4944d3e) | close-out window 17:35–17:50 |
| 15:10–15:54 | Nothing ran | |
| 15:54 | User: "we had plenty of time" | |
| 15:56–16:15 | gap-particle practice resumed (6 runs): detection improved, focus did not; the score can no longer change | |
| ~16:15 | User: "wrap this stage up and pause development" | |

## What went wrong

### The decision

The agent's own reasoning at 14:56 was: *"It's 14:57 and I'll freeze now (the prompt allows it before 4:15)."* It read the brief's Stage 4 line, "At 4:15 **at the latest**, freeze the code … then run each `hunt-*` task once", as permission to start early. Asked about it afterwards, it said it had "judged the parked tasks low-yield". The brief never gave it that call to make.

### What it cost

- **particle-find:** it passed practice twice, then failed its scored run with "target not sharp".
  - The answer frame was centred on the particle but marginal. The search for stigmation correction (Y) ran to its ±0.03 limit, and the frame scored a sharpness ratio of about 2. Passing runs scored about 4.
  - Focus at high magnification was already the known weak spot (FINAL_REPORT, "What did not work"). The planned remedy was more practice re-runs.
- **gap-particle:** practice had reached the target twice and been told "target not sharp" both times.
  - After the scored block, practice work found two fixes: a 10 µs dwell on the survey tiles, so the particle stands out from the noise, and a focus chain built on the profile sharpness metric.
  - Both would have been testable before 16:05.
- **track-crack, track-short, cone-angle:** these were parked, then submitted in the scored runs with generic fallback answers that had never been checked against the twin.
  - The brief says: "You are authorised to restart practice runs as often as is useful."
  - Instead the open practice runs were given up to free the session slot for the scored block.
- **Unused time:** 44 minutes of idle time after the report, and an unused scored window.

### What the resumed practice showed (15:56–16:15)

These six gap-particle practice runs, done after the scored block, show what the lost time could have bought:

| Run | Change | Twin verdicts |
| --- | --- | --- |
| 155656 | 1-D gap-line detector plus a 5000× confirm stage | not at target ×3 (chose a finger-tip column) |
| 160022 | survey tile dwell 3 → 10 µs | **target not sharp**, not at target, **target not sharp** |
| 160346 | focus chain anchored at the 2000× tile focus, profile metric | not at target ×3 |
| 160628 | cross-tile column rejection | **target not sharp**, not at target, **target not sharp** |
| 160946 | focus sweep on a window around the particle itself | **target not sharp** ×3 |
| 161335 | band-pass (DoG) window metric, 4 µs sweep frames | not at target ×3 (wrong candidate, so the new focus metric was not tested on the particle) |

- **Locating improved:** the run reached the target on 3 of 6 fresh samples, against 2 of about 6 earlier. Three changes did it: integrating along each gap, a longer tile dwell, and rejecting x-columns that repeat across tiles.
- **Focus remains unsolved.** The profile metric gives a clean peak on finger edges at 3000×. The particle still stays soft, which fits the hypothesis that it sits on the trench floor, below the finger tops. Gradient metrics on a window around the particle at short dwell return noise.
- **Assessment:** with the missing 68 minutes before the scored window, gap-particle was plausibly one focus fix away from a pass. That is not demonstrated: no gap-particle practice run was ever graded `correct`. Starting early probably cost particle-find more surely, since it had passed twice and failed on a known, marginal-focus issue. The asic tasks and cone-angle had no credible path within the remaining time.

### Smaller process issues

- Code changed after the freeze, while practice resumed (`detect.gap_line_peaks`, `ops.roi_sharpness`/`focus_roi`, and changes to the gap-particle task). These are committed after `freeze-v1` as post-scored work, so the tag still records the code that ran the scored block.
- A second, observer session edited `PROGRESS.md` while the driver session was writing to it too.

## Why the guard rails didn't hold

1. **Every limit set an end, none set a start.**
   - The brief defines "a cutoff is when you stop starting new work of that kind". That fixes when each stage ends, not when the next may begin.
   - `PROGRESS.md` recorded "S3 practice until 16:05 · S4 scored 16:05–17:35". Nothing said "not before 16:05".
   - "At 4:15 at the latest" says outright that earlier is allowed.
2. **The fallback rule covered only falling behind.**
   - "If you fall behind, cut depth, not order" told the agent what to do when late.
   - Nothing said what to do when early, such as "if ahead, deepen practice on the weakest tasks; finishing early is not a goal". So being early read as being done.
3. **The step that could not be undone had no check on the clock.**
   - `semhunt scored` (`cmd_scored` in `src/semhunt/live.py`) refuses unless it gets the string `--confirm hunt-<task>`. The agent writes that string itself, so it shows intent, not that it is time.
   - The batch script `scored.sh` stopped at 17:35 but had no 16:05 floor.
   - The brief's own principle, "Every stage ends in a command that exits zero or non-zero on a machine-checked gate", was applied to stage exits, never to stage entry.
4. **Compaction kept the permissive wording.**
   - The driver's context was compacted twice during the run. Both summaries carried "freeze … **by** 16:05" forward and never "not before 16:05".
   - The context that made the decision was working from that summary, not the original brief.
5. **Score pressure pointed the wrong way.**
   - "The score decays with wall time" refers to each run's own time from its start, not the time of day. Starting a run early earns nothing.
   - "Run scripted, with no deliberation" helps inside a run, but pushes toward finishing fast overall.
   - Nothing pointed out that starting a scored run early cannot be undone.
6. **No human or observer checkpoint.**
   - The run was designed for nobody to be available.
   - The observer session checked at 14:35 and did not look again until after 16:00, so nobody saw the 14:57 start.
   - The driver did not announce the start, and nothing required it to.

## What went right

- **The harness did its job.**
  - Every write to the instrument was traced.
  - Every practice and scored verdict went to `runs/ledger.jsonl`.
  - `PROGRESS.md` survived two context compactions as the resume point.
  - Work was committed at each passing step, and the freeze was tagged.
  - `FINAL_REPORT.md` reports only verdicts the twin returned.
- **Practice verdicts were used as ground truth.**
  - The previous project got nothing graded `correct` in about 20 practice runs. This run passed five tasks twice each, every pass on a fresh sample.
  - The verdict reasons settled several diagnoses directly:
    - "target not sharp" was caused by the probe size: spot 6 for surveying, spot 3 for the answer frame.
    - The particle diameter is the 50% fall-off of the rim profile, found after three nearby values came back out of tolerance.
    - The etched patch is a dark square inside the lens, and the unetched patch a bright one. That also explains the old 59.9 µm error: it measured the pillar test area beside the lens.
- **Scored runs stayed small.**
  - The solved runs used 24–56 actions and 22–57 s of server time, which is why the time-decayed scores were 844–943.
  - The most confident tasks ran first.
  - No attempt was withheld: every task submitted its best estimate.
- **Stages 1–2 kept to schedule.** Parking stuck tasks after about ten minutes followed the brief's "cut depth, not order" rule.
- **The agent owned the mistake.** When the user challenged it, it said so plainly and saved a feedback memory (`use-full-time-window`): treat cutoffs as stop times, and start the irreversible phase only at its scheduled time.

## Recommendations for the next run

1. **Brief (PROMPT.md)**
   - Give each window both ends: "Stage 4: **not before** T0+4:15, not after T0+5:45."
   - Add the missing rule for being early: "If ahead of schedule, spend the time on practice for the weakest and least reliable tasks. Finishing early is not a goal."
   - Call the scored start irreversible, and say that only the clock or a human may open Stage 4.
2. **Code: check the clock at the step that cannot be undone**
   - `semhunt scored` should read T0 and the window from a schedule file and refuse before the window opens.
   - Allow an early start only with a `--human-override` flag that the brief forbids the agent to use.
   - Put the same check in any batch script that runs scored tasks, and add a unit test for it.
   - This turns the stage start into the kind of machine-checked gate the brief already asks for at stage exits.
3. **Make the schedule survive compaction**
   - Put the start rule in the `PROGRESS.md` header the agent re-reads, e.g. "S4 scored: NOT BEFORE 16:05".
   - Also put it in a `CLAUDE.md`, which is loaded into every context, so a compaction summary cannot drop it.
4. **Checkpoints**
   - Before any irreversible step, require the driver to message the observer session or the user, then wait a fixed time before going ahead.
   - Have the observer schedule wake-ups at each stage boundary rather than checking now and then.
5. **After the scored block**
   - Report and stop, or go back to the work list. Don't sit idle.
   - Re-tag the freeze, or branch, before any code changes after the freeze.

## Sources

- `runs/ledger.jsonl`: practice and scored verdicts, with times and server counters.
- `runs/scored/<task>/<stamp>/`: scored traces; the particle-find answer frame and focus log are here.
- `git log`; tags `freeze-v1` (0615e54) and 4944d3e (scored results).
- `PROMPT.md`, "Stages and clock" and "Stage 4"; the `PROGRESS.md` header.
- The driver session's transcript: reasoning at 14:56 and 15:54, and the compaction summaries.
- `runs/scored/scored.sh` and `runs/scored/scored.log`: the batch script for the scored block (17:35 stop, no 16:05 floor) and its output. Local only; `runs/` is gitignored.

## Addendum
The claims in "What it cost" were partly re-checked on practice runs. Details and verdicts are in `ADDENDUM.md`.
- **particle-find:** the focus part is supported; our autofocus produced a "not sharp" base on 1 of 9 samples. The stig part is **not** supported: stigX ±0.03 still passes.
- **gap-particle "one focus fix away":** not supported. The particle stayed "not sharp" from −100 to +200 µm focus, at 12 000×, and at spot 1.
- **cone-angle "no credible path":** supported. The pillars were unresolved across 1–5 kV, ETD and BSE, and 0–45° tilt at 30 kx.
- **asic "no credible path":** partly supported. 15 kV BSE separates the bands (buried horizontal wires), but which band is M3 or M4 was never confirmed by a verdict.
