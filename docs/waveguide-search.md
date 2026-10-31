# Waveguide search

`scripts/search/waveguide_search.py` searches WaveOpt's waveguide geometry with the BEM. The problem each search
solves (targets, builds, shape families, knob ranges, validity rules) is a **spec** in `scripts/search/specs/`:

| Spec | Run | Problem |
|---|---|---|
| `wgs2` | *Waveguide search 2.0*, 2026-10-27/28 | Rectangular two-half concrete castings for the 002 (free-standing DE250) and 006 (SB26ADC in the cabinet baffle) builds. Raw results in gooey-audio/speakers PR #31 (`research/waveguide-search-2`). |
| `wgs3` | *Waveguide search 3*, 2026-10-31 | Free-standing elliptical DE250 horns (no baffle), flange or rolled-lip front, sized only by a quadrant TPU mould that fits a Bambu Lab A1. |

Browse the published runs at **`/findings`** on the hosted studio:

- **Searches** lists every run with the constraints it was given, what it was allowed to vary (knob ranges), its
  budget and its limits.
- **Library** lists every simulated design of every run with a tiny 3D thumbnail, filterable by search, mount, mouth
  shape and front, and sortable by score, coverage error or size.
- Each **run** shows its designs on a coverage-error vs. score plot and the shortlist with polars and casting checks.

**Open in waveguide modeller** sends any design to `/studio#d=…`.

## How a search is stored

| File (under `web/public/findings/`) | Written by | What |
|---|---|---|
| `index.json` | `findings`, `meta` | One entry per run: title, dates, spec, question, tags (mounts, mouth shapes, fronts, drivers), constraints, limitations, targets, budget, WaveOpt commit, design count. |
| `<run>/run.json` | `findings` | Everything the run page shows, plus `search`: the spec's constraints and limitations and the knob ranges and budget it ran with. |
| `<run>/<build>-points.json` | `findings` | Every solved design with its curves and design JSON. |
| `<run>/library.json`, `<run>/thumbs/*.webp` | `scripts/search/library.py` | One compact row per design and 96 px thumbnail sprite sheets (16 × 16 tiles). |

