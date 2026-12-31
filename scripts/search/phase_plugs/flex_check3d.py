"""Horns with a bending cone against horn-bem in 3-D: the cone's own ring-by-ring motion drives both.

    flex_check3d.py <flex-*.json stem>     WAVEOPT_HORN_BEM names the solver"""
import sys, time
from check3d import EXE
from flex_search import *
from axibem import solve_3d

if __name__ == "__main__":
    m = json.loads((RUNS / f"{sys.argv[1]}.json").read_text()); d = driver(KEY); hi = m["hi"]; t = time.time(); deg = (0, 30, 45)
    b = horn(d, DEPTH, m["dims"], 1.5 * hi); F = np.linspace(.6, 1, 5) * hi; air = Air(b, F); c, le = C[0]; r = respond(dataclasses.replace(d, le=le), c, air); E3 = []
    for f, u in zip(F, r["un"]):
        v = np.zeros(b.N, complex); v[air.m] = u; A = b.solve(f, [v]).far(deg)[:, 0]
        B, n = solve_3d(b, [f], v, deg, exe=EXE); E3.append(20 * np.log10(abs(B[0] / A)))
    E3 = np.array(E3); print(sys.argv[1], n, "triangles %.0fs" % (time.time() - t), "Hz", F.round().astype(int), "largest dB at 0, 30, 45 deg", np.round(abs(E3).max(0), 2), "\n", np.round(E3, 2).tolist(), flush=True)
    (RUNS / f"{sys.argv[1]}-3d.json").write_text(json.dumps(dict(f=F.tolist(), deg=deg, triangles=n, dB=E3.tolist())))
