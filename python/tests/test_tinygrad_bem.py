"""Tinygrad numerical tests; the optional extra is not needed by other tests."""

import sys
import threading

import numpy as np
import pytest
from waveopt_studio.beat.worker import Cancelled
from waveopt_studio.tinygrad_bem import gmres_metal

pytest.importorskip("tinygrad")


@pytest.mark.parametrize(
    "device",
    [
        "CPU",
        pytest.param(
            "METAL",
            marks=pytest.mark.skipif(
                sys.platform != "darwin", reason="Metal needs macOS"
            ),
        ),
    ],
)
def test_complex_nonhermitian_system(device):
    rng = np.random.default_rng(17)
    a = (rng.normal(size=(24, 24)) + 1j * rng.normal(size=(24, 24))).astype(
        np.complex64
    )
    a += np.eye(24) * 12
    b = rng.normal(size=24) + 1j * rng.normal(size=24)
    x, diagnostics = gmres_metal(a, b, device=device, restart=8, maxiter=120)
    assert diagnostics["relative_residual"] <= 2e-5
    np.testing.assert_allclose(
        x, np.linalg.solve(a.astype(np.complex128), b), rtol=1e-3, atol=1e-5
    )


def test_zero_rhs():
    x, diagnostics = gmres_metal(np.eye(3), np.zeros(3), device="CPU")
    assert not x.any() and diagnostics["iterations"] == 0


def test_nonconvergence_is_not_a_cpu_fallback():
    a = np.array([[1, 8j], [3, 1]], np.complex64)
    with pytest.raises(RuntimeError, match="did not converge"):
        gmres_metal(a, [1, 2], device="CPU", maxiter=1)


def test_cancellation():
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(Cancelled):
        gmres_metal(np.eye(2), [1, 1], device="CPU", cancel=cancel)


@pytest.mark.parametrize("a,b", [(np.eye(2), [np.nan, 1]), (np.ones((2, 3)), [1, 2])])
def test_invalid_input(a, b):
    with pytest.raises(ValueError):
        gmres_metal(a, b, device="CPU")


def test_zero_jacobi_diagonal():
    with pytest.raises(RuntimeError, match="zero diagonal"):
        gmres_metal([[0, 1], [1, 0]], [1, 2], device="CPU")


def test_backend_is_opt_in(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from waveopt_studio.server import create_app

    monkeypatch.setattr("waveopt_studio.server.DESIGNS_DIR", tmp_path)
    monkeypatch.delenv("WAVEOPT_TINYGRAD", raising=False)
    with TestClient(create_app(start_solver=False, cloud=False)) as client:
        assert "tinygrad-metal" not in {
            b["name"] for b in client.get("/api/backends").json()
        }
    monkeypatch.setenv("WAVEOPT_TINYGRAD", "1")
    with TestClient(create_app(start_solver=False, cloud=False)) as client:
        assert "tinygrad-metal" in {
            b["name"] for b in client.get("/api/backends").json()
        }


@pytest.mark.skipif(sys.platform != "darwin", reason="Metal needs macOS")
def test_real_waveguide_matches_rust_lu():
    from waveopt_studio import geometry
    from waveopt_studio.beat.request import SolveSpec
    from waveopt_studio.config import horn_bem, horn_cli
    from waveopt_studio.rust_bem import RustBem
    from waveopt_studio.tinygrad_bem import TinygradBem

    if horn_bem() is None:
        pytest.skip("build this branch's horn-bem first")
    try:
        horn_cli()
    except FileNotFoundError:
        pytest.skip("build horn-cli first")
    bem = geometry.bem_mesh(geometry.presets()[0], "quick")
    spec = SolveSpec(frequencies_hz=[400, 16000])
    cpu, gpu = [], []
    RustBem().solve(bem, spec, cpu.append)
    TinygradBem().solve(bem, spec, gpu.append)
    assert len(cpu) == len(gpu) == 2
    for reference, actual in zip(cpu, gpu, strict=True):
        cp = np.concatenate([reference["h"], reference["v"]])
        gp = np.concatenate([actual["h"], actual["v"]])
        assert np.linalg.norm(gp - cp) / np.linalg.norm(cp) < 1e-3
        assert abs(actual["z"] - reference["z"]) / abs(reference["z"]) < 1e-3
        assert actual["iterative"]["relative_residual"] <= 2e-5
        assert actual["timings"]["lu_s"] == 0

    cancel = threading.Event()
    with pytest.raises(Cancelled):
        TinygradBem().solve(bem, spec, lambda _: cancel.set(), cancel)
