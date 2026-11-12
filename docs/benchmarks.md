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

**horn-bem vs analytic** (`crates/horn-bem/README.md`):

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

## Geometry speed (native release build)

| Preset | Print-body preview, fine | Drag preview | Quick BEM mesh |
|---|---|---|---|
| Tritonia-like | 36 ms (15k tris) | 17 ms | 6 ms |
| Fluted superellipse | 41 ms | 27 ms | 11 ms |

In the browser (WASM) these run about 2–4× slower. Drags use the coarse preview, which refines 220 ms after the pointer stops.
