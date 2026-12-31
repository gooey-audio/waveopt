"""Marking the driven surface of an imported mesh: holes, surfaces, meshing."""

import json

import numpy as np
import pytest

m3d = pytest.importorskip("manifold3d")
pytest.importorskip("pymeshlab")
trimesh = pytest.importorskip("trimesh")

from fastapi.testclient import TestClient  # noqa: E402

from waveopt_studio import case, imports, references, rust_bem, sources  # noqa: E402
from waveopt_studio.beat.request import RHO, SolveSpec  # noqa: E402
from waveopt_studio.config import horn_bem  # noqa: E402
from waveopt_studio.msh import LabelledMesh  # noqa: E402
from waveopt_studio.server import create_app  # noqa: E402

R0, R1, LENGTH = 12.7, 60.0, 70.0


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(imports, "IMPORT_DIR", tmp_path / "imports")
    monkeypatch.setattr(references, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(references, "_catalog", {})  # no shared catalog
    monkeypatch.setattr(references, "_catalog_at", float("inf"))
    return tmp_path


def _mesh(solid):
    m = solid.to_mesh()
    return trimesh.Trimesh(np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts))


def _stl(t) -> bytes:
    return t.export(file_type="stl")


def horn(closed: bool = False, taps: int = 0):
    """Conical horn, rear face at z = 0, mouth towards +Z. A closed one has a
    solid throat 3 mm up; taps are Ø14 mm holes through its side walls."""
    solid = m3d.Manifold.cylinder(LENGTH, R0 + 14, R1 + 6, 96)
    air = m3d.Manifold.cylinder(LENGTH + 5, R0, R0 + (R1 - R0) * (LENGTH + 5) / LENGTH, 96)
    if closed:
        solid = solid - air.trim_by_plane((0.0, 0.0, 1.0), 3.0)
    else:
        solid = solid - air - m3d.Manifold.cylinder(2, R0, R0, 96).translate((0, 0, -1))
    for i in range(taps):
        solid = solid - m3d.Manifold.cylinder(200, 7, 7, 32).rotate((0, 90, 0)).translate((0, 0, 35)).rotate((0, 0, 360 / taps * i))
    return _mesh(solid)


def horn_sheet():
    """The wall alone: no thickness, open at the throat and the mouth."""
    n = 96
    a = np.linspace(0, 2 * np.pi, n, endpoint=False)
    zs = np.linspace(0, LENGTH, 15)
    v = np.vstack([np.c_[r * np.cos(a), r * np.sin(a), np.full(n, z)] for z, r in zip(zs, R0 + (R1 - R0) * zs / LENGTH)])
    i, j = np.arange(n), (np.arange(n) + 1) % n
    f = np.vstack([np.r_[np.c_[i, j, j + n], np.c_[i, j + n, i + n]] + k * n for k in range(len(zs) - 1)])
    return trimesh.Trimesh(v, f, process=False)


def cabinet(walled: bool = True):
    """200 × 300 × 160 mm box, front at z = 80, with a Ø100 mm woofer cut-out
    30 mm above the middle: through an 18 mm wall into the cavity, or (not
    walled) just missing from the surface, along with a Ø40 mm port."""
    box = m3d.Manifold.cube((200, 300, 160), True)
    if walled:
        box = box - m3d.Manifold.cube((164, 264, 124), True)
        return _mesh(box - m3d.Manifold.cylinder(40, 50, 50, 64).translate((0, 30, 50)))
    for r, y in ((50, 30), (20, -100)):
        box = box - m3d.Manifold.cylinder(1, r, r, 64).translate((0, y, 79.5))
    t = _mesh(box)
    z = t.triangles_center[:, 2]
    t.update_faces((z < 79) | (z > 79.99))
    t.remove_unreferenced_vertices()
    return t


def _inspect(t, **kw) -> dict:
    return imports.inspect(_stl(t), "part.stl", units="mm", **kw)


def _hole(r: dict, diameter: float, normal: tuple[float, float, float]) -> int:
    found = [h["id"] for h in r["holes"] if abs(h["diameter_mm"] - diameter) < 0.05 * diameter and np.dot(h["normal"], normal) > 0.9]
    assert len(found) == 1, r["holes"]
    return found[0]


