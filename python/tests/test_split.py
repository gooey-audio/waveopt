import numpy as np

from waveopt_studio import export, geometry, split


def _vortex():
    d = next(p for p in geometry.presets() if p["name"].startswith("Vortex"))
    d["print"]["driver"]["angle_deg"] = 45  # keep the inserts off the seams
    return d


def test_print_kit_parts_and_dowels():
    parts, kit = split.print_kit(_vortex())
    assert set(parts) == {"full", "half-R", "half-L", "quarter-1", "quarter-2", "quarter-3", "quarter-4"}
    for name, rep in kit["parts"].items():
        assert rep["valid"], name
        assert rep["volume_cm3"] > 0, name
    pins = kit["pins"]
    assert {p["seam"] for p in pins} == {"x", "y"}
    full = parts["full"]
    quarters = [parts[f"quarter-{i}"] for i in range(1, 5)]
    pin_vol = 0.0
    for p in pins:
        u, v, _ = split._FRAMES[p["seam"]] @ np.asarray(p["center"])
        cyl = split._pin(p["seam"], u, v, p["diameter"], p["depth_each_side"])
        # Each socket lies wholly in the body and is cut from every mating part.
        assert (cyl ^ full).volume() > 0.98 * cyl.volume()
        assert all((cyl ^ q).volume() < 1e-3 for q in quarters)
        pin_vol += cyl.volume()
    total = sum(q.volume() for q in quarters)
    assert abs(full.volume() - total - pin_vol) < 1e-3 * full.volume()
    # Halves only carry the x-seam sockets.
    halves = parts["half-R"].volume() + parts["half-L"].volume()
    x_vol = sum(
        split._pin("x", *(split._FRAMES["x"] @ np.asarray(p["center"]))[:2], p["diameter"], p["depth_each_side"]).volume()
        for p in pins
        if p["seam"] == "x"
    )
    assert abs(full.volume() - halves - x_vol) < 1e-3 * full.volume()


def _c4_design():
    # Square superellipse, 4 twisted creases, 16 flutes, holes and inserts by quarter turns.
    return {
        "rim": {"shape": "superellipse", "width": 200, "height": 200, "exponent": 8},
        "depth": 70,
        "profile": {"coverage_mode": "auto", "guide_fraction": 0.9, "os_k": 0.3, "term_s": 0.4, "term_s_hv": 0.0, "term_n": 4.7},
        "creases": [{"kind": "signed", "harmonic": 4, "amplitude_deg": -3, "sharpness": 5, "phase_deg": 20}],
        "crease_twist_deg": 45,
        "flutes": {"count": 16, "depth": 2, "sharpness": 2, "start": 0, "end": 0.9},
        "faceplate": {"hole_count": 8},
        "print": {"wall": 10, "driver": {"bolt_count": 4, "bolt_circle": 76, "angle_deg": 45}},
    }


def test_c4_kit_has_identical_quadrants():
    parts, kit = split.print_kit(_c4_design(), pin_diameter=6, pin_depth=10, c4=True)
    pins = kit["pins"]
    assert len(pins) % 4 == 0 and {p["seam"] for p in pins} == {"x", "y"}
    # Every pin has a partner a quarter turn on.
    centers = np.array([p["center"] for p in pins])
    turned = centers @ split._rot_z(1).T
    assert all(np.min(np.linalg.norm(centers - c, axis=1)) < 1e-6 for c in turned)
    # Residuals come from the meshes' facets only; a non-C4 body is far off.
    assert max(kit["quadrant_mismatch"]) < 0.02
    assert kit["seam_mismatch"] < 0.02
    d = _c4_design()
    d["rim"]["height"] = 170
    solid, _ = export.build_solid(d)
    assert split.seam_mismatch(solid) > 0.1
