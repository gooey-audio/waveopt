"""Cross-validate horn-bem against BEAT on a preset's quick mesh (dev tool)."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "python"))
from waveopt_studio import geometry  # noqa: E402
from waveopt_studio.beat.request import SolveSpec  # noqa: E402
from waveopt_studio.metrics import beamwidth, normalized, spl  # noqa: E402
from waveopt_studio.rust_bem import RustBem  # noqa: E402
from waveopt_studio.solvers import LocalBeat  # noqa: E402

name = sys.argv[1] if len(sys.argv) > 1 else "Round"
tier = sys.argv[2] if len(sys.argv) > 2 else "quick"
d = next(p for p in geometry.presets() if p["name"].startswith(name))
bem = geometry.bem_mesh(d, tier)
freqs = [500.0, 1000.0, 2000.0, 4000.0, 8000.0, 12000.0]
ang = np.arange(-180, 180.1, 5.0)
res = {}
for be in (LocalBeat(), RustBem(precision="f64")):
    be.start()
    if hasattr(be, "wait_ready"):
        be.wait_ready()
    out = []
    be.solve(bem, SolveSpec(frequencies_hz=freqs, symmetry=bem["mesh"]["symmetry"]), out.append)
    res[be.name] = sorted(out, key=lambda r: r["freq"])
    getattr(be, "terminate", lambda: None)()
print(f"{d['name']} ({tier}, {bem['summary']['triangles']} tris, {bem['mesh']['symmetry']})")
print(f"{'freq':>6} {'bw H beat':>9} {'bw H rust':>9} {'bw V beat':>9} {'bw V rust':>9} {'polar RMS dB':>12} {'on-axis Δ dB':>12} {'|Z| Δ %':>8}")
for a, b in zip(res["beat-cpu"], res["rust"]):
    na = normalized(spl(np.array([a["h"]])), ang)[0]
    nb = normalized(spl(np.array([b["h"]])), ang)[0]
    va = normalized(spl(np.array([a["v"]])), ang)[0]
    vb = normalized(spl(np.array([b["v"]])), ang)[0]
    m = (np.abs(ang) <= 90) & (na > -25)
    rms = np.sqrt(np.mean((na[m] - nb[m]) ** 2))
    on = spl(a["h"][len(ang) // 2]) - spl(b["h"][len(ang) // 2])
    dz = 100 * abs(abs(a["z"]) - abs(b["z"])) / abs(a["z"])
    print(f"{a['freq']:6.0f} {beamwidth(na, ang):9.0f} {beamwidth(nb, ang):9.0f} {beamwidth(va, ang):9.0f} {beamwidth(vb, ang):9.0f} {rms:12.2f} {on:12.2f} {dz:8.1f}")
