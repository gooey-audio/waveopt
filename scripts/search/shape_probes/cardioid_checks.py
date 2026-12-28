"""Probe 5b: how much the best passive cardioid depends on its resistance, stuffing and slot, and what the box shape costs."""
import json
import numpy as np
from cardioid import *

D = json.load(open("../../../runs/shape-probes/cardioid.json"))
b = D["best"]
m = (FS >= 200) & (FS <= 800)
out = {}


def show(name, F, Z, R, loss, g=b, neck=15):
    s = score(FS, F, network(FS, Z, g["radius"], g["depth"], g["slot_z"], g["slot_w"], R, loss, neck=neck))
    out[name] = dict(f=FS.tolist(), rear=s["rear"].tolist(), rear0=s["rear0"].tolist(), di=s["di"].tolist(), di0=s["di0"].tolist(), axis=s["axis"].tolist(), L=s["L"].tolist(), L0=s["L0"].tolist())
    print(f"{name:26s} rear mean {s['rear'][m].mean():6.1f} worst {s['rear'][m].max():6.1f} | DI {s['di'][m].mean():.1f} (closed {s['di0'][m].mean():.1f}) | on axis {s['axis'][m].min():.1f}..{s['axis'][m].max():.1f} | at 120-160 Hz axis {s['axis'][:3].mean():.1f} rear {s['rear'][:3].mean():.1f} | 1-1.5 kHz rear {s['rear'][-5:].mean():.1f} closed {s['rear0'][-5:].mean():.1f}")


geo = geometry(b["radius"], b["depth"], b["slot_z"], b["slot_w"])
F, Z = transfers(geo)
show("best", F, Z, b["R"], b["loss"])
for k in (.5, .7, 1.4, 2):
    show(f"resistance x{k}", F, Z, b["R"] * k, b["loss"])
show("no resistance", F, Z, 1e-3, b["loss"])
show("no stuffing", F, Z, b["R"], .01)
show("heavy stuffing", F, Z, b["R"], .3)
show("wall 30 mm at the slot", F, Z, b["R"], b["loss"], neck=30)
out["R_SI"] = b["R"] * RHO * C0 / (np.pi * ((b["radius"] - 15) * 1e-3) ** 2)
As = 2 * np.pi * b["radius"] * b["slot_w"] * 1e-6
print("specific flow resistance of the slot filling: %.0f Pa s/m; slot area %.0f cm2; cabinet %.1f l" % (out["R_SI"] * As, As * 1e4, np.pi * b["radius"]**2 * b["depth"] / 1e6))
json.dump(out, open("../../../runs/shape-probes/cardioid_checks.json", "w"))
