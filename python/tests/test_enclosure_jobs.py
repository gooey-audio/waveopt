"""Enclosure jobs with a fake monopole backend: one solve per radiator
group (each driver slot's cones, the ports), radiation load and matrix,
lumped superposition and the radiation-only cache key."""

import copy
import json
import time
from pathlib import Path

import numpy as np
import pytest

from waveopt_studio import cabinet, enclosure_metrics, geometry, jobs
from waveopt_studio.beat.request import RHO, arc_points, tag_name
from waveopt_studio.jobs import TIERS, JobManager

FIXTURES = Path(__file__).parent / "fixtures" / "radiation_load"


class MonopoleBackend:
    """Each driven radiator is a point monopole at its centre in free space:
    p = jωρ U e^{−jkr} / (4π r), with the radiation resistance of a small
    pulsating sphere and its mass (Za ≈ ρ k² c/(4π) + jωρ/(4π a))."""

    name = "mono"
    family = "mono"
    label = "Monopole"
    kind = "local"

    def __init__(self):
        self.calls = []

    def status(self):
        return {"name": self.name, "label": self.label, "state": "ready", "message": "", "kind": "local"}

    def start(self, warm_mesh=None):
        pass

    def solve(self, bem, spec, on_result, cancel=None):
        self.calls.append(dict(spec.velocities))
        rads = {r["tag"]: r for r in bem["radiators"]}
        driven = [rads[t] for t in spec.velocities if t in rads]
        area = sum(r["area_m2"] for r in driven)
        centre = np.mean([r["centre_m"] for r in driven], axis=0)
        angles, hp, vp = arc_points(spec.distance_m, spec.step_deg)
        pts = np.vstack([hp, vp, np.asarray(spec.extra_points_m, float).reshape(-1, 3)])
        for f in spec.frequencies_hz:
            w = 2 * np.pi * f
            k = w / 343.0
            r = np.linalg.norm(pts - centre, axis=1)
            p = 1j * w * RHO * area * np.exp(-1j * k * r) / (4 * np.pi * r)
            a_eq = np.sqrt(area / np.pi)
            za = RHO * 343.0 * k * k / (4 * np.pi) + 1j * w * RHO / (4 * np.pi * a_eq)
            # Driven tags: F = Za U A. Rigid tags feel the driven group's
            # monopole pressure at their centre: F = p(centre) A.
            force = {}
            for t, rad in rads.items():
                if t in spec.velocities:
                    force[t] = za * area * rad["area_m2"]
                else:
                    d = np.linalg.norm(np.asarray(rad["centre_m"], float) - centre)
                    force[t] = monopole(f, d) * area * rad["area_m2"]
            n = len(angles)
            on_result({"freq": f, "h": p[:n], "v": p[n : 2 * n], "extra": p[2 * n :], "z": za * area * area, "force_by_tag": force, "impedance_by_tag": {t: force[t] for t in spec.velocities}, "elapsed_s": 0.0})
        return {"solved": len(spec.frequencies_hz), "elapsed_s": 0.01, "layout": {"angles_deg": angles.tolist(), "n_arc": len(angles)}}


def monopole(f, r):
    """Free-field transfer impedance jωρ e^{−jkr} / (4π r) (Pa per m³/s)."""
    w = 2 * np.pi * f
    return 1j * w * RHO * np.exp(-1j * w / 343.0 * r) / (4 * np.pi * r)


def fake_mesh(design, tier):
    """`cabinet.bem_mesh` without meshing: the radiators of the design,
    tagged and grouped as the real mesh does, with their nominal areas."""
    rads = cabinet.radiators(design)
    cabinet._assign_tags(rads, parametric=True)
    out = []
    for tag in sorted({r["tag"] for r in rads}):
        g = [r for r in rads if r["tag"] == tag]
        area = sum(np.pi * r["radius"] ** 2 if "radius" in r else r["width"] * r["height"] for r in g) * 1e-6
        centre = (np.mean([r["centre"] for r in g], axis=0) / 1000.0).tolist()
        rad = {"tag": tag, "name": tag_name(tag), "role": g[0]["role"], "area_m2": area, "centre_m": centre, "normal": g[0]["normal"], "count": len(g)}
        if g[0]["role"] == "cone":
            rad["slot"] = int(g[0].get("slot", 0))
        out.append(rad)
    edges = {str(r["tag"]): 8.0 for r in out} | {"3": 20.0}
    return {"units": "mm", "depth": 0.0, "throat_radius": 60.0, "sizing": {}, "radiators": out,
            "summary": {"triangles": 10, "symmetry": "x", "max_edge_mm_by_tag": edges},
            "mesh": {"symmetry": "x", "vertices": [], "triangles": [], "tags": []}}


