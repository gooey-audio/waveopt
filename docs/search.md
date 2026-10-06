# Batch design search: runbook

The search evolves waveguide designs on RunPod GPUs and shows the results as an HTML gallery with printable STLs. It is the batch counterpart of WaveOpt Studio: instead of tweaking one design and waiting for each BEM solve, it scores thousands of designs and keeps the good ones.

`docs/studio.md` (section "Batch search") explains how the search works. This page is the practical guide: how to run it again, what it costs, and what to change when you add a parameter.

## Quick start

```bash
scripts/setup-local.sh                      # once per machine: venv (Python ≥ 3.11), Rust, wasm, npm
export RUNPOD_API_KEY=…                     # required for GPU runs
export WAVEOPT_BLOB_TOKEN=vercel_blob_rw_…  # optional: uploads results to the blob store at the end

scripts/search.sh run myrun                 # diverse search, 3 GPU pods, ≤ $10, ≤ 3.5 h (background)
scripts/search.sh status myrun              # progress, spend, running pods
scripts/search.sh stop myrun                # clean stop; pods are deleted. `run myrun` again resumes
```

When a run ends:
1. It validates the finalists on a finer mesh.
2. It writes `runs/search/myrun/gallery.html`, along with `stl/`, `designs/` and `state.json`.
3. It deletes its pods.
4. If a blob token is set, it uploads everything to `waveopt/search/myrun/`.

Then run `scripts/search.sh gallery myrun`. It rebuilds the page and adds `contact-sheet.png`, a thumbnail of every pick.

| Command | What it does |
|---|---|
| `run <label> [args…]` | Pre-flight checks, then starts in the background. Logs to `runs/search/<label>.log` and saves the arguments to `<label>.args`. |
| `status <label>` | Shows the last progress lines and any `waveopt-` pods. |
| `stop <label>` | Sends SIGTERM and waits until the pods are deleted. |
| `validate <label>` | Fine-mesh check of a finished run, using the saved arguments. |
| `gallery <label>` | Rebuilds `gallery.html` and `contact-sheet.png`. The contact sheet needs `google-chrome`. |
| `upload <label>` | Copies the gallery, STLs, designs, state and log to the blob store. |
| `bundle <label>` | Makes a `.tgz` of the gallery, STLs, designs and contact sheet, for copying elsewhere. |
| `pods [--kill]` | Lists `waveopt-` pods; `--kill` deletes leftover `waveopt-search-*` pods. |

Arguments after the label are passed to `python -m waveopt_studio search` and override the defaults.

**Script defaults** (the `diverse1` settings):

```
--mode diverse --pods 3 --pod-workers 3 --slots-per-pod 5 --budget-usd 10
--hours 3.5 --min-hours 2 --stall-minutes 30 --seeds 1500 --validate
```

**Examples:**

```bash
scripts/search.sh run wild --target 70                          # lower "decent" floor → wilder shapes
scripts/search.sh run best --mode score --target 80 --want 10   # chase the top score (converges)
scripts/search.sh run small --max-width-in 9 --max-height-in 7  # different cabinet cut-out
scripts/search.sh run smoke --backend rust --max-evals 30 --no-validate   # local CPU, no GPU cost
```

## Choosing a mode

| | `--mode score` | `--mode diverse` |
|---|---|---|
| Goal | Highest score | Many different shapes that are still decent |
| Algorithm | Per-family (μ+λ) evolution and coordinate polish | MAP-Elites: best design per shape cell |
| Acceptance | Full ≥ 80, 4 perturbed solves | Full ≥ 75, 2 perturbed solves |
| Final ten | Best score, ≤ 1 per family and ≤ 2 per style | Farthest apart in wall shape, size and proportions |
| Typical result | Ten near-copies of the best envelope (`wide12x10`) | Visibly different horns, scoring 75–93 (`diverse1`) |

