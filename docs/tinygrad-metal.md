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
