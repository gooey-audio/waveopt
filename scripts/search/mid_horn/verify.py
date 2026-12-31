"""Checks on the refined horns: what each feature earns, 3-D agreement, build errors, travel limits, timing, and a compression driver."""
import dataclasses
from finals import *
from axibem import solve_3d
from folded import law
from geometry import horn

KEYS = ("ripple", "pat", "low", "sens", "h2", "h3", "dx", "tilt")
short = lambda m: {k: round(float(m[k]), 1) for k in KEYS}


def check3d(b, d, fs, deg=(0, 30, 60)):
    b.lossy[:] = False
    hs = 2.0 if b.N > 100 else 1.0
    c = b.drive("cone", True)
    A = np.array([b.solve(f, [c]).far(deg)[:, 0] for f in fs])
    B, n = solve_3d(b, fs, c, deg, exe="../../../target/release/horn-bem", h_scale=hs)
    return (20 * np.log10(np.abs(B / A))).tolist(), n


def main():
    out = {}
    for key, arm, depth in (("8", "plug", 160), ("8", "groove", 160), ("8", "fold", 160), ("6", "plug", 130), ("6", "groove", 130)):
        d = DRIVERS[key]; q = json.load(open(OUT / f"refined-{key}-{arm}-{depth}.json")); x = q["x"]; name = f"{key}-{arm}-{depth}"
        m, b, r = evaluate(arm, d, depth, x)
        print("\n==", name, short(m), "depth %.0f path %.0f mouth %.0f passage %.1f" % (m["depth"], m["path"], m["mouth"], m["width"]), np.round(m["beam"]).astype(int))
        c = b.outline
        rec = dict(final=m, x=x, dishes=q["dishes"], variants={})
        k = d.a / 83.7
        rec["dims"] = dict(chamber=2 + 28 * x[6] ** 1.5, choke=2 * k * (34 + 56 * x[7]), plug=x[11] > .2, gap=7 + 8 * x[8], plug_d=2 * (.35 + .65 * x[9]) * (d.a - 3), roll=6 + 40 * x[5] ** 2)
        if arm == "groove": rec["dims"].update(groove_max=6 + 34 * x[12], sigma=.3 + 2 * x[13])
        print("dims", {a: round(float(v), 1) for a, v in rec["dims"].items()})
        var = {}
        if arm == "groove": var["grooves filled"] = ("plug", d, x)
        if x[11] > .2: y = list(x); y[11] = 0; var["plug removed"] = (arm, d, y)
        for lab, i, s in (("chamber +1.5 mm", 6, None), ("choke +3 mm diameter", 7, 3 / (2 * k * 56))):
            y = list(x)
            y[i] = ((28 * x[6] ** 1.5 + 1.5) / 28) ** (1 / 1.5) if s is None else x[7] + s
            var[lab] = (arm, d, y)
        if arm == "groove": y = list(x); y[12] += 2 / 34; var["grooves up to 2 mm deeper"] = (arm, d, y)
        for lab, f in (("BL -10 %", dict(bl=d.bl * .9)), ("moving mass +10 %", dict(mms=d.mms * 1.1))): var[lab] = (arm, dataclasses.replace(d, **f), x)
        for lab, (a, e, y) in var.items():
            try: v, _, _ = evaluate(a, e, depth, y)
            except ValueError as err: print(" ", lab, "not buildable:", err); continue
            rec["variants"][lab] = short(v) | dict(h2f=v["h2f"], h3f=v["h3f"], on=v["on"], delay=v["delay"]); print("  %-28s" % lab, short(v))
        fs = np.r_[np.geomspace(d.band[0], d.band[1], 5), 2 * d.band[1] * np.array([.7, 1])]
        rec["check3d"], n = check3d(evaluate(arm, d, depth, x, 2 * d.band[1])[1], d, fs); rec["check3d_f"] = fs.tolist()
        print("  3-D, triangles", n, "largest dB", np.round(np.abs(rec["check3d"]).max(1), 2))
        f, xm, on = np.array(m["f"]), np.array(m["xmm"]), np.array(m["on"])
        lim = on + 20 * np.log10(d.xmax / xm)
        i = [int(np.argmin(abs(f - q))) for q in (d.band[0], 500, 800)]
        rec["xmax_spl"] = lim[i].tolist(); print("  level at Xmax", np.round(lim[i]), "delay mm at", [(int(f[j]), round(m["delay"][j])) for j in range(8, 40, 6)])
        out[name] = rec
    # A 2 in exit on a long round horn: air moved for 105 dB at 1 m, and the same for the cones.
    fs = np.array([300, 400, 500, 700, 1000, 1400.])
    b, _ = horn(50, 400, 330, prof=law(50, 400, 330, .7, (0, 0, 0)), fmax=3000)
    v = b.drive("piston", True); U = b.flow(v); P105 = 20e-6 * 10 ** (105 / 20)
    vol = [float(P105 / abs(b.solve(f, [v]).far([0])[0, 0]) * U * np.sqrt(2) / (2 * np.pi * f) * 1e6) for f in fs]
    out["two_inch"] = dict(f=fs.tolist(), peak_cm3=vol)
    print("\n2 in throat, 330 mm horn, peak cm3 for 105 dB:", np.round(vol, 2), " mm for an 80 cm2 diaphragm:", np.round(np.array(vol) / 80 * 10, 2))
    for n in ("8-plug-160", "8-fold-160"):
        m = out[n]["final"]; x105 = np.interp(fs, m["f"], np.array(m["xmm"]) * 10 ** ((105 - np.array(m["on"])) / 20)); print(n, "mm for 105 dB", np.round(x105, 2))
    json.dump(out, open(OUT / "verify.json", "w"), default=float)


main()
