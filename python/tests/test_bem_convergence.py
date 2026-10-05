"""The refinement comparison must detect phase errors and reject invalid data."""

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

spec = importlib.util.spec_from_file_location(
    "bem_convergence",
    Path(__file__).resolve().parents[2] / "scripts/dev/bem_convergence.py",
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def result(phase=1.0):
    return {
        "freq": 1000.0,
        "h": np.ones(5, complex) * phase,
        "v": np.ones(5, complex) * phase,
        "z": 1.0 + 1j,
    }


def test_complex_pressure_comparison_detects_phase():
    delta = module.compare(result(1j), result(), np.linspace(-180, 180, 5))
    assert delta["complex_pressure_relative_l2"] == pytest.approx(np.sqrt(2))
    assert delta["complex_impedance_relative_error"] == 0
    assert delta["beamwidth_change_deg"] == {"h": 0, "v": 0}
    json.dumps(
        {"within_tolerances": max(delta["beamwidth_change_deg"].values()) <= 2},
        allow_nan=False,
    )


@pytest.mark.parametrize(
    "key,value",
    [
        ("freq", 2000.0),
        ("h", np.ones(4)),
        ("h", np.full(5, np.nan)),
        ("z", complex("nan")),
    ],
)
def test_comparison_rejects_malformed_results(key, value):
    bad = result()
    bad[key] = value
    with pytest.raises(ValueError):
        module.compare(bad, result(), np.linspace(-180, 180, 5))


def test_comparison_rejects_zero_reference():
    with pytest.raises(ValueError):
        module.compare(result(), result(0.0), np.linspace(-180, 180, 5))


@pytest.mark.parametrize("check", [False, True])
def test_early_refinement_failure_is_not_hidden_by_final_pass(
    monkeypatch, capsys, check
):
    meshes = iter(
        [
            {"sizing": dict.fromkeys(("throat", "mouth", "baffle", "rear"), 1.0)},
            *[
                {
                    "mesh": {
                        "vertices": [[0, 0, 0], [1, 0, 0], [0, 1, 0]],
                        "triangles": [[0, 1, 2]] * n,
                        "tags": [2] * n,
                        "symmetry": "off",
                    }
                }
                for n in (1, 2, 3)
            ],
        ]
    )
    amplitudes = iter([1.1, 1.0, 1.0])

    def solve(mesh, spec, callback):
        callback(result(next(amplitudes)))
        return {"layout": {"angles_deg": [-180, -90, 0, 90, 180]}, "elapsed_s": 0}

    monkeypatch.setattr(module.geometry, "presets", lambda: [{"name": "Round OS"}])
    monkeypatch.setattr(module.geometry, "bem_mesh", lambda *args: next(meshes))
    monkeypatch.setattr(
        module, "RustBem", lambda **kwargs: SimpleNamespace(solve=solve)
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["bem_convergence", "--frequencies", "1000"] + (["--check"] if check else []),
    )
    assert module.main() == int(check)
    records = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert records[-2]["within_tolerances"] is True
    assert records[-1]["within_tolerances"] is False