def _surface(r: dict, at) -> int:
    c = np.asarray(r["vertices"])[np.asarray(r["triangles"])].mean(axis=1)
    return r["surfaces"][int(np.linalg.norm(c - at, axis=1).argmin())]


def _save(t, *patches: dict, **kw) -> dict:
    return imports.save(_stl(t), "part.stl", units="mm", source=json.dumps({"patches": list(patches)}), **kw)


def _solved_mesh(entry: dict, path, tier: str = "quick") -> dict:
    """The BEM payload, after checking that it is a valid labelled case whose
    driven surface has the marked area."""
    b = references.bem_mesh(entry["id"], tier)
    v, f, tags = (np.asarray(b["mesh"][k]) for k in ("vertices", "triangles", "tags"))
    mesh = LabelledMesh(v, f, np.where(tags == 2, 2, 1), {1: "body", 2: "source"})
    case.save_case(path / "case.waveopt", mesh, {"source": ["source"]}, symmetry=b["mesh"]["symmetry"])
    images = {"xy": 4, "x": 2, "off": 1}[b["mesh"]["symmetry"]]
    assert sources.face_areas(v, f)[tags == 2].sum() * images == pytest.approx(entry["source"]["area_mm2"], rel=0.03)
    assert b["source"] == entry["source"]
    return b


def _source_faces(b: dict) -> tuple[np.ndarray, np.ndarray]:
    """Centres and unit normals of the driven triangles."""
    c = np.asarray(b["mesh"]["vertices"])[np.asarray(b["mesh"]["triangles"])[np.asarray(b["mesh"]["tags"]) == 2]]
    n = np.cross(c[:, 1] - c[:, 0], c[:, 2] - c[:, 0])
    return c.mean(axis=1), n / np.linalg.norm(n, axis=1, keepdims=True)


def test_finds_holes_not_edges():
    """Rims of openings are holes; outlines of solid faces are not."""
    r = _inspect(horn(taps=2))
    assert r["closed"] and {h["kind"] for h in r["holes"]} == {"bore"}
    assert len(r["holes"]) == 6  # mouth, throat, and both ends of each tap
    _hole(r, 2 * R1, (0, 0, 1))
    _hole(r, 2 * R0, (0, 0, -1))
    assert _inspect(_mesh(m3d.Manifold.cube((50, 50, 50)) + m3d.Manifold.cylinder(70, 10, 10, 64).translate((25, 25, 0))))["holes"] == []
    # A cap triangulates its rim, facing along the normal.
    h = r["holes"][_hole(r, 2 * R0, (0, 0, -1))]
    cap = trimesh.Trimesh(h["rim"], h["cap"], process=False)
    assert cap.area == pytest.approx(h["area_mm2"], rel=1e-3) and (cap.face_normals[:, 2] < -0.99).all()


def test_open_holes_and_edge_angle():
    r = _inspect(horn_sheet())
    assert not r["closed"] and [h["kind"] for h in r["holes"]] == ["open", "open"]
    assert [h["diameter_mm"] for h in r["holes"]] == pytest.approx([2 * R1, 2 * R0], rel=0.01)
    # 24 facets are 15° apart: one surface at 25°, separate ones at 10°.
    drum = _mesh(m3d.Manifold.cylinder(20, 30, 30, 24))
    assert len(set(_inspect(drum)["surfaces"])) == 3
    assert len(set(_inspect(drum, edge_angle=10)["surfaces"])) == 26


def test_marked_throat_matches_automatic(store):
    """Marking the rear bore gives the body that the throat search finds."""
    t = horn()
    auto = imports.save(_stl(t), "part.stl", units="mm", mount="free")
    e = _save(t, {"kind": "hole", "id": _hole(_inspect(t), 2 * R0, (0, 0, -1))}, mount="free")
    assert e["id"] != auto["id"]
    assert e["throat_radius"] == pytest.approx(R0, rel=0.01) and e["symmetry"] == auto["symmetry"] == "xy"
    a, b = references.bem_mesh(auto["id"]), _solved_mesh(e, store)
    assert b["depth"] == pytest.approx(a["depth"], abs=0.5)
    va, vb = np.asarray(a["mesh"]["vertices"]), np.asarray(b["mesh"]["vertices"])
    assert np.allclose(va.min(axis=0), vb.min(axis=0), atol=0.5) and np.allclose(va.max(axis=0), vb.max(axis=0), atol=0.5)
    assert 2 in references.preview_mesh(e["id"])["tags"]


