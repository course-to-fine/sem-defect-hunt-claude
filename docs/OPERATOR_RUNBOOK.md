# Operator runbook: post-run exploration of the SEM twin

This runbook is for a human operator. The aim is to answer the open questions from `FINAL_REPORT.md` and `POSTMORTEM.md` and write the answers up in `ADDENDUM.md`. Scores cannot change: every `hunt-*` attempt is used.

## Rules
- **Practice and sandbox only.**
  - Never run `semhunt scored`.
  - `submit`, `sweep`, `giveup` and `explore` refuse `hunt-*` ids.
- **Session limits:**
  - one sandbox and two sessions at most;
  - `explore` and `sweep` leave the practice run open on purpose;
  - finish every task with `uv run semhunt giveup <task>`, then check `uv run semhunt status`.
- **Keys:**
  - never `cat`, `grep`, print or paste `.env` or anything under `.local/`;
  - before every commit, `git grep --cached -nE 'sk-''ant|X-API''-Key:'` must print nothing.
- **Notes:** log every experiment in `runs/addendum/notes.md` (template at the end).
  - Quote verdicts exactly as the twin printed them. `submit` also appends them to `runs/ledger.jsonl` with `"operator": true`.

## Commands

| Command | What it does |
|---|---|
| `semhunt look <specimen> <name> --views "..."` | Sandbox views (specimen: `mems`, `soimems`, `asic`, `metalens`). |
| `semhunt explore <task> [--restart] --views "..."` | Practice run used as a microscope. `--restart` gives a fresh sample; without it, the open run is resumed. |
| `semhunt sweep <task> --at x_um,y_um --mag M --dz=-40:80:10 [--dwell 4e-6] [--roi 64] [--set-best] [--restart]` | Focus sweep at one spot. Saves every frame plus `scores.csv` with two metrics: `profile` (line edges) and `roi` (a band-pass window around the centre target). |
| `semhunt submit <task> (--x X --y Y \| --value V) [--move] [--mag M] [--focus F \| --dz D] [--spot S] [--cb] [--note "..."] [--restart]` | Takes one frame with the given settings, then submits. Prints the verdict; the exit code is 0 only if correct. |
| `semhunt giveup <task>` | Ends the open practice run. |

**View strings** take the form `x_um,y_um,mag[,f][,c][,key=val...]`, with views separated by `;`.
- Flags: `f` autofocuses at that view; `c` re-sets brightness and contrast.
- Keys:
  - `dz` is a focus offset in µm from the current base focus;
  - `spot`, `hv` (V), `det` (`etd` / `bse`), `dwell` (s), `stigx`, `stigy`;
  - `tilt` is in **radians**. The twin clamps it at 0.785 (45°); a request of `tilt=10` came back as 0.785.
- Each view's applied controls go to `views.json`.

**Negative numbers:** write `--views="..."` and `--dz=-40:80:10` with `=`, or argparse reads the value as an option.

**Pixel to stage**, for picking targets from a PNG (1024×768 frame):
`x = x0 − (u − 512)·px`, `y = y0 − (v − 384)·px`, where `px = 0.127 / mag / 1024` m.
x0 and y0 are the view's stage position, given in `views.json` under `ro`. The sign convention was checked live.

**Practice runs** allow 3 attempts, 1200 s and 420 actions. `--restart` always gives a **new sample**, so positions from an older run no longer apply.

## Session A: what the twin means by "sharp" (about 75 min, highest priority)
1. **Find a particle.**
   - `explore particle-find --restart --views "0,0,100"`. Open the PNG, find the large loose particle, and convert its pixel to x, y.
   - Then `explore particle-find --views "X,Y,2000,f,c"` (no `--restart`) to check that it is centred.
2. **Find the focus window at 2000×.** For each dz in 0, +10, −10, +20, −20 µm:
   `submit particle-find --x X --y Y --move --mag 2000 --spot 3 --cb --dz <dz> --note "A1 dz=<dz>"`
   - Every `--dz` is relative to the *current* focus, so use `--focus <abs>` with the base from `views.json` to avoid drift.
   - A correct verdict ends the run. Then restart (fresh sample), find the particle again, and continue with the next dz.
3. **Repeat at 6000×** to see whether the allowed focus error shrinks with magnification.
4. **Spot and stig:**
   - at the best focus, submit at `--spot 6` against `--spot 3`;
   - then set `stigx=0.03` (with `explore`, as a view key) and submit at `--spot 3`.

   The scored particle-find failed with stigY at −0.03.
5. **gap-particle, trench-floor hypothesis:**
   - Find a particle with `semhunt practice gap-particle --restart --alts 0`. Its `result.json` `choice`/`recentre_mid` gives x, y; it hits on about half of samples.
   - Better: use `explore` frames at 2000× with a 10 µs dwell across the combs, and find the bright speck in a gap by eye.
   - Then run `sweep gap-particle --at X,Y --mag 4400 --dz=-40:120:10 --dwell 8e-6 --roi 40`, and look at the frames to see where the speck is sharpest.
   - Submit at that focus with `--focus <abs>`.
   - Record the offset from the finger-top focus, which is the best `profile` dz in the same sweep.

## Session B: asic layers (about 45 min)
1. Start with `look asic b1 --views "0,0,100;0,0,800,f,c"`. Find the stepped window and its bands; known sample band positions are listed under "live facts" in `PROGRESS.md`.
2. On a fresh `explore track-crack --restart`, image each band at 800× and then 3000×.
   - Do this once at `hv=15000,det=bse` and once at `hv=5000,det=etd`.
3. Per band, note brightness, line pitch and width, and the step edges.
4. **Hypothesis:** the bands go from the top layer down, so M4 is the first exposed metal and M3 the next.
5. Submit a visible break (track-crack) or a bridging particle (track-short) on its own fresh run.

## Session C: cone-angle imaging (about 45 min)
1. Run `explore cone-angle --restart --views "0,0,100"`. The test area is the square pad beside the lens; convert its pixel to x, y.
2. Grid over:
   - `hv` 1000 / 2000 / 5000;
   - `det` etd / bse;
   - `tilt` 0 / 0.52 / 0.785 rad;
   - magnification 20–60 kx, with a `dwell` of 3–10 µs, using the `f,c` flags.
3. Pass criterion: individual pillar edges are visible.
4. If two tilts resolve:
   - measure the projected sidewall width at each tilt;
   - derive the sidewall angle from those widths and the 0.6 µm pillar height, writing the derivation into the addendum (this runbook gives no verified formula);
   - submit `--value <angle in rad>`.

## Session D: re-checking the postmortem claims (about 45 min)
1. Five runs of `semhunt practice particle-find --restart`. Record pass/fail, and from each `result.json` the answer-frame `sharp_ratio` and the `stig` values.
2. Three runs of `semhunt practice gap-particle --restart`. Record "at target" (correct or "target not sharp") against "not at the target".
3. For each claim in `POSTMORTEM.md`, "What it cost", mark it **supported**, **not supported** or **untested**, with the evidence.

## Notes template (`runs/addendum/notes.md`)
```
### <time> <session/step>
cmd: ...
dir: runs/...
settings: mag=, focus=, dz=, spot=, hv=, det=, tilt=, dwell=
looked at: <png names>
verdict: {exact twin output}
conclusion: confirmed / refuted / untested — ...
```

## End of the day
1. `semhunt status` shows no open sessions.
2. Fill in `ADDENDUM.md`.
3. Run the no-key check.
4. Commit.
