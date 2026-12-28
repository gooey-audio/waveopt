# Benchmarks and validation

Measured 2026-10-05.

| Machine | Details |
|---|---|
| Local | Conductor cloud VM: 8 vCPU Xeon @ 2.9 GHz (sandbox caps rayon at 6 threads), 16 GB, no GPU |
| GPU | RunPod Secure Cloud RTX 4090 24 GB in EU-RO-1, $0.74/h |

## Solve time per design

Times run from submit to the last frequency. They include meshing via `horn-cli`, request transport and the solve.

**Quick tier** (16 frequencies, 400 Hz–16 kHz):

| Backend | Symmetric presets (xy, 530–610 tris) | Vortex (no symmetry, 2460 tris) |
|---|---|---|
| BEAT CUDA · RunPod RTX 4090 | 1.6–3.4 s | 1.6 s |
| horn-bem · Rust, local CPU | 2.5–5.9 s | 13–22 s |
| BEAT · local CPU (reference) | 18 s | – |

**Full tier** (32 frequencies, 250 Hz–20 kHz):

| Backend | Symmetric presets (xy, 1300–1500 tris) | Vortex (no symmetry, 6134 tris) |
|---|---|---|
| BEAT CUDA · RunPod RTX 4090 | 1.5–2.1 s | 2.8 s |
| horn-bem · Rust, local CPU | 19–40 s | 168–217 s |
| BEAT · local CPU (reference) | 102 s | – |

In the studio UI, clicking **Simulate** on the Quick tier and getting the score on screen took **4.8 s** on the GPU. That covers meshing, upload, solve, analysis and rendering.

**Start-up costs:**

| Item | Time |
|---|---|
| BEAT local CPU worker | about 65 s Julia start + about 45 s first-solve JIT, paid once per server start (done at boot in the background) |
| RunPod pod, first boot ever | 281 s install (Julia + beat-engine + CUDA runtime on local disk, then tarball to the volume) + 16 s kernel warm-up |
| RunPod pod, later boots | **59 s** from clicking "Start GPU" to ready: provisioning, 10 s restore from the volume tarball, 18 s warm-up |
| horn-bem | none (native binary) |

## Suggest tweaks (coordinate search, Quick tier + Full-tier confirmation)

On the GPU, each preset took 37–45 evaluations in 55–85 s.

| Preset | Score before (Full) | Score after (Full) | What changed |
|---|---|---|---|
| Tritonia formula → tuned | 59 | 66 | term_s 0.7→0.55, os_k 1→0.6, coverage H 97→103 |
| Auto rectangle · 4 creases | 48 | 73 | rim reach 0.8→0.92, term_s→0.55, n→4.7, k→0.3, morph rate→1 |
| Fluted superellipse | 43 | 68 | rim reach 0.8→0.92, term_s→0.4, n→4.7, k→0.3, rate→2 |
| Six-petal flower | 44 | 62 | rim reach 0.78→0.84, term_s→0.55, n→4.7, k→0.3, rate→1.5 |

These scores used metric version 4; the shipped presets contain the tuned values. The throat exit angle was held fixed: it must match the driver.

## Current preset scores (metric v5)

| Preset | GPU quick | GPU full | Rust quick | Rust full |
|---|---|---|---|---|
| Tritonia-like · tuned | 76 | 77 | 76 | 77 |
| Tritonia formula (Ath) 180×156 | 68 | 69 | 68 | 69 |
| Round OS | 68 | 67 | 69 | 68 |
| Rectangle 240×150 | 71 | 72 | 71 | 72 |
| Auto rectangle · 4 creases | 77 | 77 | 79 | 78 |
| Six-petal flower | 71 | 68 | 72 | 69 |
| Fluted superellipse | 76 | 76 | 78 | 78 |
| Vortex (twisted creases) | 71 | 69 | 71 | 69 |
| Compact XS 128×110 | 65 | 65 | 63 | 65 |
| ES-800-like (parametric) ¹ | not yet scored | not yet scored | 48 | not yet scored |
| Biradial · flat bottom ¹ | not yet scored | not yet scored | 49 | not yet scored |
| Round deep · JMLC-like | not yet scored | not yet scored | 55 | not yet scored |
| Free-standing round · rolled lip ¹ ² | not yet scored | not yet scored | 85 | not yet scored |
| Elliptical shallow · SEOS-like | not yet scored | not yet scored | 61 | not yet scored |
| Narrow PA 60°×40° | not yet scored | not yet scored | 55 | not yet scored |
| C4 · Square Twister | not yet scored | not yet scored | 88 | not yet scored |
| C4 · Cross Ribs | not yet scored | not yet scored | 94 | not yet scored |

