# Headless cabinet BEM and scoring (`horn-cli box bem`)

One Rust binary meshes a parametric cabinet, solves its radiation with the BEM, couples the result to the
lumped driver/box model and scores the response. It needs no Python, browser or studio server. This is
the first slice of the [headless plan](enclosure-headless-plan.md): H1 (multi-RHS), H2 (Rust cabinet
mesh), H3 (`box bem`, without `--shard`) and H4 (`horn-score`). The search (H5) is not built yet.

## Quick start (macOS or Linux)

```bash
cargo build --release -p horn-cli
target/release/horn-cli box bem examples/enclosures/ehr-01.json            # lf-quick, flat scorer
target/release/horn-cli box bem examples/enclosures/ehr-03.json --tier lf-screen --scorer preference
target/release/horn-cli box bem "preset:Vented 20 L" -o run.json           # built-in preset
WAVEOPT_BLOB_TOKEN=… target/release/horn-cli box bem "blob:ehr-02 6.5in sealed 13L"  # saved design
```

Progress goes to stderr: one line per frequency with the elapsed time, an ETA and the assembly/LU times,
then a summary of the score, its terms, F3, the baffle step and the notes. In a terminal the full result
is written to `runs/bem/<name>-<tier>.json` (gitignored). When stdout is redirected it receives the JSON
instead; `-o FILE` writes it to a file. `--progress` replaces the human lines with NDJSON events (`start`,
`mesh`, `status`, `freq` with `done/total/eta_s`, `done` with the score) for scripts. `-q` silences
stderr.

| Option | Default | |
|---|---|---|
| `--tier` | `lf-quick` | `lf-screen` (16 freqs, 20 Hz–1.5 kHz, 28 mm mesh), `lf-quick` (24, 20 Hz–2 kHz, 28 mm), `lf-full` (48, 20 Hz–3 kHz, 18 mm) |
| `--freqs` | | Override the frequencies: `lo:hi:n` (geometric) or `f1,f2,…`. Polars need a geometric grid of 8 or more. |
| `--scorer` | `flat` | Headline score, `flat` or `preference`. Both are always computed. |
| `--target` | | `Target` JSON (path or inline), same fields as the studio: `{"f3_hz": 45, "kind": "tilt", "tilt_db_oct": -0.5}` |
| `--precision` | `f32` | Matrix precision, as the studio. `f64` doubles the memory and is slower. |
| `-j/--threads` | all cores | Rayon worker threads. |
| `--concurrency` | auto | Frequencies solved at once. Auto uses one per thread, limited by the frequency count and the memory budget. Spare threads go to each LU. |
| `--max-memory-gb` | 60 % of RAM | Budget for the dense matrices in flight (one per concurrent frequency). |

Design sources: a JSON path, `preset:<name>` (`horn-cli box presets`), `blob:<name>` (the studio's saved
designs, fetched with `curl` using `WAVEOPT_BLOB_TOKEN` or `BLOB_READ_WRITE_TOKEN`), or `-` for stdin.
Designs must validate (`horn-cli box check`); run `horn-cli box sync` on hand-edited JSON first.
Uploaded cabinets (`cabinet.source = "upload"`) are not supported headless yet.

## The proposals in `examples/enclosures/`

Five synced designs, also saved in the studio's library (Blob store, the Load menu) by
`scripts/upload-enclosure-presets.sh`:

| File | Design |
|---|---|
| `ehr-01.json` | RS180-8 bookshelf, 16 L vented at 42 Hz, front port under the woofer |
| `ehr-02.json` | SB17NRX 6.5" sealed, 13 L with light fill, 25 mm round-overs |
| `ehr-03.json` | Two RS180 stacked in a 46 L tower (parallel, 4 Ω), two front ports at 36 Hz |
| `ehr-04.json` | Scan-Speak 18W/8531 stand-mount, 26 L, rear 100 × 25 mm slot port at 35 Hz |
| `ehr-05.json` | RSS265HF 10" sub with a rear passive radiator, 48 L |

## What it does

