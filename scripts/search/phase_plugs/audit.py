"""Look between the search's frequencies: refined horns on a 10 Hz grid, for narrow modes that a coarse grid steps over.

    audit.py <polish-*.json> ...
`notch`: deepest point of the 0-30 degree level under its own 300 Hz running median. The walls near it are then given
their viscous and thermal losses, which the search leaves out."""
import sys
from band_search import *
import study


def notch(fs, w):
    n = max(3, int(150 / (fs[1] - fs[0]))); e = np.array([w[i] - np.median(w[max(0, i - n):i + n + 1]) for i in range(len(w))]); e[fs < 2 * fs[0]] = 0; i = int(np.argmin(e))      # the roll-off at the bottom is not a notch
    return float(fs[i]), float(e[i]), float((e < -1).sum() * (fs[1] - fs[0]))


def window(r): return 10 * np.log10(np.mean(10 ** (level(r["p"])[:, :5] / 10), 1))


if __name__ == "__main__":
    for path in sys.argv[1:]:
        m = json.loads(open(path).read()); d = driver(m["driver"]); lo, hi = d.band[0], m["hi"]
        b = horn(d, m["depth"], m["dims"], 2.6 * hi); n = int((hi - lo) / 10) + 1
        s, r = measure(b, d, lo, hi, n); f0, dip, wide = notch(r["f"], r["win"])
        fs = np.arange(f0 - 60, f0 + 61, 10.); b.lossy[:] = b.tag != "cone"; lossy = window(study.solve(b, d, fs)); b.lossy[:] = False; bare = window(study.solve(b, d, fs))
        out = dict(J_10Hz=s["J"], J_saved=m["J"], ripple=s["ripple"], gd_dev=s["gd_dev"], notch_hz=f0, notch_db=dip, notch_width_hz=wide, min_lossless=float(bare.min()), min_lossy=float(lossy.min()), f=r["f"].tolist(), win=r["win"].tolist())
        print(P(path).stem, {k: round(v, 2) for k, v in out.items() if not isinstance(v, list)}, flush=True)
        P(path).with_name(P(path).stem + "-audit.json").write_text(json.dumps(out))