¹ Free-standing (`mount.mode = free`), so the score includes the printed outer body, which is now the slim 90° shell. Rust quick scores for the new rows were measured 2026-10-29 with `waveopt-studio solve --tier quick`; the existing rows were re-checked on Tritonia-like · tuned (76.3).

² Measured 2026-10-30. Round OS standing free with a flat flange (same 45° body) scores 84.8 on the same tier; the rolled lip scores 84.6.

The two solvers agree within ±2 points and the two tiers within ±3.

## Accuracy

Quick and Full are mesh budgets, not validated frequency ranges. The reported
sweeps extend beyond the meshes' conservative wavelength-resolution guideline.
Solver agreement on a shared mesh does not establish discretization accuracy;
see [the BEM review and refinement study](bem-review.md) for measured mesh
sensitivity, including unresolved high-frequency differences.

**BEAT integration vs analytic pulsating sphere** (a = 0.1 m, 512-triangle octasphere, `python/tests/test_beat_validation.py`):

- Impedance is within 0.8 %, and on-axis pressure within 0.4 % with matching phase, at 300 Hz and 1 kHz.
- At ka = π (1715 Hz, an interior Dirichlet resonance) the result is still within 1.3 %. Burton–Miller works.
- Quarter (xy) vs full model: identical, 0.0 dB difference.

