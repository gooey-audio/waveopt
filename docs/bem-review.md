# BEM Solver Review

Reviewed 2026-10-05 against main `8d1d76f` and the `feat/tinygrad-metal`
worktree. File references below name the original implementation; line numbers
may change as fixes land.

## Findings

### High: false mirror symmetry changes the solved geometry

`crates/horn-geometry/src/waveguide/symmetry.rs` sampled the wall at only four
axial fractions: 0.17, 0.43, 0.71 and 0.93. Localized features could fall between
all probes. Reproduced with Round OS and three flutes of nonzero depth, phase
zero, spanning fractions 0.20 to 0.40: detection returned `xy`, although the
wall is not invariant under the x reflection. Extending the window to 0.50
returned `off`. The mesher used the false result to build a quadrant which the
solver mirrored, changing the requested geometry.

Fix direction: infer mirrors conservatively from feature parameters rather than
sampling. Include narrow windows, sharp features, phases and twisted creases in
regression tests. Invalidate persisted simulation results after the change.

### High: high-frequency mesh accuracy is not established

`crates/horn-mesh/src/waveguide_mesh.rs` uses mouth target spacings of 11 mm
(Quick) and 6.5 mm (Full). At 16 and 20 kHz these correspond to about 2 and 2.6
spacings per wavelength, respectively, versus the solver's recommended 6-8.
Actual longest triangle edges can be larger. Quick enclosure elements reach
about 77 mm, or `kh = 22` at 16 kHz.

Accurate integration of an oscillatory kernel over a large panel cannot recover
pressure variation absent from a piecewise-constant discretization. Undriven
enclosure surfaces still scatter sound. The comment claiming Full is valid
towards 16-20 kHz was unsupported by horn mesh-convergence measurements.

Fix direction: remove unsupported accuracy claims; expose actual per-region
resolution and explicit warnings. The 6-elements-per-wavelength rule is a
screening guideline, not a validated accuracy bound. Preserve affordable mesh
budgets rather than silently creating impractical dense systems. Establish
three-level convergence for complex pressure, impedance and directivity on
round, asymmetric and sharply featured horns before claiming full-band accuracy.

### Medium: finite LU output is not an accuracy check

`crates/horn-bem/src/solver.rs` checks solved surface pressures for finiteness,
but does not calculate residuals, backward error, conditioning or iterative
refinement. Studio defaults to f32 storage and factorization. The explicit
f32/f64 comparison is a sphere at `ka = 2`, not a difficult graded horn.

Follow-up: add a scaled backward-error diagnostic, difficult-horn f32/f64
comparisons and optional mixed-precision refinement or f64 retry. Preserve an
independent true-residual check when introducing iterative solvers.

### Medium: global volume misses inverted disconnected components

`crates/horn-bem/src/mesh.rs` tests outward orientation using only combined
signed volume. Reproduced with separate octahedra: a large outward component and
a smaller inward component pass validation and solve successfully.

Follow-up: validate connected components and their intended relationship to the
fluid domain separately. Geometric intersections and coincident shells also need
attention for arbitrary imported meshes.

### Medium: the horn regression is not an independent accuracy reference

`crates/horn-bem/tests/waveguide_regression.rs` compares against the same solver
before a speed optimization, on the same coarse mesh. This guards implementation
regressions but retains shared discretization error. Pressure comparisons omit
phase; `zip` does not check equal lengths; `f64::max` accumulation can conceal
NaNs.

Follow-up: assert shapes and finiteness, compare complex pressure, and retain a
separate independent mesh-convergence study.

### Medium: simulation cache lacks solver provenance

`python/waveopt_studio/jobs.py` keys results by design, tier, solver family,
metrics version, mesh version and tier definition. It omits solver build/version,
precision and numerical options, so a rebuilt solver can still serve old results.

Follow-up: key on the numerical request and solver provenance. A mesh-version
bump invalidates results for this geometry fix but does not solve general solver
versioning.

## Tinygrad Experiment

The following are recorded measurements from `docs/tinygrad-metal.md` in the
experimental worktree, not new benchmark runs. M4 Pro, median of three uncached
32-frequency sweeps; runtime/compiler caches were allowed to warm.

| Unknowns | Rust LU | CPU BLAS GMRES | Metal GMRES |
| ---: | ---: | ---: | ---: |
| 1490 | 3.44 s | 5.31 s | 6.40 s |
| 2492 | 9.80 s | 14.39 s | 15.13 s |
| 4052 | 30.03 s | 39.45 s | 36.82 s |

At 4052 unknowns the Metal stage medians include 13.36 s Rust assembly, 12.46 s
exchange and other unnamed work, and 10.71 s iterative solve. Only 5.00 s of the
iterative solve is the matvec path. Stage medians are independent and need not
sum to median wall time; the exchange bucket is not isolated disk-I/O timing.

- Assembly and field evaluation remain on CPU.
- Every frequency exports a dense binary matrix. At 4052 unknowns a complex-f32
  matrix is about 131 MB, or 4.2 GB exported over 32 frequencies, then read again.
- Each Arnoldi step uploads a vector and calls `.numpy()` before CPU
  orthogonalization. Unified memory does not remove synchronization overhead.
- Host matrix copies, complex128 residual storage and repeated `lstsq` remain.
- Native LU runs small frequencies concurrently; the hybrid worker is serial.

Metal beats comparable CPU GMRES at the largest measured case but never beats
native LU in the recorded range. Making matvec free would save only approximately
14% of total time at that point. This is a limitation of the hybrid architecture,
not proof that BEM cannot benefit from GPUs.

## Improvement Order

