# wgsearch: parallel waveguide search (Bun)

Batch evaluator, Modal fan-out, batch optimiser and the wgs4 search driver.
Dispatch and control flow are TypeScript on Bun; each solve is one
`horn-cli wg evaluate` process (Rust: mesh, horn-bem solve, score). Python is
used only as the parity oracle in `python/tests/test_wg_evaluate.py`.
Plan and measurements: `docs/waveguide-parallel-search-plan.md`,
`docs/benchmarks.md` ("Batch throughput").

```bash
cd tools/wgsearch && bun install
bun test                                   # evaluator + optimiser tests (local horn-cli)
bun src/wgs.ts all --dry-run --backend modal   # pre-flight: worst-case solves and cost, nothing solved
bun src/wgs.ts all                         # wgs4 locally (WGS_WORKERS × WGS_THREADS)
bun src/wgs.ts all --backend modal         # wgs4 on Modal; refused if the pre-flight worst case passes WGS_MODAL_BUDGET_USD ($5)
bun src/wgs.ts all --backend modal-gpu     # the same search with the CUDA solver on Modal GPUs
bun src/wgs.ts screen --backend modal      # one stage; every stage resumes from the cache
bun src/estimate.ts designs.json --count 5000  # price any batch on both Modal backends, nothing solved
bun src/wgs.ts status                      # progress and time left of every run under runs/wgsearch
bun src/wgs.ts status --out <run> --watch 60   # one run, refreshed every minute (--json for scripts)
```

`status` shows each stage's solves done and total, the measured solve rate over the last 30 min, and the time
left for the current stage and the whole job, with a clock time. Totals marked ≤ are upper bounds (local search at
its cap, refine before its designs are known), so the job estimate is "at most". It reads durable state (samples,
rows, the solve cache and its file times), so it works for runs that died or were started by an older version. A
running `wgs.ts` also writes `<run>/status.json`, which adds its process id, live stage progress, local-search
rounds and Modal spend against the cap. Each run's log starts with the `status` command for its run directory.

## Before a big job

`--dry-run` prints the worst case for the whole search and solves nothing:

```
[preflight] total    1612 solves    $6.69  worst case; cap WGS_MODAL_BUDGET_USD $5
[preflight]   modal        $9.67  ~5 min on 100 × 8 cores, $0.006 per solve at 3,114 unknowns
[preflight] → modal-gpu    $6.69  ~16 min on 10 × A10, 8 cores, $0.004 per solve at 3,114 unknowns
[preflight]   Modal this month: $3.96 so far, about $10.65 after this job (before credits)
```

It meshes a few of the actual designs and prices them from measured solve times, so it follows the tier, mesh
scale and GPU. It is an estimate: a first check predicted $0.19 for 40 designs and $0.165 was used. A job above
`WGS_MODAL_BUDGET_USD` is refused unless `--yes`. For a hard limit, set a workspace budget on Modal. If Modal
cuts a run off, its finished solves are in the cache: run it again to continue. The month's spend needs the
`modal` CLI.

## GPU backend

`modal-gpu` gives the same scores as `modal` (`docs/benchmarks.md`, "GPU sandboxes"). Choose by mesh and by
hurry: GPUs cost less per design, most of all on fine meshes (use `WGS_MODAL_GPU=A100` from about ×0.5 down),
while CPU sandboxes finish a large batch at search
meshes sooner because 100 of them run at once against 10 GPUs (Modal's Starter limit; raise `WGS_MODAL_GPU_MAX`
on a larger plan).

In another search, use the evaluator directly. It caches, dedupes and retries like the wgs4 driver:

```ts
import { Evaluator, isRecord } from "./evaluate.ts";
import { describe } from "./estimate.ts";

const ev = new Evaluator({ backend: "modal-gpu" });
const reqs = designs.map((design) => ({ design, tier: "full" as const, scale: 0.5 }));
console.log(describe([ev.estimate(reqs, "modal"), ev.estimate(reqs, "modal-gpu")], "modal-gpu").join("\n"));
try {
  const results = await ev.evaluate(reqs); // input order; a failed design is an Error
  console.log(results.filter(isRecord).map((r) => r.analysis.score));
} finally {
  await ev.close(); // GPU sandboxes stay up, and billed, between evaluate() calls until this
}
```

Without Bun, on a machine with an NVIDIA GPU, `horn-cli` built with `--features cuda` does the same work:
`horn-cli wg evaluate design.json --backend cuda` for one design, or `horn-cli wg evaluate-batch --backend cuda`
for JSON lines of `{"id", "design", "tier", "scale"}` on stdin.

