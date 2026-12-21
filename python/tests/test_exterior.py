import hashlib
import json

import numpy as np
import pytest
from waveopt_studio import exterior as ex
from waveopt_studio.config import ROOT
from waveopt_studio.exterior_api import Case, example
from waveopt_studio.tagged import exterior

SMOKE = ROOT / "examples/framed/smoke"
BLOB = (SMOKE / "015cd-framed.stl").read_bytes()


@pytest.fixture
def meta():
    return json.loads((SMOKE / "015cd-framed.sources.json").read_text())


def test_import_and_refine(meta):
    original = exterior(BLOB, meta)
    assert [s["tag"] for s in original["sources"]] == [10, 20, 21, 101, 102]
    assert original["depth"] == 0 and original["cabinet_depth_mm"] == 320
    assert original["mesh"]["symmetry"] == "off"
    result = exterior(BLOB, meta, 35)
    assert result["unknowns"] > 3246 and max(result["max_edges_mm"].values()) <= 35
    assert result["mesh"]["tags"].count(10) > 48
    for a, b in zip(original["sources"], result["sources"], strict=True):
        assert a["id"] == b["id"]
        assert a["area_m2"] == pytest.approx(b["area_m2"])
        np.testing.assert_allclose(a["normal"], b["normal"], atol=1e-8)
    full = example("full")
    assert full.map["sha256"] == "710a8782a70cab19613d83631d34fa889987c2e11fd8550aff4a97780cd02e60"
    body = Case.model_validate_json(full.model_dump_json()).body()
    assert body["unknowns"] == 34838
    assert body["matrix_bytes"] > 19e9


@pytest.mark.parametrize(
    "error", ["digest", "overlap", "gap", "scale", "units", "orientation", "degenerate", "open", "flipped", "area"]
)
def test_reject(meta, error):
    blob = bytearray(BLOB)
    if error == "digest":
        blob[-1] ^= 1
    elif error == "overlap":
        meta["groups"][1]["start"] -= 1
    elif error == "gap":
        meta["groups"][1]["count"] -= 1
    elif error == "units":
        meta["units"] = "m"
    elif error == "orientation":
        meta["groups"][-1]["normal"][2] *= -1
    elif error == "area":
        meta["groups"][-1]["area_m2"] *= 2
    else:
        xyz = np.ndarray((3246, 3, 3), dtype="<f4", buffer=blob, offset=96, strides=(50, 12, 4))
        if error == "degenerate":
            xyz[0, 1] = xyz[0, 0]
        if error == "open":
            xyz[0, 1, 0] += 1
        if error == "flipped":
            xyz[0] = xyz[0, ::-1].copy()
        if error == "scale":
            xyz *= 0.001
        meta["sha256"] = hashlib.sha256(blob).hexdigest()
    with pytest.raises(ValueError):
        exterior(blob, meta)


def test_cache_and_gate(tmp_path, monkeypatch, meta):
    body = exterior(BLOB, meta)
    monkeypatch.setattr(ex, "CACHE", tmp_path)
    binary = tmp_path / "binary"
    binary.write_bytes(b"one")
    monkeypatch.setattr(ex, "horn_bem", lambda: str(binary))
    calls = []

    def fake(body, config, freq, verify):
        calls.append(freq)
        return {"hz": freq}

    monkeypatch.setattr(ex, "_solve", fake)
    ex.basis(body, [500, 2600])
    ex.basis(body, [2600])
    assert calls == [500, 2600]
    ex.basis(body, [500], (0, 2, 0))
    ex.basis(exterior(BLOB, meta, 68), [500])
    binary.write_bytes(b"two")
    ex.basis(body, [500])
    body["mesh"]["tags"][0] = 3
    ex.basis(body, [500])
    assert len(calls) == 6
    with pytest.raises(ValueError, match="dense matrix"):
        ex.basis(body, [500], matrix_mb=1)


@pytest.mark.skipif(not ex.horn_bem(), reason="requires native horn-bem")
def test_native_basis_and_direct(tmp_path, monkeypatch, meta):
    monkeypatch.setattr(ex, "CACHE", tmp_path)
    expected = json.loads((SMOKE / "expected.json").read_text())
    body = exterior(BLOB, meta)
    result = ex.basis(body, expected["frequencies_hz"], verify=True)
    for k, row in enumerate(result["rows"]):
        assert row["direct_error"] < 1e-5
        fields = ex.decode(row["pressure_pa_per_m_s"])
        for source, h in zip(body["sources"], fields, strict=True):
            ref = ex.decode(expected["basis_pa_per_m_s"][str(source["tag"])][k])
            actual = np.r_[h[0, 0, [135, 165, 180, 195, 225]], h[0, 1, [150, 210]]]
            assert np.max(abs(actual - ref)) < 1e-4 * np.max(abs(ref))
        for left, right in [(1, 2), (3, 4)]:
            pair = fields[[left, right], 0, 0]
            assert np.max(abs(pair[0] - pair[1, ::-1])) < 0.02 * np.max(abs(pair))
        areas = np.array([s["area_m2"] for s in body["sources"]])
        force = ex.decode(row["force_n_per_m_s"])
        assert np.count_nonzero(force) == 25
        np.testing.assert_allclose(ex.decode(row["za_pa_s_m3"]), force / np.outer(areas, areas))