def test_marked_surface(store):
    """A solid throat face, on a mesh whose mouth points along +Y."""
    t = horn(closed=True)
    t.apply_transform(trimesh.transformations.rotation_matrix(-np.pi / 2, (1, 0, 0)))
    pick = {"kind": "surface", "id": _surface(_inspect(t), (0, 3, 0))}
    b = _solved_mesh(_save(t, pick, mount="free", mouth="+y"), store)
    c, n = _source_faces(b)
    assert np.allclose(c[:, 2], 0, atol=1e-3) and (n[:, 2] > 0.99).all()
    assert b["depth"] == pytest.approx(LENGTH - 3, abs=0.5)


def test_multiple_entries(store):
    """Side taps, fed from outside, move together; one alone breaks the symmetry."""
    t = horn(taps=2)
    outer = [h["id"] for h in _inspect(t)["holes"] if h["diameter_mm"] < 20 and np.dot(h["normal"][:2], h["centre"][:2]) > 0]
    assert len(outer) == 2
    e = _save(t, *({"kind": "hole", "id": i} for i in outer), mount="free")
    assert e["symmetry"] == "xy"
    c, n = _source_faces(_solved_mesh(e, store))
    assert (np.einsum("ij,ij->i", c[:, :2], n[:, :2]) < 0).all()  # into the horn
    assert _save(t, {"kind": "hole", "id": outer[0]}, mount="free")["symmetry"] == "off"
    with pytest.raises(imports.MeshImportError, match="sideways|from the front"):
        _save(t, {"kind": "hole", "id": outer[0]}, mount="baffle")


def test_sheet_needs_a_baffle(store):
    t = horn_sheet()
    throat = {"kind": "hole", "id": 1}
    with pytest.raises(imports.MeshImportError, match="still open"):
        _save(t, throat, mount="free")
    for mesh in (t, trimesh.Trimesh(t.vertices, t.faces[:, ::-1], process=False)):  # wound either way
        c, n = _source_faces(_solved_mesh(_save(mesh, throat, mount="baffle"), store))
        # The front is resampled on a grid, so the rim is not quite flat.
        assert np.median(np.abs(c[:, 2])) < 0.01 and np.abs(c[:, 2]).max() < 0.4 and np.median(n[:, 2]) > 0.99


@pytest.mark.parametrize("inverted", [False, True])
def test_missing_woofer_disc(store, inverted):
    """The other opening is closed only when asked, on a mesh of either winding."""
    t = cabinet(walled=False)
    if inverted:
        t.invert()
    with pytest.raises(imports.MeshImportError, match="Ø40 mm"):
        _save(t, {"kind": "hole", "id": 0}, mount="free")
    e = _save(t, {"kind": "hole", "id": 0}, mount="free", close_openings=True)
    assert e["size_mm"] == [200.0, 300.0, 160.0] and any("1 other opening" in n for n in e["notes"])
    b = _solved_mesh(e, store)
    assert b["depth"] == pytest.approx(sources.RECESS_MM, abs=0.01)


def test_woofer_cutout_radiates_as_a_monopole(store):
    """A cut-out in a walled cabinet: the cavity is sealed off, and at low
    frequency the level is that of its volume velocity, ρ ω U / 4π r."""
    t = cabinet()
    front = _hole(_inspect(t), 100, (0, 0, 1))
    e = _save(t, {"kind": "hole", "id": front, "fires": "out"}, mount="free")
    b = _solved_mesh(e, store)
    v = np.asarray(b["mesh"]["vertices"])
    assert len(trimesh.Trimesh(v, b["mesh"]["triangles"], process=False).split(only_watertight=False)) == 1
    if horn_bem() is None:
        pytest.skip("horn-bem is not built")
    got = []
    f = 30.0
    rust_bem.RustBem().solve(b, SolveSpec(frequencies_hz=[f], symmetry=b["mesh"]["symmetry"]), got.append)
    p = np.abs(np.r_[got[0]["h"], got[0]["v"]])
    want = RHO * 2 * np.pi * f * e["source"]["area_mm2"] * 1e-6 / (4 * np.pi * 2.0)
    assert np.mean(p) == pytest.approx(want, rel=0.05)