def wait(job, timeout=60):
    t0 = time.time()
    while job.state not in ("done", "error", "cancelled"):
        assert time.time() - t0 < timeout
        time.sleep(0.05)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(geometry, "bem_mesh", fake_mesh)
    be = MonopoleBackend()
    return be, JobManager({"mono": be}, cache_dir=tmp_path)


def preset(name):
    return next(p for p in geometry.enclosure_presets() if p["name"] == name)


def vented():
    return preset("Vented 20 L")


def two_woofers():
    return preset("2 × RS180 vented")


def test_two_solves_and_events(setup):
    be, mgr = setup
    job = mgr.submit(vented(), "lf-quick", "mono")
    wait(job)
    assert job.state == "done", job.error
    n = len(TIERS["lf-quick"]["freqs"])
    freq_events = [e for e in job.events if e["type"] == "freq"]
    assert len(freq_events) == 2 * n
    assert {e["stage"] for e in freq_events} == {"cone0", "port"}
    assert be.calls == [{10: 1.0}, {20: 1.0}]
    a = job.analysis
    load = a["load"]
    assert set(load["za"]) == {"cone", "port", "cone_port"} and len(load["frequencies"]) == n
    assert "matrix" not in load and load["reciprocity_max_rel"] < 1e-9
    # A free monopole has no baffle: BEM equals the lumped model in 4π, so
    # the step relative to the 2π lumped curve is −6 dB. Below Fb the cone
    # and the port (two monopoles 0.17 m apart) nearly cancel, and their
    # separation moves the step by up to 0.7 dB at 20 Hz.
    step = np.array([s for s in a["lem"]["baffle_step_db"] if s is not None])
    assert np.all(np.abs(step + 6.02) < 0.7), step.min()
    assert np.all(np.abs(step[step.size // 4 :] + 6.02) < 0.45)
    assert abs(a["baffle_step_db"]) < 0.6
    # Zero DI, except where the separated cone and port nearly cancel (20 Hz).
    di = np.abs(np.array(a["di"]["di"]))
    assert a["polar"]["h_db"] and di.max() < 1.0 and di[2:].max() < 0.25


def test_tier_kind_must_match(setup):
    _, mgr = setup
    with pytest.raises(ValueError):
        mgr.submit(vented(), "quick", "mono")
    with pytest.raises(ValueError):
        mgr.submit(geometry.presets()[0], "lf-quick", "mono")


def test_cache_hit_on_resubmit_and_box_edits(setup):
    be, mgr = setup
    d = vented()
    wait(mgr.submit(d, "lf-quick", "mono"))
    again = mgr.submit(d, "lf-quick", "mono")
    wait(again)
    assert again.cached and len(be.calls) == 2
    # Box tuning does not change the radiation: same cache, new lumped result.
    d2 = copy.deepcopy(d)
    d2["box"]["fb"] = 33.0
    j3 = mgr.submit(d2, "lf-quick", "mono")
    wait(j3)
    assert j3.cached and j3.analysis["lem"]["derived"]["fb"] == pytest.approx(33.0)
    # Moving the driver does.
    d3 = copy.deepcopy(d)
    d3["drivers"][0]["y"] += 10
    j4 = mgr.submit(d3, "lf-quick", "mono")
    wait(j4)
    assert not j4.cached and len(be.calls) == 4


def _close(a, b, rel=1e-9):
    """Nested lists of numbers (or None) equal to `rel`."""
    if isinstance(a, list):
        assert isinstance(b, list) and len(a) == len(b)
        for x, y in zip(a, b):
            _close(x, y, rel)
    elif a is None or b is None:
        assert a is None and b is None
    else:
        assert a == pytest.approx(b, rel=rel, abs=1e-12)


@pytest.mark.parametrize("name", ["Vented 20 L", "Closed 10 L"])
def test_single_driver_load_matches_the_fixture_saved_before_m3(setup, name):
    """The single-driver load, BEM SPL and polars are the ones the job wrote
    before driver slots got separate solves (saved with the same backend)."""
    _, mgr = setup
    want = json.loads((FIXTURES / f"{name.lower().replace(' ', '_')}_monopole.json").read_text())
    job = mgr.submit(preset(name), "lf-quick", "mono")
    wait(job)
    assert job.state == "done", job.error
    load = job.analysis["load"]
    assert set(load) == set(want["load"]) | {"reciprocity_max_rel"}
    assert set(load["za"]) == set(want["load"]["za"]) and set(load["h_axis"]) == set(want["load"]["h_axis"])
    for key in ("frequencies", "distance_m"):
        assert load[key] == want["load"][key]
    for part in ("za", "h_axis"):
        for k, v in want["load"][part].items():
            _close(load[part][k], v)
    _close(job.analysis["lem"]["spl_bem"], want["spl_bem"])
    for k in ("h_db", "v_db"):
        _close(job.analysis["polar"][k], want["polar"][k])
    assert not any("driven together" in n for n in job.analysis["notes_bad"])


def test_two_cone_load_has_the_full_matrix(setup):
    be, mgr = setup
    d = two_woofers()
    job = mgr.submit(d, "lf-quick", "mono")
    wait(job)
    assert job.state == "done", job.error
    # One solve per driver slot, then the ports.
    assert be.calls == [{10: 1.0}, {11: 1.0}, {20: 1.0}]
    n = len(TIERS["lf-quick"]["freqs"])
    assert {e["stage"] for e in job.events if e["type"] == "freq"} == {"cone0", "cone1", "port"}
    load = job.analysis["load"]
    m = load["matrix"]
    assert m["names"] == ["cone0", "cone1", "port"]
    assert len(m["za"]) == 3 and all(len(row) == 3 and all(len(z) == n for z in row) for row in m["za"])
    assert len(m["h_axis"]) == 3 and all(len(h) == n for h in m["h_axis"])
    rads = {r["name"]: r for r in job.analysis["radiators"]}
    assert [rads["cone"]["slot"], rads["cone2"]["slot"]] == [0, 1]
    centre = {"cone0": rads["cone"]["centre_m"], "cone1": rads["cone2"]["centre_m"], "port": rads["port"]["centre_m"]}
    za = np.asarray(m["za"])
    za = za[..., 0] + 1j * za[..., 1]
    freqs = np.asarray(load["frequencies"])
    for i, a in enumerate(m["names"]):
        for j, b in enumerate(m["names"]):
            if i == j:
                continue
            # Mutual terms are the free-field transfer between the centres.
            r = np.linalg.norm(np.subtract(centre[a], centre[b]))
            np.testing.assert_allclose(za[i, j], monopole(freqs, r), rtol=1e-6)
    assert load["reciprocity_max_rel"] < 1e-9
    # Row i of the on-axis transfers is group i's monopole at the listening
    # point on slot 0's axis; the grouped cone transfer is their area mean.
    axis = np.asarray(jobs._axis_point(job.analysis["radiators"], load["distance_m"]))
    h = np.asarray(m["h_axis"])
    h = h[..., 0] + 1j * h[..., 1]
    for i, a in enumerate(m["names"]):
        np.testing.assert_allclose(h[i], monopole(freqs, np.linalg.norm(axis - centre[a])), rtol=1e-9)
    assert not np.allclose(h[0], h[1], rtol=1e-3)  # the rows are told apart
    area = [rads["cone"]["area_m2"], rads["cone2"]["area_m2"]]
    hc = np.asarray(load["h_axis"]["cone"])
    np.testing.assert_allclose(hc[:, 0] + 1j * hc[:, 1], (area[0] * h[0] + area[1] * h[1]) / sum(area), rtol=1e-9)
    hp = np.asarray(load["h_axis"]["port"])
    np.testing.assert_allclose(hp[:, 0] + 1j * hp[:, 1], h[2], rtol=1e-12)
    # The grouped terms are the load of both cones moving together:
    # (Zs + Zm)/2 for two identical cones.
    cone = np.asarray(load["za"]["cone"])
    np.testing.assert_allclose(cone[:, 0] + 1j * cone[:, 1], 0.25 * (za[0, 0] + za[1, 1] + za[0, 1] + za[1, 0]), rtol=1e-9)
    cp = np.asarray(load["za"]["cone_port"])
    np.testing.assert_allclose(cp[:, 0] + 1j * cp[:, 1], 0.25 * (za[0, 2] + za[1, 2] + za[2, 0] + za[2, 1]), rtol=1e-9)
    # Slot cones are separately driven: no "driven together" note.
    assert not any("driven together" in n for n in job.analysis["notes_bad"])
    lem = job.analysis["lem"]
    assert len(lem["drivers"]) == 2


def test_two_cone_superposition_uses_each_slots_volume_velocity(setup, monkeypatch):
    """The orbits are Σ_k U_k h_k / A_k + U_p h_p / A_p: with monopole
    transfers, each slot's lumped volume velocity at its own centre."""
    _, mgr = setup
    seen = {}
    real = enclosure_metrics.analyze

    def spy(lem, freqs, angles, ph, pv, space="half", **kw):
        seen.update(freqs=freqs, angles=angles, ph=ph)
        return real(lem, freqs, angles, ph, pv, space, **kw)

    monkeypatch.setattr(enclosure_metrics, "analyze", spy)
    d = two_woofers()
    d["drivers"][1]["polarity"] = "inverted"  # the slots differ in sign
    job = mgr.submit(d, "lf-quick", "mono")
    wait(job)
    assert job.state == "done", job.error
    freqs = seen["freqs"]
    grid = {**d, "sim": {**d["sim"], "f_lo": float(freqs[0]), "f_hi": float(freqs[-1]), "n": len(freqs)}}
    at = geometry.lem_solve(grid)
    dec = lambda a: np.asarray(a)[:, 0] + 1j * np.asarray(a)[:, 1]
    rads = {r["name"]: r for r in job.analysis["radiators"]}
    angles, hp, _ = arc_points(1.0, TIERS["lf-quick"]["step"])
    want = 0
    for name, u in (("cone", dec(at["drivers"][0]["ud"])), ("cone2", dec(at["drivers"][1]["ud"])), ("port", dec(at["up"]))):
        r = np.linalg.norm(hp - np.asarray(rads[name]["centre_m"]), axis=1)
        want = want + u[:, None] * monopole(freqs[:, None], r[None, :])
    np.testing.assert_allclose(seen["ph"], want, rtol=1e-6)
    # The legacy `ud` is still the sum over the slots.
    assert np.abs(dec(at["drivers"][0]["ud"]) + dec(at["drivers"][1]["ud"]) - dec(at["ud"])).max() < 1e-9 * np.abs(dec(at["drivers"][0]["ud"])).max()


def test_two_cone_cache_key_follows_slot_geometry_not_driver_electrics(setup):
    be, mgr = setup
    d = two_woofers()
    wait(mgr.submit(d, "lf-quick", "mono"))
    assert len(be.calls) == 3
    d2 = copy.deepcopy(d)
    d2["drivers"][1]["driver"]["le"] = 2.5
    j2 = mgr.submit(d2, "lf-quick", "mono")
    wait(j2)
    assert j2.cached and len(be.calls) == 3
    d3 = copy.deepcopy(d)
    d3["drivers"][1]["y"] -= 20.0
    j3 = mgr.submit(d3, "lf-quick", "mono")
    wait(j3)
    assert j3.state == "done", j3.error
    assert not j3.cached and len(be.calls) == 6


def test_single_driver_cache_keys_are_unchanged_by_slot_tags():
    """Single-driver designs keep their cabinet-mesh key: the slot of a
    lone cone is not part of it."""
    d = vented()
    assert all("slot" not in r for r in cabinet.radiators_key(d))
    assert [r["slot"] for r in cabinet.radiators_key(two_woofers()) if r["role"] == "cone"] == [0, 1]
    assert jobs.radiation_key(d)["radiators"] == cabinet.radiators_key(d)


#: Cabinet-mesh cache keys of the single-driver presets before driver slots
#: got their own cone tags (enclosure search M3).
CABINET_KEYS = {"Vented 20 L": "8e0c0137c69c3224", "Closed 10 L": "b4e60c082e33a138", "PR sub": "aa1df327279cd560", "Infinite baffle": "1536554bc98c170d"}


def test_single_driver_cabinet_mesh_keys_did_not_move():
    for name, key in CABINET_KEYS.items():
        assert cabinet._cache_key(preset(name), "lf-quick") == key, name
    # The two-slot preset gets a new key: its cones are tagged per slot now.
    assert cabinet._cache_key(two_woofers(), "lf-quick") != "08e2becc92bf3130"


def test_lf_screen_tier():
    t = TIERS["lf-screen"]
    assert t["kind"] == "enclosure" and t["step"] == 10.0 and t["mesh"] in cabinet.TIER_EDGE
    assert len(t["freqs"]) == 16 and t["freqs"][0] == pytest.approx(20.0) and t["freqs"][-1] == pytest.approx(1500.0)


def test_radiator_groups_follow_slots():
    rads = [
        {"tag": 10, "role": "cone", "area_m2": 0.01, "slot": 0},
        {"tag": 11, "role": "cone", "area_m2": 0.02, "slot": 1},
        {"tag": 12, "role": "cone", "area_m2": 0.03, "slot": 0},
        {"tag": 20, "role": "port", "area_m2": 0.004},
        {"tag": 21, "role": "port", "area_m2": 0.001},
    ]
    g = jobs._radiator_groups(rads)
    assert list(g) == ["cone0", "cone1", "port"]
    assert g["cone0"] == {"tags": [10, 12], "area": pytest.approx(0.04)}
    assert g["port"]["tags"] == [20, 21]
    # A mesh written before slots: every cone is slot 0.
    assert list(jobs._radiator_groups([{"tag": 10, "role": "cone", "area_m2": 0.01}])) == ["cone0"]
    # The axis point stays on slot 0's cone.
    rads = [{"tag": 10, "role": "cone", "slot": 1, "centre_m": [0, 0.2, 0], "normal": [0, 0, 1]}, {"tag": 11, "role": "cone", "slot": 0, "centre_m": [0, -0.1, 0], "normal": [0, 0, 1]}]
    assert jobs._axis_point(rads, 2.0) == pytest.approx([0, -0.1, 2.0])


def test_matrix_needs_per_radiator_forces():
    """Backends without force_by_tag (BEAT) give only self terms: fine for
    one cone, an error for several driver slots."""
    row = lambda name, f: {"freq": f, "area": 0.01, "h_axis": 1j, "za": {name: 1 + 1j}}
    single = jobs._radiation_load({"cone0": [row("cone0", 100.0)], "port": [row("port", 100.0)]}, 1.0)
    assert set(single["za"]) == {"cone", "port"} and single["reciprocity_max_rel"] is None
    with pytest.raises(ValueError, match="horn-bem"):
        jobs._radiation_load({"cone0": [row("cone0", 100.0)], "cone1": [row("cone1", 100.0)]}, 1.0)


def test_radiation_load_weights_unequal_cones_and_measures_reciprocity():
    """Known answers for the grouped terms with cones of different areas
    and a mutual term that breaks reciprocity by a set amount."""
    a0, a1, ap = 0.02, 0.005, 0.003
    zs0, zs1, zp = 3 + 40j, 5 + 90j, 2 + 120j
    z01, z10 = 1 + 10j, 1.1 + 10j  # |Δ| = 0.1, larger |z10|
    z0p, zp0, z1p, zp1 = 0.5 + 4j, 0.5 + 4j, 0.2 + 3j, 0.2 + 3j
    h0, h1, hp = 2 + 1j, -1 + 3j, 0.5 - 2j
    za = {"cone0": {"cone0": zs0, "cone1": z10, "port": zp0},
          "cone1": {"cone0": z01, "cone1": zs1, "port": zp1},
          "port": {"cone0": z0p, "cone1": z1p, "port": zp}}
    area = {"cone0": a0, "cone1": a1, "port": ap}
    hx = {"cone0": h0, "cone1": h1, "port": hp}
    # Stage j holds za[i] = Za_ij (pressure on i per unit volume velocity of j).
    stage = lambda j: [{"freq": 100.0, "area": area[j], "h_axis": hx[j], "za": za[j]}]
    load = jobs._radiation_load({"port": stage("port"), "cone1": stage("cone1"), "cone0": stage("cone0")}, 2.0)
    c = lambda v: complex(*v[0])
    m = load["matrix"]
    assert m["names"] == ["cone0", "cone1", "port"]
    assert [c(row) for row in m["h_axis"]] == [h0, h1, hp]
    assert [[c(z) for z in row] for row in m["za"]] == [[zs0, z01, z0p], [z10, zs1, z1p], [zp0, zp1, zp]]
    a = a0 + a1
    assert c(load["h_axis"]["cone"]) == pytest.approx((a0 * h0 + a1 * h1) / a, rel=1e-12)
    assert c(load["h_axis"]["port"]) == hp
    want = (a0 * a0 * zs0 + a0 * a1 * (z01 + z10) + a1 * a1 * zs1) / a**2
    assert c(load["za"]["cone"]) == pytest.approx(want, rel=1e-12)
    assert c(load["za"]["port"]) == zp
    assert c(load["za"]["cone_port"]) == pytest.approx(0.5 * (a0 * (z0p + zp0) + a1 * (z1p + zp1)) / a, rel=1e-12)
    assert load["reciprocity_max_rel"] == pytest.approx(abs(z01 - z10) / abs(z10), rel=1e-12)


def upload_design(cones, n_slots=1):
    d = copy.deepcopy(vented())
    d["drivers"] = [copy.deepcopy(d["drivers"][0]) for _ in range(n_slots)]
    d["cabinet"] |= {"source": "upload", "upload": "0123456789abcdef", "radiators": [
        {"role": "cone", "centre_mm": [x, y, 0.0], "normal": [0, 0, 1], "diameter_mm": 130.0, **({} if k is None else {"driver_index": k})}
        for x, y, k in cones
    ] + [{"role": "port", "centre_mm": [0.0, -150.0, 0.0], "normal": [0, 0, 1], "diameter_mm": 50.0}]}
    return d


def test_upload_driver_index_picks_the_slot():
    d = upload_design([(-60.0, 0.0, None), (60.0, 0.0, 0)])
    rads = cabinet.radiators(d)
    assert [r.get("slot") for r in rads] == [0, 0, None]
    cabinet._assign_tags(rads, parametric=False)
    assert [r["tag"] for r in rads] == [10, 11, 20]
    # A mirrored pair on one slot keeps the symmetry; on two slots it cannot.
    assert cabinet._symmetric(rads)
    d2 = upload_design([(-60.0, 0.0, 0), (60.0, 0.0, 1)], n_slots=2)
    rads2 = cabinet.radiators(d2)
    assert [r.get("slot") for r in rads2] == [0, 1, None]
    assert not cabinet._symmetric(rads2)
    g = jobs._radiator_groups([{"tag": 10 + i, "role": "cone", "area_m2": 0.01, "slot": r["slot"]} for i, r in enumerate(rads2[:2])])
    assert list(g) == ["cone0", "cone1"]
    for bad in (2, -1, 0.5, "0", True):
        with pytest.raises(ValueError, match="driver_index"):
            cabinet.radiators(upload_design([(0.0, 0.0, bad)], n_slots=2))


def test_upload_cones_on_one_slot_keep_the_driven_together_note(setup):
    _, mgr = setup
    job = mgr.submit(upload_design([(-60.0, 0.0, 0), (60.0, 0.0, 0)]), "lf-quick", "mono")
    wait(job)
    assert job.state == "done", job.error
    assert [r["count"] for r in job.analysis["radiators"] if r["role"] == "cone"] == [2]
    assert any("driven together as one driver" in n for n in job.analysis["notes_bad"])
