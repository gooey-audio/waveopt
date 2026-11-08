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


def test_two_slot_stack_has_two_cone_recesses():
    d = preset("Closed 10 L")
    d["cabinet"]["height"] = 420.0
    slot = d["drivers"][0]
    d["drivers"] = [{**slot, "y": 70.0}, {**slot, "y": -70.0}]
    d = geometry.enclosure_sync(d)
    assert geometry.enclosure_check(d) == []
    rads = cabinet.radiators(d)
    assert [r["role"] for r in rads] == ["cone", "cone"]
    assert [r["centre"][1] for r in rads] == [70.0, -70.0]
    b = cabinet.bem_mesh(d, "lf-quick")
    areas, _, _ = _areas(b)
    sd = slot["driver"]["sd"] * 100.0  # mm² per cone
    # Parametric cabinets keep one cone tag; it covers both recesses.
    assert areas[10] == pytest.approx(2 * sd, rel=0.03)
    cone = next(r for r in b["radiators"] if r["role"] == "cone")
    assert cone["count"] == 2 and cone["area_m2"] * 1e6 == pytest.approx(areas[10])
    assert b["mesh"]["symmetry"] == "x"
    # Each recess floor is about one Sd: split the cone faces by height.
    v = np.asarray(b["mesh"]["vertices"])
    f = np.asarray(b["mesh"]["triangles"])
    t = np.asarray(b["mesh"]["tags"])
    a = 0.5 * np.linalg.norm(np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]), axis=1) * 2.0
    yc = v[f].mean(axis=1)[:, 1]
    for upper in (True, False):
        sel = (t == 10) & ((yc > 0) == upper)
        assert a[sel].sum() == pytest.approx(sd, rel=0.03)


def test_bem_mesh_dispatch_through_geometry():
    d = preset("Closed 10 L")
    b = geometry.bem_mesh(d, "lf-quick")
    assert b["radiators"][0]["name"] == "cone" and b["depth"] == 0.0
