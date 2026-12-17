# Waveopt – Parametric Waveguide Optimization with BEM

Waveopt is a web app for designing and analyzing acoustic shapes using the Boundary Element Method. It uses a [rust based BEM implementation](https://github.com/gooey-audio/boundary-element-solver) to score the directivity of waveguides and horns 3d meshes. 

## WaveOpt Studio (browser designer)

Shape baffle-mounted waveguides by dragging parameters inside a fixed rim (rectangle, oval
or superellipse). Add Tritonia-style creases, ridges and flutes, check the result with a
BEM solve (local CPU or a RunPod GPU), get a 0–100 "sounds decent?" score, and export a
watertight STL with driver and faceplate holes: a slim shell body (or a support-free 45°
one), halves or quarters with printed seam keys, and an optional flat bottom, plinth, legs, cradle stand, box block or steel bracket drawings for sitting on a cabinet.

```bash
scripts/setup-local.sh     # Julia + BEAT Engine (CPU), Python venv, wasm toolchain, npm
scripts/studio.sh          # http://127.0.0.1:8765 — the waveguide studio; /start picks a modeller
```

The hosted build (Vercel) is public: the waveguide studio is the home page (`/`; `/studio` still
works) and the modeller picker is at `/start`. Visitors need no account: the studio, the browser
solver, design links and STL export all work signed out. Saved designs are hidden until you sign
in, and nothing offers sign-in yet: go to `/signin`. The geometry engines and the horn-bem solver (Simulate, Suggest tweaks) run as
WebAssembly in the browser. Saved designs live in the Vercel Blob store, per account, and STL export —
whole bodies, halves and quarters with mounting holes and seam keys — runs in a Vercel
Function (horn-wasm plus manifold3d, the same pipeline as the local server). The Enclosure mode’s cabinet BEM,
reference horns and the RunPod GPU need the local studio server. See
[Hosted build](docs/studio.md#hosted-build-vercel).

After **Simulate**, select **Show 3D pressure** beside the verdict to explore the
waveguide’s radiation pattern. Move the mic in azimuth and elevation at 2 m
and scrub frequencies to see where the level drops by 6 dB. The
[3D pressure view](docs/studio.md#3d-pressure) interpolates between the completed
horizontal and vertical sweeps without another solve.

The Acoustic field is a private admin preview for the signed-in account
`brian@brianhurlow.com` only. After a waveguide simulation with
**horn-bem · this browser**, use **Acoustic field →
Prepare animation** to prepare surface pressure and horizontal/vertical air slices
for the complete analyzed sweep. Scrub solved frequencies or play a slowed harmonic
phase cycle; preparation is separate from ordinary simulations. See
[Acoustic field](docs/studio.md#acoustic-field) for controls and sampling limits.

**Search findings** (`/findings` on the hosted build) lists every waveguide search with the constraints it was
given and what limited it, and keeps a library of every simulated design with a small 3D thumbnail. Each search
shows the coverage-versus-score trade-off and the shortlisted castings, with one click into the modeller.
`scripts/search/waveguide_search.py` runs the searches from a spec in `scripts/search/specs/`; see
[docs/waveguide-search.md](docs/waveguide-search.md) for the method, results and learnings.

**Preset scores** (`/presets`) lists every built-in waveguide preset with its Quick and Full score, sub-scores and
beamwidth solved ahead of time, filterable by score (for example 70+), driver and mount, with one click into the
modeller. `scripts/dev/preset_scores.py` writes the data; see [Preset scores](docs/studio.md#preset-scores).

The **Enclosure** mode models a driver in a closed, vented or passive-radiator box.
A lumped Thiele/Small model gives Fb, impedance, excursion, port velocity and max SPL
instantly. An optional BEM solve of the cabinet (parametric, or a model you upload) adds
the baffle step and the low-frequency directivity. See [docs/enclosure.md](docs/enclosure.md).
[docs/enclosure-search-plan.md](docs/enclosure-search-plan.md) plans an enclosure search in the style of
the waveguide search: several drivers, scorers, distortion, bracing and published findings.
[docs/enclosure-headless-plan.md](docs/enclosure-headless-plan.md) narrows it to a headless, Rust-only
cabinet BEM, scoring and search pipeline that runs on any server. `horn-cli box bem` meshes, solves and
scores a cabinet headless (`--shard i/n` spreads it over machines), and `horn-cli box search
specs/ehr1.toml` runs a whole enclosure search: see [docs/enclosure-headless.md](docs/enclosure-headless.md).

**Baffle lab** (`/baffle`) lets you place up to ten independent drivers, inspect their
3D mesh and compare cancellation across listening angles. Adjust Mid and Side percentages,
link driver pairs and vary the stereo input correlation. Pin a response, edit spacing
or guides and run a single-frequency cabinet BEM solve in the browser. See the
[baffle lab guide](docs/stereo.md#baffle-lab-in-the-browser).

**Headless stereo coverage.** Compare spacing, recessed waveguides and Mid/Side routing with
`target/release/horn-cli box stereo specs/stereo-pair.toml --points`. Open
`runs/stereo/stereo-pair-points/index.html` for phase and cancellation plots.
Omit `--points` to solve the finite cabinet. The [stereo study guide](docs/stereo.md)
covers complex transfers, custom probes, crossovers and validation.

The **Design** page (`/design`) is for styling rather than acoustics. It generates contact sheets of distinct
speakers (form, driver layout, baffle, waveguide, port, grille, feet and materials) that you breed and edit, then
hands the cabinet to the Enclosure mode and back. `scripts/design/sheet.mjs` renders the same sheets headless. See
[docs/design.md](docs/design.md).

See [docs/studio.md](docs/studio.md) for the geometry model, the solver setup, the scoring,
printing and RunPod details, and [docs/benchmarks.md](docs/benchmarks.md) for timings.
See [docs/bem-review.md](docs/bem-review.md) for the BEM accuracy review, fixes,
refinement measurements and remaining numerical work.
[docs/research/jbl-waveguides.md](docs/research/jbl-waveguides.md) catalogs JBL's horn and waveguide
families, with links, as a menu of wall shapes to model next.
BEAT Engine (GPL-3.0, the Boundary Lab solver) is installed at runtime and driven as a
separate process. The native CLI and browser worker build from the same commit on
[Boundary Element Solver’s main branch](https://github.com/gooey-audio/boundary-element-solver).
Studio startup, headless and web build scripts refresh both together. See [BEM integration](crates/horn-bem/README.md)
for locked builds and offline use.

> The legacy `simulate`/`optimize` commands below still use `python/bem_solver/solve.py`.
> That solver is not physically valid: it shines a plane wave on an open shell with no
> throat source. Use the studio pipeline (`python -m waveopt_studio solve`) for real
> results.

## Quick Start

```bash
# Build
cargo build --release

# Generate a mesh
cargo run -- generate examples/axisymmetric_round_waveguide.toml -o output.stl

# Run a simulation (requires Python3 + numpy)
cargo run -- simulate examples/axisymmetric_round_waveguide.toml

# Run optimization
cargo run -- optimize examples/optimize_beamwidth.toml -o outputs/

# Show system info
cargo run -- info
```

## Architecture

```
Rust parametric CAD model
        ↓
Generate horn/waveguide surface mesh
        ↓
Export mesh: STL/OBJ
        ↓
Python bridge / solver runner
        ↓
BEM++ Helmholtz acoustic solve (or analytical fallback)
        ↓
Sample pressure field on listening sphere/grid
        ↓
Compute acoustic metrics
        ↓
Optimizer proposes new geometry parameters
        ↓
Repeat
        ↓
Export best design for printing/testing
```

## Crate Structure

| Crate | Purpose |
|-------|---------|
| `horn-geometry` | Parametric horn generation (axisymmetric, rectangular, spline) |
| `horn-mesh` | Mesh export (STL, OBJ) and quality analysis |
| `horn-optimize` | Optimization engine, Python solver bridge, metrics |
| `horn-cli` | CLI interface (`wg` subcommands drive the studio geometry) |
| `horn-wasm` | Browser bindings for live preview |
| `horn-bem` | Rust API and JSON CLI for the external BEM solver (studio default) |

## Supported Features

### Horn Types
- Axisymmetric (revolved 2D profile)
- Rectangular waveguide
- Spline-defined (planned)

### Flare Profiles
- Conical, Exponential, Hyperbolic
- Tractrix, Le Cléac'h, OS Waveguide

### Optimization Methods
- Nelder-Mead simplex
- Random search
- Particle swarm optimization
- Bayesian optimization (planned)

### Simulation Backends
- **BEM++** (recommended): Full boundary element method for Helmholtz exterior
- **Analytical piston-in-baffle**: Fast fallback using classical acoustics

## Dependencies

### Required
- Rust 1.74+
- Python 3.8+

### Recommended (for production use)
- `pip install bempp-cl numpy scipy trimesh`
- CUDA toolkit (for GPU-accelerated BEM solvers)

### Fallback (zero-dependency mode)
The Python solver falls back to a pure stdlib analytical model if no packages
are installed.

## Example Configurations

See the `examples/` directory:
- `axisymmetric_round_waveguide.toml` — 1" exponential horn
- `rectangular_90x60_waveguide.toml` — 90°×60° OS waveguide
- `optimize_beamwidth.toml` — Optimization problem definition

## License

MIT
