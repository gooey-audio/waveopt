"""Re-solve the finalists of the shape probes with horn-bem on the revolved mesh, no wall losses in either."""
import json, sys
import numpy as np
from axibem import *
from geometry import horn

EXE = "../../../target/release/horn-bem"
OUT = "../../../runs/shape-probes/"


def compare(name, b, fs, v, deg=(0, 30, 60), h_scale=1.0):
    A = np.array([b.solve(f, [v]).far(deg)[:, 0] for f in fs])
    B, n = solve_3d(b, fs, v, deg, exe=EXE, h_scale=h_scale)
    d = 20 * np.log10(abs(A / B)); p = np.degrees(np.angle(A / B))
    print(f"{name}: {b.N} meridian elements, {n} triangles; level difference dB\n{np.round(d, 2)}\nphase deg\n{np.round(p, 0)}", flush=True)
    return A, B


if __name__ == "__main__":
    what = sys.argv[1]
    if what == "slow":
        from slow_wall import grooved
        fs = [500, 1000, 1500, 2000]
        s, _ = horn(50, 260, 150, fmax=3000, back=30)
        g, i = grooved(50, 260, 150, 1, 20, fmax=3000, start=4, loss=False)
        a, A = compare("smooth", s, fs, s.drive("piston", True))
        b, B = compare("grooved", g, fs, g.drive("piston", True), h_scale=2.6)
        lag = lambda x, y: np.round(-np.angle(x[:, 0] / y[:, 0]) / (2 * np.pi * np.array(fs)) * C0 * 1e3, 1)
        print("extra delay mm: axisymmetric", lag(b, a), " horn-bem", lag(B, A))
        json.dump(dict(f=fs, axi=lag(b, a).tolist(), bem=lag(B, A).tolist()), open(OUT + "check-slow.json", "w"))
    if what == "folded":
        from folded import build
        for d in (160, 120):
            r = json.load(open(OUT + f"folded-folded-{d}.json"))["best"]
            b, _ = build("folded", r["x"], d, fmax=3000)
            compare(f"folded {d}", b, [400, 700, 1100, 1600, 2000], b.drive("piston", True))
    if what == "chamber":
        from chamber import build
        r = json.load(open(OUT + "chamber.json"))
        b, _ = build(np.array(r["chamber"]["x"]))
        compare("chamber", b, [400, 800, 1400, 2200, 3000, 4000], b.drive("cone", True), h_scale=1.5)
    if what == "cardioid":
        from cardioid import geometry
        r = json.load(open(OUT + "cardioid.json"))["best"]
        b = geometry(r["radius"], r["depth"], r["slot_z"], r["slot_w"])
        for t in ("cone", "slot"):
            compare("cardioid " + t, b, [200, 400, 800, 1200], b.drive(t), deg=(0, 90, 180))
