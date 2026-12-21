"""Validate the framed STL face stream. Optionally exercise Waveopt's native CLI on the small fixture."""

import argparse
import hashlib
import json
import math
import struct
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent


def read(folder):
    meta = json.loads((folder / "015cd-framed.sources.json").read_text())
    blob = (folder / meta["stl"]).read_bytes()
    if hashlib.sha256(blob).hexdigest() != meta["sha256"]:
        raise ValueError("STL checksum mismatch. Do not transfer face IDs.")
    n = struct.unpack_from("<I", blob, 80)[0]
    assert len(blob) == 84 + n * 50 and n == meta["triangles"]
    verts = {}
    faces = []
    tags = []
    edges = set()
    for g in meta["groups"]:
        assert len(tags) == g["start"]
        area = 0.0
        for i in range(g["start"], g["start"] + g["count"]):
            data = struct.unpack_from("<12fH", blob, 84 + i * 50)
            points = [data[j : j + 3] for j in (3, 6, 9)]
            ids = [verts.setdefault(p, len(verts)) for p in points]
            a, b, c = points
            u = [x - y for x, y in zip(b, a)]
            v = [x - y for x, y in zip(c, a)]
            cross = [u[j - 2] * v[j - 1] - u[j - 1] * v[j - 2] for j in range(3)]
            mag = math.hypot(*cross)
            assert mag > 0
            if "normal" in g:
                assert math.dist([x / mag for x in cross], g["normal"]) < 0.0005
                for p in points:
                    delta = [x - y for x, y in zip(p, g["center_mm"])]
                    assert abs(sum(x * y for x, y in zip(delta, g["normal"]))) < 0.001
                    assert math.hypot(*delta) <= g["radius_mm"] + 0.001
                area += mag * 0.5e-6
            for x, y in zip(ids, ids[1:] + ids[:1]):
                assert (x, y) not in edges
                edges.add((x, y))
            faces.append(ids)
            tags.append(g["tag"])
        if "normal" in g:
            assert math.isclose(area, g["area_m2"], rel_tol=1e-7)
    assert all((j, i) in edges for i, j in edges)
    assert len(tags) == n and len(verts) - len(edges) // 2 + n == 2
    print(folder.name, n, "faces checked", flush=True)
    return {
        "vertices": [[x / 1000 for x in p] for p in verts],
        "triangles": faces,
        "tags": tags,
    }


def run(exe, mesh):
    obs = []
    for a in (-45, -15, 0, 15, 45):
        obs.append([2 * math.sin(math.radians(a)), 0, 2 * math.cos(math.radians(a))])
    obs.extend([[0, -1, math.sqrt(3)], [0, 1, math.sqrt(3)]])
    freq = [500, 2600]

    def solve(weights):
        p = {
            "mesh": mesh,
            "velocities": {str(k): [v.real, v.imag] for k, v in weights.items()},
            "frequencies": freq,
            "observation_points": obs,
            "options": {"symmetry": "Off", "precision": "F64"},
        }
        proc = subprocess.run(
            [exe, "-", "--threads", "2"],
            input=json.dumps(p),
            text=True,
            capture_output=True,
            check=False,
        )
        if proc.returncode:
            raise RuntimeError(proc.stderr + proc.stdout[:500])
        rows = [json.loads(line) for line in proc.stdout.splitlines()]
        assert [r["frequency_hz"] for r in rows] == freq
        for r in rows:
            assert set(map(str, w)) <= r["force_by_tag"].keys()
            assert len(r["pressure_at_points"]) == len(obs)
        print("solved", list(weights), flush=True)
        return [r["pressure_at_points"] for r in rows]

    w = {10: 0.1, 20: 0.4j, 21: -0.2, 101: 1, 102: 0.6 - 0.3j}
    basis = {k: solve({k: 1}) for k in w}
    actual = solve(w)
    errors = []
    for f in range(len(freq)):
        mix = [sum(w[k] * complex(*basis[k][f][j]) for k in w) for j in range(len(obs))]
        direct = [complex(*p) for p in actual[f]]
        err = max(abs(a - b) for a, b in zip(mix, direct)) / max(map(abs, direct))
        errors.append(err)
        assert err < 1e-5, err
    print("Relative superposition errors", errors)
    expected = json.loads((HERE / "smoke/expected.json").read_text())
    assert expected["frequencies_hz"] == freq
    assert expected["weights"] == {str(k): [v.real, v.imag] for k, v in w.items()}
    assert all(
        math.dist(p, q) < 1e-10 for p, q in zip(expected["points_m"], obs, strict=True)
    )
    for k, b in basis.items():
        for row, ref in zip(b, expected["basis_pa_per_m_s"][str(k)], strict=True):
            assert max(
                math.dist(x, y) for x, y in zip(row, ref, strict=True)
            ) < 1e-4 * max(math.hypot(*p) for p in ref)
    for l, r in [(101, 102), (20, 21)]:
        for a, b in zip(basis[l], basis[r], strict=True):
            mirror = [b[i] for i in [4, 3, 2, 1, 0, 5, 6]]
            assert max(math.dist(x, y) for x, y in zip(a, mirror)) < 0.02 * max(
                math.hypot(*p) for p in a
            )
    print("Complex basis and mirrored fields passed.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--solver")
    args = p.parse_args()
    read(HERE)
    mesh = read(HERE / "smoke")
    if args.solver:
        run(args.solver, mesh)
