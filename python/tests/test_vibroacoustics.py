"""Physical limits, reciprocity, mapping, and the public vibration job workflow."""

import copy
import json
import threading
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient
from scipy.sparse.linalg import spsolve
from waveopt_studio import geometry
from waveopt_studio.beat.worker import Cancelled
from waveopt_studio.jobs import JobManager
from waveopt_studio.plate_fem import Assembly, Panel, element
from waveopt_studio.server import create_app
from waveopt_studio.vibroacoustics import (
    Material,
    build,
    cavity,
    circuit_coefficients,
    coupled_response,
    radiation_mesh,
    run,
    validate,
)


def design():
    d = geometry.enclosure_presets()[0]
    d["structure"] = {
        "divisions": 8,
        "modes": 32,
        "n_freqs": 16,
        "f_max": 800,
        "braces": [{"axis": "x", "u": 0.45, "v": 0.5}],
    }
    return d


def test_element_energy_mass_and_pressure():
    k, m, f = element(0.1, 0.2, 0.01, 3e9, 0.3, 750)
    np.testing.assert_allclose(k, k.T, atol=1e-8)
    np.testing.assert_allclose(m, m.T, atol=1e-15)
    rigid = np.tile([1.0, 0, 0], 4)
    assert abs(rigid @ k @ rigid) < 1e-7
    assert rigid @ m @ rigid == pytest.approx(0.1 * 0.2 * 0.01 * 750)
    assert rigid @ f == pytest.approx(0.1 * 0.2)
    assert np.linalg.eigvalsh(k).min() > -1e-7


def test_plate_frequency_converges_to_analytical_thin_plate():
    material = Material()
    a, b, t = 0.4, 0.3, 0.005
    bending = material.young_pa * t**3 / (12 * (1 - material.poisson**2))
    exact = (
        np.pi
        / 2
        * np.sqrt(bending / (material.density_kg_m3 * t))
        * (1 / a**2 + 1 / b**2)
    )
    errors = []
    for n in (6, 10, 16):
        p = Panel("plate", [0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1], a, b, n)
        assembly = Assembly([p], material, t, "simply_supported", 0, 0)
        frequencies, modes = assembly.modes(5)
        errors.append(abs(frequencies[0] / exact - 1))
        np.testing.assert_allclose(modes.T @ assembly.m @ modes, np.eye(5), atol=1e-8)
    assert errors[2] < errors[1] < errors[0]
    assert errors[2] < 0.01


def test_brace_reduces_static_compliance_and_accounts_for_mass():
    d = design()
    s = validate(d)
    base, _, _ = build(d, s.model_copy(update={"braces": []}))
    braced, _, _ = build(d, s)

    def compliance(a):
        f = a.pressure[a.free]
        return f @ spsolve(a.k[a.free][:, a.free], f)

    assert compliance(braced) < compliance(base)
    expected_volume = 0.025 * 0.025 * (0.220 - 2 * 0.018)
    assert braced.brace_volume == pytest.approx(expected_volume)
    assert braced.brace_mass == pytest.approx(expected_volume * 750)
    # A brace couples opposing plates, rather than pinning them to ground.
    difference = braced.k - base.k
    assert difference[
        base.panels[2].offset : base.panels[3].offset,
        base.panels[3].offset : base.panels[4].offset,
    ].nnz


@pytest.mark.parametrize("preset", [0, 1, 2])
def test_coupled_rigid_uniform_limit_matches_rust_circuit(preset):
    d = geometry.enclosure_presets()[preset]
    lem = geometry.lem_solve(d)
    for i in (0, 50, 100, 199):
        coefficients = circuit_coefficients(lem, i, d["sim"]["voltage"])
        _, p, flow = coupled_response(
            2 * np.pi * lem["freqs"][i],
            np.zeros(0),
            np.zeros((1, 0)),
            np.zeros(0),
            np.zeros(1),
            np.ones((1, 3)),
            coefficients,
            0.04,
            lem["coupling"]["box_model"]["vb_eff"],
        )
        assert p[0] == pytest.approx(complex(*lem["box_pressure_pa"][i]), rel=1e-10)
        assert flow[0] == pytest.approx(complex(*lem["ud"][i]), rel=1e-10)
        assert flow[1] + flow[2] == pytest.approx(
            complex(*lem["up"][i]), rel=1e-10, abs=1e-15
        )


def test_cavity_uniform_projection_and_wall_feedback():
    d = design()
    s = validate(d)
    a, dims, holes = build(d, s)
    omega, b, sources = cavity(a, dims, holes, 2)
    np.testing.assert_allclose(b[0], a.pressure, atol=1e-15)
    np.testing.assert_allclose(sources[0], 1)
    assert omega[1] / (2 * np.pi) == pytest.approx(343 / (2 * max(dims)))
    # One compliant piston attached to a lossless sealed air spring.
    w = 10.0
    compliance = 1e-6
    stiffness = 1e5
    area = 0.1
    coef = (1 / (1j * w * compliance), np.zeros(3), 0j, 1.0, 0j)
    q, _, _ = coupled_response(
        w,
        np.array([stiffness]),
        np.array([[area]]),
        np.array([1.0]),
        np.zeros(1),
        np.ones((1, 3)),
        coef,
        0.04,
        0.01,
    )
    assert q[0] == pytest.approx(1 / (stiffness + area**2 / compliance))


