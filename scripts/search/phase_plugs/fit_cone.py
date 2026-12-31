"""Cones that reproduce a driver's published response and impedance, breakup included.

    fit_cone.py <seconds>     two independent fits, side by side; writes runs/phase-plugs/cones.json
The graphs do not fix the cone uniquely, so several different good fits are kept and every horn is judged on all of them.
The response is compared from 700 Hz to 3.6 kHz (5 kHz with DRIVER=6) with one free level offset (the test baffle is unknown below that)."""
import sys, time
from multiprocessing import Pool
from band_search import *
from flex import *

SHEET = json.loads(P(__file__).with_name({"8": "8nsm64", "6": "6nsm51"}[KEY] + "_datasheet.json").read_text())
FS = np.arange(700, {"8": 3601, "6": 5001}[KEY], 50.)
S, Z = (np.interp(FS, SHEET["f"], SHEET[k]) for k in ("spl", "ohm"))
LO = np.array([np.log(1e9), np.log(.25e-3), np.log(300), np.log(.02), np.log(.5e-3), np.log(.3), .1, np.log(.15e-3), np.log(.2e-3)])
HI = np.array([np.log(12e9), np.log(1.2e-3), np.log(1100), np.log(.25), np.log(6e-3), np.log(40), .9, np.log(.7e-3), np.log(2e-3)])


def cone(x):
    y = LO + np.clip(x, 0, 1) * (HI - LO); e = np.exp
    return Cone(E=e(y[0]), t=e(y[1]), rho=e(y[2]), eta=e(y[3]), rim_m=e(y[4]), rim_c=e(y[5]), rim_k=y[6]), e(y[7])


def misfit(x, d, air, full=False):
    c, le = cone(x)
    try: r = respond(dataclasses.replace(d, le=le), c, air, least_coil=4e-3)      # no fit may leave less than 4 g for the voice coil
    except (ValueError, np.linalg.LinAlgError): return 99.
    L = level(r["p"])[:, 0]; o = np.mean(S - L); a = L + o - S; z = 20 * np.log10(abs(r["ze"]) / Z); z -= np.polyval(np.polyfit(np.log(FS), z, 1), np.log(FS))      # coil losses tilt the impedance; its bumps are the cone
    J = float(np.sqrt(np.mean(a**2)) + np.sqrt(np.mean(z**2)) + .1 * max(0, abs(o) - 2))
    return (J, dict(spl_rms=float(np.sqrt(np.mean(a**2))), ohm_rms=float(np.sqrt(np.mean(z**2))), offset=float(o), spl=(L + o).tolist(), ohm=abs(r["ze"]).tolist())) if full else J


def fit(job):
    seed, secs = job; d = driver(KEY); out = []; end = time.time() + secs; g = np.random.default_rng(seed)
    airs = {dd: Air(direct(dataclasses.replace(d, dish=d.dish + dd), 1.4 * FS[-1])[0], FS) for dd in (0, -6)}      # cone depth is unknown too
    while time.time() < end:
        dd = [0, -6][len(out) % 2]; e = dataclasses.replace(d, dish=d.dish + dd)
        J, x = cma(lambda x: misfit(x, e, airs[dd]), len(LO), 700, int(g.integers(1 << 30)), lam=14)
        c, le = cone(x); out.append(dict(J=J, dish=e.dish, x=x.tolist(), cone=dataclasses.asdict(c), le=float(le)) | misfit(x, e, airs[dd], True)[1])
    return out


if __name__ == "__main__":
    with Pool(2) as p: R = sorted(sum(p.map(fit, [(1, float(sys.argv[1])), (2, float(sys.argv[1]))]), []), key=lambda r: r["J"])
    (RUNS / f"cones{TAG}.json").write_text(json.dumps(dict(f=FS.tolist(), spl=S.tolist(), ohm=Z.tolist(), cones=R)))
    for r in R[:10]:
        c = r["cone"]; print({k: round(r[k], 2) for k in ("J", "spl_rms", "ohm_rms", "offset")}, "dish", r["dish"], "E %.1f GPa t %.2f mm rho %.0f eta %.3f rim %.1f g %.1f Ns/m k %.2f Le %.2f mH" % (c["E"] / 1e9, c["t"] * 1e3, c["rho"], c["eta"], c["rim_m"] * 1e3, c["rim_c"], c["rim_k"], r["le"] * 1e3), flush=True)
    print(len(R), "fits")
