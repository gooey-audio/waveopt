import copy
import itertools

import numpy as np
import pytest

from waveopt_studio import export, geometry, split


def _preset(prefix: str, **seam):
    d = copy.deepcopy(next(p for p in geometry.presets() if p["name"].startswith(prefix)))
    d["print"]["driver"]["angle_deg"] = 45  # keep the inserts off the seams
    if seam:
        d["print"]["seam"] = {**d["print"].get("seam", {}), **seam}
    return d


def _vortex(**seam):
    return _preset("Vortex", **seam)


def _socket_volume(p: dict) -> float:
    u, v = split._seam_uv(p["seam"], p["center"])
    return split._pin(p["seam"], u, v, p["diameter"] + 2 * p["fit"], p["depth_each_side"]).volume()


def test_seam_settings_default_missing_fields():
    assert split.seam_settings({}) == split.SEAM_DEFAULTS
    s = split.seam_settings({"print": {"seam": {"key": "rail", "fit": 0.4}}}, pin_diameter=6, pin_depth=None)
    assert (s["key"], s["fit"], s["pin_diameter"], s["pin_depth"], s["rail_width"]) == ("rail", 0.4, 6, 8.0, 6.0)
    with pytest.raises(ValueError):
        split.seam_settings({"print": {"seam": {"key": "glue"}}})


def test_print_kit_parts_and_dowels():
    parts, kit = split.print_kit(_vortex(key="dowels"))
    assert set(parts) == {"full", "half-R", "half-L", "quarter-1", "quarter-2", "quarter-3", "quarter-4"}
    for name, rep in kit["parts"].items():
        assert rep["valid"], name
        assert rep["volume_cm3"] > 0, name
    assert kit["seam"]["key"] == "dowels" and kit["rails"] == []
    pins = kit["pins"]
    assert {p["seam"] for p in pins} == {"x", "y"}
    assert all(p["diameter"] == 4.0 and p["fit"] == 0.25 for p in pins)
    full = parts["full"]
    quarters = [parts[f"quarter-{i}"] for i in range(1, 5)]
    pin_vol = 0.0
    for p in pins:
        u, v = split._seam_uv(p["seam"], p["center"])
        cyl = split._pin(p["seam"], u, v, p["diameter"] + 2 * p["fit"], p["depth_each_side"])
        # Each socket (pin + fit) lies wholly in the body and is cut from every mating part.
        assert (cyl ^ full).volume() > 0.98 * cyl.volume()
        assert all((cyl ^ q).volume() < 1e-3 for q in quarters)
        pin_vol += cyl.volume()
    total = sum(q.volume() for q in quarters)
    assert abs(full.volume() - total - pin_vol) < 1e-3 * full.volume()
    # Halves only carry the x-seam sockets.
    halves = parts["half-R"].volume() + parts["half-L"].volume()
    x_vol = sum(_socket_volume(p) for p in pins if p["seam"] == "x")
    assert abs(full.volume() - halves - x_vol) < 1e-3 * full.volume()


