"""TPU casting mould (waveopt_studio.mould, twin of api/_lib/mould.ts)."""

import io
import zipfile

import pytest

from waveopt_studio import geometry, mould


def _preset(prefix: str) -> dict:
    return next(p for p in geometry.presets() if p["name"].startswith(prefix))


def test_mould_fills_the_envelope_and_releases():
    # ES-800-like: deep and plain, every piece slides straight off on the y seam.
    built = mould.build_mould(_preset("ES-800"))
    parts, cast, envelope, rep = built["parts"], built["cast"], built["envelope"], built["report"]
    assert [n for n, _ in parts] == ["core", "half-R", "half-L"]
    assert built["seam"] == "y"
    for name, m in parts:
        assert "NoError" in str(m.status()), name
        assert rep["pieces"][name] == 1, name
        assert not rep["release"][name]["locked"], name

    # No two solids overlap, and together they fill the envelope less only the
    # bolt holes, nut pockets and vents.
    solids = [m for _, m in parts] + [cast]
    for i, a in enumerate(solids):
        for b in solids[i + 1 :]:
            assert (a ^ b).volume() < 1
    filled = solids[0] + solids[1] + solids[2] + solids[3]
    voids = envelope.volume() - filled.volume()
    assert 0 < voids < 0.01 * envelope.volume()

    assert abs(rep["concrete"]["volume_cm3"] - cast.volume() / 1000) < 1e-6
    assert rep["bolts"]["seam"]["count"] >= 4
    assert len(rep["holes_drill"]) == 4  # the driver inserts open on the rear face


def test_mould_casts_holes_vents_and_flags_undercuts():
    flat = mould.build_mould(_preset("Tritonia-like"))["report"]
    assert flat["holes_cast"] == 8
    assert flat["pour"]["vents"] > 4
    assert flat["pieces"]["core"] == 1  # pins fused to the slab

    # A dome tweeter's pocket is wider than the bore: the core cannot come out.
    dome = mould.build_mould(_preset("Dome tweeter"))["report"]
    assert dome["release"]["core"]["locked"]
    assert dome["release"]["core"]["undercut_cm3_per_mm"] > 1


def test_export_mould_zip():
    data, rep = mould.export_mould(_preset("Compact XS"), stem="xs")
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = sorted(zf.namelist())
        assert names == sorted([f"xs-mould-{n}.stl" for n in ("core", "half-L", "half-R")] + ["xs-mould-README.txt"])
        assert "M5" in zf.read("xs-mould-README.txt").decode()
    for n in ("core", "half-L", "half-R"):
        assert rep["parts"][n]["valid"] and rep["parts"][n]["fits_bed"], n


def test_rolled_lip_has_no_mould():
    # The mould parts on the flat faceplate front.
    with pytest.raises(geometry.GeometryError, match="flat faceplate"):
        mould.build_mould(_preset("Free-standing round"))
