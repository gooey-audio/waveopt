import numpy as np

from waveopt_studio import geometry, split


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
