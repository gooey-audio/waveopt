"""Second round, scored on what a mid horn for a three-way needs: even level, held pattern, steady delay, and harmonics
judged by their clipped mean and their worst point, so deep nulls and stop bands earn nothing extra. 560 mm front."""
import dataclasses
from finals import *

E8 = dataclasses.replace(DRIVERS["8"], outer=560)
ROUND = dict(smooth=("plug", 12, True), wavy=("plug", 12, False), groove=("groove", 14, True), fold=("fold", 15, False), open=("open", 6, True))


def fgrid(d, step=55.):
    lo, hi = d.band
    return np.r_[np.arange(lo, hi + 1, step), np.geomspace(hi, 3 * hi, 14)[1:]]


def score(b, d, fs, r0):
    r = solve(b, d, fs); m = metrics(r, r0, d)
    k = fs <= d.band[1]; f = fs[k]
    gd = -np.gradient(np.unwrap(np.angle(r["p"][k, 0])), 2 * np.pi * f) * C0 * 1e3
    u = (f > 1.5 * d.band[0]) & (f < .93 * d.band[1]); q = np.log(f[u])
    m["gd_dev"] = float(np.sqrt(np.mean((gd[u] - np.polyval(np.polyfit(q, gd[u], 1), q)) ** 2))); m["gd"] = float(gd[(f > .7 * d.band[1]) & (f < .93 * d.band[1])].mean())
    h2, h3 = np.array(m["h2f"]), np.array(m["h3f"])
    m["h2c"], m["h3c"], m["h2w"] = float(np.maximum(h2, -25).mean()), float(np.maximum(h3, -35).mean()), float(h2.max())
    m["J2"] = m["ripple"] + m["pat"] - .25 * m["low"] + 25 + .06 * m["h2c"] + .03 * m["h3c"] + .15 * max(0, m["h2w"]) + m["gd_dev"] / 40 + .3 * max(0, m["tilt"] - 8)
    m["gdf"] = [f.tolist(), gd.tolist()]
    return m, r


def make(name, d, depth, x, mesh):
    arm, n, smooth = ROUND[name]
    x = np.array(x, float)
    if smooth: x[2:5] = .5
    return build(arm, d, depth, x, mesh)


if __name__ == "__main__":
    name, depth, evals, seed = sys.argv[1], float(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
    d = E8; mesh = 2.8 * d.band[1]; fs = fgrid(d); r0 = solve(direct(d, mesh)[0], d, fs)
    rng = np.random.default_rng(seed); n = ROUND[name][1]; best = None; sig = .2; k = miss = 0
    while k < evals and miss < 30000:
        x = rng.random(n) if best is None or k < evals // 3 else np.clip(np.array(best["x"]) + sig * rng.normal(size=n) * (rng.random(n) < .45), 0, 1)
        try: b, i = make(name, d, depth, x, mesh)
        except ValueError: miss += 1; continue
        k += 1; m, _ = score(b, d, fs, r0); m.update(i, x=x.tolist())
        if best is None or m["J2"] < best["J2"]: best = m; sig = min(.25, 1.25 * sig)
        else: sig = max(.03, .97 * sig)
    # judged on a finer mesh and grid
    fs = fgrid(d, 27.5); mesh = 4.2 * d.band[1]
    b, i = make(name, d, depth, best["x"], mesh); m, r = score(b, d, fs, solve(direct(d, mesh)[0], d, fs)); lv = level(r["p"])
    m.update(i, x=best["x"], J_search=best["J2"], name=name, limit=depth, seed=seed, evals=evals, f=fs.tolist(), on=lv[:, 0].tolist(), a45=lv[:, 6].tolist(), outline=[o.tolist() for o in b.outline],
             xmm=(np.abs(r["v"]) / (2 * np.pi * fs) * np.sqrt(2) * 1e3).tolist())
    json.dump(m, open(OUT / f"round2-{name}-{depth:.0f}-{seed}.json", "w"), default=float)
    print(name, int(depth), seed, {a: round(float(m[a]), 1) for a in ("J2", "J_search", "ripple", "pat", "low", "sens", "tilt", "h2c", "h3c", "h2w", "gd", "gd_dev", "depth", "mouth", "width")}, np.round(m["beam"]).astype(int), flush=True)
