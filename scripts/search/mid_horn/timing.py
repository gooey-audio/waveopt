"""Group delay from the amplifier to the mouth plane, on and off axis: the number a crossover has to match."""
from finals import *
out = {}
for key, arm, depth in (("8", "plug", 160), ("8", "groove", 160), ("8", "fold", 160), ("6", "plug", 130), ("6", "groove", 130), ("8", "direct", 0)):
    d = DRIVERS[key]; f = np.arange(d.band[0] - 25, d.band[1] + 30, 25.)
    cases = [arm] + (["filled"] if arm == "groove" else [])
    for c in cases:
        if arm == "direct": b = direct(d, 2.5 * d.band[1])[0]
        else:
            x = np.array(json.load(open(OUT / f"refined-{key}-{arm}-{depth}.json"))["x"])
            b = build("plug" if c == "filled" else arm, d, depth, x, 2.5 * d.band[1])[0]
        p = solve(b, d, f)["p"]
        g = [-np.gradient(np.unwrap(np.angle(p[:, i])), 2 * np.pi * f) * C0 * 1e3 for i in (0, 4, 6)]
        n = f"{key}-{c}"; out[n] = dict(f=f.tolist(), on=g[0].tolist(), a30=g[1].tolist(), a45=g[2].tolist())
        q = np.linspace(d.band[0], d.band[1], 8)
        print(n, "Hz", q.astype(int), "mm on axis", np.interp(q, f, g[0]).round().astype(int), "30 deg", np.interp(q, f, g[1]).round().astype(int))
json.dump(out, open(OUT / "timing.json", "w"))