**horn-bem vs analytic** ([solver validation](https://github.com/gooey-audio/boundary-element-solver/blob/main/FORMULATION.md))

| Case | Error |
|---|---|
| Pulsating sphere, ka 0.1–5 | ≤ 0.027 dB, ≤ 0.51° |
| Impedance | ≤ 0.4 % |
| Dipole | ≤ 0.042 dB |
| Interior monopole | ≤ 0.045 dB |
| Symmetry Off / X / XY | agree to 1e-14 dB |

**horn-bem vs BEAT on a real waveguide** (Round OS, same mesh, `scripts/dev/cross_check.py`):

| freq | Quick mesh (528 tris): polar RMS | Quick: Δ\|Z\| | Full mesh (1306 tris): polar RMS | Full: Δ\|Z\| | Full: beamwidth H/V, BEAT vs Rust |
|---|---|---|---|---|---|
| 500 Hz | 0.11 dB | 5.7 % | 0.06 dB | 2.8 % | 206/210 vs 209/215 |
| 1 kHz | 0.07 dB | 5.3 % | 0.03 dB | 2.7 % | 132/123 vs 132/123 |
| 2 kHz | 0.12 dB | 3.7 % | 0.06 dB | 1.8 % | 135/136 vs 135/136 |
| 4 kHz | 0.29 dB | 2.8 % | 0.13 dB | 1.1 % | 80/69 vs 81/70 |
| 8 kHz | 0.45 dB | 2.7 % | 0.20 dB | 0.7 % | 91/87 vs 90/87 |
| 12 kHz | 1.03 dB | 6.4 % | 0.54 dB | 1.7 % | 82/83 vs 81/83 |

"Polar RMS" is the normalized horizontal polar within ±90°, above −25 dB. Agreement improves between these two mesh budgets, but this comparison is not proof of mesh convergence: BEAT uses Galerkin P1/DP0, horn-bem uses collocation with constant elements.

**horn-bem vs ABEC on R-OSSE (independent reference)**

This compares horn-bem against a different BEM code (ABEC), run by someone
else on a fully specified waveguide. The reference is Batík's R-OSSE sample
waveguide (R = 130 mm, 1" throat, *R-OSSE Acoustic Waveguide* rev7, 2022).
The paper's ABEC plots were digitized; provenance and uncertainty are in
[validation/rosse/SOURCE.md](validation/rosse/SOURCE.md).

The geometry comes from the paper's closed-form profile. It matches the
paper's profile figure to line width.

Three horn-bem variants are compared:

| Variant | Mesh | Source | Rear |
|---|---|---|---|
| model A | h = min(6 mm, λ/6) | spherical cap | 10 mm boss behind the cap |
| model B | 0.75 × model A's h, up to 15.7k triangles per quarter at 20 kHz | spherical cap | 10 mm boss behind the cap |
| studio import | Full tier | flat source | studio driver plug |

Models A and B mimic ABEC's setup: a 5 mm wall and a spherical-cap source
matching a0. The studio import takes the printable shell STL through the
normal import path (mount free).

Polars are normalized to 10°, as in the paper. Results are model B in the far
field. Each cell is the RMS of ours − ABEC over the band, with the max in
brackets.

| Quantity | 0.2–1 kHz | 1–5 kHz | 5–10 kHz | 10–20 kHz |
|---|---|---|---|---|
| SPL 30° / 60° (dB) | 0.01 / 0.31 | 0.02 / 0.11 | 0.07 / 0.20 | 0.16 / 0.21 |
| Isobars −3 / −6 / −10 dB (deg) | 1.6 / 1.0 / 1.4 ¹ | 0.3 / 0.5 / 0.8 | 0.4 / 0.4 / 0.6 | 0.4 / 0.4 / 0.3 |
| DI on-axis (dB) | 0.07 | 0.05 | 0.08 | 0.14 (max 0.29) |
| Throat Z, Re / Im (ρc·S) | 0.01 / 0.01 | 0.03 / 0.02 | 0.04 / 0.01 | 0.03 / 0.01 |

¹ Below 1 kHz the isobars are near-vertical. A 0.1 dB difference moves the
crossing by several degrees.

Run with `scripts/dev/rosse_vs_abec.py --check`. It passes. Plot:
[validation/rosse/rosse_vs_abec.png](validation/rosse/rosse_vs_abec.png).

**Observation geometry is the largest term.**
- At the studio's 2 m from the frontmost point, the same solutions are slightly
  wider than ABEC:
  - isobars +1.5 to +2.5°
  - 60° curve +0.5 to +0.9 dB
  - DI −0.3 to −0.4 dB
- Moving to 50 m, or to 2 m from the throat, removes that bias.
- The paper doesn't state ABEC's polar distance or origin. Treat studio
  polars of large-mouth horns as 2 m results, not far-field directivity.

**Throat impedance converges towards ABEC with mesh refinement.**
- Re Z in the 5–10 kHz band is low by 0.08 at model A and 0.04 at model B.
- This matches the O(h) convergence expected from constant elements.
- Between A and B, normalized polars change by ≤ 0.43 dB, and H and V arcs agree
  to ≤ 0.34 dB RMS. The body is axisymmetric, so the H/V difference measures
  quarter-mesh anisotropy.

**The studio import path is within about 1 dB and 3° up to 10 kHz.** Above that
it is jagged: 30° error up to 2.3 dB and isobar errors up to 7° at 10–20 kHz.
Three likely causes:
- the Full-tier remesh leaves horn-tagged triangles up to 21 mm long
- the source is flat
- the 50 mm studio driver plug sits behind the throat

## Geometry speed (native release build)

| Preset | Print-body preview, fine | Drag preview | Quick BEM mesh |
|---|---|---|---|
| Tritonia-like | 36 ms (15k tris) | 17 ms | 6 ms |
| Fluted superellipse | 41 ms | 27 ms | 11 ms |

In the browser (WASM) these run about 2–4× slower. Drags use the coarse preview, which refines 220 ms after the pointer stops.

## Browser acoustic field preparation and playback

Measured 2026-11-03 on an Apple M4 Pro, Chrome with ANGLE Metal, production web
build, default **Tritonia-like · tuned**, mesh scale 1. The dedicated preparation
sweep includes meshing, solid masking, surface pressure and both air slices; it
repeats the solve independently of the ordinary simulation cache.

| Tier | Reduced solver triangles | Frequencies prepared | XZ / YZ grid | Preparation | Cached frequency update, mean / max |
|---|---:|---:|---|---:|---:|
| Quick | 612 | 16 | 158×233 / 172×233 | 80.3 s | 16.5 / 17.5 ms |
| Full | 1,508 | 32 | 197×256 / 214×256 | 351.4 s | 16.2 / 17.8 ms |

Updates were measured over twelve frequency changes in the expanded view, through
its next animation frame. Frequency and phase controls issued no solver work.
Phase playback uses a GPU uniform, with one slowed phase cycle every two seconds.
Both tiers passed real-browser cancellation/retry, frequency keyboard controls,
slice and pressure mode switching, phase-scale locking, stale-design labels,
hidden-view suspension and resource cleanup.

Full prepares 20 kHz but disables its display: the 256-sample axis cap limits this
design's slices to 17,634 Hz at eight samples/wavelength. Quick's grid supports its
16 kHz endpoint. This display sampling limit is separate from BEM mesh resolution;
the existing conservative mesh warnings still apply, including to frequencies
that can be displayed.

Reproduce with `web/tests/acoustic_browser_smoke.mjs` (add `--full`); see
[Acoustic field](studio.md#acoustic-field). Software rendering and concurrent
preparation can exceed the 100 ms interaction target; the earlier contended Quick
software-rendered check peaked at 290 ms. The isolated Full software-rendered
check stayed below 82 ms. Preparation and rendering costs depend on geometry,
mesh scale, device and browser.

## Batch throughput: parallel waveguide search (2026-11-30)

Each solve is one `horn-cli wg evaluate` process: Rust mesh, horn-bem (f32), Rust score. Dispatch is
`tools/wgsearch` (Bun). Plan: `docs/waveguide-parallel-search-plan.md`. Raw results: `runs/wgsearch/bench/`.

**Where the time goes** (24 Full solves): meshing 0.01 s, scoring 0.4 ms and process start 0.01 s per design.
The BEM solve is over 99 %. With the score in Rust, Python overhead is gone.

**Workload.** The benchmark set is the six dome presets at dome Ø 25.4 and 28.1 mm (xy quarter models, about
1,660 Full triangles), plus 12 valid wgs4 draws. A wgs4 design is the SB26ADC guide in the 004 baffle at the 80 mm
tweeter offset. That offset leaves one mirror plane (an x half model, about 3,000 Full triangles), which is what
makes wgs4 solves 4–8× dearer than a centred preset. `wg evaluate` solves one frequency per thread within a
memory budget, as `box bem` does. horn-bem's own sweep runs frequencies one at a time above 2,500 unknowns. On the
3,500-triangle SB26ADC guide that took a Full solve from 61 s to 25 s on 12 cores, with the same score.

### Local, Apple M4 Pro (12 cores: 8 performance + 4 efficiency, 24 GB)

Other sessions were compiling throughout (load average 40–70), so these are lower bounds.

| Tier | workers × threads | solves/min | median solve (s) | peak RSS per worker (MB) |
|---|---|---|---|---|
| Full | 1×12 | 4.9 | 12.3 | 1,360 |
| Full | 2×6 | 6.5 | 19.0 | 719 |
| Full | 3×4 | 6.7 | 26.1 | 556 |
| Full | **4×3** | **6.9** | 34.8 | 430 |
| Full | 6×2 | 6.4 | 54.4 | 303 |
| Full | 12×1 | 5.4 | 108.2 | 182 |
| Quick | 1×12 | 60.5 | 1.1 | 252 |
| Quick | **2×6** | **65.5** | 2.0 | 162 |
| Quick | 6×2 | 50.9 | 7.2 | 86 |
| Quick | 12×1 | 44.2 | 15.0 | 59 |

On this Mac, 2×6 to 4×3 are within 6 % at Full. 2×6 is the default (`WGS_WORKERS`, `WGS_THREADS`): it is best at
Quick and has half the latency of 4×3 per solve. A wgs4 Full solve takes about 150 core-seconds here.

### Modal sandboxes (x86-64, 20 designs at Full, one sandbox per design)

Sandboxes are billed at Modal's non-preemptible rate: $0.00003942 per core-second and $0.00000667 per
GiB-second (2026-11), with 1 GiB per core. A sandbox with `cpu = cpuLimit = n` sees n CPUs (`nproc`), so horn-cli
runs n threads. The hosts have AVX2 and AVX-512.

| Build | cores | median solve (s) | median wgs4 solve (s) | $ per wgs4 solve |
|---|---|---|---|---|
| generic | 2 | 63.0 | 86.2 | 0.0080 |
| generic | 4 | 34.0 | 48.0 | 0.0094 |
| generic | **8** | 20.0 | **23.7** | 0.0091 |
| x86-64-v3 | 2 | 68.3 | 93.9 | 0.0089 |
| x86-64-v3 | 4 | 32.9 | 44.8 | 0.0084 |
| x86-64-v3 | 8 | 14.9 | 21.7 | 0.0082 |

Cost per solve is flat in sandbox size, so 8 cores (the default) gives the shortest rounds at the same price.
`x86-64-v3` is within host-to-host noise of the generic build, so the generic build stays. Building horn-cli on
Modal (16 cores, both variants) takes 130 s. A sandbox starts in 1–3 s.

**200-design batch:** the first 50 wgs4 samples per family at Full, dome Ø 25.4 mm, ran on 100 sandboxes in
**63 s wall for $1.66**. The same batch takes about 29 min on the Mac.

**Parity, Modal vs local** (`tools/wgsearch/src/modal-parity.ts`): six dome presets at dome Ø 25.4 mm and six wgs4
draws, at Full. The scores are **identical** on all 12 designs, and the median beamwidths differ by at most 0.12°.
The bar was 0.1 points and 0.5°.

### GPU sandboxes (2026-12-27)

`tools/wgsearch/src/gpu-bench.ts` with solver `f2819ac`, f32, Full tier (32 frequencies), wgs4 draws (x half
models). One GPU sandbox with 8 cores and 16 GiB takes the whole set, and CPU designs get one 8-core sandbox each.
GPU cost is the running cost per design: GPU, cores and memory at Modal's 2026-12 rates, without the sandbox start
(10–20 s to the first result) and each lane's first design. CPU cost includes the start. "Lanes" are `horn-cli`
processes per GPU.

| Mesh scale | Median unknowns | Designs | CPU, 8 cores | A10, 1 / 2 lanes | A100, 1 / 2 lanes |
|---|---|---|---|---|---|
| 1 | 3,026 | 12 | 13.2 s, $0.0050 | 4.9 s, $0.0039 / $0.0036 | 5.2 s, $0.0063 / $0.0050 |
| 0.75 | 5,118 | 6 | 47 s, $0.015 | 9.6 s, $0.0073 / $0.0065 | 9.1 s, $0.0106 / $0.0094 |
| 0.5 | 11,096 | 4 | 265 s, $0.090 | 33 s, $0.023 / $0.027 | 23 s, $0.025 / $0.017 |
| 0.35 | 24,750 | 2 | not run | 171 s, $0.119 / – | 94 s, $0.097 / – |

Times are the median solve with one lane. At scale 1, an L4 cost $0.0044–0.0048, and four lanes were no better
than two on any GPU: the near-singular entries and right-hand side still run on the CPU cores. The CPU solver is
also faster than in the table above, which predates the shared upstream solver.

**Parity, GPU vs CPU sandboxes:** at scales 1, 0.75 and 0.5 every score is identical and the median beamwidths
differ by at most 0.002°. Scale 0.35 has no CPU reference. One lane in these runs ended without a message (A10,
two lanes, scale 0.5) and its design was solved again in a new sandbox. The cause is unknown.

**Search stage:** 40 wgs4 designs through `wgs.ts screen --backend modal-gpu` took 48 s on five A10s with no
failures. The pre-flight estimate was $0.19 and the sandbox-time tally $0.165.

### Batch optimiser vs sequential local search (P3)

These runs use the wgs4 RR family at the Quick tier, on Modal. Each optimiser starts from the best of 20 seeded
draws (robust score 72.4) and maximises min(score at dome Ø 25.4, at 28.1) on a budget of 240 solves.

| Method | best | solves | wall |
|---|---|---|---|
| Sequential coordinate search (the pre-P3 method: one design at a time, first improvement) | 86.3 | 240 | 619 s |
| Parallel pattern search, poll only (move to the best of 2 × 12 moves) | 83.3 | 240 | 45 s |
| **Parallel pattern search with line search** (default) | **87.0** | 254 | **63 s** |
| CMA-ES, λ = 12, σ₀ = 0.15 | 86.2 | 250 | 82 s |

Polling alone wastes a round: it keeps only the best of 24 moves. The default also steps along the sum of every
improving move (×0.5, 1 and 2, in a second small batch) and adapts the step per coordinate. That matches or beats
the sequential search at the same budget in a tenth of the wall time.
