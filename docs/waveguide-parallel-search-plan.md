# Parallel waveguide search plan (horn-bem fan-out)

Status: plan, 2026-11-30. Execute milestone by milestone. Each milestone ends with a commit and a pushed branch.

**Progress, 2026-11-30.** The Rust score and P0–P3 are done, and the P4 tooling is built and smoke-tested. The
wgs4 run itself waits on the owner's budget (see the corrected budget under P4). Measurements are in
`docs/benchmarks.md`, "Batch throughput".

| Milestone | Result |
|---|---|
| Rust score | `horn-cli wg evaluate`. Same score and notes as Python on all 35 presets; curves to 1e-7 |
| P0 | Mac (M4 Pro, 12 cores): 6.5–6.9 Full solves/min at 2×6–4×3. Meshing, scoring and process start ≈ 0.02 s per solve |
| P1 | `tools/wgsearch/src/evaluate.ts`: cache, dedupe, per-design errors; tests pass |
| P2 | Modal sandboxes, no Python. 8 cores, ~$0.009 per wgs4 Full solve; 200 designs in 63 s for $1.66; parity exact |
| P3 | Parallel pattern search with line search: 87.0 vs sequential 86.3 at ~240 solves, 63 s vs 619 s |
| P4 | wgs4 run at the owner's cap of ≤ $5 per job, pre-flighted ($4.68 worst case, $4.00 measured), plus a $0.43 refine follow-up. 50 samples per family, rescore of the top 10 at 28.1 mm, pattern search in the 2 best families (216 solves each), top 3 per family on a ×0.75 mesh. Winners: Superellipse 86.0 / 86.2 (finer mesh 86.8 / 86.0) and Round 86.6 / 86.7 (finer 85.1 / 84.3) at Dome Ø 25.4 / 28.1, against 59.6 for the shipped SB26ADC preset at 25.4. Both are about 66 at 33 mm. Added as presets *SB26ADC 1in · Superellipse 167* and *· Round 135*; published to `/findings` as `wgs4` |

**Owner rule (2026-11-30):** a search job costs at most about $5, and its cost is validated before it starts. `wgs`
computes the job's worst case before any solve and refuses above `WGS_MODAL_BUDGET_USD` (default $5). Narrow the
search (`WGS_LOCAL_FAMILIES`, `WGS_LOCAL_BUDGET`, `WGS_RESCORE`, `WGS_N_VALID`) to fit.

**Follow-ups:** RR and ELL got no local search under the cap, so a second ≤ $5 job could run them (each family about
$2 at 216 solves). Round's `guide_fraction` sits at its 0.98 limit. The winners are wide (median beamwidth
110–135°); the score has no coverage target, so if narrower coverage matters, add it to the objective. Measure the
bare SB26ADC (dome Ø, surround OD, dome height) to settle the dome size. Keeping or retiring the 33 mm SB26ADC presets
is still the owner's call; both sets ship for now.

**Revision, 2026-11-30 (owner): no Python in the dispatch or the worker.** The plan below still holds for what
each milestone measures and delivers, but the stack changes:

- **Scoring moves to Rust.** `metrics.analyze` is ported to `horn_score::waveguide`, and a new
  `horn-cli wg evaluate` meshes, solves (horn-bem as a library) and scores one design in one process. A worker is
  then just the Rust binary: the Docker image for Modal holds `horn-cli` and nothing else. Python stays only as the
  parity oracle in tests (same score to 0.01 on identical polars). This replaces the Risks note "consider a Rust
  port of `metrics.analyze` later".
