"""Bracing as a search knob (enclosure search M6): layouts, displacement
arithmetic, the one volume rule and the structural metric."""

import copy
import math
import time

import pytest
from waveopt_studio import bracing, enclosure_score, geometry, vibroacoustics


def preset(name="Vented 20 L"):
    return next(d for d in geometry.enclosure_presets() if d["name"] == name)


def tall():
    """`Vented 20 L` stretched to 500 mm with the driver high and the port
    low, so a mid-height shelf meets the baffle between them."""
    d = preset()
    d["cabinet"]["height"] = 500.0
    d["drivers"][0]["y"] = 120.0
    return geometry.enclosure_sync(d)


def test_layout_counts_and_positions():
    lay = bracing.layout({"kind": "ties_x", "count": 2, "section_mm": 30})
    assert lay["shelves"] == []
    assert [(b["axis"], b["u"], b["v"]) for b in lay["braces"]] == [("x", 1 / 3, 0.5), ("x", 2 / 3, 0.5)]
    assert all(b["width_mm"] == b["depth_mm"] == 30 for b in lay["braces"])
    lay = bracing.layout({"kind": "ties_z", "count": 3})
    assert [(b["axis"], b["u"], b["v"]) for b in lay["braces"]] == [("z", 0.5, 0.25), ("z", 0.5, 0.5), ("z", 0.5, 0.75)]
    assert lay["braces"][0]["width_mm"] == 25
    lay = bracing.layout({"kind": "shelves_y", "count": 1, "section_mm": 40})
    assert lay["braces"] == []
    assert lay["shelves"] == [{"axis": "y", "position": 0.5, "thickness_mm": 18.0, "window": {"width": 0.6, "height": 0.6, "u": 0.5, "v": 0.5}}]
    for b in ({"kind": "none", "count": 3}, {"kind": "ties_x", "count": 0}, None):
        assert bracing.layout(b) == {"braces": [], "shelves": []}


@pytest.mark.parametrize(
    "bad",
    [{"kind": "diagonal"}, {"kind": "ties_x", "count": -1}, {"kind": "ties_x", "count": 1.5}, {"kind": "ties_x", "count": 7},
     {"kind": "shelves_y", "count": 5}, {"kind": "ties_x", "count": 1, "section_mm": 2}, {"kind": "ties_x", "colour": "red"}],
)
def test_invalid_bracing(bad):
    with pytest.raises(ValueError):
        bracing.normalise(bad)


def test_displacement_arithmetic():
    d = preset()  # 220 × 380 × 360 mm outside, 18 mm walls
    w, h, depth = 220 - 36, 380 - 36, 360 - 36
    assert bracing.interior_mm(d) == (w, h, depth)
    assert bracing.displacement_l(d, {"kind": "ties_x", "count": 2, "section_mm": 30}) == pytest.approx(2 * 30 * 30 * w * 1e-6, rel=1e-12)
    assert bracing.displacement_l(d, {"kind": "ties_z", "count": 1, "section_mm": 20}) == pytest.approx(20 * 20 * depth * 1e-6, rel=1e-12)
    assert bracing.displacement_l(d, {"kind": "shelves_y", "count": 2}) == pytest.approx(2 * 18 * w * depth * 0.64 * 1e-6, rel=1e-12)
    assert bracing.displacement_l(d, {"kind": "none"}) == 0
    # Per-panel thickness overrides move the inner faces as in horn-fem.
    d["structure"] = {"panels": {"left": {"thickness_mm": 25}}}
    assert bracing.interior_mm(d)[0] == w - 7
    # Drivers: the slot's own figure, else the Sd convention.
    d = preset("2 × RS180 vented")
    sd = d["drivers"][0]["driver"]["sd"]
    assert bracing.driver_displacement_l(d) == pytest.approx(2 * 0.005 * sd)
    d["drivers"][1]["displacement_l"] = 1.0
    assert bracing.driver_displacement_l(d) == pytest.approx(0.005 * sd + 1.0)


def test_apply_counts_the_volume_once():
    d = preset()
    b = {"kind": "ties_x", "count": 2, "section_mm": 30}
    out = bracing.apply(d, b)
    assert d == preset()  # input untouched
    want = bracing.driver_displacement_l(d) + bracing.displacement_l(d, b)
    assert out["box"]["displacement"] == pytest.approx(want, rel=1e-12)
    assert out["structure"]["braces"] == bracing.layout(b)["braces"] and out["structure"]["shelves"] == []
    # Net volume = inside − port − (drivers + braces): synced, so vb moved by exactly the displacement.
    bare = copy.deepcopy(d)
    bare["box"]["displacement"] = 0.0
    bare = geometry.enclosure_sync(bare)
    gross = 0.184 * 0.344 * 0.324 * 1000
    port = out["box"]["port"]
    port_l = 3.141592653589793 * (port["shape"]["diameter"] / 2) ** 2 * port["length"] * 1e-6
    assert out["box"]["vb"] == pytest.approx(gross - port_l - want, rel=1e-9)
    assert bare["box"]["vb"] > out["box"]["vb"]
    # Applying again (or to the braced result) does not count anything twice.
    again = bracing.apply(out, b)
    assert again["box"]["displacement"] == pytest.approx(want, rel=1e-12)
    assert again["box"]["vb"] == pytest.approx(out["box"]["vb"], rel=1e-12)
    # No braces: no structure written, drivers still subtracted.
    none = bracing.apply(d, {"kind": "ties_x", "count": 0})
    assert "structure" not in none
    assert none["box"]["displacement"] == pytest.approx(bracing.driver_displacement_l(d))
    # A design that had structure keeps its settings but loses the braces.
    out["structure"]["divisions"] = 8
    cleared = bracing.apply(out, None)
    assert cleared["structure"]["braces"] == [] and cleared["structure"]["divisions"] == 8