@pytest.mark.parametrize("pressure", ["uniform", "coupled"])
def test_response_scales_with_voltage_and_comparison_is_finite(pressure):
    d = design()
    d["structure"]["pressure"] = pressure
    before = copy.deepcopy(d)
    result = run(d, lambda *a, **k: None)
    assert d == before
    d["sim"]["voltage"] *= 2
    twice = run(d, lambda *a, **k: None)
    for key, v in result["variants"].items():
        assert len(v["mode_frequencies_hz"]) == 32
        np.testing.assert_allclose(
            twice["variants"][key]["panel_velocity_rms_mm_s"],
            np.array(v["panel_velocity_rms_mm_s"]) * 2,
            rtol=1e-8,
        )
        assert np.all(np.isfinite(v["peak_displacement_mm"]))
    json.dumps(result, allow_nan=False)


def test_radiation_mesh_is_closed_and_mapping_preserves_wall_velocity():
    d = design()
    s = validate(d)
    a, _, _ = build(d, s)
    dimensions = np.array([d["cabinet"][k] for k in ("width", "height", "depth")]) * 0.001
    mesh, mapping = radiation_mesh(a, dimensions)
    import trimesh

    tm = trimesh.Trimesh(
        vertices=np.asarray(mesh["vertices"]) * 0.001,
        faces=mesh["triangles"],
        process=False,
    )
    assert tm.is_watertight and tm.is_winding_consistent
    assert tm.volume == pytest.approx(np.prod(dimensions))
    velocity = mapping @ np.ones(a.ndof // 3)
    np.testing.assert_allclose(velocity, np.array(mesh["tags"]) == 3, atol=1e-12)


@pytest.mark.parametrize(
    "patch",
    [
        {"divisions": 100},
        {"material": {"loss_factor": 0}},
        {"f_min": 1000, "f_max": 20},
        {"unknown": True},
        {"pressure": "fake"},
        {"braces": [{"u": 2}]},
    ],
)
def test_invalid_settings(patch):
    d = design()
    d["structure"].update(patch)
    with pytest.raises(ValueError):
        validate(d)


def test_unsupported_geometry_and_intersecting_braces():
    d = design()
    d["cabinet"]["source"] = "upload"
    with pytest.raises(ValueError, match="parametric"):
        validate(d)
    d = design()
    d["structure"]["braces"] = [{"axis": "z", "u": 0.5, "v": 0.7}]
    with pytest.raises(ValueError, match="opening"):
        build(d, validate(d))
    d = design()
    d["structure"]["braces"] *= 2
    with pytest.raises(ValueError, match="overlap"):
        build(d, validate(d))


def wait(job):
    until = time.monotonic() + 20
    while job.state not in ("done", "error", "cancelled"):
        assert time.monotonic() < until
        time.sleep(0.01)


def test_job_api_cache_keys_and_cancellation(tmp_path, monkeypatch):
    manager = JobManager({}, cache_dir=tmp_path)
    d = design()
    j = manager.submit_vibration(d)
    wait(j)
    assert j.state == "done", j.error
    again = manager.submit_vibration(d)
    wait(again)
    assert again.cached
    d["sim"]["voltage"] *= 2
    changed = manager.submit_vibration(d)
    wait(changed)
    assert not changed.cached and changed.key != j.key
    d["structure"]["braces"][0]["u"] += 0.1
    moved = manager.submit_vibration(d)
    wait(moved)
    assert not moved.cached and moved.key != changed.key
    flag = threading.Event()
    flag.set()
    with pytest.raises(Cancelled):
        run(d, lambda *a, **k: None, flag)
    from waveopt_studio import designs

    monkeypatch.setattr(designs, "DESIGNS_DIR", tmp_path / "designs")
    app = create_app(start_solver=False, backends={})
    app.state.manager.cache_dir = tmp_path
    with TestClient(app) as client:
        r = client.post("/api/box/vibration", json={"design": d})
        assert r.status_code == 200
        wait(app.state.manager.get(r.json()["id"]))
        bad = client.post("/api/box/vibration", json={"design": {"kind": "waveguide"}})
        assert bad.status_code == 422


def test_radiation_backend_receives_frequency_dependent_wall_velocities():
    class Backend:
        def solve(self, bem, spec, callback, cancel):
            velocity = spec.element_velocities_by_frequency
            assert velocity.shape == (16, len(bem["mesh"]["triangles"]))
            assert not np.allclose(velocity[0], velocity[-1])
            assert np.max(abs(velocity[:, np.array(bem["mesh"]["tags"]) != 3])) == 0
            for f in spec.frequencies_hz:
                callback({"freq": f, "h": np.full(13, 2e-5, dtype=complex)})

    d = design()
    d["structure"]["radiation"] = True
    result = run(d, lambda *a, **k: None, radiation_backend=Backend())
    np.testing.assert_allclose(result["variants"]["braced"]["wall_spl_db"], 0)


def test_cancel_running_job_does_not_cache_partial_results(tmp_path, monkeypatch):
    from waveopt_studio import vibroacoustics

    started = threading.Event()

    def slow_run(design, emit, cancel, backend):
        started.set()
        assert cancel.wait(5), "job cancellation was not delivered"
        raise Cancelled("cancelled")

    monkeypatch.setattr(vibroacoustics, "run", slow_run)
    manager = JobManager({}, cache_dir=tmp_path)
    job = manager.submit_vibration(design())
    assert started.wait(5)
    assert manager.cancel(job.id)
    wait(job)
    assert job.state == "cancelled"
    assert job.events[-1]["type"] == "cancelled"
    assert not manager._cache_path(job.key).exists()
