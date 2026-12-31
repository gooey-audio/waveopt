"""Settle plug against no plug: re-score every known design of an arm on one dense grid, then refine from the best few.

    polish.py <driver> <depth> <tops> <evals per start> <starts>     e.g. 8 160 2200,2600 100 2
Both arms get the same number of starts and solves. Reads runs/phase-plugs/band*.json, writes polish-*.json there."""
import glob
from band_search import *


def pool(key, arm, depth):
    X = [m["x"] for p in sorted(glob.glob(str(RUNS / "band*.json"))) for m in [json.loads(open(p).read())] if "x" in m and (m["driver"], m["arm"], m["depth"]) == (key, arm, depth)]
    if arm == "wavy": X += [list(x) + [.5] * 3 for x in pool(key, "none", depth)]      # a plain wall is a wavy one at rest
    return [np.array(x) for x in X]


def cost(key, arm, depth, hi, x, n=32, mesh=1.5):
    d = driver(key)
    try: b = horn(d, depth, dims(d, depth, x, arm), mesh * hi)
    except ValueError: return None
    return measure(b, d, d.band[0], hi, n)[0]["J"]


def refine(job):
    key, arm, depth, hi, evals, rank, x, j0 = job
    g = np.random.default_rng(100 + rank); best = (j0, x); s = .08
    for _ in range(evals):                       # (1+1) steps on a random half of the knobs
        y = np.clip(best[1] + s * g.normal(size=len(x)) * (g.random(len(x)) < .5), 0, 1); j = cost(key, arm, depth, hi, y)
        if j is not None and j < best[0]: best = (j, y); s = min(.2, 1.5 * s)
        else: s = max(.01, .93 * s)
    d = driver(key); k = dims(d, depth, best[1], arm); b = horn(d, depth, k, 2.6 * hi); m, r = measure(b, d, d.band[0], hi, 60)
    m.update(driver=key, arm=arm, depth=depth, hi=hi, rank=rank, evals=evals, J_start=j0, J_search=best[0], x=best[1].tolist(), dims=k, width=b.width, f=r["f"].tolist(), win=r["win"].tolist(), lv=r["lv"].tolist(), outline=[o.tolist() for o in b.outline])
    (RUNS / f"polish-{key}-{arm}-{depth}-{hi}-{rank}.json").write_text(json.dumps(m, default=float)); return m


def rescore(job): return cost(*job)


if __name__ == "__main__":
    key, depth, evals, starts = sys.argv[1], int(sys.argv[2]), int(sys.argv[4]), int(sys.argv[5]); tops = [int(q) for q in sys.argv[3].split(",")]
    with Pool(int(os.environ.get("WORKERS", 2))) as p:
        jobs = []
        for hi in tops:
            for arm in os.environ.get("ARMS", "none,plug").split(","):
                X = pool(key, arm, depth); J = p.map(rescore, [(key, arm, depth, hi, x) for x in X])
                R = sorted(((j, i) for i, j in enumerate(J) if j is not None))
                print(hi, arm, "known designs", len(R), "best", np.round([j for j, _ in R[:4]], 2), flush=True)
                jobs += [(key, arm, depth, hi, evals, n, X[i], j) for n, (j, i) in enumerate(R[:starts])]
        for m in p.imap_unordered(refine, jobs):
            print(m["hi"], m["arm"], m["rank"], {q: round(m[q], 2) for q in ("J_start", "J_search", "J", "ripple", "pat", "low", "top", "sens", "dip", "gd_dev", "width")}, {q: np.round(v, 2).tolist() for q, v in m["dims"].items()}, flush=True)