def _probes(kit: dict) -> list[tuple[str, object]]:
    """A small solid 1-2 mm past the seam on the female side of every key:
    a peg or tongue of the male part fills it, the female part has a void."""
    import manifold3d as m3d

    out = []
    for p in kit["pins"]:
        u, v = split._seam_uv(p["seam"], p["center"])
        probe = m3d.Manifold.cylinder(1.0, 0.25 * p["diameter"], 0.25 * p["diameter"], 16).translate((u, v, 1.0))
        out.append((p["seam"], split._to_world(p["seam"], probe, p["male"])))
    for r in kit["rails"]:
        u, v = split._seam_uv(r["seam"], r["points"][len(r["points"]) // 2])
        probe = m3d.Manifold.cylinder(1.0, 0.25 * r["width"], 0.25 * r["width"], 16).translate((u, v, 1.0))
        out.append((r["seam"], split._to_world(r["seam"], probe, r["male"])))
    return out


def _keys_per_part(parts: dict, kit: dict, names: list[str]) -> dict[str, list[int]]:
    """[pegs, sockets] per part from the probes; asserts each key crosses its
    seam from exactly one part into a void of the part beyond."""
    count = {n: [0, 0] for n in names}
    for seam, probe in _probes(kit):
        vol = probe.volume()
        owner = [n for n in names if (parts[n] ^ probe).volume() > 0.95 * vol]
        assert len(owner) == 1, (seam, owner)
        assert all((parts[n] ^ probe).volume() < 1e-6 for n in names if n != owner[0])
        # The probe lies in the female part's space, across the owner's seam face.
        lo = np.asarray(probe.bounding_box()[:3])
        hi = np.asarray(probe.bounding_box()[3:])
        female = _name(split._piece(0.5 * (lo + hi), len(names)), names)
        assert female != owner[0]
        count[owner[0]][0] += 1
        count[female][1] += 1
    return count


def _name(short: str, names: list[str]) -> str:
    if len(names) == 2:
        return f"half-{short}"
    return f"quarter-{ {'RT': 1, 'LT': 2, 'LB': 3, 'RB': 4}[short] }"


def _assert_no_interference(parts: dict, names: list[str]):
    for a, b in itertools.combinations(names, 2):
        assert (parts[a] ^ parts[b]).volume() < 1e-2, (a, b)


QUARTERS = [f"quarter-{i}" for i in range(1, 5)]


def test_pegs_cross_every_seam_into_sockets():
    parts, kit = split.print_kit(_vortex())  # the default key is pegs
    assert kit["seam"] == {"key": "pegs", "count": len(kit["pins"]), "diameter": 4.0, "depth_each_side": 8.0, "fit": 0.25}
    pins = kit["pins"]
    assert pins and all(p["male"] == 1 for p in pins)
    for name in ("half-R", "half-L", *QUARTERS):
        assert len(parts[name].decompose()) == 1, name  # pegs are fused on
    _assert_no_interference(parts, QUARTERS)
    _assert_no_interference(parts, ["half-R", "half-L"])
    counts = _keys_per_part(parts, kit, QUARTERS)
    assert sum(c[0] for c in counts.values()) == sum(c[1] for c in counts.values()) == len(pins)
    # Mating faces pair up: every peg on one side of a half-seam has a socket opposite.
    for seam in "xy":
        for side in (1, -1):
            n = [p for p in pins if p["seam"] == seam and np.sign(split._seam_uv(seam, p["center"])[0]) == side]
            assert len(n) > 0, (seam, side)
    # The male half (+x, the x seam's +w side) gains the pegs, the female half loses the sockets.
    plain = dict(split.split(parts["full"], 2))
    assert parts["half-R"].volume() > plain["half-R"].volume()
    assert parts["half-L"].volume() < plain["half-L"].volume()
    total = sum(parts[n].volume() for n in QUARTERS)
    socket = sum(np.pi * (0.5 * p["diameter"] + p["fit"]) ** 2 * p["depth_each_side"] for p in pins)
    assert total < parts["full"].volume() < total + socket


def test_rail_on_tritonia():
    parts, kit = split.print_kit(_preset("Tritonia-like", key="rail"))
    assert kit["seam"]["key"] == "rail"
    assert len(kit["rails"]) > 0
    assert all(r["length_mm"] >= 3 * r["width"] for r in kit["rails"])
    for name in ("half-R", "half-L", *QUARTERS):
        assert kit["parts"][name]["valid"], name
        assert len(parts[name].decompose()) == 1, name
    _assert_no_interference(parts, QUARTERS)
    counts = _keys_per_part(parts, kit, QUARTERS)
    assert sum(c[0] for c in counts.values()) == len(kit["rails"]) + len(kit["pins"])


def test_rail_falls_back_to_pegs_with_a_note():
    # A rail wider than any section can hold.
    parts, kit = split.print_kit(_vortex(key="rail", rail_width=12, rail_depth=8))
    assert kit["rails"] == [] and kit["pins"]
    assert len(kit["seam"]["notes"]) == 4 and all("pegs instead" in n for n in kit["seam"]["notes"])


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


def _assert_c4_kit(parts: dict, kit: dict):
    keys = kit["pins"] + kit["rails"]
    assert keys and len(keys) % 4 == 0 and {k["seam"] for k in keys} == {"x", "y"}
    # Every key has a partner a quarter turn on, with the male side turned with it.
    def anchor(k):
        return np.asarray(k["center"] if "center" in k else k["points"][0])

    for k in keys:
        turned = split._rot_z(1) @ anchor(k)
        mate = [q for q in keys if np.linalg.norm(anchor(q) - turned) < 1e-6]
        assert len(mate) == 1
        w_turned = split._rot_z(1) @ split._FRAMES[k["seam"]][2]
        assert mate[0]["male"] * split._FRAMES[mate[0]["seam"]][2] @ w_turned == pytest.approx(k["male"])
    # Residuals come from the meshes' facets only.
    assert max(kit["quadrant_mismatch"]) < 0.02
    assert kit["seam_mismatch"] < 0.02
    _assert_no_interference(parts, QUARTERS)
    counts = _keys_per_part(parts, kit, QUARTERS)
    # Pegs on one face, sockets on the other: the same count on every quarter.
    assert all(c == [len(keys) // 4, len(keys) // 4] for c in counts.values()), counts


def test_c4_kit_has_identical_quadrants():
    parts, kit = split.print_kit(_c4_design(), pin_diameter=6, pin_depth=10, c4=True)
    assert kit["seam"]["key"] == "pegs" and kit["seam"]["diameter"] == 6
    assert all(p["diameter"] == 6 and p["depth_each_side"] == 10 for p in kit["pins"])
    _assert_c4_kit(parts, kit)
    d = _c4_design()
    d["rim"]["height"] = 170
    solid, _ = export.build_solid(d)
    assert split.seam_mismatch(solid) > 0.1


def test_c4_kit_with_rails_has_identical_quadrants():
    parts, kit = split.print_kit(_c4_design(), key="rail", c4=True)
    assert len(kit["rails"]) == 4 and not kit["pins"]
    _assert_c4_kit(parts, kit)


def test_export_parts_reports_the_key():
    for key in split.SEAM_KEYS:
        data, rep = split.export_parts(_preset("Tritonia-like", key=key), 4)
        assert rep["pins"]["key"] == key and rep["split"] == 4
        assert rep["pins"]["fit"] == 0.25
        assert (rep["rails"] > 0) == (key == "rail")
        assert (rep["pins"]["count"] > 0) == (key != "rail")
        assert len(rep["parts"]) == 4 and all(p["valid"] for p in rep["parts"].values())


def test_rolled_lip_splits_into_valid_parts():
    for n in (2, 4):
        data, rep = split.export_parts(_preset("Free-standing round"), n)
        assert len(rep["parts"]) == n and all(p["valid"] for p in rep["parts"].values())