From another language, `bun src/serve.ts --cap <usd>` takes one JSON array of requests per stdin line and answers with one
array of results. A request with a `probe` (`{bands: [{freqs, sizes}], planes_deg, theta_deg}`) returns complex pressures
on those half-planes instead of a score, for a study with its own objective (`scripts/search/pinch_study.py`). Use Bun
1.5.0: under 1.2.23 and 1.3.3, Modal streams longer than about 57 kB stalled.

A GPU or sandbox failure retries the design in a fresh sandbox. A design that `horn-cli` rejects is reported once.
If no GPU can be started, the batch stops with an error instead of failing its designs. The solver takes at most
65,535 unknowns.

## Pieces

| File | What |
|---|---|
| `src/evaluate.ts` | `Evaluator.evaluate(requests)`: cache first, dedupe, send the misses to a backend, results in input order; a failed design returns its `Error` |
| `src/cache.ts` | one JSON per solve under `runs/wgsearch/cache/`; key = SHA-256 of the design (without its name), tier, mesh scale, precision and the solver source (`crates/` tree + `Cargo.lock` at HEAD) |
| `src/local.ts` | `workers` horn-cli processes × `threads` each |
| `src/modal.ts` | Modal sandboxes: builds horn-cli from `git archive HEAD` on Modal, snapshots a debian-slim image with it, runs one design per exec |
| `src/modal-gpu.ts` | Modal GPU sandboxes: a few `horn-cli wg evaluate-batch --backend cuda` processes per GPU, open across batches; meshes below ×0.5 get a GPU to themselves |
| `src/serve.ts` | JSON-lines bridge to the GPU backend with a spend cap |
| `src/estimate.ts` | cost and time of a batch before it runs |
| `src/optimize.ts` | parallel pattern search (default) and CMA-ES; every run's proposals go to the evaluator in one call per round |
| `src/specs/wgs4.ts` | the wgs4 problem: SB26ADC 1 in dome, 004 baffle at the 80 mm tweeter offset, four families |
| `src/wgs.ts` | the wgs4 stages and the `/findings` output |
| `src/gpu-bench.ts` | GPU types and processes per GPU, with scores checked against CPU sandboxes |
| `src/bench.ts`, `src/modal-bench.ts`, `src/modal-parity.ts`, `src/p3-compare.ts` | P0 local throughput, P2 sandbox sizing, P2 Modal-vs-local parity, P3 optimiser vs the sequential search |

## Environment

| Variable | Default | |
|---|---|---|
| `WGS_WORKERS`, `WGS_THREADS` | cores/6 × 6 (2×6 on 12 cores) | local split (P0) |
| `WGS_CACHE` | `runs/wgsearch/cache` | evaluator cache |
| `WGS_OUT` | `runs/wgsearch/wgs4` | run directory (or `--out`) |
| `WGS_ALLOW_DIRTY` | unset | allow uncommitted solver changes (local only; Modal always builds HEAD) |
| `WGS_MODAL_CPU`, `WGS_MODAL_MAX` | 8, 100 | cores per sandbox, most sandboxes at once |
| `WGS_MODAL_VARIANT` | `generic` | `v3` builds with `-C target-cpu=x86-64-v3` (no faster in P2) |
| `WGS_MODAL_BUDGET_USD` | 5 | most a Modal job may cost: the worst case of the whole job is checked before any solve (refused above it unless `--yes`), and measured spend before every batch |
| `WGS_MODAL_GPU` | `A10` | GPU type: T4, L4, A10, L40S, A100, A100-80GB, H100 |
| `WGS_MODAL_GPU_MAX`, `WGS_MODAL_GPU_LANES`, `WGS_MODAL_GPU_CPU` | 10, 2, 8 | most GPUs at once, processes per GPU, cores per sandbox |
| `WGS_USD_PER_SOLVE`, `WGS_USD_PER_FINE_SOLVE` | estimated | override the priced cost per solve |
| `WGS_N_VALID`, `WGS_RESCORE`, `WGS_LOCAL_STARTS`, `WGS_LOCAL_ROUNDS`, `WGS_REFINE` | 400, 20, 3, 60, 3 | wgs4 budget per family |
| `WGS_LOCAL_FAMILIES`, `WGS_LOCAL_BUDGET` | 4, none | local search only in the best N families; hard cap on solves per run |
| `WGS_FAMILIES`, `WGS_TIER` | all, `full` | partial runs and Quick-tier smoke tests |
| `WGS_OPTIMISER` | `pattern` | or `cmaes` |

Modal auth is `~/.modal.toml` (`modal token new`) or `MODAL_TOKEN_ID`/`MODAL_TOKEN_SECRET`. Spend is estimated
from sandbox lifetimes at Modal's sandbox list price ($0.00003942 per core-second, $0.00000667 per GiB-second,
2026-11, plus the GPU; `modal billing rates` shows the current ones) and printed at the end of every run.
