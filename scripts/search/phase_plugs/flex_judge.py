"""The horns tuned for a rigid cone, played by cones that bend. Nothing is retuned.

    flex_judge.py <run stems...>      e.g. polish-8-plug-160-2600-0; needs cones.json from fit_cone.py
Cones: three different fits at the assumed depth, plus the best with its stiffness 25 % down and up."""
import sys
from multiprocessing import Pool
import throat
from band_search import *
from flex import *


def cones(dish=driver(KEY).dish, n=3):
    """The best fit, then the next ones whose paper differs by 5 % or more in sound speed or thickness."""
    out = []
    for r in json.loads((RUNS / f"cones{TAG}.json").read_text())["cones"]:
        c = r["cone"]; k = np.log([np.sqrt(c["E"] / c["rho"]), c["t"]])
        if r["dish"] == dish and all(abs(k - q).max() > .05 for q, _ in out): out.append((k, (Cone(**c), r["le"])))
    return [q for _, q in out[:n]]


def flex_measure(d, c, le, air):
    """throat.measure with this cone in place of the rigid one."""
    e = dataclasses.replace(d, le=le); r = respond(e, c, air); keep = throat.solve; throat.solve = lambda b, d, fs: r
    try: return measure(air.b, e, air.fs[0], air.fs[-1], len(air.fs))
    finally: throat.solve = keep


def judge(stem):
    m = json.loads((RUNS / f"{stem}.json").read_text()); d = driver(KEY); fs = np.linspace(d.band[0], m["hi"], int((m["hi"] - d.band[0]) / 20) + 1)
    b = horn(d, DEPTH, m["dims"], 1.8 * m["hi"]); air = Air(b, fs); C = cones(); c0, l0 = C[0]
    cases = {"rigid": None} | {f"fit {i + 1}": c for i, c in enumerate(C)} | {"fit 1, E -25 %": (dataclasses.replace(c0, E=.75 * c0.E), l0), "fit 1, E +25 %": (dataclasses.replace(c0, E=1.25 * c0.E), l0)}
    out = {}
    for n, c in cases.items():
        s, r = measure(b, d, d.band[0], m["hi"], len(fs)) if c is None else flex_measure(d, *c, air); out[n] = {k: s[k] for k in ("J", "ripple", "pat", "low", "top", "sens", "dip", "gd_dev")} | dict(win=r["win"].tolist(), f=fs.tolist())
    return stem, out


if __name__ == "__main__":
    F = RUNS / f"flex{TAG}-judge.json"; D = json.loads(F.read_text()) if F.exists() else {}
    with Pool(2) as p:
        for s, o in p.imap(judge, sys.argv[1:]):
            D[s] = o; print(s); [print("   %-16s" % n, {k: round(v[k], 2) for k in ("J", "ripple", "pat", "low", "top", "sens", "dip")}) for n, v in o.items()]
    F.write_text(json.dumps(D))
