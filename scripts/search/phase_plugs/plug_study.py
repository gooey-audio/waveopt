"""What does the plug itself earn in front of a cone, apart from its chamber? 8NSM64, 560 mm front, round-two score.

    control <depth> <solves> <seed>   the round-two search with the plug forbidden: chamber and choke only, tuned as hard
    ablate                            the tuned plugged horns with the plug taken out, or its size and gap changed
    check3d <depth> <seed>            a control horn against horn-bem in 3-D (WAVEOPT_HORN_BEM, else target/release)

Run from this folder. Results land in runs/phase-plugs (git-ignored); report.py collects them."""
import json, os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "mid_horn"))
from phase_round import *

RUNS = P("../../../runs/phase-plugs"); RUNS.mkdir(parents=True, exist_ok=True)
DOC = P("../../../docs/research/phase-plugs-results.json")
KEYS = ("J2", "ripple", "pat", "low", "sens", "h2c", "h3c", "h2w", "gd", "gd_dev", "width")
D = E8


def dims(x):
    return dict(chamber=2 + 28 * x[6] ** 1.5, choke=2 * (34 + 56 * x[7]), gap=7 + 8 * x[8], rim=.35 + .65 * x[9], nose=.25 + .75 * x[10], plug=bool(x[11] > .2))


def fine(x, depth, curves=False):
    fs = fgrid(D, 27.5); mesh = 4.2 * D.band[1]
    if (D, mesh) not in CACHE: CACHE[(D, mesh)] = solve(direct(D, mesh)[0], D, fs)
    b, i = make("smooth", D, depth, x, mesh); m, r = score(b, D, fs, CACHE[(D, mesh)]); m.update(i)
    out = {k: float(m[k]) for k in KEYS} | dims(x) | dict(beam=m["beam"])
    if curves:
        out.update(x=list(map(float, x)), f=fs.tolist(), on=level(r["p"])[:, 0].tolist(), a45=level(r["p"])[:, 6].tolist(), fb=m["fb"], h2f=m["h2f"], h3f=m["h3f"], gdf=m["gdf"], outline=[o.tolist() for o in b.outline])
    return out


def control(depth, evals, seed):
    fs = fgrid(D); mesh = 2.8 * D.band[1]; r0 = solve(direct(D, mesh)[0], D, fs)
    rng = np.random.default_rng(seed); best = None; sig = .2; k = 0
    while k < evals:
        x = rng.random(12) if best is None or k < evals // 3 else np.clip(best[1] + sig * rng.normal(size=12) * (rng.random(12) < .45), 0, 1)
        x[11] = 0
        try: b, _ = make("smooth", D, depth, x, mesh)
        except ValueError: continue
        k += 1; m, _ = score(b, D, fs, r0)
        if best is None or m["J2"] < best[0]: best = (m["J2"], x); sig = min(.25, 1.25 * sig)
        else: sig = max(.03, .97 * sig)
    m = fine(best[1], depth, True) | dict(J_search=best[0], evals=evals, seed=seed, depth=depth)
    json.dump(m, open(RUNS / f"control-{depth:.0f}-{seed}.json", "w"), default=float)
    print("control", int(depth), seed, {k: round(m[k], 1) for k in KEYS + ("chamber", "choke")}, np.round(m["beam"]).astype(int), flush=True)


def ablate():
    out = {}
    for depth, seed in ((160, 1), (160, 2), (220, 1), (220, 2)):
        raw = OUT / f"round2-smooth-{depth}-{seed}.json"
        x = json.load(open(raw))["x"] if raw.exists() else json.load(open(DOC))["cone"][f"plug-{depth}-{seed}"]["x"]; rows = {}
        def go(lab, **kw):
            y = list(x)
            for i, v in kw.items(): y[int(i[1:])] = v
            try: rows[lab] = fine(y, depth, lab in ("as tuned", "plug removed"))
            except ValueError as e: rows[lab] = dict(error=str(e)); print(depth, seed, lab, e, flush=True); return
            print(depth, seed, lab, {k: round(rows[lab][k], 1) for k in KEYS}, flush=True)
        go("as tuned"); go("plug removed", x11=0.)
        for r in (.35, .45, .55, .65, .75, .85): go(f"rim {r:.2f}", x9=(r - .35) / .65)
        for g in (7, 9, 11, 13, 15): go(f"gap {g} mm", x8=(g - 7) / 8)
        out[f"{depth}-{seed}"] = rows
        json.dump(out, open(RUNS / "ablate.json", "w"), default=float)


def check3d(depth, seed):
    from axibem import solve_3d
    x = json.load(open(RUNS / f"control-{depth}-{seed}.json"))["x"]
    b, _ = make("smooth", D, depth, x, 2.8 * D.band[1]); b.lossy[:] = False
    c = b.drive("cone", True); F = np.r_[np.geomspace(300, 1400, 6), 1700, 2000, 2400, 2800]; deg = (0, 30, 60)
    A = np.array([b.solve(f, [c]).far(deg)[:, 0] for f in F])
    B, n = solve_3d(b, F, c, deg, exe=os.environ.get("WAVEOPT_HORN_BEM", "../../../target/release/horn-bem"), h_scale=1.)
    e = 20 * np.log10(abs(B / A)); print(n, "triangles", np.round(F), "on axis", np.round(e[:, 0], 1), "worst angle", np.round(abs(e).max(1), 1), flush=True)
    json.dump(dict(f=F.tolist(), triangles=n, dB=e.tolist()), open(RUNS / f"check3d-control-{depth}-{seed}.json", "w"))


if __name__ == "__main__":
    if sys.argv[1] == "control": control(float(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]))
    elif sys.argv[1] == "check3d": check3d(int(sys.argv[2]), int(sys.argv[3]))
    else: ablate()
