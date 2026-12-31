"""Horns tuned for bending cones, when the cone's depth or the gaps are not as assumed.

    flex_robust.py <flex-*.json stems>...     Parts stay as drawn; the score is the mean over three cones.
The 6 mm shallower cone is also played with the paper that fits the data sheet at that depth."""
import sys
from flex_search import *
from robust import cases

if __name__ == "__main__":
    F = RUNS / f"flexrobust{TAG}.json"; D = json.loads(F.read_text()) if F.exists() else {}
    for stem in sys.argv[1:]:
        m = json.loads((RUNS / f"{stem}.json").read_text()); hi = m["hi"]; fs = np.linspace(driver(KEY).band[0], hi, int((hi - driver(KEY).band[0]) / 20) + 1); D[stem] = {}
        for n, d, k in cases(driver(KEY), m["dims"]):
            if n.startswith("BL"): continue
            n = n.replace(" deeper", " depth")
            try: b = horn(d, DEPTH, k, 1.8 * hi)
            except ValueError as e: D[stem][n] = str(e); continue
            air = Air(b, fs); D[stem][n] = float(np.mean([flex_measure(d, *c, air)[0]["J"] for c in SEEN.values()]))
            if "-6" in n: D[stem][n + ", own fit"] = float(np.mean([flex_measure(d, *c, air)[0]["J"] for c in cones(d.dish)]))
        print(stem, {a: v if isinstance(v, str) else round(v, 2) for a, v in D[stem].items()}, flush=True)
    F.write_text(json.dumps(D))