- **Dispatch, cache, optimiser and the wgs4 search are TypeScript on Bun** (`tools/wgsearch/`). The batch evaluator
  (P1), the Modal backend (P2, Modal's JS SDK running sandboxes from the horn-cli image), the batch optimiser (P3)
  and a new wgs4 driver (P4: spec, stages and `/findings` output in the existing `run.json` schema) live there.
  `scripts/search/waveguide_search.py` stays as it is for wgs2 and wgs3.
- The evaluator owns its cache (`<run>/.cache/eval/<key>.json`, key = SHA-256 of the canonical design, tier,
  mesh scale and the horn-cli build). It is shared by the local and Modal backends, not with the studio's
  `JobManager` cache.

Contents: [Why](#why) · [Baseline](#baseline) · [Target](#target) · [P0 local throughput](#p0) ·
[P1 batch evaluator](#p1) · [P2 Modal backend](#p2) · [P3 batch optimiser](#p3) ·
[P4 first run: wgs4](#p4) · [Guardrails](#guardrails) · [Decisions for the owner](#decisions) · [Risks](#risks)

<a id="why"></a>
## Why

A waveguide search is a few thousand independent BEM solves. Each one is fast: a Full-tier solve of a
symmetric baffle-mounted guide (about 1,400 triangles, 32 frequencies) takes **about 4 s** with horn-bem on a
12-core Apple Silicon Mac. That is close to BEAT on a RunPod RTX 4090 (1.5–2.1 s, `docs/benchmarks.md`), so a
GPU would buy about 2×. The real cost is running solves **one after another**:

- `scripts/search/waveguide_search.py` and ad-hoc search scripts submit one design at a time to `JobManager`.
- Local search is a sequential coordinate search: each step waits for the previous solve.

A 4-family search with a 110-design screen, 10 robustness rescores and two 40-step local searches per family is
about 1,200 Full solves: roughly **80 min** locally. Owner goal: answers in minutes, so options can be compared
quickly, and room for much larger searches (more families, more samples, robustness over driver uncertainty).

Two things fix this, and both are needed:

1. **Fan out.** Evaluate a batch of designs at once, on local processes or on many cloud CPU containers.
2. **Propose in batches.** Replace the sequential local search with an optimiser that asks for 16–32 designs per
   round (parallel coordinate moves or CMA-ES), so fan-out has work to do.

**Modal over RunPod.** horn-bem is a native binary with no warm-up, so short-lived CPU containers suit it.
Modal maps a Python function over a list with `.map()`, bills per second, and builds the image from code. RunPod
Serverless would need a handler, a pushed image and queue plumbing. The existing RunPod GPU path
(`python/waveopt_studio/runpod/`, BEAT/Julia) stays for the interactive studio. It is not used here.

<a id="baseline"></a>
## Baseline

What a waveguide solve is today (`python/waveopt_studio/jobs.py`, `JobManager._run`):

1. `geometry.bem_mesh(design, tier["mesh"], scale)` runs `horn-cli wg bem` (Rust mesher, symmetry-reduced).
2. `RustBem.solve` (`python/waveopt_studio/rust_bem.py`) pipes a JSON problem to `horn-bem - --threads N`. One
   JSON line per frequency comes back.
3. `JobManager._analyze` runs `metrics.analyze` (Python) for the 0–100 score, sub-scores and beamwidths.
4. The result is cached on disk by `geometry.design_hash(design, METRICS_VERSION, MESH_VERSION, ...)` plus tier
   and backend, under the manager's `cache_dir`.

So a worker needs `horn-cli`, `horn-bem`, Python 3.12, numpy, scipy and the `waveopt_studio` package.
Tiers: `quick` (16 freqs, 400 Hz–16 kHz) and `full` (32 freqs, 250 Hz–20 kHz), both judged to 16.5 kHz.

Search code to build on:

- `scripts/search/waveguide_search.py`: staged and resumable (`sample`, `screen`, `localsearch`, `rescore`,
  `select`, `crosscheck`, `refine`, `export`, `findings`). `solve()` is the single place a design is evaluated,
  and `WGS_BACKEND` already switches between `beat-cloud` and `rust`. Specs live in `scripts/search/specs/`.
- `docs/waveguide-search.md`, "Learnings for the next run": give local search 40–60 solves or CMA-ES; run its last
  steps at Full; refine finalists on a finer mesh; record the commit and refuse a dirty checkout.

<a id="target"></a>
## Target

```bash
# local, all cores, several solves at once
WGS_BACKEND=rust WGS_WORKERS=4 WGS_THREADS=3 python/.venv/bin/python scripts/search/waveguide_search.py all --spec wgs4
# cloud fan-out
WGS_BACKEND=modal WGS_MODAL_MAX=200 python/.venv/bin/python scripts/search/waveguide_search.py all --spec wgs4
```

| | Now | Target |
|---|---|---|
| 1,200 Full solves (the stopped SB26ADC run) | about 80 min local | ≤ 10 min on Modal, ≤ 40 min local |
| 10,000 Full solves (a large search) | about 11 h local | ≤ 30 min on Modal at a few dollars |
| Scores, Modal vs local | — | identical design hash, score within 0.1 |

<a id="p0"></a>
## P0: Measure local throughput (½ day)

Measure first, so later numbers are real.

- Add `scripts/dev/bench_parallel.py`. Take 24 designs: the six dome presets with dome Ø 25.4 and 28.1 mm plus
  random valid draws from the wgs4 space (P4). Solve all at Full with a `concurrent.futures.ProcessPoolExecutor`.
  Try `workers × threads` = 1×12, 2×6, 3×4, 4×3, 6×2 and 12×1. Each worker owns its own `JobManager` with caching
  off, or a fresh cache directory per configuration.
- Record solves per minute, peak RSS per worker, and the Quick tier too. Write the table into
  `docs/benchmarks.md` (new section "Batch throughput, Apple Silicon, 2026-12").
- Also time the three steps of one solve separately: mesh (`horn-cli wg bem`), `horn-bem`, and analysis. This
  shows how much is Python overhead that fan-out won't hide.

**Done when:** the table exists and names the best `workers × threads` for this Mac.

<a id="p1"></a>
## P1: Batch evaluator (1 day)

One interface for "solve these designs", used by every search stage:

```python
# python/waveopt_studio/batch.py
def evaluate(designs: list[dict], tier: str, *, mesh_scale: float = 1.0, backend: str = "rust",
             cache_dir: Path, workers: int | None = None, threads: int | None = None,
             on_result=None) -> list[dict | Exception]
```

- **Cache first.** Look up every design's cache key the way `JobManager` does, reusing its key function (factor
  it out of `JobManager.submit` if needed, so keys stay identical). Send only the misses. Write each result back
  into the same cache layout, so a run can be resumed with or without the cloud.
- Dedupe identical designs within a batch.
- The `rust` backend runs a process pool of `workers`, each running the existing `JobManager` + `RustBem`
  pipeline with `threads`. Defaults come from P0.
- Results come back in input order. A failed design returns its exception and doesn't sink the batch.
  `on_result` streams progress (count, ETA).
- Wire it into `waveguide_search.py`: `stage_screen`, `stage_rescore`, `stage_crosscheck` and `stage_refine` build
  their design lists, then call `evaluate` once per stage instead of looping over `solve()`. Keep `solve()` for
  single designs; it calls `evaluate([d], ...)`.
- **Tests:** `python/tests/test_batch.py` solves three presets through `evaluate` (workers=2) and compares them to
  `JobManager` directly. The scores must be equal, and a second call must be all cache hits.

**Done when:** `waveguide_search.py screen` on an existing spec runs at the P0 throughput and gives the same
scores as before.

<a id="p2"></a>
## P2: Modal backend (1–2 days)

`scripts/cloud/modal_bem.py` (a Modal app) and a `modal` backend in `batch.evaluate`.

**Image** (built from code, cached by Modal between runs):

- `debian_slim(python_version="3.12")`, `apt_install("curl", "build-essential")`, rustup with the toolchain the
  repo pins (check `rust-toolchain.toml`; else stable).
- Copy `Cargo.toml`, `Cargo.lock` and `crates/`. Run `cargo build --release --locked -p horn-cli -p horn-bem`.
- Pick the instruction set by measurement: build once generic and once with `-C target-cpu=x86-64-v3`, and use v3
  only if it is faster **and** Modal's CPU hosts support it (check `/proc/cpuinfo` for `avx2` in a container).
  Never `target-cpu=native`: images run on whatever host they land on.
- Install only what a solve needs: `numpy`, `scipy` and the `waveopt_studio` package (`pip install --no-deps -e
  python/`, then the few imports it actually needs). Don't install `pymeshlab`, `manifold3d`, `fastapi` or
  `matplotlib` unless an import of `jobs.py` pulls them in; if one does, make that import lazy rather than
  bloat the image.
- Set `WAVEOPT_HORN_CLI` and `WAVEOPT_HORN_BEM` to the built binaries.

**Function:**

```python
@app.function(image=image, cpu=CPU, memory=MEM, timeout=600, retries=1, max_containers=MAX)
def solve(design: dict, tier: str, mesh_scale: float, waveopt_commit: str) -> dict:
    # assert waveopt_commit == the commit baked into the image (refuse mismatches)
    # run the JobManager + RustBem pipeline with threads=CPU, no cache, return job.analysis + mesh summary
```

- `CPU` and `MEM` come from a P2 benchmark: 2, 4 and 8 cores per container on 20 designs. Pick the best solves
  per dollar (cost = cores × seconds × Modal's per-core price + memory). Expect 4 cores.
- The local side calls `solve.map(designs, ...)` on cache misses, in chunks of `max_containers × 2`, and writes
  results into the local cache as they arrive.
- **Version pinning.** Bake `git rev-parse HEAD` into the image. The client refuses a dirty checkout (same rule as
  `waveguide_search.py`) and passes its commit; the worker refuses a mismatch. That keeps cloud results
  comparable with local ones and with the cache keys.
- **Auth:** `modal token new` (browser) or `MODAL_TOKEN_ID`/`MODAL_TOKEN_SECRET`. In an agent thread, ask the owner
  for the token through a secret request; never paste it into a file in the repo.
- **Parity test** (`scripts/cloud/modal_parity.py`, run by hand): 12 designs (six presets, six random wgs4
  draws) at Full on Modal and locally. Different CPUs can change f32 rounding, so require scores within 0.1 and
  median beamwidths within 0.5°. Record the result in `docs/benchmarks.md`.

**Done when:** `batch.evaluate(designs, "full", backend="modal")` returns parity-checked results for 200 designs
and prints wall time and estimated cost.

<a id="p3"></a>
## P3: Batch optimiser (1 day)

Replace sequential local search with an optimiser that proposes a batch per round:

1. **Parallel pattern search** (default). It is simple and deterministic, and close to today's method. Each round
   evaluates every ±step coordinate move from the incumbent at once (2 × knobs, so 18–26 designs) and moves to
   the best improvement. If nothing improves, it halves the step. Stop at step < 0.01 or the budget.
2. **CMA-ES** (option, `pip install cma`), on the unit cube with bounds. Population 16–24, σ₀ = 0.15, seeded from
   the screen's best. Better for coupled knobs (depth with `os_k` with `term_s`).

Both run several starts at once (top N per family, all families) and pool every round's designs into **one**
`evaluate` call, so a round of 4 families × 2 starts × 22 moves is 176 solves in parallel.

- The objective is a function of a design's results, so robustness objectives work. For example
  `min(score@dome 25.4, score@dome 28.1)` evaluates both variants of every proposal in the same batch.
- Keep the history of every evaluated point (the findings explorer and the Pareto plot use it).
- Run local search at the Full tier, which `docs/waveguide-search.md` recommends and is now cheap.

**Done when:** on one family, the parallel pattern search matches or beats the sequential one's best at the
same solve budget, in a fraction of the wall time.

<a id="p4"></a>
## P4: First run — wgs4, SB26ADC with a 1 in dome (½ day + run)

This is the search that was stopped on 2026-11-30 because it was too slow locally. Write it as a spec,
`scripts/search/specs/wgs4.py`, so it gets the standard stages, provenance and a `/findings` entry.

**Problem.** The owner's tweeter is the SB Acoustics SB26ADC-C000-4, a 1 in dome (25.4 mm voice coil), mounted
bare with its faceplate removed, pegged and glued on as in the Soma Sonus guide. The shipped SB26ADC presets
assume a 33 mm radiating dome. With Dome Ø set to 25.4 mm they lose 20–25 points (Quick):

| Preset | As shipped (dome 33) | Dome 25.4 | Dome 28.1 | Dome and throat 25.4 |
|---|---|---|---|---|
| SB26ADC · Rounded square 160 | 82.7 | 59.6 | 68.9 | 83.8 |
| SB26ADC · Round 160 | 77.5 | 56.1 | 67.2 | 79.9 |
| Dome · Rounded square 230 (dome 30) | 94.0 | 66.8 | 90.7 | 78.1 |

The modeller's Dome Ø is the **radiating** diameter (dome plus moving surround). A 25.4 mm dome in a 36 mm throat
leaves a rigid flat ring where the real surround moves, and the guide sees a step. The SB26ADC datasheet gives
Sd = 6.2 cm², a 28.1 mm equivalent piston. The true value is uncertain until the bare driver is measured, and
designs tuned to one dome size fall apart a few mm either side. So:

**Base design:** the `SB26ADC · Rounded square 160` preset. It has the pegged seat (`print.tweeter.seat: pegs`,
lip 38.1, relief 76, land 0.5, four Ø4.3 holes on 52.7), dome height 6 and recess 1.5, and a 6.35 mm flange with
margin 10. It sits in the 004 cabinet baffle (203.2 × 330.2 mm, box 254 mm, edge radius 3) **at the real tweeter
height**: `mount.axis_offset_y = 80`. Set every print and outer-body parameter explicitly (learning from wgs2).

**Objective:** `min(Full score at dome Ø 25.4, Full score at dome Ø 28.1)`. Also report each separately, and the
score at 33 mm for reference. Report median H × V beamwidth and coverage error against the target below.

**Validity:** WaveOpt's instant checks (error-level findings from `horn-cli wg check`), the faceplate must fit
the baffle at the 80 mm offset (the check reports it), and throat ≥ 28.5 mm so the bore clears the moving
surround. At an 80 mm offset the flange can be at most about 164 mm tall, so the rim is at most about 144 mm tall.

**Knobs (unit cube → range):**

| Knob | Range | Families |
|---|---|---|
| `throat.diameter` | 28.5–36 mm | all |
| `throat.angle_deg` | 0–45° (WaveOpt's limit) | all |
| `rim.width` | 110–178 mm | all |
| `depth` | 15–65 mm | all |
| `profile.guide_fraction` | 0.80–0.98 | all |
| `profile.os_k` | 0.2–1.5 | all |
| `profile.term_s` | 0.2–0.85 | all |
| `profile.term_n` | 2.5–7 | all |
| `morph.rate` | 1–4 | all |
| aspect (height / width) | 0.6–1.0 (ELL 0.6–0.95) | RR, SE, ELL |
| `rim.corner_radius` | 6–30 mm | RR |
| `rim.exponent` | 2.2–6 | SE |
| `profile.term_s_hv` | −0.1–0.3 | RR, SE, ELL |

Families: RR (rounded rectangle, `rectangle`, exponent 4), SE (superellipse), RND (round oval), ELL (ellipse).
No organic, petal, flute or crease shaping (owner: keep base parts simple). `profile.coverage_mode: auto`,
`term_q: 0.995`.

**Budget** (cloud, once P1–P3 exist): screen 400 valid designs per family at Full with dome 25.4 (1,600
solves). Rescore the top 20 per family at 28.1 and 33 (160). Run parallel pattern search from the top 3 per family
on the min objective, at 60 rounds or until step < 0.01 (about 4 × 3 × 60 × 2 ≈ 1,400 solves). Refine the top 3
per family at `mesh_scale 0.75` (24). That is about 3,200 Full solves.

> **Correction (2026-11-30):** the local-search line counts one design per round. A round polls every ±step
> move, which is 2 × 12 knobs + up to 3 line points ≈ 27 designs × 2 domes ≈ 54 solves per run. Twelve runs over
> about 20 rounds come to about 13,000 Full solves, not 1,400. At the measured $0.009 per wgs4 Full solve, the plan
> as written costs about $15 (screen) + $1.4 (rescore) + ~$115 (local) + ~$1 (refine) ≈ $130 on Modal. Locally
> that is about 35 hours. `bun src/wgs.ts all --dry-run --backend modal` prints this estimate.

**Selection and output:**

- Two finalists per family (learning: one per family hides good siblings).
- `findings` and `meta` publish the run to `/findings` as `wgs4`.
- Add the best two or three as presets in `crates/horn-geometry/src/waveguide/presets.rs`, next to the
  existing SB26ADC presets, named `SB26ADC 1in · <shape> <width>`, with doc comments giving both dome scores. Keep
  or retire the 33 mm SB26ADC presets as the owner decides.
- Rerun `scripts/dev/preset_scores.py` so `/presets` shows the new presets (`python/tests/test_preset_scores.py`
  fails until it does). Update the dome section of `docs/studio.md`.
- Recommend measuring the bare SB26ADC: dome diameter, surround outer diameter, and the dome's height above the
  front plate. Those decide which dome Ø to trust.

<a id="guardrails"></a>
## Guardrails

- **Cost.** Before a cloud run, `--dry-run` prints the solve count (after cache hits), the estimated wall time
  and the cost from the P2 benchmark. Refuse to start above `WGS_MODAL_BUDGET_USD` (default $10) without
  `--yes`. Log the actual spend at the end (Modal's usage for the app, or the client's tally of container-seconds).
- `max_containers` defaults to 100. A per-call timeout of 600 s and `retries=1` stop one bad mesh from hanging a
  round. A design that fails twice is recorded as failed and skipped.
- The cache is the source of truth. A killed run resumes from the cache and redoes only the misses.
- Long runs go in a background process with a log file, not a foreground shell. The 2026-11-30 searches were
  killed at a 2-hour tool limit, so keep each stage under that or make it resumable.
- Don't commit Modal tokens, run outputs (`runs/` is gitignored) or large result files. Publish to `/findings`
  through the existing `findings` stage.

<a id="decisions"></a>
## Decisions for the owner

1. **Modal account and budget:** which workspace, a token, and a per-run cap (suggest $10).
2. **wgs4 constraints:** is the 004 baffle at the 80 mm tweeter height the right target, or should the guide
   assume a new cabinet? Is the 28.5 mm throat floor right, or should the bare driver be measured first?
3. **Presets:** after wgs4, should the 33 mm SB26ADC presets be replaced or kept alongside?

<a id="risks"></a>
## Risks

- **Python overhead dominates** for small meshes once the solve is spread out. P0 measures it. If meshing plus
  analysis is a large share, move the analysis into the worker (it already is under P2) and consider a Rust port
  of `metrics.analyze` later. Don't do that port in this plan.
- **Modal cold starts.** The first container to boot after an image change pays image pull and start-up; a warm pool
  helps only when rounds come quickly. `min_containers` stays 0 to avoid idle cost, unless P2 shows cold starts
  dominate round time.
- **Numerical drift across CPUs.** f32 solves on different x86 hosts may differ slightly from Apple Silicon. The
  parity test bounds it; selection ties within 0.1 points mean nothing.
- **Overfitting to the model.** The robustness objective covers dome size only. The finest-mesh refine and a
  physical measurement are still needed before printing.
