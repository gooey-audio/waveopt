"""Drill template for a wooden brace clamped between a B&C DE250 and a through-bolt horn.

The brace is an upright board (the tongue) on the cabinet top. The driver's M6 studs pass through it and through
the horn's flange, so driver, brace and horn are one clamped stack that can be screwed to the cabinet and can't
topple. A foot board, glued and screwed to the tongue, screws to the cabinet top. Set the design's
`print.driver.spacer` to the brace plus gasket thickness, so the stand's saddle and the print report's stud length
follow the driver back.

    python/.venv/bin/python scripts/dev/de250_brace.py examples/designs/de250-final-exr-halves.json \
        -o .context/de250_brace.svg

The SVG is 1:1 in millimetres: print it at 100 % (check the 100 mm bar), tape it to the board, and centre-punch the
holes. The script also prints the stack-up, the stud length and how far a foot board can reach under the horn or
the driver.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
HORN_CLI = os.environ.get("WAVEOPT_HORN_CLI", str(ROOT / "target" / "release" / "horn-cli"))

M6_CLEAR = 6.6  # ISO 273 medium clearance; the concrete flange's holes are 6.9
WASHER = 1.6  # M6 x 18 fender washer (DIN 9021) thickness
NUT = 5.0  # M6 hex nut (ISO 4032: 5.2; DIN 934: 5.0)
SPARE = 1.5  # thread left above the nut
FOOT_CLEAR = 3.0  # air kept between a foot board and the horn or driver


def _print_report(design: dict) -> tuple[dict, np.ndarray]:
    """The body's print report and its preview mesh vertices (body frame: throat at z = 0, +y up)."""
    with tempfile.TemporaryDirectory() as tmp:
        stl = Path(tmp) / "body.stl"
        p = subprocess.run([HORN_CLI, "wg", "print", "-", "--tier", "preview", "--stl", str(stl), "--no-mesh"],
                           input=json.dumps(design), capture_output=True, text=True, check=True)
        data = stl.read_bytes()
    n = struct.unpack_from("<I", data, 80)[0]
    rec = np.frombuffer(data, dtype=np.dtype([("n", "<f4", (3,)), ("v", "<f4", (3, 3)), ("a", "<u2")]), offset=84,
                        count=n)
    return json.loads(p.stdout), rec["v"].reshape(-1, 3).astype(float)


def foot_reach(verts: np.ndarray, floor: float, z0: float, direction: float, top: float, half_w: float) -> float:
    """How far a foot board (top at `top`, `half_w` either side of the axis) can run from z0 along `direction`
    before the horn body comes within FOOT_CLEAR of it."""
    band = verts[np.abs(verts[:, 0]) <= half_w]
    ahead = band[(band[:, 2] - z0) * direction > 0]
    low = ahead[ahead[:, 1] < top + FOOT_CLEAR]
    if not len(low):
        return float(np.max(np.abs(ahead[:, 2] - z0))) if len(ahead) else 0.0
    return float(np.min(np.abs(low[:, 2] - z0)))


def stack(design: dict, brace: float, gasket: float) -> dict:
    drv = design["print"]["driver"]
    flange = drv["hole_depth"]
    proud = gasket + brace + gasket + flange + WASHER + NUT + SPARE
    return {"gasket_mm": gasket, "brace_mm": brace, "flange_mm": flange, "washer_mm": WASHER, "nut_mm": NUT,
            "spacer_mm": round(brace + 2 * gasket, 2), "stud_proud_mm": round(proud, 1)}


