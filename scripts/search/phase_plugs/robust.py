"""Do the refined horns survive what is not known or not built exactly? Cone depth, gaps, and a softer or weaker driver.

    robust.py <polish-*.json> ...     The horn's own parts stay as drawn; each case changes one thing."""
import sys
from band_search import *


def cases(d, k):
    yield "as designed", d, k
    # The plug and lip are fixed parts, so a different cone changes the gaps under them, not their position.
    for dd in (-6, -3, 3, 6):
        e = dataclasses.replace(d, dish=d.dish + dd); z = lambda q, r: -q.dish * (1 - np.clip((r - q.cap) / (q.a - q.cap), 0, 1)); y = dict(k)
        y["lip_gap"] = k["lip_gap"] + z(d, k["lip"]) - z(e, k["lip"])
        if "rp" in k: y["gap"] = k["gap"] + z(d, k["rp"]) - z(e, k["rp"])
        yield f"cone {dd:+d} mm deeper", e, y
    shift = lambda g: k | {n: k[n] + g for n in ("lip_gap", "rim_gap", "gap") if n in k}
    yield "all gaps +1 mm", d, shift(1)
    yield "BL -10 %", dataclasses.replace(d, bl=.9 * d.bl), k


if __name__ == "__main__":
    for path in sys.argv[1:]:
        m = json.loads(open(path).read()); d0 = driver(m["driver"]); out = {}
        for n, d, k in cases(d0, m["dims"]):
            try: b = horn(d, m["depth"], k, 1.8 * m["hi"])
            except ValueError as e: out[n] = dict(error=str(e)); print(P(path).stem, f"{n:20s}", e, flush=True); continue
            s = measure(b, d, d.band[0], m["hi"], 40)[0]; out[n] = s
            print(P(path).stem, f"{n:20s}", {a: round(s[a], 2) for a in ("J", "ripple", "pat", "top", "sens", "dip")}, flush=True)
        P(path).with_name(P(path).stem + "-robust.json").write_text(json.dumps(out))
