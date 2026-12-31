"""Round-two finalists: 3-D agreement in band and at harmonics, unknown cone depth, and build errors."""
from phase_round import *
from axibem import solve_3d
name, seed, depth = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
q = json.load(open(OUT / f"round2-{name}-{depth}-{seed}.json")); x = q["x"]; d = E8; fs = fgrid(d); mesh = 3 * d.band[1]
def run(e, y):
    k = (e, mesh)
    if k not in CACHE: CACHE[k] = solve(direct(e, mesh)[0], e, fs)
    b, _ = make(name, e, depth, y, mesh); return score(b, e, fs, CACHE[k])[0]
KEY = ("ripple", "pat", "low", "sens", "h2c", "h3c", "h2w", "gd", "gd_dev")
def mod(i, dv): y = list(x); y[i] += dv; return y
ch = 2 + 28 * x[6] ** 1.5
cases = {"as designed": (d, x), "cone 8 mm shallower": (dataclasses.replace(d, dish=d.dish - 8), x), "cone 8 mm deeper": (dataclasses.replace(d, dish=d.dish + 8), x),
         "chamber +1.5 mm": (d, mod(6, ((ch - .5) / 28) ** (1 / 1.5) - x[6])), "choke +3 mm": (d, mod(7, 1.5 / 56)), "BL -10 %": (dataclasses.replace(d, bl=.9 * d.bl), x)}
if name == "groove": cases |= {"groove limit +2 mm": (d, mod(12, 2 / 34)), "groove limit -2 mm": (d, mod(12, -2 / 34)), "grooves filled": (d, None)}
out = {}
for lab, (e, y) in cases.items():
    try:
        if y is None:
            b, _ = build("plug", e, depth, np.r_[x[:2], .5, .5, .5, x[5:12]], mesh); m = score(b, e, fs, CACHE[(e, mesh)])[0]
        else: m = run(e, y)
    except ValueError as err: print(lab, err); continue
    out[lab] = {k: float(m[k]) for k in KEY}; print(name, seed, lab, {k: round(v, 1) for k, v in out[lab].items()}, flush=True)
b, _ = make(name, d, depth, x, 2.8 * d.band[1]); b.lossy[:] = False
c = b.drive("cone", True); F = np.r_[np.geomspace(300, 1400, 6), 1700, 2000, 2400, 2800]; deg = (0, 30, 60)
A = np.array([b.solve(f, [c]).far(deg)[:, 0] for f in F])
for hs in ((1.3, 2.2) if b.N > 100 else (1.,)):
    B, n = solve_3d(b, F, c, deg, exe="../../../target/release/horn-bem", h_scale=hs)
    e = 20 * np.log10(abs(B / A)); print(name, "3-D", n, "triangles, on axis", np.round(e[:, 0], 1), "worst angle", np.round(abs(e).max(1), 1), flush=True); out[f"3d_{n}"] = e.tolist()
print("rel level on axis per unit velocity", np.round(20 * np.log10(abs(A[:, 0]))))
json.dump(out | dict(f3d=F.tolist()), open(OUT / f"checks2-{name}-{depth}.json", "w"))
