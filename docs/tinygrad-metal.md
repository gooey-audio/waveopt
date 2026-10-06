# Tinygrad Metal BEM Prototype

This is an opt-in experimental backend, not a replacement for `horn-bem`.
It runs on macOS through Tinygrad's explicit `METAL` device. It never silently
falls back to a CPU linear solve. Tinygrad is an optional, version-pinned Python
dependency; the normal studio setup and Rust backend are unchanged.

## Architecture

- Rust validates the mesh and prepares geometry once per sweep.
- Rust assembles the same Burton-Miller matrix and RHS as the native solver,
  including symmetry images, singular self integrals, adaptive near integration,
  oscillatory quadrature, and the static adjoint correction.
- A persistent Rust subprocess sends one frequency at a time to Python using
  JSON control messages and temporary binary complex-float32 matrix/RHS files.
- Tinygrad keeps the right-Jacobi-preconditioned matrix on Metal as two real
  float32 tensors and executes complex matrix-vector products on the GPU.
- Restarted GMRES uses CPU complex-float64 Arnoldi, reorthogonalization, and
  small Hessenberg least-squares solves. There is a host/device round trip per
  iteration. This is a hybrid algorithm, not an entirely GPU-resident solver.
- Convergence requires a true relative residual of at most `2e-5`, checked on
  the CPU against the assembled matrix using the actual float32 output pressure.
  Failure after 400 iterations is an error, not a successful approximate result.
- Rust evaluates the acoustic field, force, impedance, and power from that
  pressure using the original quadrature and conventions.

The first milestone is numerical compatibility and a real GPU execution path.
CPU assembly, host Arnoldi, transfers, and cold JIT costs may make this slower
than the established CPU LU solver, especially on small symmetric meshes.

## Run

From the worktree root:

```bash
cargo build --release -p horn-cli -p horn-bem
uv venv --python 3.12 python/.venv
uv pip install --python python/.venv/bin/python -e 'python[dev,tinygrad]'

# Headless, including meshing, 16-frequency solve, and scoring:
python/.venv/bin/python -m waveopt_studio solve 'preset:Tritonia' --backend tinygrad-metal

# Register the experimental backend in the UI, on a separate API port:
WAVEOPT_TINYGRAD=1 python/.venv/bin/python -m waveopt_studio serve --no-solver --port 8766
```

The backend appears as `Tinygrad Metal (experimental hybrid)`. Rust remains the
first/preferred backend. `--no-solver` only disables automatic BEAT warm-up.
For Vite development, its proxy must target this worktree's API port; the
existing proxy targets `8765`. Avoid connecting a worktree UI to the original
checkout's server. Alternatively build this worktree's web assets and open
the worktree API port directly:

```bash
(cd web && npm ci && npm run wasm && npm run build)
```

The required `horn-bem --tensor-worker` bridge is present only in this branch.
Do not point `WAVEOPT_HORN_BEM` at an older native binary. Both this worktree's
Python environment and Rust binaries are independent of the original checkout.

## Validate

```bash
python/.venv/bin/python -m pytest python/tests/test_tinygrad_bem.py -q
python/.venv/bin/python scripts/dev/validate-metal.py
python/.venv/bin/python scripts/dev/validate-metal.py --tier full --frequencies 400 1000 8000 16000
```

The comparison script runs the same mesh through Rust float32 LU and Metal
GMRES, reports iterations, true residual, acoustic errors, stage timings, and
end-to-end times including startup and JIT. It fails if complex pressure or
impedance relative error exceeds `0.1%`. Acoustic agreement with Rust is not a
new independent validation of the underlying physical model.

## Limits And Follow-Up

- Dense storage is still O(N^2). The experimental backend rejects meshes above
  4096 unknowns before creating multiple host/GPU matrix copies.
- Metal arithmetic is float32; integration and host residual checks are float64.
  This is not a double-precision GPU backend.
