# WaveOpt Studio

WaveOpt Studio is a browser tool for designing baffle-mounted waveguides. You drag parameters to sculpt a horn inside a fixed mounting rim, check its acoustics with a boundary-element (BEM) solver, and export a printable STL.

```
web/ (Vite + TypeScript + three.js + horn-wasm)   live 3D preview, sliders, profile handles, plots
        │  HTTP / SSE
python/waveopt_studio (FastAPI)                   jobs, metrics, STL export, cloud control
        ├─ horn-cli wg …          (Rust)            BEM body, print solid, instant checks
        ├─ horn-bem · Rust, local CPU  (default)    native Burton–Miller solver, no Julia
        ├─ BEAT Engine · local CPU (Julia)          reference solver, warm worker process
        ├─ BEAT Engine · RunPod GPU (CUDA)          pod worker over HTTPS
        └─ explore.py                               "Suggest tweaks" search
```

The geometry exists once, in Rust (`crates/horn-geometry/src/waveguide`, `crates/horn-mesh/src/waveguide_mesh.rs`). It is compiled to WASM for the instant browser preview, and the server runs the same code through `horn-cli`. The mesh you see is the mesh that gets simulated and printed.

## Quick start

```bash
scripts/setup-local.sh            # Julia 1.12.6, Python venv, BEAT Engine (CPU), wasm toolchain, npm deps
scripts/studio.sh                 # builds wasm + web, serves http://127.0.0.1:8765
# In a Conductor cloud workspace: conductor preview set --port 8765
```

Headless use:

```bash
python/.venv/bin/python -m waveopt_studio solve "preset:Tritonia" --tier quick [--backend rust|beat-cpu|beat-cloud]
python/.venv/bin/python -m waveopt_studio export my_design.json -o horn.stl
python/.venv/bin/python -m waveopt_studio cloud start|status|stop|teardown
target/release/horn-cli wg check "preset:Six-petal flower"
target/release/horn-cli wg bem design.json --tier full --stl bem.stl
```

## The waveguide family

Coordinate frame: the throat is at z = 0 and the rim lies in the baffle plane z = depth. +Z points forward, +X is horizontal and +Y is vertical; θ is measured from +X towards +Y. This matches Boundary Lab and BEAT. Design JSON uses millimetres and degrees, and partial JSON is fine because missing fields take their defaults.

