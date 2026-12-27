"""Labelled analysis meshes: the `.msh` + `.waveopt` pair."""

import hashlib
import json
import shutil
from pathlib import Path

import numpy as np
import pytest

from waveopt_studio.beat.request import tag_name
from waveopt_studio.case import CaseError, load_case, save_case
from waveopt_studio.msh import LabelledMesh, MshError, format_msh, parse_msh, read_msh

# Written by Rust: crates/horn-mesh/src/msh.rs, matches_the_fixture_shared_with_python.
FIXTURES = Path(__file__).parent / "fixtures" / "msh"

# The layout of Boundary Lab's Fusion exporter (Gmsh 4.15 writing 2.2 ASCII):
# names with spaces, 16-digit coordinates, geometrical tags unlike the physical ones.
FUSION = """$MeshFormat
2.2 0 8
$EndMeshFormat
$PhysicalNames
2
2 1 "CONE (1)"
2 2 "Exterior Box"
$EndPhysicalNames
$Nodes
4
1 0 1.77635683940025e-14 0
2 30 0 -3.5527136788005e-14
5 0 30 0
9 0 0 30.0000000000001
$EndNodes
$Elements
4
1 2 2 1 7 1 5 2
2 2 2 2 8 1 2 9
3 2 2 2 9 2 5 9
4 2 2 2 9 5 1 9
$EndElements
"""


@pytest.fixture
def pair(tmp_path):
    for ext in ("msh", "waveopt"):
        shutil.copy(FIXTURES / f"tagged_box.{ext}", tmp_path)
    return tmp_path / "tagged_box.waveopt"


def edit(path, change):
    raw = json.loads(path.read_text())
    change(raw)
    path.write_text(json.dumps(raw))


def edit_mesh(path, change):
    """Change the mesh and its hash, so that only the mesh rule can fail."""
    msh = path.with_suffix(".msh")
    text = change(msh.read_text())
    msh.write_text(text)
    edit(path, lambda c: c["mesh"].update(sha256=hashlib.sha256(text.encode()).hexdigest()))


def remesh(change):
    def f(text):
        m = parse_msh(text)
        change(m)
        return format_msh(m)

    return f


def test_reads_exactly_what_rust_wrote(pair):
    want = json.loads((FIXTURES / "tagged_box.json").read_text())
    got = load_case(pair)
    assert got.mesh.vertices.tobytes() == np.array(want["mesh"]["vertices"]).tobytes()
    assert got.mesh.triangles.tolist() == want["mesh"]["triangles"]
    assert got.mesh.tags.tolist() == want["mesh"]["tags"]
    assert got.mesh.names == {int(k): v for k, v in want["names"].items()}
    assert got.mesh.names == {t: tag_name(t) for t in want["mesh"]["tags"]}
    assert got.tags_by_excitation() == {"hf": [2], "mid": [10, 11]}


def test_python_writer_round_trips(pair, tmp_path):
    a = load_case(pair)
    save_case(tmp_path / "again.waveopt", a.mesh, {"hf": ["source"], "mid": ["cone", "cone2"]}, origin_mm=(0, 0, 77.578))
    b = load_case(tmp_path / "again.waveopt")
    assert b.mesh.vertices.tobytes() == a.mesh.vertices.tobytes()
    assert (b.mesh.triangles == a.mesh.triangles).all() and (b.mesh.tags == a.mesh.tags).all()
    assert b.mesh.names == a.mesh.names
    skip = {"mesh": {"file", "sha256"}}
    assert b.case.model_dump(exclude=skip) == a.case.model_dump(exclude=skip)


def test_reads_fusion_exporter_layout(tmp_path):
    m = parse_msh(FUSION.replace("\n", "\r\n").encode())
    assert m.names == {1: "CONE (1)", 2: "Exterior Box"}
    assert m.triangles.tolist() == [[0, 2, 1], [0, 1, 3], [1, 2, 3], [2, 0, 3]]
    assert m.tags.tolist() == [1, 2, 2, 2]
    save_case(tmp_path / "f.waveopt", m, {"lf": ["CONE (1)"]})
    assert load_case(tmp_path / "f.waveopt").tags_by_excitation() == {"lf": [1]}


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda c: c["boundaries"].pop("horn"), "'horn' is in the mesh but has no boundary"),
        (lambda c: c["boundaries"].update(tap="rigid"), "'tap' is not a surface in the mesh"),
        (lambda c: c["boundaries"].update(horn="moving"), "'horn' is moving but no excitation"),
        (lambda c: c["boundaries"].update(source="rigid"), "'source' is rigid but excitation 'hf'"),
        (lambda c: c["boundaries"].update(horn="absorbing"), "boundaries.horn"),
        (lambda c: c["excitations"][0]["surfaces"].append("cone"), "'cone' is driven more than once"),
        (lambda c: c["excitations"][0]["surfaces"].append("tap"), "'tap', which has no boundary"),
        (lambda c: c["excitations"][1].update(id="hf"), "'hf' is given twice"),
        (lambda c: c["excitations"][0].update(motion={"kind": "axial"}), "motion.kind"),
        (lambda c: c["excitations"][0].update(gain=2), "excitations.0.gain"),
        (lambda c: c.update(notes="x"), "notes"),
        (lambda c: c.update(version=2), "version 2"),
        (lambda c: c.update(version=True), "version True"),
        (lambda c: c.update(format="blab"), "not a .waveopt file"),
        (lambda c: c["mesh"].update(sha256="0" * 64), "has changed"),
        (lambda c: c["mesh"].update(units="m"), "mesh.units"),
        (lambda c: c["mesh"].update(file="../tagged_box.msh"), "must be a file name"),
        (lambda c: c["mesh"].update(file="other.msh"), "is not next to"),
        (lambda c: c["mesh"].update(symmetry="x"), "keeps x >= 0"),
        (lambda c: c["observation"].update(up="-Z"), "same axis"),
    ],
)
def test_case_rules(pair, change, message):
    edit(pair, change)
    with pytest.raises(CaseError) as e:
        load_case(pair)
    assert message in str(e.value)


