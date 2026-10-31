"""Adapter ring between a printed one-piece waveguide and a B&C DE250.

The DE250's mounting holes are tapped (2x M6 on Ø76 at 180°, plus 3x M6 on
Ø57), so the bolts have to come from the horn side, and on a one-piece
print that side is buried under the horn wall. The ring bolts to the driver
first with countersunk M6 screws, heads flush on the horn side. The horn
then screws to the ring with M4 screws from behind, into heat-set inserts
on the design's driver bolt circle (`print.driver`), outside the Ø120
driver body. The ring is printed on the same plate as the horn.

    python/.venv/bin/python scripts/dev/de250_ring.py examples/designs/de250-validation-round130.json \
        -o .context/de250_ring.stl --sim .context/horn_ring_sim.stl

`--sim` writes the horn (without holes) with a solid ring under it, in the
export frame. Import that file free-standing with the DE250 as the driver
plug (`plug_r` 60, `plug_len` 62), so the simulated bore is the full
rear-plate + ring length.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import manifold3d as m3d

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))

from waveopt_studio import export  # noqa: E402

THICKNESS = 6.0
M6_CLEAR = 6.6
M6_HEAD = 12.0  # countersunk head diameter (90°)
DRIVER_CIRCLE = 76.0
DRIVER_ANGLES = (0.0, 180.0)
M4_CLEAR = 4.5
M4_HEAD = 7.0  # socket head diameter
DRIVER_BODY_D = 120.0
SEG = 64


def _cyl(h: float, r: float, x: float = 0.0, y: float = 0.0, z: float = 0.0, r_top: float | None = None):
    return m3d.Manifold.cylinder(h, r, r if r_top is None else r_top, SEG).translate((x, y, z))


def _polar(r: float, deg: float) -> tuple[float, float]:
    a = math.radians(deg)
    return r * math.cos(a), r * math.sin(a)


def ring(design: dict, outer_d: float):
    """The ring with its horn-side face at z = 0 (the horn's rear face)."""
    drv = design["print"]["driver"]
    throat_r = 0.5 * design["throat"]["diameter"]
    circle, n, a0 = drv["bolt_circle"], drv["bolt_count"], drv["angle_deg"]
    head_edge = 0.5 * (circle - M4_HEAD)
    if head_edge < 0.5 * DRIVER_BODY_D + 1.0:
        raise SystemExit(f"M4 heads (inner edge r {head_edge:.1f}) foul the Ø{DRIVER_BODY_D:.0f} driver body: widen print.driver.bolt_circle")
    if 0.5 * (circle + M4_HEAD) > 0.5 * outer_d:
        raise SystemExit(f"M4 heads overhang the Ø{outer_d:.1f} ring")
    z0 = -THICKNESS
    body = _cyl(THICKNESS, 0.5 * outer_d, z=z0)
    cut = [_cyl(THICKNESS + 2, throat_r, z=z0 - 1)]
    sink = 0.5 * (M6_HEAD - M6_CLEAR)  # 90° countersink depth
    for deg in DRIVER_ANGLES:
        x, y = _polar(0.5 * DRIVER_CIRCLE, deg)
        cut.append(_cyl(THICKNESS + 2, 0.5 * M6_CLEAR, x, y, z0 - 1))
        cut.append(_cyl(sink + 0.01, 0.5 * M6_CLEAR, x, y, -sink, r_top=0.5 * M6_HEAD))
        cut.append(_cyl(1.0, 0.5 * M6_HEAD, x, y, -0.001))
    for i in range(n):
        x, y = _polar(0.5 * circle, a0 + 360.0 * i / n)
        cut.append(_cyl(THICKNESS + 2, 0.5 * M4_CLEAR, x, y, z0 - 1))
    return body - m3d.Manifold.batch_boolean(cut, m3d.OpType.Add)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("design", type=Path)
    ap.add_argument("-o", "--output", type=Path, default=Path("de250_ring.stl"))
    ap.add_argument("--sim", type=Path, help="also write horn + solid ring for the free-standing BEM import")
    args = ap.parse_args()
    design = json.loads(args.design.read_text())
    body, pb = export.build_body(design)
    lo = body.bounding_box()
    z_rear = lo[2]
    outer_d = min(pb["report"]["rear_footprint_mm"])
    r = ring(design, outer_d)
    # Printed flat: horn-side face down would put the countersinks on the bed,
    # so the ring prints driver-side down (z from 0 up).
    args.output.write_bytes(export.stl_bytes(r.translate((0, 0, THICKNESS))))
    print(f"wrote {args.output}: Ø{outer_d:.1f} × {THICKNESS:.0f} mm, bore Ø{design['throat']['diameter']:.1f}")
    if args.sim:
        import trimesh

        solid = _cyl(THICKNESS + 0.5, 0.5 * outer_d, z=-THICKNESS) - _cyl(THICKNESS + 2, 0.5 * design["throat"]["diameter"], z=-THICKNESS - 1)
        sim = trimesh.load(trimesh.util.wrap_as_stream(export.stl_bytes(body + solid.translate((0, 0, z_rear)))), file_type="stl")
        sim.merge_vertices()
        # The union leaves a few zero-volume slivers where the ring bore meets
        # the horn's: keep the body.
        sim = max(sim.split(only_watertight=False), key=lambda m: len(m.faces))
        if not sim.is_watertight:
            raise SystemExit("horn + ring is not watertight")
        args.sim.write_bytes(sim.export(file_type="stl"))
        rear = design["print"]["rear_thickness"]
        print(f"wrote {args.sim}: bore {rear + THICKNESS:.0f} mm (rear plate {rear:.0f} + ring {THICKNESS:.0f})")


if __name__ == "__main__":
    main()
