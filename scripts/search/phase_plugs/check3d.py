"""Refined horns against horn-bem in 3-D, on the frequencies where a chamber mode would show.

    check3d.py <polish-*.json> ...     WAVEOPT_HORN_BEM names the solver (default target/release/horn-bem)"""
import json, os, sys, time
from band_search import *
from axibem import solve_3d

EXE = os.environ.get("WAVEOPT_HORN_BEM", str(P(__file__).resolve().parents[3] / "target/release/horn-bem"))

if __name__ == "__main__":
    for path in sys.argv[1:]:
        m = json.loads(open(path).read()); d = driver(m["driver"]); hi = m["hi"]; t = time.time()
        b = horn(d, m["depth"], m["dims"], 1.5 * hi); c = b.drive("cone", True); F = np.r_[400, 800, np.linspace(.55, 1, 6) * hi]; deg = (0, 30, 45)
        A = np.array([b.solve(f, [c]).far(deg)[:, 0] for f in F]); B, n = solve_3d(b, F, c, deg, exe=EXE)
        e = 20 * np.log10(abs(B / A))
        print(P(path).stem, n, "triangles", "%.0fs" % (time.time() - t), "\n  Hz", np.round(F), "\n  axis", np.round(e[:, 0], 2), "\n  30  ", np.round(e[:, 1], 2), "\n  45  ", np.round(e[:, 2], 2), flush=True)
        P(path).with_name(P(path).stem + "-3d.json").write_text(json.dumps(dict(f=F.tolist(), deg=deg, triangles=n, dB=e.tolist())))