def test_two_boundaries_for_one_surface(pair):
    pair.write_text(pair.read_text().replace('"horn": "rigid"', '"horn": "rigid", "horn": "rigid"'))
    with pytest.raises(CaseError, match="'horn' is given twice"):
        load_case(pair)


def _drop_last(m):
    m.triangles, m.tags = m.triangles[:-1], m.tags[:-1]


def _flip_all(m):
    m.triangles = m.triangles[:, ::-1]


def _flip_first(m):
    m.triangles[0] = m.triangles[0][::-1].copy()


def _inward_second_body(m):
    k = len(m.vertices)
    m.vertices = np.vstack([m.vertices, m.vertices + 500.0])
    m.triangles = np.vstack([m.triangles, m.triangles[:, ::-1] + k])
    m.tags = np.r_[m.tags, np.full(len(m.tags), 3)]


def _fin(m):
    m.triangles = np.vstack([m.triangles, m.triangles[:1]])
    m.tags = np.r_[m.tags, 1]


@pytest.mark.parametrize(
    "change, message",
    [
        (_drop_last, "3 open edges"),
        (_flip_all, "wound inwards"),
        (_flip_first, "opposite directions"),
        (_inward_second_body, "wound inwards on surface 'enclosure'"),
        (_fin, "more than two triangles"),
    ],
)
def test_mesh_rules(pair, change, message):
    edit_mesh(pair, remesh(change))
    if change is _drop_last:  # its label went with it
        edit(pair, lambda c: c["boundaries"].pop("tag30"))
    with pytest.raises(CaseError) as e:
        load_case(pair)
    assert message in str(e.value) and "surface '" in str(e.value)


def test_moving_surface_without_triangles(pair):
    edit_mesh(pair, lambda s: s.replace("$PhysicalNames\n12\n", '$PhysicalNames\n13\n2 99 "tap"\n'))
    edit(pair, lambda c: (c["boundaries"].update(tap="moving"), c["excitations"][0]["surfaces"].append("tap")))
    with pytest.raises(CaseError, match="'tap' is moving but has no triangles"):
        load_case(pair)


def test_open_edges_are_allowed_on_symmetry_planes(tmp_path):
    # Corner of an octahedron: open on x = 0 and y = 0, closed below by z = 0.
    m = LabelledMesh(
        np.array([[0.0, 0, 0], [10, 0, 0], [0, 10, 0], [0, 0, 10]]),
        np.array([[1, 2, 3], [0, 2, 1]]), np.array([1, 2]), {1: "source", 2: "body"},
    )
    save_case(tmp_path / "q.waveopt", m, {"hf": ["source"]}, symmetry="xy")
    assert load_case(tmp_path / "q.waveopt").case.mesh.symmetry == "xy"
    with pytest.raises(CaseError, match="open edges"):
        save_case(tmp_path / "half.waveopt", m, {"hf": ["source"]}, symmetry="x")
    assert not (tmp_path / "half.msh").exists()


@pytest.mark.parametrize(
    "old, new, message",
    [
        ("2.2 0 8", "4.1 0 8", "version 4.1"),
        ("2.2 0 8", "2.2 1 8", "binary"),
        ("1 2 2 1 7 1 5 2", "1 4 2 1 7 1 5 2 9", "tetrahedron"),
        ("1 2 2 1 7 1 5 2", "1 2 2 0 7 1 5 2", "no named surface"),
        ("1 2 2 1 7 1 5 2", "1 2 2 1 7 1 5 3", "'CONE (1)': element 1 uses missing node 3"),
        ("1 2 2 1 7 1 5 2", "1 2 2 1 7 1 5 5", "repeats a node"),
        ("2 30 0", "2 nan 0", "bad node"),
        ('"Exterior Box"', '"CONE (1)"', "names more than one tag"),
        ("$Elements\n4", "$Elements\n5", "header says 5"),
        ("$EndElements\n", "", "cut short"),
    ],
)
def test_msh_errors(old, new, message):
    assert old in FUSION
    with pytest.raises(MshError) as e:
        parse_msh(FUSION.replace(old, new, 1))
    assert message in str(e.value)


def test_read_msh_rejects_other_files(tmp_path):
    p = tmp_path / "x.msh"
    p.write_bytes(b"solid horn\nendsolid\n")
    with pytest.raises(MshError, match="not a Gmsh mesh"):
        read_msh(p)
