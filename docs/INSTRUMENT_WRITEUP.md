# Operating the Virtual SEM, and what each defect took

Team Course to Fine, MLM3 challenge 3.2. Written 2026-12-18, after the scored run (`FINAL_REPORT.md`), the practice probes (`ADDENDUM.md`) and the last experiment (`POSTSCRIPT.md`).

This document covers two things:
1. How the agent ran the instrument.
2. What it took to find, or fail to find, each of the nine defects.

Every result comes from a verdict the twin returned. Each operating claim is then checked against the published SEM literature, using the [Valency](https://www.valency.io/) literature MCP.

## How the literature was used

- **Searched after the run.** The searches were run on 2026-12-18. This agent's design was driven by the twin's verdicts, not by papers. The literature here tests whether what we learned from the twin matches known SEM behaviour; it did not shape the scored code. (The first agent, `sem-defect-hunt-agent`, did use Valency at design time; its ledger is cited where relevant.)
- **Provenance.** 19 semantic searches; the raw responses are in [`docs/valency/raw/`](valency/raw/), and the queries in [`docs/valency/README.md`](valency/README.md). Every paper cited below appeared in those results, and each claim attributed to a paper is taken from its abstract as Valency returned it.
- **Tags.** Each claim carries one tag, using the first agent's scheme:

| Tag | Meaning |
|---|---|
| `historic_confirm` | Matches a known SEM result |
| `consistent_nuance` | Same direction; different instrument, sample or scale |
| `literature_gap` | No comparable published result found; do not read as a discovery |
| `twin_fact` | A property of this twin's API or grader, learned from verdicts; not a physics claim |

## Part 1: operating the instrument

### 1.1 Starting state: undo the misalignment in one action
Each challenge starts with the column misaligned at an unknown stage position: tilt, rotation, beam shift, stigmation and focus are all off. `ops.recover` puts everything back in **one batched set** (one action):
- tilt, rotation, beam shift and stig set to 0;
- focus set to the working distance readout;
- column alignment knobs (gun tilt/shift, aperture, scan) set to 0;
- detector and kV chosen per task, resolution 1024×768.

Tag: `twin_fact`. The twin counts actions, so batching matters. The solved scored runs used 24–56 actions out of 150.

### 1.2 Navigation: pixels to stage from readbacks
Targets are picked in an image and converted to a stage move with `x = x0 − (u − 512)·px`, where `px = hfw/1024` and `hfw = 0.127 m / mag`. x0 and y0 come from the *readback* stage position, not the commanded one. Measured centring error was 1.3 px. Locate answers landed inside the 1.5–3 µm tolerances.

Tag: `twin_fact`. Valency's registration results (`stage_coord.json`) cover image-to-image alignment, not this kind of stage calibration, so none is cited.

### 1.3 Probe size: survey with a big spot, answer with a small one
**What the twin showed.** On particle-find, the same frame at the same focus was graded "target not sharp" at spot 6 and "correct" at spot 3. After that change, the agent surveys at spot 6 (signal) and takes the answer frame at spot 3, re-levelling brightness and contrast.

**Literature.**
- Joy & Pawley (1992) list three limits on SEM resolution: the probe diameter, the beam–specimen interaction volume, and the Poisson statistics of the signal.
- A larger spot buys signal (fewer Poisson-limited pixels) and costs probe diameter. That is the trade we were forced into.

Tag: `historic_confirm`.

### 1.4 Dwell and noise under a clock
**What the twin showed.**
- Frames are noisy. Raising the gap-particle tile dwell from 3 µs to 10 µs was one of three changes that took detection from failing to reaching the target on 3 of 6 samples.
- Acquire takes about 1.8 s regardless of frame time, so the action count, not dwell, is the scarce resource.

**Literature.**
- Trampert et al. (2018) frame the same problem: under a fixed acquisition-time budget, shot noise (low SNR) has to be traded against acquisition time.
- The SNR review by Sim et al. (2025) covers noise sources and hardware/software ways to raise SNR.
- Both were already keepers in the first agent's ledger (cluster G).

Tag: `historic_confirm` for the trade-off. The specific dwell values that work on this twin are `twin_fact`.

### 1.5 Focus metrics in noise
**What the twin showed.**
- At high magnification on flat, noisy targets, the fast 256×192 focus ladders scored with 2-D gradient energy returned noise.
- A *profile* metric (average along the line direction, then 1-D derivative energy) gave clean focus curves on comb fingers at 3000–6000×.
- The last experiment (POSTSCRIPT, experiment E) scored a band-pass window on a single noisy frame per focus step. Its curves peaked only 1.2–1.5× above the floor, and it passed 1 of 8 live samples.

**Literature.**
- Rudnaya et al. (2010) compared autofocus functions on SEM through-focus series. Derivative- and Fourier-based functions were generally better than statistical or histogram ones, and one extra parameter could change quality dramatically.
- Oho et al. (2004) treat focusing in *extremely noisy* SEM conditions as its own problem, solved with a covariance metric from a special scan.
- Ishitani & Sato (2006) found that random noise degrades measured resolution more for narrower edges (in pixels).

So the failure mode is known: a derivative metric is the right family, but on single noisy frames, and worst on small targets, it needs averaging. Our profile metric averages along lines. That is consistent with the literature, not a new result.

Tag: `historic_confirm` for noise sensitivity; `consistent_nuance` for the profile metric.

### 1.6 What "sharp" means to the grader
**What the twin showed.** Particle-find focus offsets from the pipeline's focus, each with a dz = 0 control on the same sample (ADDENDUM, A):

| Magnification | Passed | Failed "not sharp" |
|---|---|---|
| 3933× | +80 µm | |
| 4343× | +40 µm | |
| 5325× | | ±200 µm |
| 16 605× | | ±80 µm |

The tolerance shrinks as magnification rises. Stig anywhere within ±0.03 passed (A4–A6).

**Literature.**
- The direction is standard geometric optics: SEM depth of field is set by the convergence angle and the size of the smallest blur you can see, which is about one pixel, and pixel size falls as 1/mag.
- Valency did not return a paper that states this scaling directly. The nearest hits were Boyde (2005), who treats the SEM's depth-of-field limit as the reason for through-focus stacks, and Ishitani et al. (2001), who show that aperture shape trades depth of focus against contrast.
- Blackburn & Sasaki (2020) relate the particle diameter, SNR and beam width needed to resolve a particle. That supports the POSTSCRIPT hypothesis that the grader's tolerance tracks *target size* as well as magnification: the sub-µm gap particle may need focus within 5–25 µm, not 80–200 µm.

Tag: `consistent_nuance` for the 1/mag direction. The grader's actual rule is `twin_fact` and only partly known: two magnifications bracketed, nothing on gap-particle passed.

### 1.7 Dose: contamination and charging
**Contamination.** Repeated high-magnification scans left a dark footprint on the target.
- Lau et al. (2009) and Knox (1976) describe electron-beam-induced carbon deposition as a long-known side effect, growing where the beam dwells.
- But on the twin, 15 extra frames on a particle at about 3400× and then a submit was still correct (A8). The footprint is real; at that dose it did not cost a verdict.

Tag: `historic_confirm` for the footprint; the verdict impact was refuted at the tested dose (`twin_fact`).

**Charging.** On the metalens at 3–5 kV, frames showed horizontal scan-line streaks. At 5 kV the profile metric scored those frames 100–1000× higher than clean ones, so a focus step on that metric alone picks the artefact.
- Cazaux (2004) reviews charging of insulators in SEM and its dependence on beam energy.
- Thong et al. (2002) and Suzuki & Oho (2013) reduce charging artefacts by changing the scan pattern (vector scan, special raster), combined with low kV.
- Park et al. (2025) note the trade: fast scans avoid charging but are noisy, and slow scans charge.

The twin reproduces this physics, and our metric did not account for it.

Tag: `historic_confirm`.

### 1.8 Detector and kV: BSE sees below the surface
On the asic stepped window, 15 kV BSE showed fine *horizontal* wires in bands where 5 kV SE showed only mottled surface (ADDENDUM, B).
- Piňos et al. (2017) measured BSE information depth directly against FIB sections of buried features, across beam energies of a few keV.
- Postek et al. (2001) discuss backscattered (low-loss) imaging for integrated-circuit metrology, against the charging and beam-interaction effects of SE signals.
- Higher-energy BSE reaching buried wiring is expected.

Tag: `historic_confirm`. Which band is M3 or M4 was never confirmed by a verdict.

## Part 2: what each defect took

Scored results come from the twin's `/v1/scores/me`. Practice counts are correct verdicts over submits, from `runs/ledger.jsonl`. **Final: 3597.12, 4 of 9.**

### patch-unetched: solved (943.48; 24 actions, 22.1 s server time)
**Pipeline.**
1. 3 kV ETD at 100×; the lens is the largest bright disc.
2. Look for a **bright** square inside the lens.
3. Zoom so the square spans about 40 % of the field.
4. Edge fit, seeded with the expected size, gives the side length.

**What it took.**
- Three wrong answers ("value out of tolerance") had measured the dark central Fresnel zone.
- Before that, a prior of 59.9 µm had measured the square *beside* the lens, which turned out to be the pillar test area.
- The verdicts settled the semantics: unetched = bright square inside the lens.

**Literature.** None needed: these were the twin's task semantics. Valency's metalens hits (Baracu et al. 2021) describe real metalenses as fields of sub-µm pillars, which is consistent with the side square being a pillar test area.

### patch-etched: solved (843.97; 28 actions, 29.2 s)
Same pipeline as patch-unetched, looking for a **dark** square. The zone rings are also dark-banded at 1400×, so an unconstrained edge fit locks onto them. Seeding the fit with the expected size fixed it. Passed practice twice, then the scored run.

### pad-crack: solved (913.9; 52 actions, 48.2 s)
**Pipeline.**
1. 5 kV ETD at 100×; find the bond pads.
2. Survey the pads at 500×, two per frame where they fit.
3. Look for a thin dark line inside a pad mask.
4. Zoom so the crack spans about a third of the field; focus at twice that magnification, then take the answer frame.

**What it took.** Exploration on a practice sample to learn what the crack looks like. After that, the first submit on each of two fresh samples was correct.

**Literature.** Valency's defect-inspection results (the systematic review by Dehaerne et al. 2024; their RL localisation work, 2023) are image-analysis methods on already-acquired SEM images. That review was already a keeper in the first agent's cluster H, noted there as "CV ≠ knobs": it does not prescribe how to run the column. A scripted pad survey is ordinary practice; there is nothing novel to claim. Tag: `consistent_nuance`.

### particle-size: solved (895.77; 56 actions, 56.7 s)
**Pipeline.**
1. Two 100× frames at y = ±0.28 mm cover the whole stage; collect candidate particles.
2. Visit the top candidates at mid magnification and keep the largest round one, capped at 50 µm.
3. Focus and stig at twice the answer magnification; take the answer frame at spot 3.
4. Diameter = the **50 % fall-off of the rim's radial profile** (`detect.radial_edge`).

**What it took.**
- Three edge definitions gave 10.56, 8.51 and 11.09 µm, all "value out of tolerance". The fourth, the 50 % fall-off, was correct.
- Two more failures on the way: a 79 µm device disc was picked as the particle (hence the 50 µm cap), and a defocused answer frame.

**Literature.**
- Salvat-Pujol & Villarrubia (2019) note that conventional SEM width measurements assign the boundary with an *arbitrary* criterion, "e.g., a 50 % threshold crossing", and use simulation to estimate its error.
- Crouzier et al. (2019) make the same point for nanoparticle diameters: the boundary definition is the critical, uncertain step.
- Yañez et al. (2003) show that measured particle area changes with kV.

So the grader's edge convention matches the field's conventional one, and our three wrong answers are the boundary-definition uncertainty those papers describe. Tag: `historic_confirm`.

### particle-find: lost in scoring ("target not sharp", 0), later understood
**Pipeline.** The particle-size pipeline; the answer is the silhouette centroid.

**What happened.**
- Practice passed twice. The scored run located the right particle but was graded "target not sharp".
- The postmortem blamed stig at its −0.03 bound. The addendum refuted that: stig within ±0.03 passed.
- The cause was our own autofocus. On 1 of 9 conclusive samples (A3), even dz = 0 at the pipeline's focus was "not sharp", which reproduces the scored failure.
- A wide single-frame ROI sweep was tried next (POSTSCRIPT, E). It passed 12 of 12 on the offline fake SEM and 1 of 8 on the twin.

**Literature.**
- The autofocus failure is the noise problem in 1.5 (Rudnaya et al.; Oho et al.).
- The fake-to-twin gap is a noise-model gap. Estimating SEM noise is a research topic of its own (Rahman et al. 2025, *EstimateNoiseSEM*), and a fake SEM with a cleaner focus curve will reward the wrong method.

Tag: `historic_confirm` for the autofocus failure; `twin_fact` for the fake-to-twin gap.

### gap-particle: never passed (0 of 40 practice submits)
**Pipeline.**
1. 5 kV ETD at 100×; find the comb-drive regions by their horizontal stripe texture.
2. Tile them at 2000×, with the dwell later raised to 10 µs.
3. Detect a bright speck inside a gap: `detect.gap_line_peaks` averages across the gap's width and searches along its length; columns that repeat across tiles are rejected (finger tips line up).
4. Focus beside the target, then answer at 4000–12 000×.

**What it took and where it stopped.**
- Detection reached the particle on 3 of 6, then 3 of 4, fresh samples.
- Every submit at the particle was "target not sharp":
  - focus −100 to +200 µm from the finger tops at 4400×;
  - 12 000×;
  - spot 1.
- That rules out simple defocus over the range the particle-find tolerances would suggest.

**Literature, and two untested levers it points to.**
- **Signal from a trench floor is weak.** Sun et al. (2019) show by Monte Carlo that the BSE signal from inside a high-aspect-ratio hole falls *exponentially* with depth, and propose high-energy BSE for imaging the bottom. If the particle sits on the trench floor, a 5 kV ETD frame of it is signal-starved, so noisy, so hard to focus and possibly graded soft. Higher kV with BSE was never tried on this task.
- **Tolerance may scale with target size.** Blackburn & Sasaki (2020) tie the beam width needed to resolve a particle to its diameter. A sub-µm particle may need much tighter focus than a several-µm one, within about 5–25 µm. The probes stepped in 35–100 µm.

Tag: `consistent_nuance`. These are hypotheses with literature behind them, not results.

### track-crack and track-short: never passed (asic)
**Pipeline.**
1. 15 kV BSE; find the stepped window at 100×.
2. Tile up to 12 frames at 800×.
3. Flag compact blobs that break the line pattern (residual against row and column medians).
4. Refine at 2500× and 6000×.

This was a generic fallback, because the task needs a defect *in a specific layer*: a break in an M4 wire, or a particle bridging two M3 wires. The scored verdicts were "not at the target".

**What it took and where it stopped.**
- The band layout differs between samples.
- 15 kV BSE separates bands of vertical wires from bands of horizontal wires (1.8), which fits alternating routing layers.
- No verdict ever tied a band to M3 or M4.

**Literature.**
- BSE depth sensitivity (Piňos et al.; Postek et al.) supports using 15 kV BSE to see the layers.
- Valency's IC-imaging hits (`delayer.json`) are about physical delayering and segmenting metal lines, not about naming a layer from a top-down image.

Tag: `historic_confirm` for the imaging choice; `literature_gap` for layer identification from a single top-down view. One verdict per band type is the only route we know.

### cone-angle: never measured (prior only, "value out of tolerance")
**What it took.**
- The pillars of the metalens test area were never resolved.
- The grid covered 1, 2 and 5 kV × ETD and BSE × tilt 0, 0.52 and 0.785 rad, all at 30 kx. Every frame was featureless or showed charging streaks.
- A prior of 0.1 rad was submitted so the task was not left blank.

**Literature.**
- **Not magnification-limited (if the twin's pillars resemble real ones).** Baracu et al. (2021) report silicon metalens pillars about 230 nm wide at 835 nm pitch. At 30 kx a pixel is 0.127 m / 30 000 / 1024 ≈ 4 nm, so such a pillar would span about 55 px. The blocker was contrast, i.e. charging (1.7).
- **An angle without tilt.** Lee et al. (2013) measure sidewall angle top-down, from the edge width in the image and the known feature height: the edge narrows as the sidewall steepens. The task's 0.6 µm pillar height would let that work without tilt, *once pillars are resolved*.
- Arat et al. (2019) extract step height from top-down SE images, another route that avoids tilt.

Next untried levers: charge-reducing scans (Thong et al.; Suzuki & Oho), ≤ 0.5 kV, line averaging.

Tag: `consistent_nuance`. Measurement path known in the literature; imaging prerequisite unmet.

## Summary: claims and their support

| Claim | Evidence on the twin | Literature (via Valency) | Tag |
|---|---|---|---|
| Small spot for the answer frame, big spot for survey | spot 6 "not sharp", spot 3 correct, same frame | Joy & Pawley 1992 | `historic_confirm` |
| Dwell/SNR is a budgeted trade | 10 µs tiles enabled gap detection | Trampert et al. 2018; Sim et al. 2025 | `historic_confirm` |
| Single-frame gradient focus fails in noise; averaging helps | ladders return noise; profile metric clean; E: 1 of 8 | Rudnaya et al. 2010; Oho et al. 2004; Ishitani & Sato 2006 | `historic_confirm` |
| Focus tolerance shrinks with magnification | +80 µm passes at 3.9 kx; ±80 µm fails at 16.6 kx | Boyde 2005; Ishitani et al. 2001 (indirect) | `consistent_nuance` |
| Tolerance may scale with target size | gap particle never sharp | Blackburn & Sasaki 2020 | `consistent_nuance` (hypothesis) |
| Beam leaves a contamination footprint | dark footprint seen; 15 frames did not change verdict | Lau et al. 2009; Knox 1976 | `historic_confirm` / refuted for verdicts |
| Metalens charges; streaks fool focus metrics | 3–5 kV streaks; metric ×100–1000 | Cazaux 2004; Thong et al. 2002; Suzuki & Oho 2013; Park et al. 2025 | `historic_confirm` |
| 15 kV BSE shows buried wiring | horizontal wires visible only in BSE | Piňos et al. 2017; Postek et al. 2001 | `historic_confirm` |
| 50 % threshold is the boundary convention | 3 other definitions out of tolerance; 50 % correct | Salvat-Pujol & Villarrubia 2019; Crouzier et al. 2019 | `historic_confirm` |
| Trench-floor particle is signal-starved | not tested | Sun et al. 2019 | `consistent_nuance` (hypothesis) |
| Sidewall angle from top-down edge width | not tested (pillars unresolved) | Lee et al. 2013; Arat et al. 2019 | `consistent_nuance` (path) |
| A quantified agent on this twin's nine tasks is published | — | not found; nearest are AutoRASOR (Zhang et al. 2026), RL localisation (Dehaerne et al. 2023), DL autofocus (Lee et al. 2021) | `literature_gap` |

**Non-claims.**
- Nothing here is a discovery about SEM physics. Where the twin agreed with the literature, the twin reproduces known behaviour.
- The grader's rules (sharpness, edge convention, the meaning of M3/M4) are learned from verdicts, and only as far as the verdicts go.

## References
All retrieved through Valency on 2026-12-18; the file in `docs/valency/raw/` that holds each one is in brackets.

- Arat, K. T. et al. (2019). Estimating step heights from top-down SEM images. doi:10.1017/S143192761900062X [sidewall_tilt]
- Baracu, A. M. et al. (2021). Silicon metalens fabrication from electron beam to UV-nanoimprint lithography. doi:10.3390/nano11092329 [fresnel]
- Blackburn, A. M. & Sasaki, T. (2020). Particle diameter, signal-to-noise ratio and beam requirements for extended Rayleigh resolution measurements in the SEM. doi:10.1093/jmicro/dfaa018 [dof_mag]
- Boyde, A. (2005). Improved depth of field in the scanning electron microscope derived from through-focus image stacks. PMID 15612201 [dof_conv]
- Cazaux, J. (2004). Charging in scanning electron microscopy "from inside and outside". PMID 15473270 [charging]
- Crouzier, L. et al. (2019). A new method for measuring nanoparticle diameter from a set of SEM images using a remarkable point. doi:10.1016/j.ultramic.2019.112847 [particle_size_sem]
- Dehaerne, E. et al. (2023). Benchmarking feature extractors for reinforcement learning-based semiconductor defect localization. arXiv:2311.11145 [autonomous_sem]
- Dehaerne, E. et al. (2024). SEM-based automatic defect inspection for semiconductor manufacturing: a systematic review. arXiv:2409.06833, doi:10.1117/1.JMM.24.2.020901 [autonomous_sem]
- Ishitani, T. et al. (2001). Beam characteristics for various sizes of annular aperture on scanning electron microscope. PMID 11463194 [dof_conv]
- Ishitani, T. & Sato, M. (2006). Influence of a combination of random noise and pattern-edge width (in pixels) on contrast-to-gradient image resolution in SEM. PMID 17172265 [fe_resolution_nm]
- Joy, D. C. & Pawley, J. B. (1992). High-resolution scanning electron microscopy. PMID 1481281 [spot_res]
- Knox, W. A. (1976). Contamination formed around a very narrow electron beam. PMID 1028185 [contamination]
- Lau, D. et al. (2009). Electron-beam-induced carbon contamination on silicon. doi:10.1017/S1431927609991206 [contamination]
- Lee, S. et al. (2013). A technique for the non-destructive EUV mask sidewall angle measurement using SEM. PMID 24266186 [sidewall_tilt]
- Lee, W. et al. (2021). Robust autofocusing for SEM based on a dual deep learning network. doi:10.1038/s41598-021-00412-5 [autonomous_sem]
- Oho, E. et al. (2004). Metrics for focusing in extremely noisy scanning electron microscopy condition. PMID 15283247 [af_noise]
- Park, H. et al. (2025). Deep learning denoising enables rapid SEM imaging under charging conditions. doi:10.1038/s41598-025-33273-3 [sim2real]
- Piňos, J. et al. (2017). About the information depth of backscattered electron imaging. doi:10.1111/jmi.12542 [bse_subsurface]
- Postek, M. T. et al. (2001). Application of the low-loss SEM image to integrated circuit technology. Part 1. PMID 11587322 [bse_subsurface]
- Rahman et al. (2025). EstimateNoiseSEM: deep learning based noise estimation of SEM images. doi:10.1016/j.ultramic.2025.114192 [sim2real]
- Rudnaya, M. E. et al. (2010). Evaluating sharpness functions for automated scanning electron microscopy. doi:10.1111/j.1365-2818.2010.03383.x [af_noise]
- Salvat-Pujol, F. & Villarrubia, J. S. (2019). Conventional vs. model-based measurement of patterned line widths from SEM profiles. doi:10.1016/j.ultramic.2019.112819 [edge_threshold]
- Sim, K. S. et al. (2025). Signal-to-noise ratio in scanning electron microscopy: a comprehensive review. arXiv:2510.07886 [dwell_snr]
- Sun, W. et al. (2019). Depth-correlated backscattered electron signal intensity for 3D-profile measurement of high aspect ratio holes. doi:10.1093/jmicro/dfz026 [trench]
- Suzuki, K. & Oho, E. (2013). Special raster scanning for reduction of charging effects in SEM. doi:10.1002/sca.21112 [charging]
- Thong, J. T. et al. (2002). Reduction of charging effects using vector scanning in the SEM. PMID 11770935 [charging]
- Trampert, P. et al. (2018). How should a fixed budget of dwell time be spent in SEM to optimize image quality? arXiv:1801.04085 [dwell_snr]
- Yañez, M. J. et al. (2003). Changes in particle area measurements due to SEM accelerating voltage and magnification. PMID 12845573 [particle_size_sem]
- Zhang, K. et al. (2026). AutoRASOR: autonomous rapid scanning electron microscope operator. arXiv:2609.22411 [autonomous_sem]