The score rewards a large mouth and a smooth profile. Creases, flutes and lobes rarely add points, so a score-only search ends with near-identical horns. Use diverse mode to explore shapes.

## Cost and speed

| Run | Mode | Pods | Time | Solves | Cost | Outcome |
|---|---|---|---|---|---|---|
| `wide12x10` | score | 3 (4090 / 5090 / L4) | ≈ 2.5 h | 26,216 | $5.21 | 10 picks at 91.6–92.7 (fine mesh), all the same envelope |
| `diverse1` | diverse | 3 | 3.5 h | 63,932 | $7.82 | 1,976 shape cells, 1,706 of them ≥ 75; 10 picks at 75.7–93.3 |

- **Throughput:** about 300 Quick solves a minute across 3 pods, each running 3 warm BEAT workers.
- **Hourly cost:** 3 pods cost about $2.2/h. The budget meter adds up pod-hours × price and stops the run at `--budget-usd`.
- **Cost guards:** pods delete themselves after `--hours` + 0.5 h or 15 idle minutes. Stopping the search (Ctrl-C, SIGTERM or `stop`) deletes them at once.
- **Boot time:** pods take 2–4 minutes to boot. They restore the install from the `waveopt-beat` network volume in EU-RO-1. If a pod can't start there, it is retried without the volume in any datacenter, which takes about 5 minutes to install.
- **Local CPU (`--backend rust`):** costs nothing, but runs about 4 s per symmetric Quick solve and 15–40 s per twisted one. Use it for smoke tests only.

## Results

`runs/search/<label>/`:

| File | Contents |
|---|---|
| `evals.jsonl` | Every solve: genome, design, tier, score, subscores, symmetry, shape descriptors, Full-tier plot data. Re-running the label resumes from it. |
| `state.json` | Config, spend, families/cells, accepted designs (with fine-mesh scores), current selection |
| `gallery.html` | Self-contained page: summary table plus one card per pick (orbitable STL, score breakdown, beamwidth chart, parameters, STL / design JSON / "Open in Studio" links). three.js loads from a CDN. |
| `stl/NN-*.stl`, `designs/NN-*.json` | The printable part and the Studio design for each pick |
| `contact-sheet.png` | Thumbnails of all picks (`scripts/search.sh gallery` or `sheet`) |

**Viewing the results:**
- **Locally:** open `gallery.html`.
- **From a cloud workspace:**
  1. Serve the folder with `python3 -m http.server 8000 --bind 127.0.0.1 --directory runs/search/<label>`.
  2. Run `conductor preview set --port 8000`.
  3. Or copy the `bundle` to your machine, for example through a temporary draft GitHub release that you delete afterwards.

## Adding a parameter

A new shape feature has to exist in three places: the geometry, the Studio and the search. Work through this checklist. Lobes, spiral flutes and tilt were added this way; see commit `365f507` for a complete example.

**1. Geometry (Rust, `crates/horn-geometry/src/waveguide/`)**
- `design.rs`: add the field with a doc comment. Add it to `Default`, and to `validate()` if it has limits. All structs are `#[serde(default)]`, so old design JSON still loads.
- `presets.rs`: add the field to any struct literals that `cargo build` complains about.
- `surface.rs`: the wall is `HornSurface::radius(z, θ)`.
  - **Keep the rim exact:** at t = 1 the radius must equal `rim.radius(θ)`. Either fade the feature to zero, or add it before the morph inside `r_osse`, which is how lobes work.
  - **Avoid pinches:** anything that makes the wall move inward along the depth gets rejected.
- `symmetry.rs`: decide which mirrors the feature keeps, and add a test.
  - An even pattern with F cycles keeps the x mirror if F·(90−φ)/180 is an integer, and the y mirror if F·φ/180 is.
  - Twist removes both mirrors. Any top/bottom asymmetry removes the y mirror.
  - A wrong mirror means a wrong BEM result, so when unsure, return `Off`.
