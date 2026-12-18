# Valency searches behind INSTRUMENT_WRITEUP.md

Run 2026-12-18 through the Valency MCP (`semantic_search_papers`, limit 6), using the CLI bridge from the first agent's repo (`sem-defect-hunt-agent/scripts/valency_mcp_bridge.py`). No tokens are stored here. Each file in `raw/` is the unedited JSON response, including Valency's own `confidence` and `top_similarity`.

| File | Query |
|---|---|
| `dof_mag.json` | scanning electron microscope depth of field inversely proportional to magnification and convergence angle |
| `dof_conv.json` | depth of focus scanning electron microscope aperture convergence semi-angle image sharpness |
| `spot_res.json` | SEM probe size spot size beam current trade-off resolution and signal to noise |
| `dwell_snr.json` | SEM dwell time frame averaging signal to noise ratio imaging small features |
| `af_noise.json` | autofocus sharpness metric robustness to noise in scanning electron microscopy images |
| `fe_resolution_nm.json` | SEM image sharpness criterion blur relative to feature size resolution assessment |
| `contamination.json` | electron beam induced carbon contamination deposition darkening scanned area SEM |
| `charging.json` | charging artifacts insulating samples SEM low accelerating voltage scan line streaks |
| `bse_subsurface.json` | backscattered electron imaging of buried subsurface interconnects integrated circuit higher beam energy |
| `trench.json` | SEM imaging bottom of high aspect ratio trench contact hole secondary electron signal loss |
| `edge_threshold.json` | SEM critical dimension metrology edge detection threshold linescan algorithm bias |
| `particle_size_sem.json` | particle size measurement from SEM images boundary definition uncertainty |
| `edge_effect.json` | secondary electron edge effect bright rim particle topographic contrast SEM |
| `sidewall_tilt.json` | measuring sidewall angle of nanostructures from tilted SEM images |
| `fresnel.json` | metalens nanopillar SEM characterization fabrication |
| `delayer.json` | integrated circuit reverse engineering delayering SEM metal layer imaging |
| `stage_coord.json` | automated SEM navigation stage coordinate pixel calibration image registration |
| `autonomous_sem.json` | autonomous scanning electron microscope agent closed loop defect search |
| `sim2real.json` | simulated SEM images domain gap noise model realistic simulation training |

`edge_effect`, `delayer` and `stage_coord` returned nothing the writeup relies on. They are kept so the record shows what was searched, not only what was cited.

The first agent's earlier claim ledger (2026-12-14/15, clusters A–H) is in the `sem-defect-hunt-agent` repo at `docs/research/valency-literature.md`.
