"""Plug against no plug again, tuned with a cone that bends.

    flex_search.py <evals> <tops> <seeds>     e.g. 300 2200,2600 1,2     ARMS, WORKERS as in band_search.py; DRIVER=6 for the 6 in
Each horn is scored on three cones (best data-sheet fit, stiffness 25 % down and up) and the mean counts, so a horn cannot win
by cancelling one exact breakup. GOAL=loud drops the penalty on a sloping response and counts the top octave's level double
(an equaliser can flatten a slope, but not add efficiency); those runs are saved as loud-*.json. The winner is then judged on a 10 Hz grid, also on cones the search never saw."""
import os, sys, time
from multiprocessing import Pool
from flex_judge import *

C = cones(); c0, l0 = C[0]; E = lambda s: (dataclasses.replace(c0, E=s * c0.E), l0)
SEEN = {"fit 1": C[0], "E -25 %": E(.75), "E +25 %": E(1.25)}
UNSEEN = {"fit 3": C[2], "E -12 %": E(.88), "E +12 %": E(1.12), "thicker 10 %": (dataclasses.replace(c0, t=1.1 * c0.t), l0)}

if KEY == "6":      # the best 6 in fits put 6 g, their limit, in the surround; judge also on the best one with a lighter surround
    q = next(r for r in json.loads((RUNS / "cones6.json").read_text())["cones"] if r["dish"] == driver(KEY).dish and r["cone"]["rim_m"] < 3e-3)
    UNSEEN["light surround"] = (Cone(**q["cone"]), q["le"])

LOUD = os.environ.get("GOAL") == "loud"


def goal(m): return m["J"] if not LOUD else m["J"] - .3 * max(0, m["tilt"] - 8) - .25 * (m["top"] - 100)


def run(job):
    arm, hi, seed, evals = job; out = RUNS / f"{'loud' if LOUD else 'flex'}{TAG}-{arm}-{hi}-{seed}.json"
    if out.exists(): return json.loads(out.read_text())
    d = driver(KEY); lo = d.band[0]; fs = np.linspace(lo, hi, int((hi - lo) / 50) + 1); t = time.time()
    def fun(x):
        try: b = horn(d, DEPTH, dims(d, DEPTH, x, arm), 1.5 * hi)
        except ValueError: return None
        air = Air(b, fs); return float(np.mean([goal(flex_measure(d, *c, air)[0]) for c in SEEN.values()]))
    J, x = cma(fun, NK[arm], evals, seed); k = dims(d, DEPTH, x, arm); b = horn(d, DEPTH, k, 2.2 * hi)
    fine = np.linspace(lo, hi, int((hi - lo) / 10) + 1); air = Air(b, fine); R = {}; W = {}
    for n, c in (SEEN | UNSEEN).items():
        s, r = flex_measure(d, *c, air); R[n] = {q: s[q] for q in ("J", "ripple", "pat", "low", "top", "sens", "dip", "tilt", "gd_dev")}; W[n] = r["win"].tolist()
        if n == "fit 1": a45 = (r["lv"][:, 6] - r["lv"][:, 0]).tolist()
    m = dict(driver=KEY, arm=arm, depth=DEPTH, hi=hi, seed=seed, evals=evals, J_search=J, seen=float(np.mean([goal(R[n]) for n in SEEN])), unseen=float(np.mean([goal(R[n]) for n in UNSEEN])),
             cones=R, x=x.tolist(), dims=k, f=fine.tolist(), win=W, a45=a45, outline=[o.tolist() for o in b.outline], secs=time.time() - t)
    out.write_text(json.dumps(m, default=float)); return m


if __name__ == "__main__":
    L = lambda s: [int(q) for q in s.split(",")]
    jobs = [(a, hi, s, int(sys.argv[1])) for s in L(sys.argv[3]) for hi in L(sys.argv[2])[::-1] for a in os.environ.get("ARMS", "none,plug,wavy").split(",")]
    with Pool(int(os.environ.get("WORKERS", 2))) as p:
        for m in p.imap_unordered(run, jobs):
            f = m["cones"]["fit 1"]; print(m["hi"], m["arm"], m["seed"], {q: round(m[q], 2) for q in ("J_search", "seen", "unseen")}, {q: round(f[q], 2) for q in ("ripple", "pat", "low", "top", "sens", "dip")}, {q: np.round(v, 1).tolist() for q, v in m["dims"].items()}, "%.0fs" % m["secs"], flush=True)
