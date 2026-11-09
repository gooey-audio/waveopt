"""Cabinet BEM meshes: imprinted radiators, tags and the symmetry cut."""

import numpy as np
import pytest

pytest.importorskip("manifold3d")
pytest.importorskip("pymeshlab")

from waveopt_studio import cabinet, geometry  # noqa: E402


@pytest.fixture(autouse=True)
def _cache(tmp_path, monkeypatch):
    monkeypatch.setattr(cabinet, "CACHE_DIR", tmp_path)


def preset(name):
    return next(p for p in geometry.enclosure_presets() if p["name"] == name)


def _areas(b):
    v = np.asarray(b["mesh"]["vertices"])
    f = np.asarray(b["mesh"]["triangles"])
    t = np.asarray(b["mesh"]["tags"])
    a = 0.5 * np.linalg.norm(np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]), axis=1)
    k = 2.0 if b["mesh"]["symmetry"] == "x" else 1.0
    return {int(tag): k * a[t == tag].sum() for tag in np.unique(t)}, v, f


def test_imprinted_body_is_watertight_before_the_cut():
    import trimesh

    d = preset("Vented 20 L")
    body = cabinet._body(d)
    for r in cabinet.radiators(d):
        body = body - cabinet._cutter(r)
    m = body.to_mesh()
    t = trimesh.Trimesh(np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts))
    assert t.is_watertight and t.volume > 0


@pytest.mark.parametrize("name", ["Vented 20 L", "PR sub", "Closed 10 L"])
def test_tags_and_areas(name):
    d = preset(name)
    b = cabinet.bem_mesh(d, "lf-quick")
    areas, v, f = _areas(b)
    assert 3 in areas and 10 in areas
    sd = d["driver"]["sd"] * 100.0  # mm²
    assert areas[10] == pytest.approx(sd, rel=0.03)
    if d["box"]["type"] != "closed":
        assert 20 in areas
        if d["box"]["type"] == "vented":
            want = np.pi * (d["box"]["port"]["shape"]["diameter"] / 2) ** 2 * d["box"]["port"]["count"]
        else:
            want = d["box"]["pr"]["sp"] * 100.0 * d["box"]["pr"]["count"]
        assert areas[20] == pytest.approx(want, rel=0.03)
    assert b["mesh"]["symmetry"] == "x"
    # Nothing straddles the symmetry plane after the cut.
    assert (v[:, 0] >= 0).all()
    assert not (v[f][:, :, 0] == 0).all(axis=1).any()
    rad = {r["tag"]: r for r in b["radiators"]}
    assert rad[10]["area_m2"] * 1e6 == pytest.approx(areas[10])


def test_offset_driver_breaks_symmetry():
    d = preset("Closed 10 L")
    d["drivers"][0]["x"] = 20.0
    b = cabinet.bem_mesh(d, "lf-quick")
    assert b["mesh"]["symmetry"] == "off"


def two_slots(positions, width=200.0, height=420.0):
    d = preset("Closed 10 L")
    d["cabinet"]["width"], d["cabinet"]["height"] = width, height
    slot = d["drivers"][0]
    d["drivers"] = [{**slot, "x": x, "y": y} for x, y in positions]
    d = geometry.enclosure_sync(d)
    assert geometry.enclosure_check(d) == []
    return d, slot


def test_two_slot_stack_has_a_cone_tag_per_slot():
    d, slot = two_slots([(0.0, 70.0), (0.0, -70.0)])
    rads = cabinet.radiators(d)
    assert [(r["role"], r["slot"]) for r in rads] == [("cone", 0), ("cone", 1)]
    assert [r["centre"][1] for r in rads] == [70.0, -70.0]
    b = cabinet.bem_mesh(d, "lf-quick")
    areas, _, _ = _areas(b)
    sd = slot["driver"]["sd"] * 100.0  # mm² per cone
    # Each slot is driven on its own: tags 10 and 11, one recess each.
    assert areas[10] == pytest.approx(sd, rel=0.03) and areas[11] == pytest.approx(sd, rel=0.03)
    cones = [r for r in b["radiators"] if r["role"] == "cone"]
    assert [(r["tag"], r["name"], r["slot"], r["count"]) for r in cones] == [(10, "cone", 0, 1), (11, "cone2", 1, 1)]
    assert [r["centre_m"][1] for r in cones] == pytest.approx([0.07, -0.07])
    for r in cones:
        assert r["area_m2"] * 1e6 == pytest.approx(areas[r["tag"]])
    # Both cones sit on x = 0, so the half model still holds.
    assert b["mesh"]["symmetry"] == "x"


def test_side_by_side_slots_break_symmetry():
    d, slot = two_slots([(-80.0, 0.0), (80.0, 0.0)], width=420.0, height=320.0)
    b = cabinet.bem_mesh(d, "lf-quick")
    assert b["mesh"]["symmetry"] == "off"
    areas, _, _ = _areas(b)
    sd = slot["driver"]["sd"] * 100.0
    assert areas[10] == pytest.approx(sd, rel=0.03) and areas[11] == pytest.approx(sd, rel=0.03)
    assert [r["centre_m"][0] for r in b["radiators"] if r["role"] == "cone"] == pytest.approx([-0.08, 0.08])


def test_bem_mesh_dispatch_through_geometry():
    d = preset("Closed 10 L")
    b = geometry.bem_mesh(d, "lf-quick")
    assert b["radiators"][0]["name"] == "cone" and b["depth"] == 0.0
