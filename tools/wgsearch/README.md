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
bun src/wgs.ts screen --backend modal      # one stage; every stage resumes from the cache
bun src/wgs.ts status                      # progress and time left of every run under runs/wgsearch
bun src/wgs.ts status --out <run> --watch 60   # one run, refreshed every minute (--json for scripts)
```

`status` shows each stage's solves done and total, the measured solve rate over the last 30 min, and the time
left for the current stage and the whole job, with a clock time. Totals marked ≤ are upper bounds (local search at
its cap, refine before its designs are known), so the job estimate is "at most". It reads durable state (samples,
rows, the solve cache and its file times), so it works for runs that died or were started by an older version. A
running `wgs.ts` also writes `<run>/status.json`, which adds its process id, live stage progress, local-search
rounds and Modal spend against the cap. Each run's log starts with the `status` command for its run directory.

## Pieces

| File | What |
|---|---|
| `src/evaluate.ts` | `Evaluator.evaluate(requests)`: cache first, dedupe, send the misses to a backend, results in input order; a failed design returns its `Error` |
| `src/cache.ts` | one JSON per solve under `runs/wgsearch/cache/`; key = SHA-256 of the design (without its name), tier, mesh scale, precision and the solver source (`crates/` tree + `Cargo.lock` at HEAD) |
| `src/local.ts` | `workers` horn-cli processes × `threads` each |
| `src/modal.ts` | Modal sandboxes: builds horn-cli from `git archive HEAD` on Modal, snapshots a debian-slim image with it, runs one design per exec |
| `src/optimize.ts` | parallel pattern search (default) and CMA-ES; every run's proposals go to the evaluator in one call per round |
| `src/specs/wgs4.ts` | the wgs4 problem: SB26ADC 1 in dome, 004 baffle at the 80 mm tweeter offset, four families |
| `src/wgs.ts` | the wgs4 stages and the `/findings` output |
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
| `WGS_USD_PER_SOLVE` | 0.009 | P2 calibration for the estimate |
| `WGS_N_VALID`, `WGS_RESCORE`, `WGS_LOCAL_STARTS`, `WGS_LOCAL_ROUNDS`, `WGS_REFINE` | 400, 20, 3, 60, 3 | wgs4 budget per family |
| `WGS_LOCAL_FAMILIES`, `WGS_LOCAL_BUDGET` | 4, none | local search only in the best N families; hard cap on solves per run |
| `WGS_FAMILIES`, `WGS_TIER` | all, `full` | partial runs and Quick-tier smoke tests |
| `WGS_OPTIMISER` | `pattern` | or `cmaes` |

Modal auth is `~/.modal.toml` (`modal token new`) or `MODAL_TOKEN_ID`/`MODAL_TOKEN_SECRET`. Spend is estimated
from sandbox lifetimes at Modal's sandbox list price ($0.00003942 per core-second, $0.00000667 per GiB-second,
2026-11) and printed at the end of every run.
