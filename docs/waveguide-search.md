# Waveguide search

`scripts/search/waveguide_search.py` searches WaveOpt's waveguide geometry with the BEM. The problem each search
solves (targets, builds, shape families, knob ranges, validity rules) is a **spec** in `scripts/search/specs/`:

| Spec | Run | Problem |
|---|---|---|
| `wgs2` | *Waveguide search 2.0*, 2026-10-27/28 | Rectangular two-half concrete castings for the 002 (free-standing DE250) and 006 (SB26ADC in the cabinet baffle) builds. Raw results in gooey-audio/speakers PR #31 (`research/waveguide-search-2`). |
| `wgs3` | *Waveguide search 3*, 2026-10-31 | Free-standing elliptical DE250 horns (no baffle), flange or rolled-lip front, sized only by a quadrant TPU mould that fits a Bambu Lab A1. |
| `wgs4` | *Waveguide search 4*, 2026-11-03 | The final DE250 horn: wgs3's Lb020 ellipse re-optimised with a rolled lip, slim concrete body and 12 mm through-bolt flange, small enough for a **halves** TPU mould on an A1. |

Browse the published runs at **`/findings`** on the hosted studio:

- **Searches** lists every run with the constraints it was given, what it was allowed to vary (knob ranges), its
  budget and its limits.
- **Library** lists every simulated design of every run with a tiny 3D thumbnail, filterable by search, mount, mouth
  shape and front, and sortable by score, coverage error or size.
- Each **run** shows its designs on a coverage-error vs. score plot and the shortlist with polars and casting checks.

**Open in waveguide modeller** sends any design to `/?mode=waveguide#d=…` (the studio).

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

## wgs3: free-standing ellipse (2026-10-31)

### Problem

A horn for the B&C DE250 that sits on top of a cabinet, so there is no baffle: the BEM models the casting alone
(`mount.mode: free`). The brief left one hard limit, the TPU mould: printed in quadrants, every part must fit a
Bambu Lab A1 (256 × 256 × 256 mm).

| | wgs3 |
|---|---|
| Mouth | ellipse only (rim `oval`), width 150–410 mm, W/H 1.0–2.0 |
| Front | searched: 12 mm flat flange (8–30 mm margin) or rolled lip (10–40 mm radius, ≤ depth / 2) |
| Depth | horn 50–220 mm + 18 mm rear plate |
| Size limit | quadrant mould (12 mm wall, 20 mm ears, 3 mm keys, 10 mm slab) ≤ 254 mm on every side; nothing else |
| Body | set explicitly: wall 10 mm, `max_overhang_deg` 90, no base |
| Symmetry | both mirror planes (no twist, mirrored organic flow only) |
| Target | 100° H × 70° V over 1.6–16.5 kHz, as wgs2 |

Seven families, all elliptical: smooth (EL), shallow flutes (ELF), softened Cross Ribs (EXR), soft untwisted ribs
(EUR), organic petals (EOP), organic current (EOC) and organic bloom (EOB). The front is two unit-cube knobs:
`front` picks the style and `front_size` is the lip radius or the flange margin, so neither style has a dead knob.

### What changed from wgs2

- **Local horn-bem instead of BEAT.** The free-standing quarter models are small (about 650–2,900 triangles at
  Full), so a 4-vCPU VM solves Quick in 4–12 s and Full in 50–200 s. No RunPod spend or flakiness.
- **40 solves per local-search run** (wgs2: 20), and **8 candidates, at most 2 per family**.
- **Finer-mesh cross-check.** With the search already on horn-bem, `crosscheck` re-solves each candidate at Full ×
  0.75 mesh scale instead of comparing two solvers.
- **Front A/B** (`frontpair`): each candidate is re-solved at Full with the other front, horn unchanged.
- **Mould fit.** `reasons()` rejects any design whose quadrant mould envelope exceeds the bed.
  - The envelope matches the built parts (`test_search_specs.py`).
  - `export` also builds the real quadrant mould and runs its release check.
  - The published wgs3 run predates rolled-lip moulds, so it checked its lip candidates against the envelope only.

### Results

