# Headless Rust enclosure pipeline (ehr)

This plan narrows the [enclosure search plan](enclosure-search-plan.md) (ebs). It keeps the physics and
schema that already landed (M1 driver slots, M2 N-driver lumped model, M3 cabinet BEM coupling, M4
scorers). It replaces M5–M10 with a **Rust-only, UI-free pipeline**: clone the repo on any Linux server,
`cargo build --release`, and run cabinet BEM, scoring and an enclosure search from one binary. No Python,
browser, studio server or GPU needed.

**Status.** H1 (multi-RHS), H2 (Rust cabinet mesh), H3 (`box bem` with `--shard` and `box bem-merge`), H4
(`horn-score`), H5 (`box search`, spec `specs/ehr1.toml`) and H6 (`Dockerfile`, `scripts/headless.sh`, docs)
are built. See the usage guide in [enclosure-headless.md](enclosure-headless.md). Differences from the
plan below: sharded and merged `box bem` results equal the unsharded ones to rounding, not bit for bit
(rayon field sums); the search shards with a stage barrier (repeat the command once the other shards'
files are in `--out`), and `--merge` is a flag of the same command.

Contents: [Why](#why) · [Baseline](#baseline) · [Target](#target) · [Milestones](#milestones)
([H0](#h0) · [H1](#h1) · [H2](#h2) · [H3](#h3) · [H4](#h4) · [H5](#h5) · [H6](#h6)) ·
[Deferred](#deferred) · [Conventions](#conventions) · [Budget](#budget) · [Risks](#risks)

<a id="why"></a>
## Why

- **Cabinet BEM is spread over three layers.** The solver (`horn-bem`) and the lumped model (`horn-lem`) are
  Rust. The cabinet BEM mesh (`python/waveopt_studio/cabinet.py`: manifold3d cutters, pymeshlab remesh),
  per-radiator orchestration, radiation-matrix assembly and superposition (`jobs.py`) and scoring
  (`enclosure_score.py`) are Python. Running it off the studio needs both toolchains plus native Python
  wheels.
- **Compute is the bottleneck, not the UI.** Measured on a 4-core VM, one frequency of one radiator group
  takes about 3 s (Vented 20 L, 3.7k triangles) or about 8.5 s (2 × RS180, 6.1k triangles). Matrix assembly
  is about 60 % of that and the LU about 25–35 %. Today the same matrix is assembled and factorised again
  for every radiator group (cone0, cone1, port), so a two-woofer `lf-quick` run is about 10 min. M8's
  `bench` put the original `ebs1` search at about 69 h on 4 CPUs.
- **Frequencies are independent.** Once there is one binary, a run can be spread over more cores or more
  machines with a plain `--shard i/n`, with no service to operate.

<a id="baseline"></a>
## Baseline (what this plan builds on)

`main` with M0–M4 merged:

- `horn-geometry`: `EnclosureDesign` with driver slots, wiring, polarity and filters; `sync`/`validate`;
  presets including `2 × RS180 vented`.
- `horn-lem`: N-driver network, `RadiationTable` with the full `matrix` (self and mutual `Za`, on-axis
  `h`).
- `horn-mesh`: `cabinet_preview` (rounded box via `rounded_box`; radiators drawn as non-conforming disks;
  preview only).
- `horn-bem`: Burton–Miller collocation with dense LU (faer, rayon). Velocities enter only the right-hand
  side (`solver.rs`, `solve_impl`), so one assembled and factorised matrix can serve every radiator.
  `force_by_tag` gives the per-radiator forces M3 needs.
- `horn-cli box check|sync|solve [--radiation-load]|vibration|preview`. horn-cli does not depend on
  horn-bem yet; horn-bem has its own binary.
- Python (unchanged by this plan, still used by the studio): `cabinet.bem_mesh`, `jobs._run_enclosure`,
  `_radiation_load`, `_analyze_enclosure`, `enclosure_score`.

<a id="target"></a>
## Target

```bash
cargo build --release -p horn-cli
target/release/horn-cli box bem preset:"2 × RS180 vented" --tier lf-quick --score > run.json
target/release/horn-cli box search specs/ehr1.toml --out runs/ehr1 [--shard 2/8] [--threads 16]
target/release/horn-cli box search specs/ehr1.toml --out runs/ehr1 --merge   # after the shards finish
```

Output is JSON (plus NDJSON progress on stderr with `--progress`). The studio keeps working. Its Python
`RustBem` backend can call the new multi-RHS solve (H1), and later `box bem` itself (H3), so studio and
headless runs share one implementation.

<a id="milestones"></a>
## Milestones

Each milestone is one PR against `main`, small enough to review in one sitting. Branches are
`ehr/h<n>-<slug>`; PR titles are `Headless enclosure H<n>: <title>`.

<a id="h0"></a>
### H0: This plan

Add this file. Mark M5–M10 in `enclosure-search-plan.md` as deferred, with a link here. PRs #54–#59 are
parked as drafts (see [Deferred](#deferred)).

<a id="h1"></a>
### H1: Multi-RHS in horn-bem

**Goal.** Solve every radiator group from one assembly and one LU per frequency.

**Design.**
- `solve_frequency_multi(prep, f_hz, excitations: &[Vec<C>]) -> Vec<FrequencyResult>`: assemble the
  matrix and the frequency-dependent quadrature once, factorise once, then for each excitation build the
  RHS, back-substitute and evaluate the field and `force_by_tag`. `solve_frequency_with_velocities`
  becomes the single-excitation case.
- `Problem.excitations: Option<Vec<{name, velocities: {tag: v}}>>`. When present, the result carries
  `by_excitation: {name: FrequencyResult-without-timings}` and the shared timings. Old inputs are
  unchanged.
- `solve_sweep` threads the excitations through. Frequency-parallel scheduling stays as is.
- Python `RustBem.solve` and `jobs._run_enclosure` send all groups in one horn-bem call when the binary
  supports it, and fall back to one call per group otherwise. `METRICS_VERSION` does not move, because the
  results are identical.

**Tests.**
- Multi equals N separate solves: f64 within 1e-10 relative, f32 within 1e-5.
- Pulsating-sphere known answer, driven as two hemisphere excitations.
- Python `test_enclosure_jobs.py` unchanged, plus a test that only one backend call is made.

**Verify.** Timing on Vented 20 L and 2 × RS180 at `lf-quick`, before and after. Expected about 1.9× and
about 2.7× faster.

<a id="h2"></a>
### H2: Cabinet BEM mesh in Rust (`horn-mesh::cabinet_bem`)

**Goal.** `cabinet_bem_mesh(design, tier) -> BemCabinet {mesh: TaggedMesh, radiators, symmetry}` for
parametric cabinets, replacing `cabinet.bem_mesh` for headless use.

**Design.**
- **Body.** Reuse `rounded_box` at the tier's edge length (`lf-quick` 28 mm, `lf-full` 18 mm, as in
  `cabinet.TIER_EDGE`).
- **Radiators.** These are conforming tagged patches, flush with the wall rather than 1 mm recesses. Each
  flat panel is meshed in 2D with each radiator's outline (circle, or rectangle for slot ports) as a
  constrained boundary, using polar rings inside the disk, so the tagged area equals Sd and the port area
  exactly. Grading goes from the radiator size (`2π·r/28`, clamped to 3 mm … edge, as in
  `_remesh_graded`) out to the tier edge length. Ports on the rear or side panels use the same panel
  mesher.
- **Tags.** Use the M3 convention: cones `10 + slot`, ports and passive radiators `20 + j`, rigid `3`.
- **Symmetry.** Use the X half-model when every radiator and its mirror are in the same drive group
  (M3's `_symmetric` rule). Otherwise use the full model.
- **Checks.** Run `horn_bem::check_mesh` (closed, consistently oriented). Each tagged area must be within
  0.5 % of the design area.
- **Fallback.** If conforming panels prove fragile on rounded edges, tag by centroid on a graded mesh and
  scale the velocity by `A_design / A_tagged` so volume velocity is preserved. The fallback is recorded in
  the PR and tested the same way.
- `horn-cli box preview --bem [--tier]` writes the mesh (JSON or STL) for inspection.

**Out of scope.** Uploaded cabinets (they stay in Python), internal geometry, and the 1 mm recess.

**Tests.**
- Every preset: closed, tagged areas, symmetry choice (vertical stack gives X; side by side gives off).
- Triangle count within ±30 % of the Python mesh.
- Pulsating-box sanity check: a uniform-velocity cube's radiated power against a sphere of equal volume at
  ka ≪ 1.

**Parity (in H3).** Rust mesh against the Python mesh, both through the same solver. The criteria are set
there.

<a id="h3"></a>
### H3: `horn-cli box bem`: mesh → sweep → load → lumped → response

**Goal.** One command reproduces the studio's cabinet Simulate result for parametric designs.

**Design.** A new module, `horn-cli/src/cabinet_bem.rs` (horn-cli gains a horn-bem dependency).
- **Tiers.** `lf-screen` (16 freqs, 20 Hz–1.5 kHz), `lf-quick` (24, 20 Hz–2 kHz) and `lf-full` (48,
  20 Hz–3 kHz), all geometric spacing and all at a 10° polar step, as in `jobs.TIERS`. Also allow
  `--freqs` and `--distance` (default 1 m).
- **Excitations.** One per drive group (`cone<slot>`, `port`) through H1. The observation points are the
  on-axis point at slot 0's cone, plus the horizontal and vertical arcs (`arc_points`).
- **Radiation load.** Port `jobs._radiation_load` and `_stage_row`: grouped `za`/`h_axis`/`cone_port`, the
  full `matrix` for N > 1, and `reciprocity_max_rel`. The JSON is identical, so `box solve
  --radiation-load` and the studio read it unchanged.
- **Response.** Call `horn_lem::solve` with the load. Superpose the on-axis value and the polars as
  `Σ_k U_k h_k / A_k + U_p h_p / A_p` (port of `_analyze_enclosure`). The output is `{design, tier, load,
  lem, spl_bem, baffle_step_db, polars, di, timings, mesh_stats}`.
- **Sharding.** `--shard i/n` solves every n-th frequency and writes a partial result.
  `box bem-merge parts/*.json` assembles the rest. The split is deterministic, so shards can run anywhere:
  other servers, RunPod Serverless or Modal.

**Tests.**
- Port the Python fixtures `python/tests/fixtures/radiation_load/*_monopole.json`: the same stage rows give
  the same load (1e-9) and the same SPL/polars (1e-9).
- Two-cone monopole matrix: mutual terms equal `jωρe^{−jkr}/(4πr)`, reciprocity ≈ 0.
- Sharded and merged equals unsharded (bit-identical).

**Verify (parity against the studio).** Vented 20 L and 2 × RS180 at `lf-quick`, Rust pipeline against
Python `jobs` on the Python mesh: on-axis SPL within 0.5 dB at 20–1000 Hz, `|Za_self|` within 5 %, baffle
step within 0.5 dB. The difference comes only from the mesh (H2). Paste both curves and timings into the
PR.

<a id="h4"></a>
### H4: Scorer in Rust (`horn-score`)

**Goal.** Port `enclosure_score.py` (M4) so `box bem --score` and the search need no Python.

**Design.**
- A new crate, `horn-score`, with `rustfft` for the IRFFT. It covers `Target`, `smooth` (1/N octave and
  ERB), the shared terms (target error, extension, ripple, time domain, headroom) and both scorers (`flat`,
  `preference` with NBD/SM/LFX/tilt and `pref_proxy`), with the M4 weights, ramps and verdict thresholds.
- Distortion and structure terms are absent (deferred), so the weights renormalise over the terms that are
  present, as in M4.
- Orbits come from H3's polars (LW/ER/SP/PIR, port of `metrics.spinorama` for the LF band).
- Output matches the Python `scores` block field for field.

**Tests.**
- Every known-answer test in `test_enclosure_score.py`, mirrored.
- Parity against Python `enclosure_score` on H3's two verify runs: score within 0.1 points, every subscore
  within 0.5.

<a id="h5"></a>
### H5: `horn-cli box search`

**Goal.** A resumable enclosure search from a TOML spec, using only Rust.

**Design.**
- **Spec (`specs/ehr1.toml`):** id, build (driver, material thickness, target), families (`V2P` vented
  parallel, `V25` 2.5-way with LP2 on slot 1, `C2` closed), knobs `[path, lo, hi, log?]`, categorical knobs,
  rejection rules, budgets (`n_valid`, `n_bem`, `local_budget`, `n_select`, `max_per_family`), tiers
  (screen `lf-screen`, rescore `lf-quick`/`lf-full`), scorer and objectives (`target_error_db` min,
  `score` max). It starts from M8's `ebs1` knobs and ranges, without bracing or nonlinear terms.
- **Stages,** each idempotent, with results written per design under `--out`:
  1. `sample`: seeded Latin hypercube until `n_valid` designs pass `sync`, `validate`, fit and the rules.
  2. `screen`: lumped model plus a lumped-only score, rayon-parallel, seconds in total.
  3. `bem`: the top `n_bem` per family at the screen tier.
  4. `local`: coordinate search on the BEM score from the best designs.
  5. `rescore`: final tier.
  6. `select`: Pareto plus a per-family cap.
  7. `export`: `design.json`, cabinet STL (`box preview --stl`), `summary.md` with cut list, port, Vb/Fb/F3
     and score.
- **Parallelism.** `--shard i/n` splits the BEM stages by design; `--merge` gathers the shards. Threads per
  process are set with `--threads`.
- `--dry-run` uses the lumped model only, for tests and CI.

**Tests.**
- Same seed gives the same sample.
- Coordinate search converges on a quadratic.
- Pareto on a hand-made set.
- `--dry-run` runs end to end on a tiny spec in under 30 s.
- Shard and merge give the same result as a single process.

**Verify.** `bench` (one design per tier) on the build server; a reduced real run (`n_valid 24`,
`n_bem 4`, `local_budget 6`) with timings in the PR.

<a id="h6"></a>
### H6: Run it elsewhere (docs and packaging)

- A `docs/enclosure-headless.md` usage guide covering commands, spec reference, output layout, budget
  table from `bench`, memory per tier (dense matrix `8·N²` bytes in f32) and thread guidance.
- A minimal `Dockerfile` (Rust build stage plus a slim runtime holding `horn-cli`) and a one-line
  `scripts/headless.sh` for a fresh Linux box.
- How to fan out: `--shard` over SSH hosts, or a RunPod Serverless or Modal handler that runs
  `horn-cli box bem --shard`. This is documented only, not built.
- Studio docs: cabinet Simulate and the search share one implementation.

<a id="deferred"></a>
## Deferred from the ebs plan

These PRs are parked as drafts. The work is kept for later, not lost.

| ebs | PR | Status |
|---|---|---|
| M5 nonlinearity proxy | #54 | Deferred. Can return as a `horn-lem` feature plus a score term once H5 runs. Its open review finding (RK4 step cost) must be fixed first. |
| M6 bracing / FEM N-driver | #55 | Deferred. The structure term stays absent from scores. |
| M7 `scripts/search/common.py` | #56 | Dropped. The Rust search replaces it. |
| M8 `enclosure_search.py` + `ebs1` | #57 | Superseded by H5. Its knob ranges, rejection rules and `bench` measurements carry over to `ehr1`. |
| M9 findings explorer | #58 | Deferred. Can read H5's output later. |
| M10 docs | #59 | Superseded by H6. |

Also out of scope: uploaded cabinets in Rust, UI changes, GPU solvers, a hosted solver service.

<a id="conventions"></a>
## Conventions

- **Green before and after:** `cargo test --workspace`, `cargo clippy --workspace --all-targets -- -D
  warnings` (compare the lint inventory; some lints already fail on `main`), `cargo build --release -p
  horn-cli -p horn-bem`, the wasm builds, and `python/.venv/bin/python -m pytest python/tests -q -k "not beat
  and not runpod"`.
- **Compatibility:** single-driver studio results are unchanged unless a PR says why. Old design JSON
  loads. The radiation-load JSON stays readable by the studio and `box solve`.
- **Python is the reference** until H3/H4 parity passes. After that, Rust is the source of truth for
  headless runs, and the studio may switch to it.
- Every new equation has a known-answer test. No `unwrap` on user JSON.

<a id="budget"></a>
## Budget (estimates; H5's `bench` replaces them)

Per frequency, all groups, after H1:

| Design (lf-quick mesh) | 4 cores today | 4 cores after H1 | 16 cores after H1 |
|---|---|---|---|
| Vented 20 L, 2 groups | 6 s | ~3.3 s | ~1 s |
| 2 × RS180, 3 groups | 25 s | ~9.3 s | ~2.5 s |

A two-woofer `lf-quick` run (24 frequencies) goes from about 10 min to about 3.7 min on 4 cores, and
about 1 min on 16. Frequencies run side by side when memory allows (`PARALLEL_SWEEP_MEMORY`). With
`--shard` across n machines, wall time divides by about n.

<a id="risks"></a>
## Risks

- **The Rust mesh differs from the Python mesh.** H3's parity gate is set to tolerances that matter for
  scoring, and the fallback tagging keeps volume velocity exact.
- **Two implementations drift.** Python stays the reference until parity passes, and fixtures are shared
  through `python/tests/fixtures`.
- **The scorer port is the largest piece.** It is mirrored test by test. If H4 lags, H5's `sample`,
  `screen` and `--dry-run` stages can still land first.
- **BEM cost is still high for `lf-full`.** The search uses `lf-screen` and `lf-quick`, with `lf-full` only
  for rescoring the shortlist.
