"""Search winners again on a finer mesh and denser frequencies, with timing; and how far the unknowns move them."""
import dataclasses, glob, json, sys
from study import *

OUT = P("../../../runs/mid-horn")
CACHE = {}


def fine_grid(d):
    lo, hi = d.band
    return np.r_[np.geomspace(.6 * lo, hi, 40), np.geomspace(hi, 3.05 * hi, 34)[1:]]


def control(d, mesh):
    k = (d, mesh)
    if k not in CACHE:
        CACHE[k] = solve(direct(d, mesh)[0], d, fine_grid(d))
    return CACHE[k]


def evaluate(arm, d, depth, x, mesh=None):
    mesh = mesh or 3.4 * d.band[1]
    b, i = build(arm, d, depth, np.array(x), mesh)
    r = solve(b, d, fine_grid(d)); m = metrics(r, control(d, mesh), d)
    lv = level(r["p"])
    # Delay from the cone to the mouth plane: the acoustic part only (pressure per cone velocity, less the 90 degrees of a source).
    ph = np.unwrap(np.angle(r["p"][:, 0] / r["v"]))
    f = r["f"]; tau = -np.gradient(ph, 2 * np.pi * f) * C0 * 1e3
    m.update(i, J=cost(m), f=f.tolist(), on=lv[:, 0].tolist(), a30=lv[:, 4].tolist(), a45=lv[:, 6].tolist(), a60=lv[:, 8].tolist(), delay=tau.tolist(),
             xmm=(np.abs(r["v"]) / (2 * np.pi * f) * np.sqrt(2) * 1e3).tolist(), outline=[o.tolist() for o in b.outline])
    m["geom"] = i
    return m, b, r


if __name__ == "__main__":
    rows = []
    for p in sorted(glob.glob(str(OUT / "[68]-*.json"))):
        q = json.load(open(p)); d = DRIVERS[q["driver"]]
        m, b, r = evaluate(q["arm"], d, q["depth"], q["best"]["x"])
        c = r = None
        m.update(driver=q["driver"], arm=q["arm"], limit=q["depth"], x=q["best"]["x"], J_search=q["best"]["J"], evals=sum(map(len, q["J"])), seeds=[min(j) for j in q["J"]])
        rows.append(m)
        print(q["driver"], q["arm"], int(q["depth"]), {k: round(float(m[k]), 1) for k in ("J", "J_search", "ripple", "pat", "low", "sens", "h2", "h3", "dx", "tilt", "depth", "path", "mouth", "width")}, np.round(m["beam"]).astype(int), flush=True)
    base = {k: dict(f=fine_grid(d).tolist(), on=level(control(d, 3.4 * d.band[1])["p"][:, 0]).tolist()) for k, d in DRIVERS.items()}
    json.dump(dict(rows=rows, direct=base), open(OUT / "finals.json", "w"), default=float)
