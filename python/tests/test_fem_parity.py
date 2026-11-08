"""horn-fem (Rust, via horn-cli) against the Python reference solver."""

import json
from pathlib import Path

import numpy as np
import pytest
from waveopt_studio import vibro_reference, vibroacoustics

FIXTURES = sorted((Path(__file__).parent / "fixtures" / "vibration").glob("*.json"))
#: horn-fem version-2 curves of every fixture, written by the last version-2
#: build (enclosure search M6 lifted the cabinet model to N drivers/ports).
FROZEN_V2 = json.loads((Path(__file__).parent / "fixtures" / "vibration_v2.json").read_text())
SCALARS = ["panel_velocity_rms_mm_s", "peak_displacement_mm", "peak_acceleration_m_s2", "box_pressure_pa"]


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.stem)
def test_rust_matches_reference(path):
    design = json.loads(path.read_text())
    ref = vibro_reference.run(design, lambda *a, **k: None)
    out = vibroacoustics.run(design, lambda *a, **k: None)
    assert out["version"] == 3 and out["kind"] == "vibroacoustic"
    assert out["variants"].keys() == ref["variants"].keys()
    tol = 1e-5 if design["structure"]["pressure"] == "coupled" else 1e-6
    for name, r in ref["variants"].items():
        v = out["variants"][name]
        np.testing.assert_allclose(v["mode_frequencies_hz"][:20], r["mode_frequencies_hz"][:20], rtol=1e-6)
        assert len(v["mode_frequencies_hz"]) == len(r["mode_frequencies_hz"])
        for key in SCALARS:
            np.testing.assert_allclose(v[key], r[key], rtol=tol, err_msg=key)
        np.testing.assert_allclose(v["cone_volume_velocity"], r["cone_volume_velocity"], rtol=tol, atol=1e-12)
        for key in ("brace_mass_kg", "brace_volume_l", "geometric_volume_l"):
            assert v[key] == pytest.approx(r[key], rel=1e-12, abs=1e-15)
        assert v["structural_dofs"] == r["structural_dofs"]
        assert v["cavity_modes"] == r["cavity_modes"]
        assert set(r["warnings"]) <= set(v["warnings"])
        for pv, pr in zip(v["panels"], r["panels"]):
            assert pv["tags"] == pr["tags"] and pv["divisions"] == pr["divisions"]
            assert pv["width_mm"] == pytest.approx(pr["width_mm"])
        # Energy fractions partition the panel kinetic energy.
        frac = np.sum([p["energy_fraction"] for p in v["panels"]], axis=0)
        np.testing.assert_allclose(frac, 1, atol=1e-9)
        # Mesh: one node triplet per triangle, all nodes inside the field.
        assert len(v["mesh"]["nodes"]) == len(v["mesh"]["triangles"]) == len(v["mesh"]["tags"])
        assert max(max(n) for n in v["mesh"]["nodes"]) < v["field"]["nodes"]


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.stem)
def test_single_driver_matches_frozen_version_2(path):
    """The N-driver/N-port lift leaves single-driver numbers alone. They
    matched bit for bit when M6 was written (the PR compares the whole
    output); 1e-12 leaves room for another CPU's SIMD paths in faer."""
    out = vibroacoustics.run(json.loads(path.read_text()), lambda *a, **k: None)
    frozen = FROZEN_V2[path.stem]
    assert out["variants"].keys() == frozen.keys()
    for name, want in frozen.items():
        v = out["variants"][name]
        for key, ref in want.items():
            np.testing.assert_allclose(v[key], ref, rtol=1e-12, atol=1e-300, err_msg=f"{name} {key}")
        # One driver, one basket force per frequency.
        assert len(v["basket_force_n"]) == 1 and len(v["basket_force_n"][0]) == len(v["frequencies_hz"])