336 designs were screened (768 drawn; pinches and sharp creases rejected most, the mould 63). Local search took 568
solves, and 28 finalists were rescored at Full. All 8 exported castings are watertight, one body per half, with
identical halves. All fit the A1 mould envelope.

| Candidate | Front | Full score | Coverage error | Mean H × V | Casting mm | Concrete kg | Finer mesh | Other front | Mould spare mm |
|---|---|---|---|---|---|---|---|---|---|
| #1 soft ribs, fs-EUR-La041 | lip R26 | 90.1 | 0.089 oct | 94° × 69° | 422 × 298 × 150 | 15.6 | 90.1 / 0.089 | 89.2 / 0.083 | 8.0 |
| #2 smooth ellipse, fs-EL-La039 | flange 15 | 88.4 | 0.082 | 100° × 73° | 376 × 230 × 119 | 2.4 | 88.5 / 0.081 | 88.1 / 0.077 | 31.2 |
| #3 Cross Ribs, fs-EXR-La040 | flange 18 | 89.0 | 0.092 | 96° × 73° | 343 × 227 × 116 | 2.3 | 88.7 / 0.093 | 87.3 / 0.101 | 47.6 |
| #4 Cross Ribs, fs-EXR-Lb020 | flange 22 | 93.4 | 0.163 | 93° × 80° | 337 × 271 × 118 | 2.5 | 93.0 / 0.162 | 93.6 / 0.158 | 50.5 |
| #5 organic current, fs-EOC-La028 | flange 14 | 91.1 | 0.135 | 90° × 72° | 349 × 259 × 139 | 2.6 | 90.9 / 0.136 | 90.0 / 0.146 | 44.6 |
| #6 organic petals, fs-EOP-Lb015 | flange 19 | 92.8 | 0.168 | 86° × 74° | 384 × 322 × 161 | 3.4 | 92.1 / 0.168 | 93.9 / 0.176 | 27.0 |
| #7 organic bloom, fs-EOB-La034 | lip R15 | 87.5 | 0.095 | 107° × 71° | 425 × 235 × 126 | 9.3 | 86.9 / 0.097 | 87.6 / 0.107 | 6.6 |
| #8 shallow flutes, fs-ELF-Lb042 | lip R15 | 96.8 | 0.254 | 81° × 79° | 432 × 388 × 179 | 18.5 | 96.8 / 0.254 | 94.5 / 0.256 | 2.8 |

- **Better than wgs2 on both axes.** Five candidates beat wgs2 002's best coverage error (0.161 oct), and every one
  scores above its best (86.9). The free ellipse had room to grow: candidates are 340–430 mm wide, against
  wgs2's 230 mm cap.
- **The front barely matters to the BEM.** Swapping flange and lip moved Full scores by −2.3 to +1.1 points and
  coverage error by −0.006 to +0.012 oct. Over all solved designs, the medians are 87.8 (flange) and 86.8 (lip). The
  front is a mould and weight decision, not an acoustic one.
- **Flange designs are the castable ones today.** For all five flange candidates the real quadrant mould builds,
  every part fits the A1 and every part releases. Each needs about 4–9 kg of TPU.
- **Lips are heavy and not castable yet.** A lip's 45° taper fills the outer body, so lip castings weigh 9–19 kg
  against 2–3.5 kg. With the export guard removed as a test, the current quadrant shell locks on a lip (about
  4.4 cm³ of undercut per mm of pull). Casting a lip needs its own parting, for example at the lip's widest ring.
- **Finer mesh agrees.** At 0.75× mesh, scores moved by ≤ 0.7 points and coverage error by ≤ 0.002 oct.
- **#8 is the score trap again.** It scores 96.8 but is 81° × 79°: square coverage, 0.254 oct off target.

- **Mesh refinement passes.** Candidates #1, #2, #5 and #6 were run through horn-bem f64 at Full × 1 → 0.8 → 0.64,
  2–20 kHz. Three stay within the 2 % / 2 % / 2° tolerances throughout. #6 (organic petals) misses by a hair at
  20 kHz (2.0 % pressure on the 1 → 0.8 step), above the scored band.

## wgs4: final DE250 ellipse in an A1 halves mould (2026-11-03)

### Problem

This is the final free-standing horn. The brief was to keep wgs3 fs-EXR-Lb020's shape and performance, but with
these changes:

- a rolled lip and a slim body, with a 90° lip taper and no cone behind the lip;
- a 12 mm concrete through-bolt flange for the DE250's M6 studs;
- a TPU mould in **two halves** on a Bambu Lab A1, not quadrants.

A halves core is (W + 24) × (H + 64) mm, because the clamp ears stand out along the seam. That caps the front at
about 230 × 190 mm. Lb020 with a lip is 340 × 275, so the search ran at about 0.66 scale.

| | wgs4 |
|---|---|
| Mouth | ellipse, width 150–215 mm, W/H 1.0–1.6 |
| Front | rolled lip only, 10–25 mm radius, 90° lip taper |
| Depth | horn 50–150 mm + 14 mm rear plate |
| Body | wall 10 mm (concrete minimum), max overhang 90°, 12 mm through-bolt flange, 2 × M6 on 76 mm |
| Size limit | halves mould (core and both halves) ≤ 254 mm on every side, seam across the long axis |
| Families | EXR (Lb020's softened Cross Ribs), plus EL as a plain control |
| Seed | Lb020 scaled by 0.66 (`SEEDS` in the spec): solved with the samples and offered as a local-search start |
| Target | 100° H × 70° V over 1.6–16.5 kHz, as wgs2 and wgs3 |

### Results

There were 81 screened designs: 40 per family plus the seed. The mould rejected 122 of the draws. Local search made
160 solves (four 40-solve runs), and 8 finalists were rescored at Full. All four candidates export watertight and
build a halves mould that fits the A1.

| Candidate | Full score | Coverage error | Mean H × V | Finer mesh | Casting mm |
|---|---|---|---|---|---|
| #1 Cross Ribs, fh-EXR-Lb036 | 88.9 | 0.231 oct | 94° × 86° | 88.5 / 0.232 | 225 × 185 × 69 |
| #2 Cross Ribs, fh-EXR-103 | 87.2 | 0.230 | 94° × 86° | 86.5 / 0.231 | 226 × 187 × 69 |
| #3 Cross Ribs, fh-EXR-La038 | 81.7 | 0.226 | 87° × 77° | 81.2 / 0.228 | 221 × 178 × 80 |
| #4 smooth ellipse, fh-EL-La018 | 78.6 | 0.242 | 89° × 81° | 78.9 / 0.240 | 221 × 187 × 76 |

- **Scaling alone costs 12.6 points.** Lb020 scaled to 0.66 (fh-EXR-S0) scores 81.0 at Full. Its pattern control
  rises from 0.9 / 1.4 kHz to 1.6 / 2.4 kHz, because the mouth shrinks while the throat stays 25.4 mm.
- **Search recovers most of it.** Lb036 reaches 88.9 and holds pattern from 1.36 kHz H and 1.81 kHz V. It is
  shallower (55 mm), with a lower OS k, a slightly wider mouth and the smallest lip.
- **Coverage error stays around 0.23 oct for every candidate.** At this size the vertical can't narrow to 70°, and
  the best designs settle at about 86°.
- **The ribs still pay.** The smooth-ellipse control tops out at 82.6 at Full (fh-EL-Lb008), against 88.9.
- **Mesh refinement passes** for #1 and #2 (Full × 1 → 0.8 → 0.64, 2–20 kHz, all within 2% / 2°).
- **The halves mould needs the seam across the long axis.** With the y seam, the halves undercut less, but the ears
  run 289 mm. `build_mould` used to choose by undercut alone, which picked a mould that didn't fit. It now prefers a
  seam whose parts fit the bed.
- **Strict release check.** The cross-rib dents reach the slim outer body at the seam, so every EXR half has
  0.02–0.04 cm³/mm of undercut. The strict check flags that as "locked", but it is far below what TPU flexes past.
- **The final design moves a little from the search.** `examples/designs/de250-final-exr-halves.json` is #1 on the
  final mounting:
  - an 18 mm rear plate (the search used 14);
  - bolts at 90° (the search used 0°), which clears 15 mm over the nuts;
  - the validation part's cradle stand;
  - a 14.7 mm brace spacer.

  It scores 88.5 (88.2 at 0.75× mesh). See [de250-final.md](de250-final.md).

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
