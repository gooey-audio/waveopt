"""Imported waveguide meshes: normalize, store, mesh for BEM, serve."""

import json
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("manifold3d")
pytest.importorskip("pymeshlab")
trimesh = pytest.importorskip("trimesh")

from fastapi.testclient import TestClient  # noqa: E402

from waveopt_studio import export, geometry, imports, references  # noqa: E402
from waveopt_studio.server import create_app  # noqa: E402

MINI = Path(__file__).resolve().parents[2] / "examples" / "designs" / "c4-cross-ribs-mini.json"


@pytest.fixture(scope="module")
def mini_stl() -> bytes:
    """The Cross Ribs Mini print body as exported (studio frame, mm)."""
    solid, _ = export.build_solid(json.loads(MINI.read_text()))
    return export.stl_bytes(solid)


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(imports, "IMPORT_DIR", tmp_path / "imports")
    monkeypatch.setattr(references, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(references, "_catalog", {})  # no shared catalog
    monkeypatch.setattr(references, "_catalog_at", float("inf"))
    return tmp_path


def _moved(data: bytes, mouth: str, scale: float) -> bytes:
    """The same part with its mouth along another axis, in other units."""
    t = trimesh.load(trimesh.util.wrap_as_stream(data), file_type="stl")
    rot = {"+y": trimesh.transformations.rotation_matrix(-np.pi / 2, (1, 0, 0))}[mouth]
    t.apply_transform(rot)
    t.apply_scale(scale)
    return t.export(file_type="stl")


def test_import_print_stl(store, mini_stl):
    """A WaveOpt print STL imports as a quarter-symmetric baffle horn whose
    source sits on the driver mating face, and meshes for the BEM."""
    e = imports.save(mini_stl, "mini.stl", name="Mini", units="mm", baffle=(296.6, 318.0, 240.0))
    assert e["id"].startswith("import-") and e["name"] == "Mini"
    assert abs(e["throat_radius"] - 12.7) < 0.2
    assert e["symmetry"] == "xy"
    assert e["source_plane_mm"] < 1.0  # rear face: the bore through the plate is kept
    assert e["mount"] == {"mode": "baffle", "width": 296.6, "height": 318.0, "depth": 240.0, "edge_radius": 12.0}
    assert abs(e["size_mm"][0] - 209.0) < 0.5 and abs(e["size_mm"][1] - 209.0) < 0.5
    # Saving the same file again returns the stored import.
    assert imports.save(mini_stl, "mini.stl", name="Mini", units="mm", baffle=(296.6, 318.0, 240.0))["sha256"] == e["sha256"]

    assert e["id"] in [r["id"] for r in references.list_references() if r.get("imported")]
    b = geometry.bem_mesh({"reference": e["id"], "name": "Mini"}, "quick")
    assert b["mesh"]["symmetry"] == "xy" and b["summary"]["source_triangles"] > 0
    v, f = np.asarray(b["mesh"]["vertices"]), np.asarray(b["mesh"]["triangles"])
    assert v[:, 0].min() >= 0 and v[:, 1].min() >= 0
    assert abs(b["depth"] - (68.5 + 20.0)) < 1.0  # mouth plane above the rear face
    assert len(np.unique(v.round(6), axis=0)) == len(v), "duplicate vertices (cracks)"
    a = 0.5 * np.linalg.norm(np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]), axis=1)
    e2 = sum(np.linalg.norm(v[f[:, k]] - v[f[:, (k + 1) % 3]], axis=1) ** 2 for k in range(3))
    assert (4 * np.sqrt(3) * a / e2 < 0.05).sum() < 0.01 * len(f), "too many slivers"
    assert len(references.preview_mesh(e["id"])["indices"]) > 0

    assert imports.delete(e["id"]) and not imports.delete(e["id"])
    assert references.get(e["id"]) is None


def test_import_orientation_and_units(store, mini_stl):
    """Mouth along +Y, drawn in inches: normalizes to the same part."""
    a = imports.save(mini_stl, "mini.stl", units="mm")
    b = imports.save(_moved(mini_stl, "+y", 1 / 25.4), "mini-in.stl", units="in", mouth="+y")
    assert np.allclose(a["size_mm"], b["size_mm"], atol=0.5)
    assert abs(a["throat_radius"] - b["throat_radius"]) < 0.2
    assert b["symmetry"] == "xy"


def test_import_free_driver_plug(store, mini_stl):
    """A free-standing import carries the driver body size given (B&C DE250: Ø120 × 62)."""
    e = imports.save(mini_stl, "mini.stl", units="mm", mount="free", plug_r=60.0, plug_len=62.0)
    assert e["mount"] == {"mode": "free"}
    assert e["plug"] == {"radius": 60.0, "length": 62.0}
    assert imports.save(mini_stl, "mini.stl", units="mm", mount="free")["plug"]["radius"] == 50.0


def test_import_errors(store):
    with pytest.raises(imports.MeshImportError, match="unsupported file type"):
        imports.save(b"x", "model.step")
    with pytest.raises(imports.MeshImportError, match="mouth direction"):
        imports.save(b"x", "model.stl", mouth="up")
    with pytest.raises(imports.MeshImportError):
        imports.save(b"solid empty\nendsolid\n", "empty.stl")


def test_import_endpoints(store, mini_stl):
    app = create_app(start_solver=False, backends={}, cloud=False)
    with TestClient(app) as c:
        assert "imports" in c.get("/api/health").json()["features"]
        r = c.post(
            "/api/imports",
            files={"file": ("mini.stl", mini_stl, "model/stl")},
            data={"name": "Mini", "units": "mm", "mouth": "+z", "rotate": "false", "mount": "baffle", "baffle_width": "296.6", "baffle_height": "318", "box_depth": "240"},
        )
        assert r.status_code == 200, r.text
        e = r.json()
        assert e["mount"]["width"] == 296.6
        assert [x["id"] for x in c.get("/api/imports").json()] == [e["id"]]
        assert any(x["id"] == e["id"] and x["imported"] for x in c.get("/api/references").json())
        assert c.post("/api/imports", files={"file": ("a.step", b"x", "application/octet-stream")}).status_code == 400
        assert c.delete(f"/api/imports/{e['id']}").json() == {"ok": True}
        assert c.delete(f"/api/imports/{e['id']}").status_code == 404