A spec module defines `TARGET_H/V`, `BAND`, `BUILDS`, `FAMILIES`, `COMMON_KNOBS`, `build_design()`, `reasons()`
(rejections on top of WaveOpt's instant checks), `casting_checks()` and `SEARCH`, the metadata for the explorer
(`question`, `constraints`, `limitations`, `tags`). `meta --spec S --run-id R` republishes that metadata and the
library for a run without its raw results; that is how wgs2 got its entry.

The library works from the published files only. Thumbnails are the printable body from the WaveOpt geometry when
the library was built (`wg print`, preview tier, cached by design hash in `runs/.thumbcache`), so for wgs2 they show
the current slim outer body, not the one the run solved.

## Mount mode in past searches

Mount mode (`baffle` or `free`) has never been a search parameter; each build fixes it.

- **wgs2 / 002** was free-standing (`free`) throughout, but it was solved on 76a19e8, before the free-mount BEM mesh
  fix (#26). BEAT needed the duplicate-vertex repair on 43 solves. Re-solving the six candidates on `main` moved scores
  by −0.3 to +0.8 points and coverage error by ≤ 0.005 oct.
- **wgs2 / 006** was in the cabinet baffle (`baffle`), and its meshes are unchanged.
- **wgs3** is free-standing only, solved after the fix.

## wgs2: Waveguide search 2.0

The first run covered the gooey-audio 002 and 006 speakers. It ran from the speakers repo against a pinned WaveOpt,
on 2026-10-27 and 2026-10-28; its spec is now `specs/wgs2.py`.

### Problem

| | 002 | 006 |
|---|---|---|
| Driver | B&C DE250, 25.4 mm exit, 0° wall angle | SB Acoustics SB26ADC with the faceplate removed (*assumed* dome and pocket geometry) |
| Mount | free-standing casting (`mount.mode: free`) | flush, centred in the 006 cabinet baffle (304.8 × 539.75 × 317.5 mm) |
| Casting W × H incl. flange | 210–230 × 145–175 mm, W/H 1.3–1.6 | same |
| Total depth incl. rear mount | ≤ 120 mm | ≤ 90 mm |
| Target | 100° H × 70° V (−6 dB), 1.6–16.5 kHz | same |

The casting splits at the horizontal plane through the throat. Every design has 180° rotational symmetry:

- even flute counts;
- even signed-crease harmonics;
- even petal counts;
- no spiral organic flow.

So the upper and lower halves are one mould part, cast twice.

### Method

1. **Sample.** Each family draws a Latin hypercube (`scipy.stats.qmc`, seed `20261027 + 1000·build + index`) until
   48 designs pass:
   - WaveOpt's instant checks: no invalid parameters, `pinch`, `mouth_angle` or `sharp_crease`;
   - the casting bounds and the depth cap;
   - the symmetry rule above.

   Rejections are kept with their reasons.

   | Family | What varies, beyond the shared knobs |
   |---|---|
   | RR, SE | rounded rectangle / superellipse |
   | RRF, SEF | the same plus 12–24 shallow flutes |
   | XR | softened Cross Ribs: eight peak creases and eight flutes |
   | TR (002) | mildly twisted soft ribs |
   | UR (006) | the same ribs untwisted |
   | OP | organic petals |
   | OC | organic current: Cross Ribs bent along mirrored flow |
   | OB | organic bloom: ribs with petals and flow |

   The shared knobs are overall width and height, flange margin, depth, guide fraction, OS k, termination s, n and
   H/V difference, and morph rate. For 006 the throat angle varies too.
2. **Screen** every valid sample at the Quick tier. Two numbers come out:
   - the studio **score** (`metrics.py`);
   - the **coverage error**: the RMS over log frequency of log2(beamwidth ÷ target), H and V combined, over the
     band, in octaves. 0.1 oct is about ±7 %.
3. **Local search.** Each family gets two coordinate-search runs in its unit cube, 20 Quick solves each:
   - a *coverage* run minimises coverage error, with a penalty for each point of score below the family median;
   - a *quality* run maximises score, with a penalty for coverage error above the family median.
4. **Rescore** the start and the best design of every run at the Full tier.
5. **Select** six candidates from the Pareto front of (coverage error, score): at most one per family, then ranked by
   normalised score minus normalised coverage error.
6. **Check:**
   - local horn-bem cross-check at the Full tier;
   - for 006, a solve at the real tweeter height;
   - mesh refinement with `scripts/dev/bem_convergence.py`;
   - the casting cut at y = 0 with manifold3d: watertight, one body per half, exact reassembly, and the two halves
     identical after a 180° turn.

### Results (rev 2, 2026-10-28)

Each build screened 432 samples, ran about 370 local-search solves and rescored 36 finalists at the Full tier. All
12 exported castings pass the checks.

| 002 (DE250, free-standing) | Full score | Coverage error | Mean H × V |
|---|---|---|---|
| #1 mildly twisted ribs | 86.9 | 0.167 oct | 91° × 77° |
| #2 organic petals | 85.3 | 0.161 | 92° × 76° |
| #3 organic current | 84.2 | 0.170 | 93° × 78° |
| #4 smooth rounded rectangle | 84.3 | 0.184 | 92° × 78° |
| #5 organic bloom | 86.3 | 0.215 | 95° × 83° |
| #6 smooth superellipse | 84.3 | 0.196 | 100° × 83° |

| 006 (SB26ADC, centred in the cabinet) | Full score | Coverage error | Mean H × V |
|---|---|---|---|
| #1 shallow-fluted superellipse | 68.0 | 0.304 oct | 97° × 79° |
| #2 soft ribs (untwisted) | 70.2 | 0.346 | 99° × 83° |
| #3 shallow-fluted rounded rectangle | 70.2 | 0.374 | 83° × 68° |
| #4 organic current | 65.2 | 0.338 | 99° × 81° |
| #5 smooth rounded rectangle | 66.8 | 0.398 | 92° × 73° |
| #6 smooth superellipse | 57.3 | 0.293 | 96° × 81° |

- **002** meets both coverage targets with every candidate. Its mesh refinement passes the 2 % / 2 % / 2° screening
  tolerances, except for the organic designs at 16 kHz, which miss by 0.2 %.
- **006** stays in the Fair range. Below about 3 kHz the shallow guides are too wide (up to about 135° vertical);
  above about 10 kHz the dome beams. Mesh refinement fails at 16–20 kHz.
- The earlier C4 Cross Ribs scores 92.3 under 002's conditions, but it is square (95° × 95°). Its coverage error is
  0.32 oct, worse than every 002 candidate.

### Learnings for the next run

#### Compute and infrastructure

- **Use the GPU.** BEAT on a RunPod GPU took about 2.5–3.5 s per Quick or Full solve, with or without symmetry.
  Local horn-bem on a 4-vCPU VM is far slower. The 006 cabinet alone made it about 90 s per Quick and about 20 min
  per Full solve, roughly 17 h for 006 against about 1 h on the GPU. The two runs cost about $1 and $1.60.
- **RunPod is the weak link.** Fix these in `runpod/session.py` rather than per run:
  - The `waveopt-beat` network volume is in EU-RO-1, where stock was often zero.
  - `allowedCudaVersions` matched no host at all, for any version, on 2026-10-27 and 2026-10-28.

  The search fell back to any datacenter with a pod-local volume and no CUDA filter. That costs about 10–13 min of
  Julia/BEAT install per boot, and the worker still refuses to report ready unless CUDA loads. Transient API
  disconnects during boot should re-attach to the pod, not replace it; the script now does that. Consider:
  - a fallback datacenter list or a second volume;
  - dropping the CUDA filter in favour of the worker's own check.
- **The BEAT mesh crash is fixed upstream.** BEAT 0.2.0 crashed (`remap_shared_edge` BoundsError) on free-mount
  meshes with a zero-area band at the flange edge. #26 fixed this in the mesher. The script's `clean()` repair is now
  only a safety net: 43 solves needed it across both runs.

#### Reproducibility

- **Geometry moved after the run.** The slim printed mount and `print.max_overhang_deg` (default 90, a ball-offset
  wall) changed every design's printed body, and #26 changed free-mount BEM meshes.
  - **006** (baffle mount): its BEM meshes are unchanged.
  - **002** (free-standing, where the body radiates): re-solving the six candidates on `main` (horn-bem, Full tier)
    moved scores by −0.3 to +0.8 points and coverage error by ≤ 0.005 oct.

  Record the WaveOpt commit with every result; the script does this and refuses a dirty checkout. Set
  print/outer-body parameters explicitly in the base designs, so new defaults can't change the searched geometry.
- **Every solve is cached by design hash** in `<out>/.cache/jobs`, so restarts are cheap. Keep the out directory
  between stages.

#### Search space

- **Don't add a draft threshold for compression drivers.** A 0° exit has zero wall slope at the throat, so
  `min_flare_slope ≥ 0.03` rejected about 88 % of the 002 draws. It only filtered on OS k. The `pinch` check is
  enough for an axial release.
- **Organic families need oversampling.** Deep petals and strong swells pinch, so only 25–33 % of OP/OB draws were
  valid. That costs nothing, since geometry checks take milliseconds.
- **Organic shapes helped 002 but not 006.** For 002 they took three of six places, and petals had the lowest coverage
  error. For 006 only organic current made the shortlist.
- **006 needs more freedom or better inputs:**
  - The 90 mm depth cap leaves at most 86 mm of horn. Consider a deeper body behind the baffle, or a larger throat
    angle range.
  - The dome geometry is assumed. Measure the bare SB26ADC first.
  - Moving to the real tweeter height costs up to 3.6 points; search there directly.
- **Add a screw-ledge constraint for baffle mounts.** Every 006 candidate leaves less than the current 1 in screw
  ledge vertically, and one leaves none. Add a validity check on the body width just under the flange.

#### Optimiser

- **Give local search more budget.** Most of its 20-solve runs were still improving on the last step. On the GPU,
  40–60 solves per run, or Nelder–Mead or CMA-ES, cost minutes.
- **The Quick objective can mislead.** The twisted-ribs coverage run improved its Quick coverage error but lost 3.9
  points at Full. Keep the start points among the finalists, as the script now does. Consider running the last steps
  at the Full tier, which costs about the same on the GPU.
- **Score alone is a trap.** The Cross Ribs reference scores 92 but misses the coverage target by 0.32 oct. Keep the
  coverage error as a separate objective, or fold it into a weighted objective deliberately.
- **One-per-family selection hides good siblings.** `002-OP-La019` had the study's lowest coverage error (0.153 oct,
  Full score 84.5) but was not shown. The explorer shows all finalists; consider allowing two per family.

#### Accuracy

- **Refine the mesh on finalists.** 002 passes refinement; 006 and the organic designs fail at 16–20 kHz. `main` now
  has a BEM mesh-scale control (#31): rescore the finalists at a finer scale, not only the default Full mesh.
- **Two solvers agree, which is not validation.** BEAT and horn-bem agree within 2.8 points, and horn-bem reads the
  organic designs 1.2–2.3 points lower. Agreement doesn't validate either one. Use the DE250 bench-validation horn
  (#30) to compare measured and BEM results before trusting high-frequency detail.

## Running a search

```bash
cargo build --release -p horn-cli -p horn-bem          # and scripts/setup-local.sh for python/.venv
export RUNPOD_API_KEY=...                              # GPU backend (default); WGS_BACKEND=rust for local horn-bem
WGS_OUT=runs/waveguide-search/<run-id> python/.venv/bin/python scripts/search/waveguide_search.py all \
  --spec <spec> --run-id <run-id> --title "…"
```

1. Copy a spec in `scripts/search/specs/` and edit `BUILDS` (drivers, mounts, depth ranges), `FAMILIES`, the knob
   ranges, the validity rules (`reasons`) and the targets. Fill in `SEARCH` (question, constraints, limitations,
   tags): the explorer shows it next to the results.
2. Each stage can also run alone: `sample`, `screen`, `localsearch`, `rescore`, `select`, `reference` (wgs2),
   `crosscheck`, `frontpair` (specs with `flip_front`), `refine`, `export`, `findings`, `meta`.
3. `all` ends with `findings`, which writes `web/public/findings/<run-id>/`, adds the run to
   `web/public/findings/index.json` and builds its library rows and thumbnails. `--note` adds a caveat above the
   run. `scripts/search/library.py --run <id>` rebuilds a library on its own.
4. Commit those files and deploy; the explorer lists the run automatically.