1. Fix geometry reduction and establish an accuracy envelope using mesh
   convergence, complex-pressure checks and numerical diagnostics.
2. Benchmark in-process Rust GMRES against LU, including geometric block-Jacobi
   or sparse near-field preconditioning and incremental Givens rotations.
3. For Metal, remove dense file exchange and iteration round trips, reduce
   copies, keep Krylov work resident, then consider regular-interaction assembly
   offload while retaining trusted singular/near integration.
4. For substantially finer meshes, investigate hierarchical compression/FMM and
   higher-order elements. Halving surface spacing roughly quadruples unknowns,
   multiplying dense memory by 16 and LU work by 64.

## Verification and Follow-Up

The review used a fresh isolated release build: 26 tests and one doctest passed.
The existing target directory contained branch-mismatched artifacts, so use a
separate Cargo target directory for verification and benchmarking across worktrees.

Passing existing tests or comparing two solvers on the same mesh must not be
described as full-band mesh convergence.

### Symmetry fix

Replaced wall sampling with parameter-based mirror checks for every active
crease and flute. Signed cosine features have axes every half-period; absolute
cosine features have twice as many axes. Active twisting disables mirror
reduction. Inactive features do not disable it. The detector conservatively
ignores accidental cancellation between features and coverage clipping.

Regression tests cover the reproduced narrow-window bug, extremely sharp
flutes, rotated features, signed versus peak creases, twist, disabled features,
offset mounting, preset behavior and direct surface checks for accepted mirrors.
The original narrow-window case was also exercised through fresh `horn-cli` and
`horn-bem` binaries: it now produces an unreduced 2150-triangle mesh and completes
a finite f64 solve at 2 kHz.

### Resolution mitigation

Mesh summaries now include actual longest edges by physical tag. Studio converts
them to minimum elements/wavelength, maximum `kh`, and the conservative
`c/(6 h)` guideline frequency at the requested upper frequency. It displays a
persistent warning when a region exceeds that guideline, with expandable
per-region details, and includes the warning with the score/report. Cached jobs
replay the same diagnostics. The mesh cache version is bumped to invalidate
pre-fix results, including results computed with incorrect symmetry.

Neither the frequency list nor mesh density is silently changed. Full is now
described as a finer screening budget, not a validated 16-20 kHz mesh. These
changes expose uncertainty rather than correcting the discretization error.

### Reproducible refinement study

`scripts/dev/bem_convergence.py` runs three or more mesh sizes through native
Rust without simulation-result caching. It reports complex-pressure relative L2
change over H/V arcs, complex-impedance relative change, H/V -6 dB beamwidth
change, actual source area and unknown count. It rejects incomplete, nonfinite
or mismatched output. The unknown-count limit defaults to 8000 to bound dense
solver memory; mesh generation itself is not resource-limited by this check.

Run from the repository root with freshly built binaries:

```sh
cargo build --release -p horn-cli -p horn-bem
python/.venv/bin/python scripts/dev/bem_convergence.py --preset 'Round OS' --check
python/.venv/bin/python scripts/dev/bem_convergence.py --preset 'Tritonia-like' --check
python/.venv/bin/python scripts/dev/bem_convergence.py --preset 'Vortex' --tier quick --check
```

When using an isolated Cargo target directory, set `WAVEOPT_HORN_CLI` and
`WAVEOPT_HORN_BEM` to its binaries. Defaults are f64, 2/8/16/20 kHz, and mesh
spacing scales 1.0, 0.8 and 0.64. `--check` exits 1 if either successive
refinement exceeds 2% complex-pressure L2, 2% complex impedance or 2 degrees
beamwidth change. These are explicit screening tolerances, not universal
accuracy bounds. Fixed 1 m/s velocity means source-area changes contribute to
the comparison; the finest mesh is not assumed to be exact.

Measured after the symmetry fix, using isolated release binaries on 2026-10-05:

| Design / base tier | Unknowns at the three levels | Max pressure change, first / second refinement | Max impedance change, first / second refinement | `--check` |
| --- | --- | --- | --- | --- |
| Round OS / Full | 1320 / 1996 / 3074 | 2.26% / 1.01% | 1.69% / 0.74% | Fail |
| Tritonia-like / Full | 1508 / 2318 / 3554 | 1.86% / 0.84% | 1.71% / 0.65% | Pass |
| Vortex / Quick | 2640 / 4058 / 6208 | 9.05% / 3.32% | 8.80% / 2.68% | Fail |

Maxima span the four sampled frequencies. Round OS fails the first pressure
comparison at 20 kHz. Vortex still exceeds pressure tolerances at 16 and 20 kHz
on the second refinement; its largest first-step beamwidth change is 4.79
degrees at 16 kHz. Vortex intentionally uses the Quick geometry with the same
study frequencies as the other designs, including 20 kHz beyond the usual Quick
sweep. Timings are not benchmark results because the studies ran concurrently.

Tritonia's pass is encouraging but is not a general 20 kHz accuracy guarantee:
only four frequencies and two polar cuts were tested, with finite refinement
steps and no exact reference. Further refinement, off-plane fields, narrow
features, frequency sampling and higher-order/scalable formulations remain
follow-up work. The second high finding is mitigated by diagnostics and honest
reporting, not fully numerically resolved.

### Quality gates

- Full Rust workspace release tests passed (59 tests and one doctest).
- Python suite: 26 passed, one BEAT validation module skipped.
- Native CLI/solver, WASM and frontend production builds passed.
- Workspace Clippy completed with existing warnings in unrelated code; scoped
  Python lint and whitespace checks passed.
- The refinement tool's nonzero exits for Round OS and Vortex are measured
  tolerance failures, not test harness failures. They remain follow-up work.