1. **Mesh** (`horn_mesh::cabinet_bem`). Each panel of the box is triangulated in 2D (constrained
   Delaunay, `spade`) with the panel outline, the tangent lines of the rounded edges and every
   radiator outline as constraints, so cones and ports are flush, conforming patches whose tagged area
   is within about 1 % of the design area. Elements grade from the radiator outline (`2πr/28`, 3 mm to
   the tier size) to the tier size. The sharp box is then mapped onto the rounded box. Symmetric
   designs (every radiator on `x = 0` or mirrored in its drive group) use the X half model. A radiator
   that does not fit the flat part of its panel is tagged by centroid instead, with a warning; the
   solve then scales its velocity by `A_design / A_mesh` so the volume velocity is the design's.
   `horn-cli box preview --bem [--tier] [--stl out.stl]` writes the mesh.
2. **BEM** (`horn_bem::solve_sweep_multi`). One excitation per drive group (`cone<slot>`, `port`), all
   solved from one matrix assembly and one LU per frequency. Small problems solve several frequencies
   side by side, larger ones one at a time with every thread.
3. **Radiation load**: a port of the studio's `jobs._radiation_load` (grouped `za`/`h_axis`, the full
   `matrix` for several driver slots, reciprocity check), read by `horn_lem::solve` unchanged.
4. **Response**: the lumped model with that load gives `spl_bem`; on the BEM grid its volume
   velocities superpose the H/V orbits (`Σ_g U_g h_g`), which give the polars and DI.
5. **Figures** (port of `enclosure_metrics.analyze`): baffle step and its centre, F3 in free space,
   max SPL with the BEM load, DI.
6. **Score** (`horn-score`, a port of `enclosure_score.py`): the `flat` and `preference` scorers with the
   M4 weights and ramps. Distortion and panel terms have no input yet and are left out, so the weights
   renormalise as in the studio.

## Output

`{kind, version, design, tier, mesh {symmetry, stats, radiators, unknowns}, load, lem, figures, score,
timings}`. `score` has the studio's shape (`scorer, score, verdict, subscores, weights, figures, curves,
scores {flat, preference}, notes_good, notes_bad, target`). `load` can be passed to
`horn-cli box solve --radiation-load` or loaded in the studio.

## Accuracy and cost

Against the studio's Python pipeline (Python mesh, horn-bem), at `lf-screen`:

| Design | ΔSPL on axis 20 Hz–1 kHz | Δ\|Za cone\| | Baffle step | Flat score | Time (2-thread VM) |
|---|---|---|---|---|---|
| Vented 20 L | ≤ 0.24 dB | ≤ 3.4 % | 7.40 vs 7.44 dB | 68.8 vs 69.4 | 15 s vs 107 s |
| 2 × RS180 vented | ≤ 0.22 dB | ≤ 4.2 % | 8.05 vs 8.10 dB | 68.8 vs 69.2 | 60 s vs 802 s |

The Rust mesh has fewer triangles than the Python one (1.6k against 3.7k for Vented 20 L and 2.7k against 6.1k for 2 × RS180, both X half models)
because the radiators are flush instead of recessed 1 mm. Together with the multi-RHS solve, that makes
it several times faster. Frequencies are independent, so by default every thread solves its own frequency, with the
frequencies handed out as each worker frees up. This is limited only by memory: one f32 matrix is
`8·N²` bytes, so about 67 MB for the 2.9k-unknown `ehr-03` tower. When fewer frequencies fit than there
are threads, the spare threads go to each LU. On this 2-thread VM, 2 frequencies in flight ran 2× faster
than 1 frequency using both threads (6.3 s against 12.7 s for 4 frequencies of `ehr-03`), with
identical results. The start line shows the plan, e.g. `2 in flight × 1 LU thread(s)`.
For a native-CPU build use `RUSTFLAGS="-C target-cpu=native" cargo build --release -p horn-cli`.

Not built yet: `--shard`/merge, the search (`box search`), uploaded cabinets, distortion and panel score
terms.