def test_analytic_tie_volume_matches_horn_fem():
    d = bracing.apply(preset(), {"kind": "ties_x", "count": 2, "section_mm": 30})
    m = vibroacoustics.structural_metric(d)
    assert m["brace_volume_l"] == pytest.approx(bracing.displacement_l(d, {"kind": "ties_x", "count": 2, "section_mm": 30}), rel=1e-9)
    d = bracing.apply(tall(), {"kind": "shelves_y", "count": 1})
    m = vibroacoustics.structural_metric(d)
    assert m["brace_volume_l"] == pytest.approx(bracing.displacement_l(d, {"kind": "shelves_y", "count": 1}), rel=0.1)


def test_metric_is_lower_braced_and_feeds_the_scorer():
    base = preset()
    t0 = time.perf_counter()
    unbraced = vibroacoustics.structural_metric(bracing.apply(base, None))
    seconds = time.perf_counter() - t0
    braced = vibroacoustics.structural_metric(bracing.apply(base, {"kind": "ties_x", "count": 2, "section_mm": 30}))
    shelved = vibroacoustics.structural_metric(bracing.apply(tall(), {"kind": "shelves_y", "count": 1}))
    tall_bare = vibroacoustics.structural_metric(bracing.apply(tall(), None))
    print(f"structural metric: unbraced {unbraced['panel_rad_rel_db']:.2f} dB, ties_x×2 {braced['panel_rad_rel_db']:.2f} dB, "
          f"tall {tall_bare['panel_rad_rel_db']:.2f} dB → shelves_y×1 {shelved['panel_rad_rel_db']:.2f} dB; one run {seconds:.2f} s (fem {unbraced['seconds']['fem']:.2f} s)")
    assert braced["panel_rad_rel_db"] < unbraced["panel_rad_rel_db"]
    # The ties quieten the side walls they join by well over 10 dB; the
    # baffle, driven by the basket reaction, dominates the sum and barely moves.
    for wall in ("left", "right"):
        assert braced["wall_rad_rel_db"][wall] < unbraced["wall_rad_rel_db"][wall] - 10.0
    assert unbraced["wall_rad_rel_db"]["front"] == max(unbraced["wall_rad_rel_db"].values())
    walls = sum(10 ** (x / 10) for x in braced["wall_rad_rel_db"].values())
    assert 10 * math.log10(walls) == pytest.approx(braced["panel_rad_rel_db"], abs=1e-9)
    # A windowed shelf solves; whether it helps depends on where its modes fall.
    assert math.isfinite(shelved["panel_rad_rel_db"]) and shelved["brace_mass_kg"] > 0
    assert unbraced["settings"] == vibroacoustics.SEARCH_STRUCTURE
    assert len(unbraced["frequencies_hz"]) == 24 and unbraced["band_hz"] == [100.0, 1000.0]
    # Every sweep point in 100–1000 Hz counts, including the 1000 Hz end point
    # that geomspace(60, 1000, 24) lands an ulp above 1000.
    in_band = [f for f in unbraced["frequencies_hz"] if 100.0 * (1 - 1e-9) <= f <= 1000.0 * (1 + 1e-9)]
    assert len(in_band) == 19 and unbraced["band_frequencies_hz"] == in_band
    assert unbraced["band_frequencies_hz"][-1] == pytest.approx(1000.0, rel=1e-12)
    assert seconds < 30.0
    lem = geometry.lem_solve(base)
    with_s = enclosure_score.score_lem(lem, design=base, structure=braced)
    without = enclosure_score.score_lem(lem, design=base)
    assert with_s["subscores"]["structure"] is not None and without["subscores"]["structure"] is None
    assert with_s["weights"]["structure"] == 10.0 and "structure" not in without["weights"]
    assert with_s["figures"]["panel_rad_rel_db"] == pytest.approx(braced["panel_rad_rel_db"])


def test_metric_closed_form_direct_power():
    """P_direct = p²·2πr²/(ρc) is the radiated power of the lumped monopole
    in half space: ρω²|U|²/(2πc)."""

    d = preset("Closed 10 L")
    d["sim"].update(f_lo=100.0, f_hi=1000.0, n=8, space="half")
    lem = geometry.lem_solve(d)
    for i, f in enumerate(lem["freqs"]):
        p = vibroacoustics.P_REF * 10 ** (lem["spl"][i] / 20)
        u2 = abs(complex(*lem["ud"][i]) + complex(*lem["up"][i])) ** 2
        w = 2 * math.pi * f
        r = d["sim"]["distance"]
        assert p**2 * 2 * math.pi * r * r / (vibroacoustics.RHO * vibroacoustics.C) == pytest.approx(vibroacoustics.RHO * w * w * u2 / (2 * math.pi * vibroacoustics.C), rel=1e-6)
