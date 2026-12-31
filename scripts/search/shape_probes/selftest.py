"""Known answers for axibem, and one horn against horn-bem."""
import time
import numpy as np
from axibem import *

# 1. Pulsating sphere, through the first two interior resonances (k a = pi, 2 pi)
a = 100.0
t = np.linspace(0, np.pi, 41)
o = Outline().loop([(a * np.sin(x), a * np.cos(x), 8, "s") for x in t]).done()
for ka in (.3, 1, 2, np.pi, 4.4934, 2 * np.pi):
    f = ka * C0 / (2 * np.pi * .1)
    s = o.solve(f, [o.drive("s")])
    ex = 1j * ka * RHO * C0 / (1 + 1j * ka)
    exf = ex * .1 * np.exp(1j * ka)
    print(f"sphere ka {ka:.2f}: surface {abs(s.P[:,0] / ex - 1).max():.4f}  far {abs(s.far(30)[0,0] / exf - 1):.4f} near-field {abs(s.at([(.15,.05)])[0,0]/(ex*.1/np.hypot(.15,.05)*np.exp(-1j*ka*(np.hypot(.15,.05)/.1-1)))-1):.4f}")
# oscillating sphere
ka = 2.; f = ka * C0 / (2 * np.pi * .1); s = o.solve(f, [o.drive("s", True)]); x = ka
z = 1j * x * (1 + 1j * x) / (2 + 2j * x - x * x)  # p/(rho c u cos)
print("oscillating sphere", abs(s.P[:, 0] / (RHO * C0 * z * o.n[:, 1]) - 1)[:30].max())
# reciprocity: point field from a plane wave = far field from a source
from geometry import horn
b, info = horn(throat=50, mouth=300, depth=200)
fs = [300, 800, 1500, 3000]
v = b.drive("piston", True)
t0 = time.time(); A = np.array([b.solve(f, [v]).far([0, 30, 60])[:, 0] for f in fs]); t1 = time.time()
B, n = solve_3d(b, fs, v, [0, 30, 60], exe="../../../target/release/horn-bem"); t2 = time.time()
print(f"horn: {b.N} elements {t1-t0:.1f} s, horn-bem {n} triangles {t2-t1:.1f} s; dB difference")
print(np.round(20 * np.log10(abs(A / B)), 2)); print("phase deg", np.round(np.degrees(np.angle(A / B)), 1))
s = b.incident(1500); r = b.solve(1500, [v])
m = b.tag == "piston"
print("reciprocity", abs(-(s.P[m, 0] * r.dpdn[m, 0] * b.area[m]).sum() / (4 * np.pi) / r.far(0)[0, 0] - 1))