- Jacobi preconditioning does not guarantee convergence on every mesh/frequency.
  More challenging geometries may require a stronger preconditioner.
- Matrix-vector operations are accelerated; assembly and field evaluation are
  not. The separate cache family prevents accidental reuse of Rust LU results.
- Next: profile cold versus warm solves, move Arnoldi/vector operations onto the
  GPU to eliminate per-iteration transfers, and benchmark stronger preconditioners.
- Only after solve behavior is understood should regular-interaction assembly
  move to Metal. Preserve and compare the existing singular/near corrections.

## Rust Worker Protocol

`horn-bem - --tensor-worker DIR` reads the normal CLI request as one JSON line.
For each frequency it writes a `type: system` JSON line, then waits for a
`{"solve_s": seconds}` line before evaluating and emitting a normal frequency
result. `DIR/matrix.bin` is column-major interleaved little-endian complex f32;
`rhs.bin` and the returned `pressure.bin` use the same scalar encoding.
The caller owns the private temporary directory and removes it on success,
failure, or cancellation. The Rust worker is killed and reaped if the Python
solver fails or a job is cancelled.

## Initial Results

Measured on an Apple M4 Pro (16 GPU cores, 24 GB RAM) on 2026-10-05 with
Tinygrad 0.13.0. Each row uses 400, 1000, 8000, and 16000 Hz, including process
startup and Metal JIT. These are single-run development measurements, not
statistical benchmarks. Rust retains its existing parallel-frequency scheduling;
the hybrid processes frequencies serially.

| Design / mesh | Unknowns | Rust CPU | Hybrid Metal | GMRES steps per frequency |
| --- | ---: | ---: | ---: | ---: |
| Tuned Tritonia / Quick | 612 | 0.18 s | 0.41 s | 18-31 |
| Tuned Tritonia / Full | 1508 | 0.71 s | 1.19 s | 24-41 |
| Vortex / Quick, no symmetry | 2640 | 1.13 s | 1.95 s | 20-33 |

Across these comparisons, the worst relative complex field-pressure error
against Rust float32 LU was `4.33e-5` (0.00433%); the worst impedance error was
`1.70e-5` (0.00170%). Every solve met the independently checked `2e-5` residual
threshold. A complete 16-frequency Quick sweep of tuned Tritonia produced the
same 76.3 score as Rust. A separate uncached 16-frequency job also completed
through the worktree's HTTP API.

The prototype is currently slower overall. At higher frequencies on Vortex,
the GMRES solve stage alone was faster than CPU LU, but binary transport and
other host work erased that advantage. This supports profiling transport and
GPU-resident iterations before attempting GPU quadrature.

Verification: all 29 Rust tests (including the doctest), Clippy with warnings
denied, and Rust formatting passed. Python tests passed (26 tests; BEAT physics
validation skipped because beat-engine is not installed). Ruff passes for the
new Python files; a broader check still reports pre-existing FastAPI default
argument and broad-exception warnings in `server.py`. WebAssembly, TypeScript,
and the production web build passed. The standalone worktree studio is running
on port 8766; the original checkout's port 8765 server was left running.

## 32-Frequency Full Sweep

The full studio sweep was also compared on tuned Tritonia's Full mesh (1508
unknowns): 32 log-spaced frequencies from 250 Hz to 20 kHz, delivered in the
studio's progressive order. Three uncached runs reused the exact same prebuilt
mesh for both backends and alternated backend execution order. Wall-clock timing
includes backend preparation, subprocess startup, transfers, solve, and field
evaluation, but excludes shared meshing and subsequent acoustic scoring. Metal
compiler caches were already populated by earlier development tests; these are
not pristine first-install timings. Rust retains parallel-frequency scheduling;
Metal remains serial.

