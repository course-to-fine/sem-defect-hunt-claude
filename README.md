# semhunt: an agent for the Universal SEM Defect Hunt

Team **Course to Fine**, Machine Learning for Microscopy Hackathon 3 (Dec 15–17, 2026).

`semhunt` drives the [Virtual SEM](https://virtual-sem-hackathon.bracara-photonics.com/guide?competition=sem-defect-hunt) from INL and Bracara Photonics through the nine tasks of challenge 3.2. Each task starts with a misaligned column at an unknown stage position, and the agent has to find or measure a defect. A scored attempt allows one try, at most 150 actions and 600 s.

Our focus is the process: build the instrument interface first, then treat every practice verdict from the twin as ground truth. The writeup is at [course-to-fine.github.io/writeup.html](https://course-to-fine.github.io/writeup.html).

Each scored verdict, read as analysis (details in [FINAL_REPORT.md](FINAL_REPORT.md) and [ADDENDUM.md](ADDENDUM.md)):

| Task | Twin verdict | What it tells us |
|---|---|---|
| patch-unetched | correct | A bright square inside the lens; three earlier answers had measured the dark central zone |
| pad-crack | correct | A thin dark line inside a bond pad, found by a 500× pad survey |
| particle-size | correct | The rim's 50% fall-off, after three other definitions were out of tolerance |
| patch-etched | correct | A dark square inside the lens, edge fit seeded with the expected size |
| particle-find | target not sharp | Located correctly; our autofocus chose a bad focus (reproduced on 1 of 9 later samples) |
| gap-particle | not at the target | No particle found, so a partial estimate went in; later found but never sharp |
| track-crack | not at the target | ASIC layers (M3/M4) never identified; generic fallback |
| track-short | not at the target | Same cause as track-crack |
| cone-angle | value out of tolerance | Pillars never resolved; only a prior was submitted |

## Read first

| File | What it is |
|---|---|
| [FINAL_REPORT.md](FINAL_REPORT.md) | Per-task results, what worked, what did not |
| [POSTMORTEM.md](POSTMORTEM.md) | Why the scored runs started 68 minutes early, and the fixes |
| [ADDENDUM.md](ADDENDUM.md) | Post-run practice probes that re-check the postmortem's claims |
| [POSTSCRIPT.md](POSTSCRIPT.md) | Last experiment, final practice standing, and where the project stops |
| [PROMPT.md](PROMPT.md) | The brief the agent ran under (six-hour autonomous run) |
| [PROGRESS.md](PROGRESS.md) | The agent's resume file, as it stood at the end of the run |
| [docs/OPERATOR_RUNBOOK.md](docs/OPERATOR_RUNBOOK.md) | Procedure for human-driven practice probes |
| [docs/INSTRUMENT_WRITEUP.md](docs/INSTRUMENT_WRITEUP.md) | How the instrument was run and what each defect took, checked against the literature (Valency) |

The code that produced the scored results is tagged [`freeze-v1`](https://github.com/course-to-fine/sem-defect-hunt-claude/tree/freeze-v1). Later commits add post-scored practice work and operator tooling.

## Run it

Needs [uv](https://docs.astral.sh/uv/) and Python 3.10 or later. The `semtwin` client is vendored in [`vendor/`](vendor/).

```bash
uv sync --group dev
uv run pytest -q                          # offline unit tests (17 pass)
uv run semhunt fake particle-find --seed 3   # one hunt on the built-in fake SEM
```

These commands need no network and no key. `uv run semhunt gate stage0` runs the tests plus three fake hunts. On current `main` it fails: 1 of 3 fake hunts is graded correct, and the other two "target not sharp". The fake SEM is an offline stand-in; only the live twin's verdicts count.

Live commands (`status`, `look`, `explore`, `practice`, `submit`, `sweep`, `scored`, ...) need a hackathon operator key. Put it in a `.env` file, which is gitignored:

```bash
SEMTWIN_KEY=...   # never commit or print this
```

`uv run semhunt --help` lists every command. Run outputs (traces, frames, the verdict ledger) go to `runs/`, which is gitignored.

> **Scored runs are one-shot and cannot be undone.** `semhunt scored <task> --confirm hunt-<task>` starts one immediately. It does not check the clock. The postmortem recommends a schedule check; it is not implemented here.

## Layout

| Path | Role |
|---|---|
| `src/semhunt/instrument.py`, `twin.py` | Traced instrument layer over the twin API; budget envelopes; stage readback |
| `src/semhunt/ops.py`, `metrics.py`, `imaging.py` | Focus ladders, sharpness metrics, frame acquisition |
| `src/semhunt/detect.py`, `geometry.py` | Detectors (particles, patches, cracks, gap lines) and pixel-to-stage conversion |
| `src/semhunt/tasks.py` | One scripted pipeline per task |
| `src/semhunt/live.py`, `operator.py`, `probe.py` | Live runners, practice-only operator tools, probe campaigns |
| `src/semhunt/fake.py`, `adversity.py` | Offline fake SEM and challenge-like start states |
| `tests/` | Offline tests; tests marked `live` hit the twin and are opt-in |

## Licence

The code in this repository is under the [MIT License](LICENSE). The vendored `semtwin` wheel in [`vendor/`](vendor/) keeps its own CeCILL-B licence and attribution terms.

## Credits

- The Virtual SEM and the `semtwin` client are by Diogo Aguiam and Joana Santos (INL, International Iberian Nanotechnology Laboratory), distributed under CeCILL-B. See [vendor/](vendor/).
- **Sponsors whose tools we used:** [Anthropic](https://www.anthropic.com/) (the agent was built and driven with Claude Code), [Valency](https://www.valency.io/) (the literature MCP behind the first agent's [claim ledger](https://github.com/course-to-fine/sem-defect-hunt-agent/blob/main/docs/research/valency-literature.md)), and INL / Bracara Photonics (the Virtual SEM).
- Thanks to all [MLM3 sponsors and supporters](https://kaliningroup.github.io/mic_hackathon_3/sponsors/). Listing them does not mean we used their products.
- Thanks to Teresa Head-Gordon (Chemistry, UC Berkeley), John Brewer (Astrophysics, San Francisco State University) and Raymond Esquerra (Chemistry, San Francisco State University), and to the MLM3 organizers.
- Author: [Brent Thorne](https://fractalclockwork.github.io/). The agent was built with Claude Code.