def test_source_errors():
    t = horn()
    for text, match in (
        ("{", "source"),
        ('{"patches": []}', "patches"),
        ('{"patches": [{"kind": "edge", "id": 0}]}', "kind"),
        ('{"patches": [{"kind": "hole", "id": 0}, {"kind": "hole", "id": 0, "fires": "out"}]}', "twice"),
        ('{"patches": [{"kind": "hole", "id": 99}]}', "not in this mesh"),
    ):
        with pytest.raises(imports.MeshImportError, match=match):
            imports.save(_stl(t), "part.stl", units="mm", source=text)
    with pytest.raises(imports.MeshImportError, match="either"):
        imports.save(_stl(t), "part.stl", source='{"patches": [{"kind": "hole", "id": 0}]}', throat_z=1.0)
    # A piston that faces into the sealed cabinet is not heard.
    c = cabinet()
    inner = _surface(_inspect(c), (0, 0, -62))
    with pytest.raises(imports.MeshImportError, match="reaches the outside air"):
        _save(c, {"kind": "hole", "id": _hole(_inspect(c), 100, (0, 0, 1)), "fires": "out"}, {"kind": "surface", "id": inner}, mount="free")


def test_endpoints():
    t = horn()
    with TestClient(create_app(start_solver=False, backends={}, cloud=False)) as c:
        file = {"file": ("part.stl", _stl(t), "model/stl")}
        r = c.post("/api/imports/inspect", files=file, data={"units": "mm"})
        assert r.status_code == 200, r.text
        assert len(r.json()["surfaces"]) == len(r.json()["triangles"])
        assert not imports.entries()  # nothing stored
        pick = {"patches": [{"kind": "hole", "id": _hole(r.json(), 2 * R0, (0, 0, -1)), "fires": "in"}]}
        e = c.post("/api/imports", files=file, data={"units": "mm", "mount": "free", "source": json.dumps(pick)})
        assert e.status_code == 200, e.text
        assert e.json()["source"]["patches"] == pick["patches"]
        bem = c.post("/api/bem-mesh", json={"design": {"reference": e.json()["id"]}, "tier": "quick"}).json()
        assert bem["summary"]["source_triangles"] > 0
        assert c.post("/api/imports/inspect", files=file, data={"edge_angle": "90"}).status_code == 400


def test_independent_crossing_holes(store):
    from waveopt_studio.labelled_exterior import labelled_exterior
    from waveopt_studio.multi_source import marked_case

    t = horn(taps=2)
    outer = [h for h in _inspect(t)["holes"] if h["diameter_mm"] < 20 and np.dot(h["normal"][:2], h["centre"][:2]) > 0]
    # Reverse the survey order so an accidental index reassignment is visible.
    picks = [{"kind": "hole", "id": h["id"]} for h in reversed(outer)]
    source = json.dumps({"independent": True, "patches": picks})
    entry = imports.save(_stl(t), "cross.stl", units="mm", source=source, mount="free")
    assert entry["symmetry"] == "off"
    with pytest.raises(ValueError, match="multi-source"):
        references.bem_mesh(entry["id"])
    path = store / "cross.waveopt"
    marked_case(entry["id"], path)
    body = labelled_exterior(case.load_case(path))
    assert body["mesh"]["symmetry"] == "off"
    assert len(body["sources"]) == 2
    for source, h in zip(body["sources"], reversed(outer)):
        assert source["id"] == f"hole-{h['id']}"
        patch, = source["patches"]
        assert np.dot(patch["center_mm"][:2], h["centre"][:2]) > 0
        assert np.dot(patch["center_mm"][:2], patch["normal"][:2]) < 0
        assert patch["area_m2"] == pytest.approx(h["area_mm2"] * 1e-6, rel=0.1)