| Run | Execution order | Rust CPU | Hybrid Metal |
| --- | --- | ---: | ---: |
| 1 | Rust, Metal | 3.56 s | 7.46 s |
| 2 | Metal, Rust | 3.63 s | 6.95 s |
| 3 | Rust, Metal | 3.50 s | 6.45 s |
| Median | | 3.56 s | 6.95 s |

The ratio of median times is **1.95x**: Metal is approximately **95% slower**,
not faster, on this design. This is a small repeated development benchmark, not
a claim about every geometry or GPU.

Both backends returned all 32 frequencies and scored **76.7** on every run.
Worst complex field-pressure relative error was `9.75e-5` (0.00975%); worst
impedance relative error was `1.87e-5` (0.00187%). All independently checked
residuals were below `2e-5`, with 14-44 GMRES iterations per frequency.

On run 2, Metal's serial stage totals were approximately 2.78 s assembly,
0.05 s RHS, 2.15 s iterative solve, and 0.21 s field evaluation. Roughly another
1.72 s inside the Rust frequency calls was outside those named stages, including
the external-worker exchange. The solve time itself also includes host Arnoldi
and per-iteration transfers, not just GPU execution. Increasing the sweep to 32
frequencies does not overcome the current hybrid/transport overhead. Profiling
and removing those round trips, then testing frequency concurrency, remain the
next performance work.

## Mesh-Size Crossover Benchmark

Run the reproducible size sweep with:

```bash
python/.venv/bin/python scripts/dev/benchmark-metal-curve.py
# Shorter diagnostic sweep:
python/.venv/bin/python scripts/dev/benchmark-metal-curve.py --repeats 1 --frequencies 400 1000 8000 16000
```

The default sweep refines the same tuned Tritonia design using custom element
sizes, producing 532, 970, 1490, 2492, 2526, and 4052 unknowns. All use the same
32-frequency Full-tier frequency list and progressive order, regardless of mesh
resolution. Each point performs three uncached sweeps with rotated backend order:

- Existing Rust float32 LU, with its normal frequency scheduling.
- CPU BLAS GMRES, using `TinygradBem(device="NUMPY")` in the benchmark only.
- Tinygrad Metal GMRES, using the normal experimental backend.

CPU and Metal GMRES share the exact same Jacobi preconditioner, float32
split-complex matrix-vector formulation, host Arnoldi, restart size, iteration
limit, and float64 true-residual validation. CPU uses NumPy BLAS, not Tinygrad's
CPU compiler. They also share the same Rust assembly, field evaluation, and
external-worker transport, so this comparison isolates matrix-vector execution
much better than comparing Metal GMRES only with native LU. CPU GMRES is not
registered as a new studio backend or selected automatically.

The local NumPy 2.5.3 build uses Apple's Accelerate BLAS/LAPACK. The script also
reports BLAS build metadata and explicit thread environment overrides. Library
thread counts are not forced, so measurements use each backend's platform
defaults. "Uncached" refers to bypassing simulation-result caches: runtime/JIT
compiler caches can warm across frequencies and runs within this process. The
matrix-vector timer includes float32 input packing, execution, and Metal
upload/readback/JIT; the final conversion to a complex128 host vector is charged
to host iteration work. These are whole matvec-path timings, not GPU kernel-only
measurements.

JSON lines report per-run wall times, summed assembly/RHS/solve/field stages,
GMRES setup, matrix-vector execution (including transfer/JIT for Metal), host
iteration work, true-residual validation, iterations, and acoustic error against
Rust LU. `exchange_and_other_s` is the portion of Rust frequency-call time
outside named stages, not a precise isolated I/O measurement. Rust LU stage
sums span concurrent frequencies and must not be interpreted as wall times.

The two meshes around 2500 unknowns deliberately bracket Rust's switch from
parallel frequencies to one frequency at a time. Coarse meshes are used to
measure performance, not to assert physical accuracy at 20 kHz. Every comparison
checks both iterative backends against LU on the *same* mesh, with the same
0.1% maximum relative acoustic-error threshold.

