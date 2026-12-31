"""Probe 2b: the smooth horn that a grooved horn imitates, by response (on axis and at 30 degrees) and by delay."""
import json
import numpy as np
from axibem import *
from geometry import horn
from slow_wall import grooved, response

fs = np.geomspace(300, 2000, 30)
lib = {}
for d in range(150, 271, 10):
    b, _ = horn(50, 260, d, fmax=3000, back=30)
    lib[d] = response(b, fs, (0, 30))
lev = lambda h: 20 * np.log10(abs(h))
out = dict(f=fs.tolist(), lib={d: [lev(h)[:, 0].tolist(), lev(h)[:, 1].tolist()] for d, h in lib.items()}, rows=[])
for sigma, dmax in ((.5, 10), (.5, 20), (1, 20), (1, 27), (2, 27), (1, 35)):
    b, i = grooved(50, 260, 150, sigma, dmax, fmax=3000, start=4)
    H = response(b, fs, (0, 30))
    r = dict(sigma=sigma, dmax=dmax, outer=i["outer"], L=[lev(H)[:, 0].tolist(), lev(H)[:, 1].tolist()])
    for top in (1200, 1600, 2000):
        m = fs <= top
        e = {d: float(np.sqrt(np.mean((lev(H) - lev(h))[m] ** 2))) for d, h in lib.items()}
        d = min(e, key=e.get)
        r[str(top)] = (d, round(e[d], 2), round(e[150], 2))
    gd = lambda h: -np.gradient(np.unwrap(np.angle(h[:, 0])), 2 * np.pi * fs) * C0 * 1e3
    r["gd_extra"] = np.round((gd(H) - gd(lib[150])), 0).tolist()
    out["rows"].append(r)
    print(sigma, dmax, "outer %.0f" % i["outer"], {k: r[k] for k in ("1200", "1600", "2000")}, "low 300-450", np.round((lev(H) - lev(lib[150]))[fs < 450, 0].mean(), 1), flush=True)
json.dump(out, open("../../../runs/shape-probes/slow_equiv.json", "w"))
