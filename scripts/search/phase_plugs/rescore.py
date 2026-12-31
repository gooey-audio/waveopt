"""Every tuned horn, searched or refined, on one 10 Hz grid and one mesh, so no arm gains from the grid it was tuned on.

    rescore.py     WORKERS processes (default 2); writes runs/phase-plugs/rescored.json and keeps what is already there"""
import glob, os
from band_search import *

FILE = RUNS / "rescored.json"


def one(path):
    m = json.loads(open(path).read()); d = driver(m["driver"]); lo, hi = d.band[0], m["hi"]
    b = horn(d, m["depth"], dims(d, m["depth"], m["x"], m["arm"]), 2.6 * hi); s, r = measure(b, d, lo, hi, int((hi - lo) / 10) + 1)
    return P(path).stem, {k: m[k] for k in ("driver", "arm", "depth", "hi")} | s


if __name__ == "__main__":
    old = json.loads(FILE.read_text()) if FILE.exists() else {}
    todo = [p for p in sorted(glob.glob(str(RUNS / "band*-*.json")) + glob.glob(str(RUNS / "polish-*.json"))) if P(p).stem not in old and "x" in json.loads(open(p).read())]
    with Pool(int(os.environ.get("WORKERS", 2))) as p:
        for n, s in p.imap_unordered(one, todo): old[n] = s; FILE.write_text(json.dumps(old))
    G = {}
    for n, s in old.items(): G.setdefault((s["driver"], s["depth"], s["hi"], s["arm"]), []).append((round(s["J"], 2), "refined" if n.startswith("polish") else "search"))
    for k in sorted(G): print(k, "refined", sorted(j for j, t in G[k] if t == "refined"), "search", sorted(j for j, t in G[k] if t == "search"))