def svg(design: dict, rep: dict, brace: float, width: float, top: float) -> str:
    drv = design["print"]["driver"]
    axis_h = rep["axis_height_mm"]
    m = drv.get("thread_diameter", 6.0)
    seat = 2 * m + 5
    r_flange = 0.5 * drv["bolt_circle"] + 0.5 * seat + design["print"]["wall"]
    bore = design["throat"]["diameter"]
    body_d = drv.get("body_diameter", 120.4)
    n, a0 = drv["bolt_count"], drv["angle_deg"]
    holes = [(0.5 * drv["bolt_circle"] * math.cos(math.radians(a0 + 360 * k / n)),
              0.5 * drv["bolt_circle"] * math.sin(math.radians(a0 + 360 * k / n))) for k in range(n)]
    pad = 15.0
    w, h = width + 2 * pad, axis_h + top + 2 * pad + 40
    ox, oy = pad + width / 2, pad + top  # axis centre in SVG coordinates (y down)

    def P(x, y):  # body frame (+y up) -> SVG
        return ox + x, oy - y

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.1f}mm" height="{h:.1f}mm" viewBox="0 0 {w:.1f} {h:.1f}" '
           'font-family="Helvetica, Arial, sans-serif">',
           f'<rect x="{P(-width / 2, top)[0]:.2f}" y="{P(-width / 2, top)[1]:.2f}" width="{width:.2f}" '
           f'height="{top + axis_h:.2f}" rx="3" fill="none" stroke="#000" stroke-width="0.35"/>']
    cx, cy = P(0, 0)
    for r, dash, label in ((body_d / 2, "4 2", f"driver body Ø{body_d:.1f} (behind)"),
                           (r_flange, "2 1.5", f"horn flange Ø{2 * r_flange:.0f} (in front)")):
        out.append(f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{r:.2f}" fill="none" stroke="#777" stroke-width="0.25" '
                   f'stroke-dasharray="{dash}"/>')
    out.append(f'<text x="{cx:.2f}" y="{cy - body_d / 2 - 1.5:.2f}" font-size="2.6" text-anchor="middle" fill="#555">'
               f'driver body Ø{body_d:.1f} (behind) · horn flange Ø{2 * r_flange:.0f} (in front)</text>')
    for x, y in [(0.0, 0.0)] + holes:
        px, py = P(x, y)
        d = bore if (x, y) == (0.0, 0.0) else M6_CLEAR
        out.append(f'<circle cx="{px:.2f}" cy="{py:.2f}" r="{d / 2:.2f}" fill="none" stroke="#000" stroke-width="0.35"/>')
        out.append(f'<path d="M{px - d / 2 - 3:.2f} {py:.2f}H{px + d / 2 + 3:.2f}M{px:.2f} {py - d / 2 - 3:.2f}'
                   f'V{py + d / 2 + 3:.2f}" stroke="#000" stroke-width="0.18"/>')
    out.append(f'<text x="{cx:.2f}" y="{cy + bore / 2 + 5:.2f}" font-size="3" text-anchor="middle">'
               f'Ø{bore:.1f} bore (1" Forstner)</text>')
    hx, hy = P(*holes[0])
    out.append(f'<text x="{hx:.2f}" y="{hy + 8:.2f}" font-size="3" text-anchor="middle">'
               f'{n} × Ø{M6_CLEAR} on Ø{drv["bolt_circle"]:.0f}</text>')
    fx0, fy = P(-width / 2 - 8, -axis_h)
    fx1, _ = P(width / 2 + 8, -axis_h)
    out.append(f'<path d="M{fx0:.2f} {fy:.2f}H{fx1:.2f}" stroke="#000" stroke-width="0.6"/>')
    out.append(f'<text x="{cx:.2f}" y="{fy + 5:.2f}" font-size="3" text-anchor="middle">cabinet top · axis '
               f'{axis_h:.1f} mm above it · board {brace:.1f} mm · {width:.0f} × {top + axis_h:.0f} mm</text>')
    sx, sy = pad, h - pad - 8
    out.append(f'<path d="M{sx:.2f} {sy:.2f}h100M{sx:.2f} {sy - 2:.2f}v4M{sx + 100:.2f} {sy - 2:.2f}v4" '
               'stroke="#000" stroke-width="0.35"/>')
    out.append(f'<text x="{sx + 50:.2f}" y="{sy + 5:.2f}" font-size="3" text-anchor="middle">100 mm: print at 100 %'
               f' and check</text>')
    out.append(f'<text x="{sx:.2f}" y="{sy - 5:.2f}" font-size="3">{design.get("name", "")} · brace seen from the '
               'horn side</text>')
    out.append("</svg>")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("design", type=Path)
    ap.add_argument("-o", "--out", type=Path, default=Path(".context/de250_brace.svg"))
    ap.add_argument("--brace", type=float, default=12.7, help="board thickness, mm (1/2 in birch ply: 12.7)")
    ap.add_argument("--gasket", type=float, default=1.0, help="gasket on each face of the brace, mm")
    ap.add_argument("--width", type=float, default=150.0, help="tongue width, mm")
    ap.add_argument("--top", type=float, default=70.0, help="tongue top above the axis, mm")
    a = ap.parse_args()

    design = json.loads(a.design.read_text())
    rep, verts = _print_report(design)
    r = rep["report"]
    st = stack(design, a.brace, a.gasket)
    spacer = design["print"]["driver"].get("spacer", 0.0)
    floor = -r["axis_height_mm"]
    zb = -design["print"]["rear_thickness"]
    foot_top = floor + a.brace
    half_w = 0.5 * a.width
    body_r = 0.5 * design["print"]["driver"].get("body_diameter", 120.4)
    front = foot_reach(verts, floor, zb, +1.0, foot_top, half_w)
    under_driver = r["axis_height_mm"] - body_r - a.brace
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(svg(design, r, a.brace, a.width, a.top))
    out = {"svg": str(a.out), "axis_height_mm": round(r["axis_height_mm"], 1), "tongue_mm": [a.width, round(a.top + r["axis_height_mm"], 1)],
           "stack": st, "design_spacer_mm": spacer,
           "spacer_matches": abs(spacer - st["spacer_mm"]) < 0.05,
           "foot_forward_under_horn_mm": round(front, 1),
           "air_over_a_foot_under_the_driver_mm": round(under_driver, 1),
           "base": r["base"]}
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