1. **Rim (hard constraint).** The mouth outline in the baffle plane: a rounded rectangle, an oval or circle, or a superellipse. The wall always lands exactly on it.
2. **OS-SE profile per azimuth** (Ath's formula):
   `r(z,θ) = √((k r0)² + 2 k r0 z tan a0 + z² tan² α(θ)) + r0(1−k) + (s(θ) L / q)(1 − (1 − (q z/L)ⁿ)^(1/n))`,
   where `s(θ) = s + Δs·cos²θ`.
3. **Coverage α(θ).** Either *auto* or *manual*:
   - *Auto*: solved in closed form so the OS-SE wall reaches `guide_fraction` × rim radius at the mouth.
   - *Manual*: set from H/V angles.
4. **Crease layers.** These add to α(θ) and are what shape the creases and ridges inside the fixed rim:
   - `Signed`: `A·sign(c)|c|^p`, with `c = cos(m(θ − φ))`.
   - `Peaks`: `A·|c|^p`, giving 2m sharp creases.

   Ath's Tritonia is exactly `α = 48.5 − 7 cos⁵(2θ) − 16 sin¹²(θ)` with `s(θ) = 0.7 + 0.2 cos²θ`. That is the default preset. Optional *spiral twist* rotates the crease phase with depth.
5. **Morph onto the rim.** `r = r_osse(z) + w(t)·(R_rim(θ) − r_osse(L))`, with `w = ((t − fixed)/(1 − fixed))^rate`.
6. **Flutes.** Fine radial ripples with a smooth axial window, so the rim stays exact. `flutes.twist_deg` turns them into spirals by rotating the pattern from throat to mouth.
   - **Lobes** (`lobes`) have the same shape as flutes but are bold: 2–16 petals (positive depth) or scallops (negative), up to ±20 mm.
   - Lobes grow over `start`…`end` and are then held. They are added before the morph, which blends them into the exact rim; large lobes with an abrupt morph can pinch, and the instant checks flag it.
   - `lobes.twist_deg` swirls them.
   - **Top/bottom tilt** (`profile.tilt_deg`) adds tilt·sin θ to the coverage angle, so the upper half flares wider than the lower (or the reverse). It keeps the left/right mirror only, so the BEM uses a half model.
   - Twisted flutes or lobes need the full model, like twisted creases.
7. **ES-800-like (parametric).** An editable stand-in for Joseph Crowe's ES-800 bi-radial horn. It uses the published 300×152 mm outline and the 1" throat on 4 × M6 / 76 mm, and is the closest fit of this family to the real horn's simulated beamwidth. For exact comparison use the real-geometry reference (see Reference horns; needs blob access).
8. **Faceplate.** A flat flange around the rim, flush with the baffle, with countersunk screw holes.

### Symmetry and cost

Mirror symmetry is decided from the parameters (`crates/horn-geometry/src/waveguide/symmetry.rs`). The BEM then solves a quarter model (`xy`) or a half model (`x`). Asymmetric shapes need the full model, which means 4× the unknowns and up to 64× the LU cost. Shapes that need the full model:

- spiral twist (with any active crease layer)
- odd `Signed` harmonics at phase 0
- odd flute counts at phase 0
- crease or flute phases that are not a multiple of 90°/F (F = m for `Signed`, 2m for `Peaks`, the count for flutes)

An off-centre axis in the baffle only removes the horizontal mirror, so it gives a half model (`x`).

The UI shows a cost badge.

## Simulation

**Body.** The BEM body is closed:

- a flat throat piston (tag 2, unit normal velocity)
- the horn wall (tag 1)
- a rigid enclosure (tag 3). This is either a box with rounded edges and the waveguide flush in its baffle, or the printed part alone.

All parts are meshed by a contour loft. Rings are sampled at equal arc length, neighbouring rings are stitched in θ order (conforming by construction), and vertices sit exactly on the symmetry planes. Element sizes are graded from throat to mouth to baffle to rear, like Ath/Boundary Lab: Quick uses 5/11/24/45 mm and Full uses 3/6.5/15/32 mm.

These are target spacings, not maximum triangle edges or frequency-validity guarantees. Studio reports the **actual longest triangle edge per physical tag** (horn, source, enclosure) and, at the requested maximum frequency, `elements/wavelength = c/(f h)` and `kh = 2 pi f h/c`, where `h` is that edge in metres and `c = 343 m/s`. It also reports `c/(6 h)` as a conservative **6 elements/wavelength guideline frequency**, not a validated accuracy ceiling. Meeting this guideline does not establish convergence; exceeding it flags potential underresolution, including on the enclosure even when the horn is finer.

An underresolution warning stays visible during and after simulation, including cached runs, and is included with the score/report. Adaptive or high-order quadrature improves integral evaluation on the existing mesh; **quadrature accuracy is not discretization accuracy**. Reliable high-frequency plots and scores require mesh-convergence checks. Studio neither truncates the requested frequency range nor silently increases mesh sizes/cost to satisfy the guideline.

**Solvers.** Three backends share one request/response shape (`jobs.Backend`):

- **horn-bem** (default, `crates/horn-bem`): native Rust collocation Burton–Miller with constant elements, analytic singular terms, kh-adaptive quadrature, rayon and faer LU. It needs no Julia and runs a Quick sweep in about 3 s locally. It is cross-checked against BEAT on real waveguide meshes (`docs/benchmarks.md`).
- **BEAT CPU**: the reference solver, described below.
- **BEAT CUDA on RunPod**: the same engine on a GPU.

BEAT Engine (the solver behind Boundary Lab) runs as a separate warm Julia process with inline meshes. It uses Galerkin P1/DP0 Burton–Miller, dense LU, float32 and the `exp(+iωt)` convention. Outputs:

- complex pressure on horizontal and vertical arcs (±180°, 5° steps, 2 m from the mouth centre)
- throat radiation impedance

The integration is validated against the analytic pulsating sphere: impedance within 0.8 %, pressure within 0.4 %, and phase matching (`python/tests/test_beat_validation.py`).

**Tiers.** Frequencies are solved endpoints-first, then by van der Corput refinement, so plots fill in progressively.

| Tier | Mesh | Frequencies |
|---|---|---|
| Quick | quick | 16 log-spaced, 400 Hz–16 kHz |
| Full | full | 32 log-spaced, 250 Hz–20 kHz |

These are requested solve ranges, **not validated accuracy ranges**. Neither tier is guaranteed accurate towards 16-20 kHz; inspect its resolution diagnostics before interpreting high-frequency results or scores. Result caches are versioned with the mesher; the symmetry-detection/edge-diagnostics revision invalidates older persisted results.

Measured times are in `docs/benchmarks.md`.

## "Will it sound decent?" — the score

`python/waveopt_studio/metrics.py` computes everything from the H/V polars:

- normalized isobars
- −6 dB beamwidth
- pattern-control frequency: the lowest frequency above which beamwidth stays within ±22 % of the band median
- beamwidth constancy: σ of log2(beamwidth) above 1.5 kHz
- lobing/fingering: the largest re-rise after a dip in the main lobe, plus an on-axis-dip check
- CTA-2034-style listening window, early reflections, sound power (two orbits, spherical-band weights) and DIs
- throat impedance ripple: RMS deviation of normalized Re(Z) from a smooth fit, 1–12 kHz

Directivity is judged up to 16.5 kHz. Above that a 1" throat beams regardless of the horn, so it is reported as a note. The pattern-control sub-score is continuous: it is the log-frequency-weighted fraction of 1–16.5 kHz where beamwidth stays within ±10 % (fading to ±30 %) of its median above 2 kHz. This keeps small solver differences from flipping it.

Five sub-scores combine into a 0–100 score:

| Sub-score | Points |
|---|---|
| Pattern control | 25 |
| Constant beamwidth | 25 |
| Clean polars | 20 |
| Smooth DI | 15 |
| Smooth throat load | 15 |

The verdict is Excellent (≥ 80), Good (≥ 65), Fair (≥ 50) or Problematic. These thresholds are **screening heuristics**, not a standard. Read them with the plots. The 2 m observation distance is not far-field for large mouths at high frequency; Boundary Lab uses the same convention, and normalizing to on-axis keeps the comparison fair.

## Reference horns (real geometry)

The presets menu has a **References (compare)** group. A reference is a real horn built from its CAD/STL file and simulated with the same solvers, conditions and score as your designs. Simulate it, click **Pin as reference**, then switch to your own design to see its beamwidth curves and score delta overlaid. References are fixed geometry: they cannot be edited, tweaked or exported.

Reference meshes are third-party designs, some proprietary, so they are **not in git**. They live in the private Gooey Vercel Blob store under `waveopt/references/`:

- `manifest.json` is the catalog: id, name, description, author, license, source URL, throat radius, symmetry, mount and driver-plug size per horn.
- `<id>/body.stl` is the horn in the standard format: one closed STL of the whole horn, in mm, with the throat centre at the origin, the throat plane at z = 0, +Z towards the mouth, X horizontal and Y vertical.
- `<id>/source/` keeps the original downloaded files.

Set `WAVEOPT_BLOB_TOKEN` (a read-write token for that store; `BLOB_READ_WRITE_TOKEN` also works) and the server fetches the catalog, downloads each body once into `runs/references/files/`, and caches the meshes. Without a token the group is hidden. For offline work, put a `manifest.json` plus bodies in `references/` (gitignored) or the dir in `WAVEOPT_REFERENCES`; a local manifest replaces the blob catalog.

Each manifest entry also sets the mount:
- **free**: the part on its own, with the driver as a cylindrical plug behind the throat. The plug's face inside the throat is the source.
- **baffle**: the part flush in the front of a rounded box, 260 × 320 × 240 mm or larger if needed (the studio's default cabinet). The box face at the bottom of the bore is the source. Flush parts are stored as the solid under their front-visible surface, so hidden ribs and screw holes don't form cavities.

`references.py` remeshes the closed body (pymeshlab, 6 mm for Quick, 3.5 mm for Full). Exterior surfaces away from the horn are coarsened to 20 mm / 12 mm and tagged separately: the baffle box and driver plug as enclosure (tag 3), the part's back and outer walls as outer (tag 5). The resolution diagnostics then report the horn surface on its own. Finally the body is cut to the quarter or half model given by the manifest's `symmetry`.

To add a horn, convert it and upload it with `scripts/dev/normalize_reference.py`. The script reorients the file (`--frame`), centres it on the throat bore, unions parts or mirrors half models (`--mirror`), measures the throat and symmetry, writes `references/<id>/body.stl`, and with `--upload` stores the files and updates the manifest. Run it with `--help` for the options.

## Reference matrix (solver regression check)

`matrix` simulates every reference horn and compares the run with an earlier one. Use it after changing the BEM solver:

```bash
export WAVEOPT_BLOB_TOKEN=...                                # catalog + run storage
python/.venv/bin/python -m waveopt_studio matrix             # rebuild horn-bem, run all, compare with the latest run
python/.venv/bin/python -m waveopt_studio matrix --baseline <label> --only es800 mcl-60x60-horn
python/.venv/bin/python -m waveopt_studio matrix --list      # stored runs (local and blob)
python/.venv/bin/python -m waveopt_studio matrix --report <label> --baseline <label>
python/.venv/bin/python -m waveopt_studio matrix --gallery <label>  # HTML: 3D model + score per horn
```

Each run:
- rebuilds `horn-bem` first for the Rust backend (`--no-build` to skip);
- never reuses cached job results (`--cached` reuses them, which is only useful for re-reporting);
- records the git commit, the solver binary hash and each horn's mesh hash and triangle count.

The run is saved as `runs/matrix/<label>.json` plus a Markdown report and an HTML gallery (each horn's simulated body as an orbitable 3D model next to its score, beamwidth table and beamwidth-vs-frequency chart). The JSON and report are also uploaded to `waveopt/matrix/` in the blob store, so a baseline made on one machine can be used on another. The report gives:
- score, −6 dB beamwidth at 1/2/4/8/16 kHz, DI and lobing per horn, each with its change from the baseline;
- the largest score, beamwidth and DI changes;
- the solve-time speedup on unchanged meshes.

Horns whose mesh changed are marked ⚠, so a geometry change isn't read as a solver change; `--remesh` rebuilds the reference meshes when the mesher itself changed. `--backend beat-cpu` runs the same matrix on BEAT, for cross-checking.

## Suggest tweaks

`explore.py` runs a two-round coordinate search on the parameters that mostly affect the sound:

- rim reach (or manual coverage angles)
- termination s and n
- OS k
- morph rate
- crease depths

Everything visual stays fixed: the rim, crease harmonics and sharpness, flutes and faceplate. Each candidate is a Quick-tier BEM job. The best three are then re-scored on the Full tier, and the list is ranked by that. Results are cached, so re-runs are cheap.

The throat exit angle is varied only when you opt in, because it must match your driver. Typical cost is about 40 evaluations: about 1 minute on the GPU, or about 2–3 minutes with horn-bem.

## Batch search

How to run it, what it costs, and how to add parameters: see [search.md](search.md) and `scripts/search.sh`.

There are two modes:
- `--mode score` (the default) chases the best score. It converges: all of the first run's ten winners were near-identical large rectangles.
- `--mode diverse` explores shapes instead, as described in "Diverse mode" below.

`python -m waveopt_studio search` runs the loop the other way round. Instead of tweaking one design and waiting for each solve, it samples and evolves thousands of designs on several GPU pods at once. It keeps the ones that score well and still score well after a second check (`python/waveopt_studio/search.py`).

```bash
python/.venv/bin/python -m waveopt_studio search --label wide --pods 3 --budget-usd 25   # RunPod GPUs
python/.venv/bin/python -m waveopt_studio search --label smoke --backend rust --max-evals 40
python/.venv/bin/python -m waveopt_studio search --gallery wide                          # rebuild the page
```

**The space.**
- **Rim:** a rectangle that is wider than tall (width ≥ 1.1 × height). The faceplate must fit a cabinet cut-out; the default is 12″ × 10″, set with `--max-width-in` and `--max-height-in`.
- **Profile:** free depth, corner radius, auto or manual coverage, every OS-SE term, and morph.
- **Creases and flutes:** up to two crease layers (kind, harmonic, depth, sharpness, phase), spiral twist, and flutes.
- **Fixed:** the throat is held at 1″ / 0° because it must match the driver. The baffle is grown around the plate the same way the presets do it.
- **Screening:** `horn-cli wg check` rejects candidates with invalid, pinched or razor-sharp geometry before any solve.

**The loop.** All stages share every solver slot.

1. Latin-hypercube seeds with random structure, plus the presets reshaped to fit the space.
2. A (μ+λ) evolution inside each structural family (crease layers × twist × flutes), so the population stays diverse.
   - Mutation is Gaussian, with step sizes set by the 1/5 rule.
   - New family bests in the top 30 get a coordinate polish.
3. Confirmation. A Quick score of 78 or more, close to its family's best, triggers a Full-tier solve and four slightly perturbed Quick solves. A design is **accepted** when all of these hold:
   - Full ≥ 80
   - |Quick − Full| ≤ 4
   - the median perturbed score is ≥ 77

**The final ten.**
- Accepted designs are picked greedily by score. At most one comes from each crease/flute family, and at most two from each style: plain, creases, ridges, twist, flutes, or a combination.
- Near-duplicates are skipped. Crease and flute phases count as the same when they differ by a whole rotation period or by a mirror image.
- `--validate` re-solves the finalists on a refined mesh: the hidden `fine` tier, about 2× the Full-tier triangles. A finalist must also score ≥ 80 there, within 4 points of its Full score. If one fails, the next candidate is checked. Once a design is validated, its fine-mesh score is the headline score.
- `--no-search --validate` validates a finished search.

The run lasts at least `--min-hours` (1 h by default). After that it stops when ten pairwise-distinct accepted designs exist and that top ten has not changed for `--stall-minutes` (20). In practice the top scores keep creeping up, so `--budget-usd` or `--hours` is usually what ends a long run.

**Pods.**
- Each pod is `waveopt-search-<i>` with its own state file, and all of them restore the shared `waveopt-beat` install volume.
- If a pod can't start there, it is replaced by one in any datacenter that installs from scratch.
- Each pod runs `--pod-workers` warm BEAT workers (`WAVEOPT_POD_WORKERS`), because one Quick solve leaves the GPU mostly idle.
- The client keeps `--slots-per-pod` requests in flight.
- Every pod is deleted when the search ends, including on Ctrl-C or SIGTERM.

**Output.** Everything goes to `runs/search/<label>/`:
- `evals.jsonl`: every solve
- `state.json`: families, acceptances, spend
- `gallery.html`: the selected designs, as an orbitable STL, score breakdown, beamwidth chart and parameters, next to a summary table
- `stl/` and `designs/`: the printable part and design JSON for each selected design

Re-running with the same label resumes. Spend and elapsed time carry over.

### Diverse mode

`--mode diverse` runs MAP-Elites: it keeps the best design for every *look* rather than one best design. The look comes from the wall itself: `wg check` reports a coarse r(t, θ) grid and the relief added by creases, flutes, lobes and tilt.

**Archive cells** combine seven descriptors:
- relief RMS (mm)
- the dominant number of lobes around the wall
- twist
- top/bottom tilt
- rim shape (rectangle, oval or superellipse)
- depth ÷ √(W·H)
- aspect

**Defaults:**
- **Space:** a plate ≤ 12″ × 10″ with any aspect, wider ranges, and lobes, spirals and tilt switched on.
- **Floor:** "decent" is Full ≥ 75, checked with two perturbed solves.
- **Children:** each one mutates the elite of a random occupied cell. Most take bold steps, with structural changes, to reach new cells. Some take small steps from elites just under the floor, to lift them over it.
- **Final selection:** farthest-point picks over the normalized wall shape, size and proportions, starting from the best score. Mirror images count as the same shape. `--validate` re-checks the picks on the fine mesh.

With `WAVEOPT_BLOB_TOKEN` (or `BLOB_READ_WRITE_TOKEN`) set, a finished search also copies its gallery, STLs, design JSONs, `state.json` and `evals.jsonl` to the private blob store under `waveopt/search/<label>/`. `search --upload <label>` does the same for an existing run.

## Printing

The printable solid prints with the rear plate on the bed and the mouth up:

- The horn cavity is a bowl, so it is support-free when the wall flares monotonically (the instant checks flag pinches).
- The outer body grows at ≤ 45° to the faceplate and keeps `print.wall` of material around the cavity.
- A driver boss carries blind holes for heat-set inserts (default 2 × M6 on a 76.2 mm circle).
- The flat ledge under the faceplate is the only overhang, and it is non-acoustic. Alternatively choose the 45° chamfer ledge and chamfer the baffle cutout to match.

The holes are cut with `manifold3d` booleans at export. The export report covers:

- size and bed fit
- estimated grams
- overhang area, split into the horn surface and everything else
- watertightness and genus

## RunPod GPU

`python -m waveopt_studio cloud start` (or **Start GPU** in the UI) does three things:

1. Creates a `waveopt-beat` network volume (40 GB, ≈ $2.8/month) in the datacenter with the best network-storage GPU stock.
2. Launches a Secure Cloud pod. It takes the first available GPU from RTX 4090, 5090, L40S, RTX 6000 Ada, A6000, A40, RTX PRO 6000 and L4, and requires CUDA ≥ 12.8 drivers.
3. Ships the stdlib-only worker (`runpod/pod_worker.py`) in an env var.

First boot installs Julia, beat-engine and the CUDA runtime on the pod's local disk, then saves a single tarball to the volume. Later boots restore that tarball in seconds; network volumes are slow for thousands of small files.

Solves go through `https://<pod>-8000.proxy.runpod.net`, bearer-token protected, using long-polling (the proxy drops idle connections after about 100 s).

A restarted studio server re-attaches to a running pod (state in `runs/cloud/state.json`); stopping the server does not stop the pod.

**Cost guards:**

- refuses to start below a $5 balance
- the local server stops the pod after 12 idle minutes
- the pod deletes itself after 15 idle minutes or 3 hours of uptime
- only `waveopt-` resources are ever modified

`cloud teardown` deletes the pod and the volume. The pod receives the API key in an env var, used only to delete itself.

## Licensing

waveopt is MIT. BEAT Engine and Boundary Lab are GPL-3.0. BEAT is installed at runtime (`scripts/setup-local.sh`, or on the pod) and driven as a separate process over its JSON worker protocol; no BEAT or Boundary Lab code is vendored or copied. Ath's Tritonia formula is reproduced from its public description. The native `horn-bem` crate is the path to dropping the Julia dependency.

## Tests

```bash
cargo test --workspace --release                     # geometry, meshing, watertightness, symmetry
python/.venv/bin/python -m pytest python/tests -q    # metrics, export, BEAT validation (slow ones need Julia)
node web/tests/smoke.mjs [--simulate]                # headless Chrome UI smoke test, screenshots
```
