"""Does a throat plug widen a cone horn's band? Plug and no plug tuned equally hard, for bands with a rising top.

    band_search.py <driver> <evals> <depths> <tops> <seeds>     e.g. 8 300 110,160 1400,1800,2200 1,2
WORKERS processes (default 2). Each finished run is saved to runs/phase-plugs/band32-*.json and skipped next time."""
import dataclasses, json, os, sys, time
from multiprocessing import Pool
from throat import *
from drivers import DRIVERS

RUNS = P(__file__).resolve().parents[3] / "runs/phase-plugs"
OUTER = {"8": 560, "6": 420}


def driver(key): return dataclasses.replace(DRIVERS[key], outer=OUTER[key])


def run(job):
    key, arm, depth, hi, seed, evals = job
    out = RUNS / f"band32-{key}-{arm}-{depth}-{hi}-{seed}.json"
    if out.exists(): return json.loads(out.read_text())
    d = driver(key); lo = d.band[0]; t = time.time()
    def fun(x):
        try: b = horn(d, depth, dims(d, depth, x, arm), 1.5 * hi)
        except ValueError: return None
        return measure(b, d, lo, hi, 32)[0]["J"]
    J, x = cma(fun, NK[arm], evals, seed)
    k = dims(d, depth, x, arm); b = horn(d, depth, k, 2.6 * hi); m, r = measure(b, d, lo, hi, 60)      # finer mesh and grid
    m.update(driver=key, arm=arm, depth=depth, hi=hi, seed=seed, evals=evals, J_search=J, x=x.tolist(), dims=k, width=b.width, f=r["f"].tolist(), win=r["win"].tolist(), lv=r["lv"].tolist(), outline=[o.tolist() for o in b.outline], secs=time.time() - t)
    out.write_text(json.dumps(m, default=float)); return m


if __name__ == "__main__":
    key, evals = sys.argv[1], int(sys.argv[2]); L = lambda s: [int(q) for q in s.split(",")]
    jobs = [(key, a, dp, hi, s, evals) for s in L(sys.argv[5]) for hi in L(sys.argv[4]) for dp in L(sys.argv[3]) for a in os.environ.get("ARMS", "none,plug").split(",")]
    RUNS.mkdir(parents=True, exist_ok=True)
    with Pool(int(os.environ.get("WORKERS", 2))) as p:
        for m in p.imap_unordered(run, jobs):
            print(m["arm"], m["depth"], m["hi"], m["seed"], {q: round(m[q], 2) for q in ("J", "J_search", "ripple", "pat", "low", "top", "sens", "dip", "tilt", "gd_dev")}, {q: np.round(v, 2).tolist() for q, v in m["dims"].items()}, "%.0fs" % m["secs"], flush=True)
