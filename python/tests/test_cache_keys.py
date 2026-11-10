"""Cache keys that the enclosure search milestones must not move.

The hashes were taken on `ebs/m00-plan`, before driver slots. Waveguide
designs are untouched by the enclosure work, and a single-driver enclosure
radiates exactly as before, so its BEM radiation cache key (and with it the
cached cabinet runs) must stay valid. Update a value only in a PR that says
why the key moves.
"""

import pytest

from waveopt_studio import geometry, jobs

WAVEGUIDE = {
    "Tritonia-like · tuned": "07892d626a95ffa4",
    "Round OS": "8b451ce705ef7583",
    "Rectangle 240×150": "4df010514632336f",
    "C4 · Square Twister": "8dc9cd9a2b027f97",
}

ENCLOSURE_RADIATION = {
    "Vented 20 L": "b1bfd5ea6b517318",
    "Closed 10 L": "8278895f0db9ab26",
    "PR sub": "5c4fabc6d164de26",
    "Infinite baffle": "8d81bcedf08f68d1",
}


@pytest.mark.parametrize("name", WAVEGUIDE)
def test_waveguide_preset_design_hash_is_stable(name):
    p = next(p for p in geometry.presets() if p["name"] == name)
    assert geometry.design_hash(p) == WAVEGUIDE[name]


@pytest.mark.parametrize("name", ENCLOSURE_RADIATION)
def test_single_driver_radiation_key_is_stable(name):
    p = next(p for p in geometry.enclosure_presets() if p["name"] == name)
    assert geometry.design_hash(jobs.radiation_key(p)) == ENCLOSURE_RADIATION[name]
    # The same design saved before driver slots keys the same.
    legacy = {k: v for k, v in p.items() if k not in ("drivers", "wiring")}
    assert geometry.design_hash(jobs.radiation_key(legacy)) == ENCLOSURE_RADIATION[name]
