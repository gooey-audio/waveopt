"""Uploaded cabinets: repair, hole suggestions, volume, radiators, BEM mesh."""

import io

import numpy as np
import pytest

m3d = pytest.importorskip("manifold3d")
pytest.importorskip("pymeshlab")
trimesh = pytest.importorskip("trimesh")

from fastapi.testclient import TestClient  # noqa: E402

from waveopt_studio import cabinet, geometry, uploads  # noqa: E402
from waveopt_studio.server import create_app  # noqa: E402

W, H, D, WALL = 240.0, 360.0, 260.0, 18.0
HOLES = [(0.0, 60.0, 65.0), (0.0, -120.0, 25.0)]  # x, y, radius (mm)


def walled_box_stl() -> bytes:
    """A hollow box (18 mm walls) with two holes through the front panel."""
    outer = m3d.Manifold.cube((W, H, D), True)
    inner = m3d.Manifold.cube((W - 2 * WALL, H - 2 * WALL, D - 2 * WALL), True)
    body = outer - inner
    for x, y, r in HOLES:
        body = body - m3d.Manifold.cylinder(3 * WALL, r, r, 128).translate((x, y, D / 2 - 2 * WALL))
    m = body.to_mesh()
    t = trimesh.Trimesh(np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts))
    buf = io.BytesIO()
    t.export(buf, file_type="stl")
    return buf.getvalue()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(uploads, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(cabinet, "CACHE_DIR", tmp_path / "cache")
    app = create_app(start_solver=False, backends={}, cloud=False)
    with TestClient(app) as c:
        yield c


def test_upload_suggestions_volume_and_bem_mesh(client):
    r = client.post("/api/uploads", files={"file": ("box.stl", walled_box_stl(), "model/stl")}, data={"wall": str(WALL)})
    assert r.status_code == 200, r.text
    meta = r.json()
    assert meta["bounds_mm"] == pytest.approx([W, H, D], abs=0.5)
    radii = sorted(s["equivalent_radius"] for s in meta["suggestions"])
    assert len(radii) == 2
    for got, want in zip(radii, sorted(h[2] for h in HOLES)):
        assert got == pytest.approx(want, rel=0.02)
    inside = (W - 2 * WALL) * (H - 2 * WALL) * (D - 2 * WALL) / 1e6
    assert meta["vb_measured_l"] == pytest.approx(inside, rel=0.05)
    assert meta["symmetry"] == "x"
    # Suggestions sit on the baffle (z = 0), facing +Z, at the hole centres.
    for s in meta["suggestions"]:
        assert s["centre"][2] == pytest.approx(0.0, abs=0.5) and s["normal"][2] > 0.99
    assert client.get(f"/api/uploads/{meta['id']}").json()["id"] == meta["id"]
    prev = client.get(f"/api/uploads/{meta['id']}/mesh").json()
    assert len(prev["indices"]) > 0
    # Place the cone and the port on the suggested openings.
    big, small = sorted(meta["suggestions"], key=lambda s: -s["equivalent_radius"])
    rads = [
        {"role": "cone", "centre_mm": big["centre"], "normal": big["normal"], "diameter_mm": 2 * big["equivalent_radius"]},
        {"role": "port", "centre_mm": small["centre"], "normal": small["normal"], "diameter_mm": 2 * small["equivalent_radius"]},
    ]
    assert client.put(f"/api/uploads/{meta['id']}/radiators", json=rads).json()["radiators"] == rads
    d = next(p for p in geometry.enclosure_presets() if p["name"] == "Vented 20 L")
    d["cabinet"] |= {"source": "upload", "upload": meta["id"], "radiators": rads}
    b = cabinet.bem_mesh(d, "lf-quick")
    v, f, t = np.asarray(b["mesh"]["vertices"]), np.asarray(b["mesh"]["triangles"]), np.asarray(b["mesh"]["tags"])
    a = 0.5 * np.linalg.norm(np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]), axis=1)
    k = 2.0 if b["mesh"]["symmetry"] == "x" else 1.0
    assert k * a[t == 10].sum() == pytest.approx(np.pi * HOLES[0][2] ** 2, rel=0.03)
    assert k * a[t == 20].sum() == pytest.approx(np.pi * HOLES[1][2] ** 2, rel=0.03)
    assert client.delete(f"/api/uploads/{meta['id']}").json()["ok"]
    assert client.get(f"/api/uploads/{meta['id']}").status_code == 404


def test_upload_rejects_bad_files(client):
    assert client.post("/api/uploads", files={"file": ("box.txt", b"hello", "text/plain")}).status_code == 400
    assert client.post("/api/uploads", files={"file": ("box.stl", b"not an stl", "model/stl")}).status_code == 400
    assert client.get("/api/uploads/not-an-id").status_code == 404
