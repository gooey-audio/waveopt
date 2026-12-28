"""Probe 5: a passive cardioid mid. Rear output of the cone leaves through a damped slot round the cabinet.

Two drives (cone, slot) are solved once per geometry with their mutual loading; the inside is a lossy 1-D pipe with
the slot as a side branch (resistance R and air mass M). So R, stuffing and slot size are searched for free.
"""
import json, sys
import numpy as np
from axibem import *
from geometry import lip

FS = np.geomspace(120, 1500, 26)
DEG = np.arange(0, 181, 15)
SR = 65.0


def geometry(radius, depth, slot_z, slot_w, edge=12, fmax=1800):
    """Cylinder cabinet, flat cone on the front, a ring slot from slot_z to slot_z + slot_w behind the front."""
    h = 343e3 / fmax / 9
    hs = max(4, slot_w / 2)
    pts = [(0, 0, 14, "cone"), (SR, 0, 14, "cone"), (radius - edge, 0, 14, "body")] + lip(radius - edge, 0, edge, 10)
    pts += [(radius, -slot_z, hs, "body"), (radius, -slot_z - slot_w, hs, "slot"), (radius, -depth, h, "body"), (0, -depth, h, "body")]
    return Outline().loop(pts).done()


def transfers(b, fs=FS, deg=DEG):
    """Per frequency: far field per unit volume velocity of cone and slot, and mean pressures on cone and slot."""
    vc, vs = b.drive("cone"), b.drive("slot")
    Uc, Us = b.flow(vc), b.flow(vs)
    F, Z = [], []
    for f in fs:
        s = b.solve(f, [vc / Uc, vs / Us])
        F.append(s.far(deg)); Z.append([s.mean("cone"), s.mean("slot")])
    return np.array(F), np.array(Z)      # (f, angle, 2), (f, 2 [where], 2 [drive])


def network(fs, Z, radius, depth, slot_z, slot_w, R, loss, wall=15, neck=15):
    """Slot flow per unit cone flow. R: slot resistance in units of rho c / pipe area. loss: stuffing, Im(k)/Re(k)."""
    w = 2 * np.pi * fs
    A = np.pi * ((radius - wall) * 1e-3) ** 2
    k = w / C0 * (1 - 1j * loss)
    zc = RHO * C0 / A
    As = 2 * np.pi * radius * slot_w * 1e-6
    a, c = (slot_z + slot_w / 2 - wall) * 1e-3, (depth - slot_z - slot_w / 2 - wall) * 1e-3
    a = max(a, .005); c = max(c, .005)
    Zrear = zc / (1j * np.tan(k * c))                 # closed pipe behind the slot
    Zs = R * zc + 1j * w * RHO * neck * 1e-3 / As     # through the slot, before the outside pressure
    # Pipe from the cone back (flow Q0 = -Uc into it) to the node: p0 = p cos + j zc Q sin; Q0 = Q cos + j p/zc sin
    Q0 = -1.0
    cs, sn = np.cos(k * a), np.sin(k * a)
    # node: Q = p/Zrear + U ; p - (Z21 + Z22 U) = Zs U
    # Q0 = (p/Zrear + U) cs + j p sn / zc
    al = cs / Zrear + 1j * sn / zc
    # p = Zs U + Z21 + Z22 U
    zt = Zs + Z[:, 1, 1]
    U = (Q0 - al * Z[:, 1, 0]) / (al * zt + cs)
    return U


def score(fs, F, U, band=(200, 800)):
    m = (fs >= band[0]) & (fs <= band[1])
    p = F[..., 0] + F[..., 1] * U[:, None]
    p0 = F[..., 0]
    L, L0 = 20 * np.log10(abs(p)), 20 * np.log10(abs(p0))
    w = np.sin(np.radians(DEG)); w[0] = w[-1] = .13 / 4
    di = lambda q: 10 * np.log10(abs(q[:, 0]) ** 2 * w.sum() / (abs(q) ** 2 @ w))
    rear = DEG >= 120
    rr = lambda q: 10 * np.log10((abs(q[:, rear]) ** 2 @ w[rear]) / w[rear].sum() / abs(q[:, 0]) ** 2)
    return dict(rear=rr(p), rear0=rr(p0), di=di(p), di0=di(p0), axis=L[:, 0] - L0[:, 0], m=m, L=L, L0=L0)


def J(s):
    m = s["m"]
    r = s["rear"][m]
    # rear level, even over the band, without giving away more than 3 dB on axis
    return r.mean() + .5 * r.std() + 1.0 * np.maximum(0, -3 - s["axis"][m]).mean() + .3 * np.std(s["axis"][m])


if __name__ == "__main__":
    rng = np.random.default_rng(3)
    out = []
    ng = int(sys.argv[1]) if len(sys.argv) > 1 else 90
    best = None
    for n in range(ng):
        if best is None or n < ng // 2:
            g = [rng.uniform(85, 150), rng.uniform(140, 350), rng.uniform(.1, .85), np.exp(rng.uniform(np.log(4), np.log(50)))]
        else:
            g = [np.clip(best["g"][i] + rng.normal() * s, lo, hi) for i, (s, lo, hi) in enumerate([(12, 85, 150), (35, 140, 350), (.1, .1, .85), (7, 4, 50)])]
        radius, depth, fr, sw = g
        sz = max(16, fr * (depth - sw - 10))
        b = geometry(radius, depth, sz, sw)
        F, Z = transfers(b)
        loc = None
        for R in np.geomspace(.02, 8, 28):
            for loss in (.03, .1, .25):
                s = score(FS, F, network(FS, Z, radius, depth, sz, sw, R, loss))
                j = J(s)
                if loc is None or j < loc["J"]:
                    loc = dict(J=float(j), R=float(R), loss=loss, rear=s["rear"].tolist(), rear0=s["rear0"].tolist(), di=s["di"].tolist(), di0=s["di0"].tolist(), axis=s["axis"].tolist(), L=s["L"].tolist(), L0=s["L0"].tolist())
        loc.update(g=[float(x) for x in g], radius=radius, depth=depth, slot_z=sz, slot_w=sw)
        out.append(loc)
        if best is None or loc["J"] < best["J"]:
            best = loc
            m = (FS >= 200) & (FS <= 800)
            print(n, "J %.2f" % loc["J"], f"radius {radius:.0f} depth {depth:.0f} slot at {sz:.0f} width {sw:.0f} R {loc['R']:.2f} loss {loc['loss']}", "rear", np.round(np.array(loc["rear"])[m][::3], 1), "closed", np.round(np.array(loc["rear0"])[m][::3], 1), "axis", np.round(np.array(loc["axis"])[m][::3], 1), flush=True)
    json.dump(dict(fs=FS.tolist(), deg=DEG.tolist(), rows=out, best=best), open("../../../runs/shape-probes/cardioid.json", "w"))