- `checks.rs` (`shape_sample`): switch the feature off in the `plain` copy, so that it counts as *relief*.
- Run `cargo test --workspace --release`.

**2. Studio (`web/src/params.ts`)**
- Add a slider with a range, step, unit and hint, plus a `when:` condition if it depends on another field.
- If changing the field shows or hides other sliders, add its path to the `syncInputs()` check in `main.ts`.
- Build with `cd web && npm run wasm && npm run build`. This needs `wasm-bindgen-cli` at the `wasm-bindgen` version in `Cargo.lock`.

**3. Search (`python/waveopt_studio/search.py`)**
- `space()`: add `Dim`s. Usually there is an `x_on` bool plus the value dims. Ranges can depend on `cfg.mode`.
- `fill()`: genomes from older runs get the new dims switched off. This happens automatically for bools; check the default for value dims.
- `decode()` and `encode()`: map the genome to and from design JSON. When the feature is off, emit the Rust defaults, so that identical shapes hash identically.
- `active_dims()`: list the new dims when the feature is on. Mutation and perturbation only touch active dims.
- `family()`: add a name token, and a `WEAK_*` threshold below which the feature doesn't count.
- `Operators.random()`: set the probability of switching the feature on in diverse mode. In score mode keep it at 0 unless you want it there.
- `Operators.mutate()`: add the `x_on` toggle to the diverse-mode structural toggles.
- `phase_period()`: needed if the feature has a rotation phase.
- `descriptors()`: needed only if the feature deserves its own axis in the MAP-Elites archive. Relief size and lobe count already pick up most features from the sampled wall. Each new axis multiplies the number of cells, so add bins sparingly.

**4. Gallery (`python/waveopt_studio/gallery.py`)**
- Describe the feature in `_family_name()` (the card title) and `_describe()` (the parameter table).

**5. Tests and caches**
- `python/tests/test_search.py`: extend the diverse-space test so the feature appears and its designs pass screening.
- `python/waveopt_studio/jobs.py`: bump `MESH_VERSION` only if the feature changes the geometry of *existing* designs. New fields that are off by default don't.
- Run `python/.venv/bin/python -m pytest python/tests -q -m "not slow"`.

**6. Smoke, then run**

```bash
scripts/search.sh run smoke-newparam --backend rust --max-evals 40 --seeds 30 --no-validate
scripts/search.sh gallery smoke-newparam        # check the shapes look right
scripts/search.sh run diverse2                  # the real GPU run
```

## Gotchas

- **Don't edit the Python package while a run is going.** Modules load lazily, so a running search can pick up a newer `gallery.py` alongside its older `search.py`. That broke the end-of-run gallery once. If it happens, run `scripts/search.sh gallery <label>`; the run's data is unaffected.
- **Resume with the same mode and space.** `run <label>` reuses `<label>.args`. Changing the mode or the space for an existing label mixes incompatible archives, so start a new label instead.
- **Quick scores of winners run high.** For the best designs, Quick scores sit about 2–3 points above Full, because the search selects on Quick. Acceptance therefore uses Full, perturbed solves and the fine mesh.
- **The score is a screening heuristic.** It is metric v5, not a standard. The top octave is under-resolved by the meshes even after the fine-mesh check (see `docs/bem-review.md`).
- **Pinch and razor-crease rejections are normal.** In diverse mode about 20 % of random designs pass screening, and mutations of valid parents pass more often. Screening takes about 15 ms per candidate.
- **RunPod's proxy returns occasional 502/520 errors.** Failed solves are retried once on another slot. A slot with 5 failures in a row marks its pod as failed, and the pool replaces it up to twice.
- **Don't run `pkill -f "<pattern>"` from a shell whose own command line contains the pattern.** It kills that shell. Use `scripts/search.sh stop`, which uses the saved pid.
- **Most results exceed a 256 mm bed.** The gallery flags this per design.
