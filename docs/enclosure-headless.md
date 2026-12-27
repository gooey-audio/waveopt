# Headless cabinet BEM, scoring and search (`horn-cli box bem`, `box search`)

One Rust binary meshes a parametric cabinet, solves its radiation with the BEM, couples the result to the
lumped driver/box model, scores the response, and runs a whole enclosure search from a TOML spec. It needs
no Python, browser or studio server. This is the [headless plan](enclosure-headless-plan.md): H1
(multi-RHS), H2 (Rust cabinet mesh), H3 (`box bem` with `--shard` and `box bem-merge`), H4 (`horn-score`),
H5 (`box search`) and H6 (packaging).

For independently driven pistons, horizontal interference, flared recesses and DSP routing,
see [Stereo coverage on a finite baffle](stereo.md). The stereo study uses prescribed volume
velocities so you can compare layouts before selecting drivers.

Contents: [Quick start](#quick-start-macos-or-linux) · [What it does](#what-it-does) · [Output](#output) ·
[Accuracy and cost](#accuracy-and-cost) · [Sharding one run](#sharding-one-run-box-bem---shard) ·
[Search](#search-box-search) · [Running it elsewhere](#running-it-elsewhere)

## Quick start (macOS or Linux)

The headless build script follows [the solver's main branch](../crates/horn-bem/README.md).
For a distributed search, use the same `Cargo.lock` on all machines and run
`WAVEOPT_BEM_LOCKED=1 scripts/headless.sh` so every shard uses the same solver.

```bash
scripts/headless.sh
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

Not built yet: uploaded cabinets, distortion and panel score terms, bracing in the search.

<a id="sharding-one-run-box-bem---shard"></a>
## Sharding one run (`box bem --shard`)

Frequencies are independent, so one run can be spread over machines. `--shard i/n` solves every n-th
frequency from i (`i, i+n, …`) and writes a part file (mesh stats, radiator groups and the per-group
transfers of its frequencies). `box bem-merge` takes all n parts in any order, checks that they come from
the same design, tier and precision and cover every frequency once, and finishes the run (radiation load,
lumped model, polars, figures, score) as one unsharded `box bem` would:

```bash
horn-cli box bem examples/enclosures/ehr-03.json --tier lf-full --shard 0/3 -o p0.json   # machine A
horn-cli box bem examples/enclosures/ehr-03.json --tier lf-full --shard 1/3 -o p1.json   # machine B
horn-cli box bem examples/enclosures/ehr-03.json --tier lf-full --shard 2/3 -o p2.json   # machine C
horn-cli box bem-merge p0.json p1.json p2.json -o run.json
```

The scorer and target given to the shards are kept in the parts. The merged result matches the unsharded
one to rounding: the field sums run on rayon, so the last bit can change between any two runs, sharded or
not. Each shard meshes the cabinet itself; the mesh is deterministic.

<a id="search-box-search"></a>
## Search (`box search`)

```bash
horn-cli box search specs/ehr1.toml --bench                    # timings and an estimate for this machine
horn-cli box search specs/ehr1.toml --dry-run                  # the whole search, lumped only (seconds)
horn-cli box search specs/ehr1.toml --out runs/ehr1            # the real search; run it again to resume
horn-cli box search specs/ehr1.toml --out runs/ehr1-small \
  --n-valid 24 --n-bem 4 --local-budget 6 --n-select 3 --rescore-tier lf-screen   # a reduced run
```

The stages run in order. Each one writes its results under `--out` (default `runs/search/<id>`, or
`<id>-dry` with `--dry-run`) and skips the ones already there whose design, tier, precision, target and
scorer match, so an interrupted run resumes where it stopped and a changed spec recomputes only what it
changed. `--until <stage>` stops after that stage.

| Stage | Writes | Work |
|---|---|---|
| `sample` | `sample.json` | Latin hypercube batches per family (SplitMix64, seeded by `seed` and the family id) until `n_valid` designs pass `sync`, `validate`, the fit checks and the spec's `rules`. Rejections are counted by reason. |
| `screen` | `screen.json` | The lumped model and both scorers for every valid design, in parallel. Milliseconds each. |
| `bem` | `bem/<id>.json` | The best `n_bem` per family (Pareto over the two objectives first, then utility) through `box bem` at the screen tier. |
| `local` | `local/<family>-<min\|max>.json` | Two coordinate searches per family from the two ends of its BEM trade-off (least min-objective above the median max-objective, and the reverse), `local_budget` BEM solves each. Steps go to `bem/<family>-La…`/`-Lb…`. Invalid steps cost no solve. |
| `rescore` | `rescore/<id>.json`, `<id>.full.json` | The start and best of every run at the rescore tier, with the full `box bem` result. |
| `select` | `select.json` | Pareto plus utility (normalised max-objective − normalised min-objective), at most `max_per_family` per family and `n_select` in all. |
| `export` | `export/<rank>-<id>/{design.json, cabinet.stl, summary.md, bem.json}`, `summary.md` | Per finalist: the design (loads in the studio), a preview STL, and a sheet with figures, cut list for a butt-jointed box, driver positions, low-pass L/C values, port and scores. The run summary has the finalists, per-stage counts, top rejections and the local runs. |

Also written: `spec.toml` (a copy) and `provenance.json` (git SHA and dirty flag, version, arguments,
tiers, budgets). `--dry-run` replaces every BEM run by the lumped model with a piston load (the tiers are
recorded as `dry-run(<tier>)`), for tests and CI. `--bench` times one lumped solve and one BEM run per
tier on the first family's mid-point design and estimates the whole search. `--progress` prints NDJSON
events (`start`, `stage`, `sample`, `design`, `local`, `local_done`, `waiting`, `chosen`, `done`).

Options: `--families V2P,C2`, `--n-valid`, `--n-bem`, `--local-budget`, `--n-select`, `--screen-tier`,
`--rescore-tier`, `--precision`, `-j/--threads`, `--concurrency`, `--max-memory-gb` (as `box bem`),
`--keep-full` (keep the full `box bem` result of every BEM-stage design, about 1 MB each), `-q`.

### Spec

`specs/ehr1.toml` is the reference: two RS180-8 in a floorstander, three families (vented parallel,
vented 2.5-way with an LP2 on the lower woofer, closed), ported from M8's `ebs1` without bracing or the
nonlinear terms.

| Key | |
|---|---|
| `id`, `title`, `question`, `seed` | Names and the sampling seed. |
| `scorer`, `objectives`, `trade` | Headline scorer (`flat`/`preference`); two objectives `[key, "min"]`, `[key, "max"]`, where a key is `score` or any field of the score's `figures` or `subscores`; score points worth one unit of the min-objective in the local search. |
| `[build]` | `base` (a design JSON path relative to the spec, `preset:` or `blob:`), `set` (design paths set on every family), `target` (the studio's `Target`), `assumptions` (copied into the summary). |
| `[budget]` | `n_valid`, `n_bem`, `local_budget`, `n_select`, `max_per_family`, `max_batches` (40). |
| `[tiers]` | `screen` and `rescore` BEM tiers. |
| `[rules]` | `min_vb_l`, `min_aspect`, `max_aspect` (height/width), `inner_depth_margin` (port length ≤ inner depth − margin), `port_clear` (mm from a front port to the lowest cone, for `@port_y_u`). |
| `[local]` | `step` (0.12 of each range) and `min_step` (0.02). |
| `[[knobs]]`, `[[families]]` | Knobs of every family, then each family's `id`, `name`, `blurb`, `set` and own `knobs`. |

A knob is `{path, lo, hi, log?}` (linear, or geometric with `log`) or `{path, values = [...]}`
(categorical). A path is a dotted design path with numeric array indices (`cabinet.width`,
`drivers.1.filter.fc`, `box.port.position`). Four derived knobs are built in: `@driver_top` (cabinet top to
the upper cone centre) and `@driver_gap` (centre to centre) stack every driver slot at x = 0;
`@port_d` makes the port round with that diameter; `@port_y_u` puts the port row at that fraction of its
free span (the rear panel, or the baffle below the lowest cone less `port_clear`). A vented family with a
`box.fb` knob gets its port length from the tuning in `sync`; an Fb the box cannot reach is a rejection.

### Sharding a search

`--shard i/n` computes every n-th item of the BEM stages (designs in `bem` and `rescore`, runs in
`local`). `sample` and `screen` are cheap and deterministic, so every shard computes them the same way.
A shard stops at the end of a stage until the other shards' files are in its `--out`, and prints how many
it has; run the same command again once they are there. On a shared disk (NFS, a mounted bucket) every
shard can use the same `--out` and just repeat its command. On separate machines, copy the files
between stages:

```bash
# on each machine k of 4 (same commit, same spec):
horn-cli box search specs/ehr1.toml --out runs/ehr1 --shard k/4      # stops after bem
# gather: rsync every machine's runs/ehr1/bem/ into every machine's runs/ehr1/bem/, then repeat (local),
# gather local/ and bem/, repeat (rescore), gather rescore/, and finally on one machine:
horn-cli box search specs/ehr1.toml --out runs/ehr1 --merge          # select + export, no BEM
```

`--merge` computes no BEM and fails if a result is missing. A shard and a single process give the same
`select.json`.

<a id="running-it-elsewhere"></a>
## Running it elsewhere

- **A fresh Linux box:** `scripts/headless.sh` installs rustup if needed, builds horn-cli for the host
  CPU and prints the next commands.
- **Docker:** `docker build -t horn-cli .` gives a slim image whose entrypoint is `horn-cli`, with `specs/`
  and `examples/enclosures/` in `/work`: `docker run --rm -v "$PWD/runs:/work/runs" horn-cli box search
  specs/ehr1.toml --out runs/ehr1`.
- **Memory:** one dense f32 matrix is `8·N²` bytes for N unknowns (f64: `16·N²`), one per frequency in
  flight. An ehr1 floorstander (X half model) has about 2.5k unknowns at lf-screen/lf-quick (28 mm) and
  about 5.5k at lf-full (18 mm), so about 50 MB and 240 MB per matrix. `box bem` keeps 60 % of RAM for
  matrices by default (`--max-memory-gb`).
- **Threads:** by default every frequency gets its own thread and spare threads go to each LU; a search
  runs one design at a time with every thread. On a large machine `-j` limits the threads, and several
  `--shard` processes on one machine (each with `-j`) also work.
- **Fan-out:** a shard is a plain command, so any runner works. Over SSH hosts, start
  `horn-cli box search … --shard k/n` on host k and rsync the result directories between stages. A
  serverless handler (RunPod Serverless, Modal) only needs to run `horn-cli box bem <design> --tier …
  --shard k/n -o part.json` and return the part; the caller merges with `box bem-merge`. This is
  documented, not built.
- **Bench on this Mac (12 threads):** ehr1's mid-point V2P design takes 3.8 s at lf-screen and 65 s at
  lf-full; the whole ehr1 spec (360 screens, 240 BEM at lf-screen, about 12 at lf-full) is about 28 min.
