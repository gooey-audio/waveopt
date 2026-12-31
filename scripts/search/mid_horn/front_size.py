"""Is the pattern set by the horn or by the size of the front it sits in? Same search, other cabinet diameters."""
import dataclasses
from finals import *
rows = []
for w in (300, 420, 560):
    e = dataclasses.replace(DRIVERS["8"], outer=w)
    m, _ = min((search("plug", e, 160, 160, s) for s in (1, 2)), key=lambda r: r[0]["J"])
    q, _, _ = evaluate("plug", e, 160, m["x"])
    rows.append(dict(outer=w, **{k: q[k] for k in ("beam", "pat", "low", "ripple", "mouth", "h2")}))
json.dump(rows, open(OUT / "front.json", "w"), default=float); print(rows)
