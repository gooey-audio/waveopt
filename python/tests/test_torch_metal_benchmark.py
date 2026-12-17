"""Numerical audit helpers run without installing the optional PyTorch nightly."""

import importlib.util
from pathlib import Path

import numpy as np
import pytest

path = Path(__file__).resolve().parents[2] / "scripts/dev/benchmark_torch_metal.py"
spec = importlib.util.spec_from_file_location("torch_benchmark", path)
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


def test_residual_uses_original_complex_system():
    a = np.array([[[3 + 2j, 1 - 1j], [2 + 3j, 5 - 2j]]], np.complex64)
    x = np.array([[1 + 2j, 3 - 1j]], np.complex64)
    b = (a @ x[..., None])[..., 0]
    assert bench.residuals(a, b, x) == [0.0]
    assert bench.residuals(a, b, np.zeros_like(x)) == [1.0]
    assert bench.residuals(a, b, x.conj())[0] > 0.1
    with pytest.raises(ValueError):
        bench.residuals(a, np.zeros_like(b), x)


def test_residual_checks_multiple_row_blocks():
    a = np.eye(130, dtype=np.complex64)[None]
    b = np.ones((1, 130), np.complex64)
    p = b.copy()
    p[0, -1] = 0
    assert bench.residuals(a, b, p)[0] == pytest.approx(1 / np.sqrt(130))


def test_complex_phase_error_and_nonfinite_rejected():
    reference = np.array([1 + 2j, -2 + 3j])
    assert bench.relative_error(reference.conj(), reference) > 0.1
    with pytest.raises(ValueError):
        bench.relative_error(np.array([np.nan]), np.ones(1))
    with pytest.raises(ValueError):
        bench.relative_error(np.ones(1), np.zeros(1))


def test_acoustic_comparison_checks_frequencies_and_impedance():
    result = {
        "frequency_hz": 1000,
        "pressure_at_points": [[1, 2], [3, 4]],
        "impedance_by_tag": {"2": [5, 6]},
    }
    assert max(bench.compare_results([result], [result]).values()) == 0
    with pytest.raises(ValueError):
        bench.compare_results([], [result])
    with pytest.raises(ValueError):
        bench.compare_results([{**result, "frequency_hz": 2000}], [result])
    changed = {**result, "impedance_by_tag": {"2": [5, -6]}}
    assert bench.compare_results([changed], [result])["max_impedance_error"] > 1


def test_memory_budget_includes_workspaces():
    assert bench.fits_memory(4000, 8, 8)
    assert not bench.fits_memory(10000, 8, 8)
    assert bench.fits_memory(10000, 1, 8)


def test_short_or_high_frequency_sweeps_skip_scoring():
    assert bench.score([{"frequency_hz": 400}], None, None) is None
    assert (
        bench.score([{"frequency_hz": 18000}, {"frequency_hz": 20000}], None, None)
        is None
    )


def test_shared_truncation_does_not_pass_comparison():
    result = {
        "frequency_hz": 1000,
        "pressure_at_points": [[1, 2]],
        "impedance_by_tag": {"2": [5, 6]},
    }
    with pytest.raises(ValueError, match="sequence"):
        bench.compare_results([result], [result], [1000, 2000], 1)
    with pytest.raises(ValueError, match="observation"):
        bench.compare_results([result], [result], [1000], 2)
    # Decimal JSON round trips may change the last bit of a log-spaced frequency.
    assert max(bench.compare_results([result], [result], [np.nextafter(1000.0, 1001.0)], 1).values()) == 0


def test_ffi_rejects_unsafe_buffers_before_native_call():
    bridge = object.__new__(bench.Bridge)
    bridge.sizes = {1: 2}
    a = np.eye(2, dtype=np.complex64)[None].copy()
    b = np.ones((1, 2), np.complex64)
    with pytest.raises(ValueError, match="overlap"):
        bridge.run(1, "lu", [1000], a, b, b)
    unaligned = np.ndarray((1, 2, 2), np.complex64, buffer=bytearray(33), offset=1)
    with pytest.raises(ValueError, match="aligned"):
        bridge.run(1, "assemble", [1000], unaligned, b)


def test_ffi_rejects_double_destroy():
    from unittest.mock import Mock

    bridge = object.__new__(bench.Bridge)
    bridge.sizes = {1: 2}
    bridge.lib = Mock()
    bridge.destroy(1)
    with pytest.raises(KeyError):
        bridge.destroy(1)
    bridge.lib.waveopt_bench_destroy.assert_called_once_with(1)


def test_ffi_reference_and_external_pressure_agree():
    library = (
        path.parents[2] / "target/torch-metal-bench/release/examples/libbench_ffi.dylib"
    )
    if not library.exists():
        pytest.skip("build the optional benchmark shared library for integration test")
    problem = {
        "mesh": {
            "vertices": [
                [0.1, 0.1, 0.1],
                [-0.1, -0.1, 0.1],
                [-0.1, 0.1, -0.1],
                [0.1, -0.1, -0.1],
            ],
            "triangles": [[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]],
            "tags": [2, 2, 2, 2],
        },
        "velocities": {"2": [1.0, 0.0]},
        "observation_points": [[0, 0, 2]],
        "options": {"precision": "f32", "compute_surface_pressure": True},
    }
    bridge = bench.Bridge(library)
    handle = bridge.create(problem)
    try:
        freqs = [400.0, 2000.0]
        a, b = np.empty((2, 4, 4), np.complex64), np.empty((2, 4), np.complex64)
        p = np.empty_like(b)
        bridge.run(handle, "assemble", freqs, a, b)
        bridge.run(handle, "lu", freqs, a, b, p)
        assert max(bench.residuals(a, b, p)) < 2e-5
        np.testing.assert_allclose(
            p, np.linalg.solve(a, b[..., None])[..., 0], rtol=1e-5
        )
        actual = bridge.run(handle, "evaluate", freqs, p=p)["results"]
        reference = bridge.run(handle, "reference", freqs)["results"]
        assert max(bench.compare_results(actual, reference).values()) < 1e-5
        with pytest.raises(ValueError, match="shape"):
            bridge.run(handle, "assemble", freqs, a[:1], b)
        with pytest.raises(RuntimeError):
            bridge.run(handle, "reference", [-1.0])
    finally:
        bridge.destroy(handle)
