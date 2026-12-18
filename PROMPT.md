You're building a new agent for the Bracara Virtual SEM "3.2 Universal SEM Defect Hunt" and taking it end to end inside six hours of wall-clock time: instrument smoke test, sandbox validation, practice challenges, then scored challenges. Nobody will be available during the run, so the decisions you would otherwise ask about are made below.

## What already exists

A previous implementation is in the sibling repository `sem-defect-hunt-agent` (private). Treat it as a reference: read it and port from it, but don't modify it. Read in this order:

1. `HANDOFF.md`: status, connecting, timeouts and retries, the three session modes, hard rules.
2. `docs/campaigns/challenges/challenge_briefing.md`: the nine tasks ranked by difficulty, tolerances, scoring formula. Per-task detail is in `try-hunt-*.md` beside it.
3. `docs/research/instrument-usage-guide.md` (coordinates), `docs/research/sem-operator-controls.md` and `docs/campaigns/challenges/tutorial-operate-sem.md` (operating the column).
4. `docs/campaigns/lab-notes.md` and `docs/campaigns/challenges/attempt-ledger.md`: what was tried and how it failed.

That project built a careful harness and submitted four answers across about twenty live practice runs. None was graded `correct`. Understand why before you design anything:

- The sandbox has no truth coordinates. Only a practice submit returns a verdict. The project spent most of its time on a sandbox proxy and withheld most practice submits, so it learned little from the only grader it had.
- It tuned to the practice budget (1200 s, 420 actions), and single runs often used 180 to 380 actions. The scored budget is 600 s and 150 actions including the submit.
- The budget clock is server wall time from Start. One run reached 2266 s of `time_used` with 289 s of instrument time, and its next write was refused. Thinking, vision calls and retries all spend that clock.
- Stage requests past ±0.6 mm are clamped with no error. Convert pixels from the stage readback, not the commanded value.
- Sharpness of a single fast frame measures shot noise and is flat in focus. Score focus on something that survives noise.
- Vision-model locate at low magnification repeatedly sent the stage to the wrong object.
- The one measure submit (unetched side length, 59.9 µm from an edge fit) was repeatable in sandbox and still came back `value out of tolerance`. The cause was never found.

Worth porting as is: the transport layer in `src/sem_hunt/backends/twin.py` (tested in `tests/test_net.py`), pixel-to-stage and stage limits in `geometry.py`, the fake SEM for offline tests, and the challenge-like start sampler in `adversity.py`. The 3,700-line hunt loop in `staged_hunt.py` is the part to rethink.

## Where you work

Work in a new repository in your current directory. Use `uv`, Python 3.10 or later, and the vendored `semtwin` wheel from the reference `vendor/`. Copy `.env` from the reference repo (`SEMTWIN_KEY`, `ANTHROPIC_API_KEY`) and gitignore it before your first commit. Never print or commit either key. If a key is missing or rejected, stop and say so; that is the only blocker worth stopping for.

## How to work: agentic engineering first

Build the harness before the task logic, so progress is something a command can prove.

- Every stage ends in a command that exits zero or non-zero on a machine-checked gate.
- Every instrument write goes to a JSONL trace with the server's own counters.
- Keep state on disk in `PROGRESS.md`: start time, current stage, a per-task status table, the next action. Your context will be compacted during six hours, and a fresh you must be able to resume from that file and the traces.
- Open the PNGs yourself at every gate. A metric that passes on a frame of the wrong object is how the last project misled itself.
- Commit at each green rung.
- One operator gets one sandbox and two open sessions, so instrument time is the bottleneck. Use subagents for offline work (porting, tests, analysing saved frames) while the instrument is busy. Only one agent drives sessions.

## Stages and clock

Run `date` first and record it as T0. Check the clock at every stage boundary and before every live start. A cutoff is when you stop starting new work of that kind.

