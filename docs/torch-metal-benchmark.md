# PyTorch Metal LU Experiment

This is an opt-in benchmark, not a new Studio backend. It tests PyTorch's native
complex64 Metal LU against the existing Rust BEM solver, using identical meshes,
assembly, source conditions, and acoustic postprocessing. No production Python
dependency or default backend is changed.

## Reproduce

Use a fresh target directory to avoid the branch-mismatched artifacts noted in
`bem-review.md`. The shared library is available only through an explicit Cargo
feature and example build.

```sh
cargo build --release -p horn-cli --target-dir target/torch-metal-bench
cargo build --release -p horn-bem --features benchmark --example bench_ffi --target-dir target/torch-metal-bench
uv venv --python 3.12 target/torch-metal-bench/.venv
uv pip install --python target/torch-metal-bench/.venv/bin/python numpy==2.5.3 pytest==9.1.1
uv pip install --python target/torch-metal-bench/.venv/bin/python torch==2.16.0.dev20261006 --index-url https://download.pytorch.org/whl/nightly/cpu
WAVEOPT_HORN_CLI="$PWD/target/torch-metal-bench/release/horn-cli" target/torch-metal-bench/.venv/bin/python scripts/dev/benchmark_torch_metal.py --preset Tritonia-like --mode both
```

The nightly pin is intentional: stable 2.14.1's MPS LU paths do not support
complex64. The script also executes a complex LU smoke test instead of assuming
support from a version number. `PYTORCH_ENABLE_MPS_FALLBACK=1` is rejected.

Use `--frequencies 400 2000 8000 16000` for a shorter sweep, `--scales` for mesh
refinement relative to the selected tier, and `--preset Vortex --tier quick` for
an asymmetric test. The default is a 32-frequency 250 Hz-20 kHz sweep, batches
1/4/8, three warm repetitions plus an initial repetition. `--mode kernel` tests
the linear solve boundary; `--mode sweep` includes the acoustic pipeline.

## Measurement Contract

- The benchmark shared library shares NumPy buffers with Rust in-process. There
  are no dense matrix files or per-frequency subprocesses.
- Integration remains f64, then coefficients are cast to complex64, as in the
  production Studio solver. No GPU quadrature approximation is introduced.
- Kernel timing excludes assembly, but includes host layout conversion/copy for
  native LU and upload/readback for Metal. Native factorization timings are also
  returned separately. GPU timers explicitly synchronize.
- Full-sweep timing includes problem preparation, assembly, array allocation,
  layout conversion, device transfers, factorization, solve, field evaluation,
  result JSON, and cleanup. It excludes meshing, scoring, and acoustic comparison.
- Metal sweeps also report time including and excluding the independent CPU
  residual audit. The unmodified CPU baseline does not perform that audit.
- `reference` invokes production `solve_sweep`, retaining its small-system
  concurrent-frequency scheduling. GPU batches contain distinct frequency
  matrices, not repeated copies of the same matrix or a multiple-RHS solve.
- Backend order rotates. Repetition 0 is an excluded warm-up for each benchmark
  configuration, not necessarily first shape use or a fresh-process/cold-compiler
  run. Import and initial smoke-test timings are recorded separately.
- Residuals are accumulated in CPU complex128 against the original assembled
  complex64 system, using bounded row blocks. This is not an f64 reassembly.
  Acceptance is relative residual <= 2e-5 and complex field/impedance error
  <= 0.1% versus native LU. Surface-pressure agreement is checked in kernel mode.
- Device allocation/driver memory is sampled after solving, not a true peak.
  macOS RSS is the process lifetime high-water mark, not per-backend memory.
  A conservative working-set estimate skips oversized batches (8 GiB default).
- All results bypass simulation caches. Compiler/allocator caches may warm.
  Binary hashes, Torch commit/version, thread environment, and hardware are
  recorded in the JSONL configuration record.

Scores and solver agreement on a fixed mesh do not establish physical mesh
convergence. The limitations in `bem-review.md` still apply, particularly for
high-frequency asymmetric designs.

## Validation

```sh
cargo test --release -p horn-bem --features benchmark --target-dir target/torch-metal-bench
target/torch-metal-bench/.venv/bin/python -m pytest python/tests/test_torch_metal_benchmark.py -q
```

The Python numerical-audit tests do not require Torch. The ctypes integration
test runs when the optional shared library exists; otherwise it is skipped.
