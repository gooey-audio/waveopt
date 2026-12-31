"""Why the plug helps: the tuned plugged horn, then the plug removed (the horn keeps its area law), and its size and the lip changed.

    why.py <band32-*.json or polish-*.json>"""
import json, sys
from band_search import *

if __name__ == "__main__":
    m = json.loads(open(sys.argv[1]).read()); d = driver(m["driver"]); hi = m["hi"]; dp = m["depth"]; k0 = m["dims"]; out = {}
    bare = {a: v for a, v in k0.items() if a not in ("rp", "gap", "nose", "blunt")}
    cases = {"as tuned": k0, "plug out, same air": bare} | {f"plug radius {s:.0%}": k0 | dict(rp=s * k0["rp"]) for s in (.5, .75, 1.15)} | {f"gap {g:+d} mm": k0 | dict(gap=k0["gap"] + g) for g in (-1, 1, 3)} | {"no lip": k0 | dict(lip=d.a + 8)}
    for n, k in cases.items():
        try: b = horn(d, dp, k, 1.8 * hi)
        except ValueError as e: print(f"{n:22s}", e); continue
        s, r = measure(b, d, d.band[0], hi, 40); out[n] = {a: s[a] for a in ("J", "ripple", "pat", "low", "top", "sens", "dip")} | dict(f=r["f"].tolist(), win=r["win"].tolist())
        print(f"{n:22s}", {a: round(s[a], 2) for a in ("J", "ripple", "pat", "low", "top", "sens", "dip")}, flush=True)
    P(sys.argv[1]).with_name(P(sys.argv[1]).stem + "-why.json").write_text(json.dumps(out))