| Stage | Window | Exit |
| --- | --- | --- |
| 0 Orient and scaffold | 0:00–0:25 | Offline smoke green on the fake backend |
| 1 Instrument smoke | 0:25–1:05 | Operations proven live; four specimens imaged |
| 2 Sandbox validation | 1:05–2:30 | Per-task sandbox gate |
| 3 Practice challenges | until 4:15 | Per-task `correct` from the twin |
| 4 Scored challenges | 4:15–5:45 | Each `hunt-*` run once |
| 5 Close-out | 5:45–6:00 | Final report |

**Stage 1.** Prove the operations everything else depends on: authenticate, open a sandbox, read the schema, set controls and compare with the applied values, move the stage and read it back (include one deliberate out-of-range request), acquire, close. Then prove geometry live: pick a feature, command the move that should centre it, and check that it lands within a few pixels.

Then image all four sandbox specimens (`mems`, `soimems`, `asic`, `metalens`) the way a careful operator would. Choose kV and detector for what you want to see. Navigate at low magnification. Set brightness and contrast so the histogram isn't clipped. Focus coarse, then fine at a higher magnification than you will image at. Correct stigmation. Acquire at a dwell that gives a clean frame. For each specimen, save a low-magnification overview and one detail frame with the settings used, in a report that embeds the images. The gate is a machine check (not clipped, sharpness clearly above the noise floor) plus your own look. Note which challenge targets you can find on which specimen; that tells you what the sandbox can rehearse.

**Stage 2.** Implement the nine tasks against the scored envelope from the start. Rehearse under challenge start conditions: off-centre, tilted, rotated, defocused, column misaligned, and no `auto*` actions, which are locked in challenges. The sandbox can't tell you an answer is right. It can tell you it is repeatable and affordable. The gate per task has three parts:

- Two runs from different start poses on one seed agree within the task tolerance.
- Each run fits in 600 s wall and 149 actions.
- You have looked at the answer frame, and for locate tasks the target is centred, sharp and at least 15 px across.

Build the shared core first (pose recovery, focus, navigation), then go in difficulty order: missing pillars and loose particle, particle diameter and unetched film, then cracked pad, open track, short circuit, electrode gap, pillar taper. Give each task about ten minutes. If it misses its gate, park it and move on. A simple approach working on five tasks beats a refined one working on one.

**Stage 3.** A task goes to practice as soon as it passes its sandbox gate; don't wait for all nine. Practice is free: zero points, three answers per run, and a restart gives a new sample. The verdict and its `reason` are the only ground truth you have, so submit. A wrong answer with a reason teaches more than a withheld one. You are authorised to restart practice runs as often as is useful. The gate is `correct` from the twin in a run that stayed inside the scored envelope, and a second `correct` on a fresh sample if time allows. Before the first start, read the operator's state from the server: earlier runs were left open or expired, and the docs may be stale.

**Stage 4.** The reference docs say scored challenges are frozen until a human opens "Phase 4". This prompt is that go-ahead, on these terms. At 4:15 at the latest, freeze the code (commit and tag), re-read the live challenge list and guide for changes, then run each `hunt-*` task once. Each task allows one answer per operator with no restart, so nothing undoes a start.

- Run tasks with a practice `correct` first, most confident first.
- Run tasks that never passed practice last, with the best implementation you have. An unused attempt and a wrong one both score zero and the score cannot go negative, so submit your best estimate instead of withholding.
- The score decays with wall time and loses points for touch alarms. Run scripted, with no deliberation inside an open scored run.
- Make no code changes during this block except to fix a crash.
- Stop starting new runs at 5:45.

**Stage 5.** Write the final report: a per-task table (sandbox gate, practice verdict and reason, scored result as the twin returned it, wall time, actions), what worked, what didn't, and where the traces are. Report only scores the twin returned.

## Boundaries

- Don't infer API or scoring behaviour from the docs alone. Confirm against the live schema, `/v1/info` and the guide.
- Close every sandbox you open and respect the rate limits.
- The MLM3 video and summary are out of scope for this run.
- If you fall behind, cut depth, not order: keep the stage sequence and drop the hardest tasks.