### Measured Curve

Measured on the same M4 Pro with NumPy 2.5.3 / Accelerate and Tinygrad 0.13.0.
No explicit BLAS, OpenMP, or Rayon thread environment overrides were set. Each
entry is the median of three complete uncached 32-frequency sweeps. This is
18 comparisons (54 backend sweeps, 1728 frequency solves), not a fit or an
extrapolation. Runtime/compiler caches were allowed to warm; simulation-result
caches were bypassed.

| Unknowns | Rust LU | CPU BLAS GMRES | Metal GMRES | Metal / CPU GMRES | Metal / LU |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 532 | 0.80 s | 1.11 s | 1.84 s | 1.65x | 2.31x |
| 970 | 1.73 s | 2.51 s | 3.54 s | 1.41x | 2.05x |
| 1490 | 3.44 s | 5.31 s | 6.40 s | 1.21x | 1.86x |
| 2492 | 9.80 s | 14.39 s | 15.13 s | 1.05x | 1.54x |
| 2526 | 11.40 s | 15.05 s | 16.25 s | 1.08x | 1.43x |
| 4052 | 30.03 s | 39.45 s | 36.82 s | 0.93x | 1.23x |

There is an observed **backend crossover against CPU GMRES somewhere between
2526 and 4052 unknowns** for this design and sweep: Metal is about 6.7% faster
at 4052. The gap is narrowing, but is not perfectly monotonic. At 4052, Metal
ran in 36.45-37.79 s; CPU GMRES ran in 38.71-48.95 s. There is **no measured
end-to-end crossover against Rust LU** up to the prototype's maximum tested
size; Metal remains about 23% slower than LU at 4052.

At 4052 unknowns, separately medianed serial GMRES stage totals were:

| Stage, summed over 32 frequencies | CPU GMRES | Metal GMRES |
| --- | ---: | ---: |
| Rust assembly | 13.75 s | 13.36 s |
| Iterative solve, including setup and host work | 12.75 s | 10.71 s |
| Matrix-vector path, a subset of iterative solve | 5.97 s | 5.00 s |
| External exchange and other unnamed frequency work | 12.80 s | 12.46 s |
| Field evaluation | 0.38 s | 0.38 s |

Metal's measured matrix-vector path is about 16% faster at this size, including
its per-iteration transfers and JIT. At 1490 unknowns it was still much slower:
1.51 s versus 0.43 s on CPU. The current GPU advantage at 4052 is real within
this repeated sample, but is not sufficient to offset the hybrid's transport
cost against the native solver. Stage medians are computed independently and
need not sum to the median wall time. The backend improvement also includes
differences in setup/host timing; it must not be attributed entirely to GPU
kernel execution.

Worst complex field-pressure relative error across all runs was `1.26e-4`
(0.0126%); worst impedance relative error was `2.41e-5` (0.00241%). Every CPU
and Metal GMRES result passed the true `2e-5` residual threshold. These are
solver-agreement checks on each shared mesh, not proof that the coarse meshes
are physically converged at 20 kHz.

Next work: remove the dense binary exchange (about a third of Metal's time at
4052), reduce host matrix copies/preconditioning setup, and keep Krylov vector
operations GPU-resident. Do not claim or extrapolate a Rust-LU crossover beyond
4096 unknowns without first revisiting memory limits and running larger cases.

The updated Python suite passed all 27 tests (BEAT physics validation remains
skipped). The CPU-only baseline tests also passed in an environment without
Tinygrad: 8 passed, with the three Tinygrad/Metal cases skipped. Ruff lint and
format checks passed for the new benchmark and changed numerical/test modules.

## Session Handoff: 2026-10-06

### Repository And Commits

- Worktree: `/Users/pretzel/code/gooey/waveopt-tinygrad-metal`.
- Branch: `feat/tinygrad-metal`, tracking `origin/feat/tinygrad-metal`.
- `5de8694`: optional Tinygrad Metal hybrid backend, Rust tensor-worker bridge,
  numerical/protocol tests, validation script, and initial documentation.
