"""Refine a search winner on the fine mesh, scored over three assumed cone depths (B&C does not publish it)."""
import dataclasses
from finals import *

DISH = (-8, 0, 8)


def spread(arm, d, depth, x, mesh, dishes=DISH):
    ms = []
    for q in dishes:
        e = dataclasses.replace(d, dish=d.dish + q)
        k = (e, mesh)
        if k not in CACHE:
            CACHE[k] = solve(direct(e, mesh)[0], e, grid(e, 19))
        b, i = build(arm, e, depth, np.array(x), mesh)
        m = metrics(solve(b, e, grid(e, 19)), CACHE[k], e); m.update(i, J=cost(m)); ms.append(m)
    return ms


if __name__ == "__main__":
    key, arm, depth, evals = sys.argv[1], sys.argv[2], float(sys.argv[3]), int(sys.argv[4])
    d = DRIVERS[key]; mesh = 3.2 * d.band[1]
    x = np.array(json.load(open(OUT / f"{key}-{arm}-{depth:.0f}.json"))["best"]["x"])
    J = lambda ms: float(np.mean([m["J"] for m in ms]) + .5 * np.ptp([m["J"] for m in ms]))
    try: best = spread(arm, d, depth, x, mesh); j = J(best)
    except ValueError: best, j = None, 1e9
    j0 = j; rng = np.random.default_rng(4); sig = .1; n = 0
    while n < evals:
        y = np.clip(x + sig * rng.normal(size=len(x)) * (rng.random(len(x)) < .4), 0, 1)
        try: ms = spread(arm, d, depth, y, mesh)
        except ValueError: continue
        n += 1
        if J(ms) < j: x, j, best, sig = y, J(ms), ms, min(.2, 1.3 * sig)
        else: sig = max(.02, .96 * sig)
    json.dump(dict(driver=key, arm=arm, depth=depth, x=x.tolist(), J0=j0, J=j, evals=evals, dishes=[{k: m[k] for k in ("J", "ripple", "pat", "low", "sens", "h2", "h3", "dx", "tilt")} for m in best]), open(OUT / f"refined-{key}-{arm}-{depth:.0f}.json", "w"), default=float)
    print(key, arm, depth, "J %.2f -> %.2f" % (j0, j), [{k: round(float(m[k]), 1) for k in ("ripple", "pat", "low", "sens", "h2", "h3", "tilt")} for m in best], flush=True)
