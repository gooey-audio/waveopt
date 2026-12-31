"""Is it the plug, or the wide opening the plugged searches found? Plug-free horns searched from the loud plugged ones.

    flex_unplug.py <evals>     WORKERS processes (default 2); writes runs/phase-plugs/unplug.json
The plug is taken out (the horn keeps its air's area law), then (1+1) steps retune the horn with the lip opening held at 140 mm or more.
Same three search cones and the same seven judges as flex_search.py; both goals."""
import os, sys
from flex_search import *

D8 = driver("8"); LIP = ((70 / (D8.a + 8)) - .35) / .65 * .9      # the lip knob at a 140 mm opening


def goals(m): return m["J"], m["J"] - .3 * max(0, m["tilt"] - 8) - .25 * (m["top"] - 100)


def unplug(job):
    stem, arm, loud, evals = job; m = json.loads((RUNS / f"{stem}.json").read_text()); hi = m["hi"]; fs = np.linspace(300, hi, int((hi - 300) / 50) + 1)
    x = np.array(m["x"][:6] + ([.5] * 3 if arm == "wavy" else [])); x[3] = max(x[3], LIP); g = np.random.default_rng(7)
    def fun(x):
        try: b = horn(D8, 160, dims(D8, 160, x, arm), 1.5 * hi)
        except ValueError: return 99.
        air = Air(b, fs); return float(np.mean([goals(flex_measure(D8, *c, air)[0])[loud] for c in SEEN.values()]))
    best = (fun(x), x); first = best[0]; s = .12
    for _ in range(evals):
        y = np.clip(best[1] + s * g.normal(size=len(x)) * (g.random(len(x)) < .5), 0, 1); y[3] = max(y[3], LIP); j = fun(y)
        if j < best[0]: best = (j, y); s = min(.25, 1.5 * s)
        else: s = max(.02, .95 * s)
    k = dims(D8, 160, best[1], arm); b = horn(D8, 160, k, 2.2 * hi); fine = np.linspace(300, hi, int((hi - 300) / 10) + 1); air = Air(b, fine)
    S = [flex_measure(D8, *c, air) for c in (SEEN | UNSEEN).values()]; W = np.mean([r["win"] for _, r in S], 0)
    return dict(start=stem, arm=arm, goal="loud" if loud else "score", first=first, J_search=best[0], J=float(np.mean([s["J"] for s, _ in S])), loud=float(np.mean([goals(s)[1] for s, _ in S])),
                ripple=float(np.mean([s["ripple"] for s, _ in S])), pat=float(np.mean([s["pat"] for s, _ in S])), upper=float(W[fine >= 1200].mean()), x=best[1].tolist(), dims=k, f=fine.tolist(), win=W.tolist())


if __name__ == "__main__":
    jobs = [(s, a, l, int(sys.argv[1])) for s in ("flex-plug-2200-2", "loud-plug-2600-2") for a in ("none", "wavy") for l in (0, 1)]
    with Pool(int(os.environ.get("WORKERS", 2))) as p: out = p.map(unplug, jobs, chunksize=1)
    (RUNS / "unplug.json").write_text(json.dumps(out, default=float))
    for r in out: print(r["start"], r["arm"], r["goal"], {q: round(r[q], 2) for q in ("first", "J_search", "J", "loud", "ripple", "pat", "upper")}, {q: np.round(v, 1).tolist() for q, v in r["dims"].items()})