- `bac5626`: repeated 32-frequency Full-tier comparison against Rust LU.
- `dc70c89`: shared CPU BLAS GMRES baseline, detailed timing diagnostics,
  reproducible six-size benchmark, and crossover results.
- The implementation is not merged into `main`. The native Rust backend remains
  the default; Metal is opt-in, and CPU GMRES is benchmark-only.

### Earlier Environment Fixes

The original checkout initially failed with `sh: wasm-bindgen: command not found`.
Installed `wasm-bindgen-cli` 0.2.126 to match `Cargo.lock`, and verified
`npm run wasm` succeeded. The wasm32 target was already installed.

Vite then reported `ECONNREFUSED 127.0.0.1:8765` because the API was not running,
and the Python environment and native solver binaries were absent. Created the
Python 3.12 environment, installed the studio dependencies, built `horn-cli` and
`horn-bem`, started the local API without BEAT warm-up, and verified an uncached
16-frequency Rust simulation and Vite's `/api/backends` proxy. No Julia, BEAT,
or paid cloud GPU was started.

The Metal worktree has its own Python environment, Rust target directory, and
built web assets. Its studio was separately launched on port 8766, and an
uncached 16-frequency Metal simulation completed through the HTTP API.

### Current Runtime State

At handoff, **neither port 8765 nor 8766 has a listening process**. Earlier
references to the running studios describe the state during validation, not
the current state. The Tinygrad size-sweep process has completed.

Restart the experimental studio from the worktree root with:

```bash
WAVEOPT_TINYGRAD=1 python/.venv/bin/python -m waveopt_studio serve --no-solver --port 8766
```

The worktree's already-built web UI is served directly at
`http://127.0.0.1:8766`. Select `Tinygrad Metal (experimental hybrid)` to use it.
The existing Vite development proxy still targets port 8765; do not accidentally
connect it to the wrong checkout's API.

Local diagnostic artifacts, which are temporary and not committed:

- Size-sweep JSONL: `/private/var/folders/ww/mzn2p7s1323_mdjcnjv_wt680000gn/T/opencode/metal-curve.jsonl`.
- Original API log: `/private/var/folders/ww/mzn2p7s1323_mdjcnjv_wt680000gn/T/opencode/waveopt-backend.log`.
- Experimental API log: `/private/var/folders/ww/mzn2p7s1323_mdjcnjv_wt680000gn/T/opencode/waveopt-metal-backend.log`.

The durable benchmark tables, methods, limitations, and reproduction commands
are recorded above. The raw size-sweep trace predates the additional BLAS/thread
metadata and finite-output guards; the finished benchmark script was separately
smoke-tested after those reporting/validation changes.

### Next Session

1. Profile the external-worker exchange rather than attributing all unnamed
   time to disk I/O. Consider shared memory or an in-process bridge to eliminate
   full matrix serialization and repeated copies.
2. Reduce host preconditioning/matrix copies and move Krylov vector operations
   onto Metal to remove per-iteration synchronization.
3. Repeat the same CPU GMRES / Metal GMRES / Rust LU comparisons after changes,
   preserving true residual checks and acoustic agreement thresholds.
4. Review memory use before increasing the 4096-unknown guard. No end-to-end
   win against Rust LU has been demonstrated within the tested range.
5. Only then consider GPU regular-interaction assembly; preserve Rust's singular,
   near-singular, symmetry, and adjoint corrections and their regression tests.

At exit, the original `/Users/pretzel/code/gooey/waveopt` checkout contains
uncommitted work involving a Torch/Metal benchmark and Rust solver refactoring.
Those changes are outside this worktree's work and were not modified, committed,
or reverted. Inspect that checkout's current state before coordinating any
merge or combining implementations.
