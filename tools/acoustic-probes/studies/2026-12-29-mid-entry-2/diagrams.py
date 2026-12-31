#!/usr/bin/env python3
"""Diagrams for the mid-entry report: the section with the compression driver's inside and the two sound
paths, and the block diagram of the model. Pure SVG strings, sized for the report's 712 px drawing width."""
from __future__ import annotations

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # tools/acoustic-probes, for the `probes` library
from probes import midsystem as sd  # noqa: E402
from probes.charts import W, esc  # noqa: E402

C1, C2, C3, C4 = "var(--c1)", "var(--c2)", "var(--c3)", "var(--c4)"


def section(horn: dict, pad: dict, driver_name: str, frame: float, depth: float, cone_r: float, port_x: float, hole: float, duct: float, cd, plane: str = "h", gap: float = 3.0) -> str:
    """Half section in the drivers' plane, to scale, with the compression driver's inside (from the lumped
    model `cd`) and the two paths the midrange's sound takes.

    `pad` is the mockup's pad geometry: angle_deg, centre_z_mm, centre_r_mm (the pad plane's centre under the cone)."""
    wall = [tuple(p) for p in horn["wall_" + plane]]
    al = math.radians(pad["angle_deg"])
    u, n = (math.cos(al), math.sin(al)), (-math.sin(al), math.cos(al))
    zc, rc = pad["centre_z_mm"], pad["centre_r_mm"]
    rw = sd.wall_at(wall, port_x)
    pt = lambda a, b: (zc + a * u[0] + b * n[0], rc + a * u[1] + b * n[1])  # noqa: E731
    bore, exit_len, slot = cd.bore_len * 1e3, cd.exit_len * 1e3, cd.slot_len * 1e3
    z_dia = -(bore + exit_len + slot)
    r_dia = math.sqrt(cd.sd / math.pi) * 1e3
    r_top = max(pt(0.5 * frame, 0)[1], pt(-0.3 * frame, depth)[1], pt(0.3 * frame, depth)[1]) + 10
    zmin, zmax, rmin = -96.0, 112.0, -34.0
    s = min(3.3, (W - 24) / (zmax - zmin))
    height = int((r_top - rmin) * s) + 8
    X = lambda z: 12 + (z - zmin) * s  # noqa: E731
    Y = lambda r: 4 + (r_top - r) * s  # noqa: E731
    P = lambda pts: " ".join(f"{X(z):.1f},{Y(r):.1f}" for z, r in pts)  # noqa: E731
    o = ['<defs><marker id="ah1" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0.5 L7.5,4 L0,7.5 z" fill="var(--c2)"/></marker>'
         '<marker id="ah2" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0.5 L7.5,4 L0,7.5 z" fill="var(--c3)"/></marker></defs>']
    # Horn body as printed.
    outer = sorted([tuple(p) for p in horn["outer_" + plane] if p[1] > 30 and not (abs(p[0] - wall[-1][0]) < 1e-6 and abs(p[1] - wall[-1][1]) < 1e-6)], key=lambda p: (-p[0], -p[1]))
    clip_r = r_top - 2
    body = [(-bore, 12.7), (0.0, 12.7)] + [(z, min(r, clip_r)) for z, r in wall] + [(z, min(r, clip_r)) for z, r in outer] + [(-bore, 12.7)]
    o.append(f'<polygon points="{P(body)}" fill="var(--ink2)" fill-opacity="0.16" stroke="var(--ink2)" stroke-width="1"/>')
    # Compression driver: body, exit tube, phase plug, diaphragm, rear chamber.
    z_back = -bore - 62.0
    o.append(f'<rect x="{X(z_back):.1f}" y="{Y(60):.1f}" width="{62 * s:.1f}" height="{60 * s:.1f}" fill="var(--ink2)" fill-opacity="0.08" stroke="var(--ink2)" stroke-width="1.2"/>')
    tube = [(-bore, cd.exit_d1 * 500), (-bore - exit_len, cd.exit_d0 * 500), (-bore - exit_len, 0), (-bore, 0)]
    o.append(f'<polygon points="{P(tube)}" fill="var(--surf)" stroke="var(--ink2)" stroke-width="1"/>')
    plug = [(-bore - exit_len, cd.exit_d0 * 500), (z_dia, r_dia), (z_dia, 0), (-bore - exit_len, 0)]
    o.append(f'<polygon points="{P(plug)}" fill="{C4}" fill-opacity="0.22" stroke="{C4}" stroke-width="1"/>')
    for k in (0.3, 0.55, 0.8):  # the plug's slots, as lines from the diaphragm to the exit tube
        o.append(f'<line x1="{X(z_dia):.1f}" y1="{Y(k * r_dia):.1f}" x2="{X(-bore - exit_len):.1f}" y2="{Y(k * cd.exit_d0 * 500):.1f}" stroke="{C4}" stroke-width="1"/>')
    dome = " ".join(f"{X(z_dia - 7 * math.cos(math.asin(min(1.0, t)))):.1f},{Y(t * r_dia):.1f}" for t in [i / 12 for i in range(13)])
    o.append(f'<polyline points="{dome}" fill="none" stroke="{C4}" stroke-width="2.2"/>')
    # Bore (open air) and the axis.
    o.append(f'<rect x="{X(-bore):.1f}" y="{Y(12.7):.1f}" width="{bore * s:.1f}" height="{12.7 * s:.1f}" fill="var(--surf)" stroke="none"/>')
    o.append(f'<line x1="{X(zmin):.1f}" x2="{X(zmax):.1f}" y1="{Y(0):.1f}" y2="{Y(0):.1f}" stroke="var(--ink2)" stroke-width="1" stroke-dasharray="10 3 2 3"/>')
    # Pad block, duct, driver.
    z_a, z_b = pt(-0.5 * frame, 0)[0], pt(0.5 * frame, 0)[0]
    block = [pt(-0.5 * frame, 0), pt(0.5 * frame, 0)] + [(z, r) for z, r in reversed([w for w in wall if z_a <= w[0] <= z_b])]
    o.append(f'<polygon points="{P(block)}" fill="{C3}" fill-opacity="0.22" stroke="{C3}" stroke-width="1"/>')
    h2 = 0.5 * hole
    port = [(port_x - h2 * u[0], rw - h2 * u[1]), (port_x + h2 * u[0], rw + h2 * u[1]), (port_x + h2 * u[0] + duct * n[0], rw + h2 * u[1] + duct * n[1]), (port_x - h2 * u[0] + duct * n[0], rw - h2 * u[1] + duct * n[1])]
    o.append(f'<polygon points="{P(port)}" fill="var(--surf)" stroke="var(--ink)" stroke-width="1.2"/>')
    o.append(f'<polygon points="{P([pt(-0.4 * frame, 0), pt(0.4 * frame, 0), pt(0.3 * frame, depth), pt(-0.3 * frame, depth)])}" fill="{C1}" fill-opacity="0.18" stroke="{C1}" stroke-width="1.5"/>')
    o.append(f'<polyline points="{P([pt(-0.5 * frame, 0), pt(0.5 * frame, 0)])}" fill="none" stroke="{C1}" stroke-width="3" stroke-linecap="round"/>')
    o.append(f'<polyline points="{P([pt(-cone_r, gap), pt(cone_r, gap)])}" fill="none" stroke="{C1}" stroke-width="1.5" stroke-dasharray="4 3"/>')
    # The two paths from the port.
    p0 = (port_x + 3, rw - 7)
    out_pt = (min(zmax - 14, 96.0), 0.42 * sd.wall_at(wall, min(zmax - 14, 96.0)))
    o.append(f'<path d="M{X(p0[0]):.1f},{Y(p0[1]):.1f} Q{X(port_x + 22):.1f},{Y(rw * 0.55):.1f} {X(out_pt[0]):.1f},{Y(out_pt[1]):.1f}" fill="none" stroke="{C2}" stroke-width="2.4" marker-end="url(#ah1)"/>')
    back = f'M{X(port_x - 4):.1f},{Y(rw - 9):.1f} Q{X(port_x * 0.45):.1f},{Y(rw * 0.42):.1f} {X(1):.1f},{Y(5.5):.1f} L{X(z_dia + 3):.1f},{Y(5.5):.1f}'
    o.append(f'<path d="{back}" fill="none" stroke="{C3}" stroke-width="2.4" marker-end="url(#ah2)"/>')
    ret = f'M{X(z_dia + 3):.1f},{Y(-5.5):.1f} L{X(60):.1f},{Y(-5.5):.1f} L{X(out_pt[0]):.1f},{Y(-9):.1f}'
    o.append(f'<path d="{ret}" fill="none" stroke="{C3}" stroke-width="2.4" stroke-dasharray="6 4" marker-end="url(#ah2)"/>')

    def label(z, r, text, anchor="start", dx=0, dy=0, cls="lab"):
        o.append(f'<text x="{X(z) + dx:.1f}" y="{Y(r) + dy:.1f}" text-anchor="{anchor}" class="{cls}" stroke="var(--surf)" stroke-width="3" paint-order="stroke">{esc(text)}</text>')

    def leader(a, b):
        o.append(f'<line x1="{X(a[0]):.1f}" y1="{Y(a[1]):.1f}" x2="{X(b[0]):.1f}" y2="{Y(b[1]):.1f}" stroke="var(--ink2)" stroke-width="1"/>')

    # Dimension line under the axis: diaphragm to throat plane to port.
    yd = Y(-24)
    for za, zb, text in ((z_dia, -bore, f"{exit_len + slot:.0f} inside the driver"), (-bore, 0, f"{bore:.0f}"), (0, port_x, f"{port_x:.0f} mm to the port")):
        o.append(f'<line x1="{X(za):.1f}" x2="{X(zb):.1f}" y1="{yd:.1f}" y2="{yd:.1f}" stroke="var(--ink)" stroke-width="1"/>')
        for z in (za, zb):
            o.append(f'<line x1="{X(z):.1f}" x2="{X(z):.1f}" y1="{yd - 4:.1f}" y2="{yd + 4:.1f}" stroke="var(--ink)" stroke-width="1"/>')
        o.append(f'<text x="{(X(za) + X(zb)) / 2:.1f}" y="{yd + 15:.1f}" text-anchor="middle" class="lab">{esc(text)}</text>')
    label(z_back + 4, 56, "Compression driver", "start", dy=12)
    leader((z_dia - 6.5, 0.5 * r_dia), (z_dia - 14, 36))
    label(z_dia - 14, 36, "diaphragm", "middle", dy=-5)
    leader((-bore - exit_len - 0.5 * slot, 0.75 * r_dia), (-bore - exit_len - 2, 44))
    label(-bore - exit_len - 2, 44, "phase plug", "start", dx=-8, dy=-5)
    label(-bore - 0.5 * exit_len, 12.5, "exit tube", "middle", dy=-6)
    label(-0.5 * bore, 12.7, "bore", "middle", dy=-6)
    m = pt(0, 0.62 * depth)
    label(m[0], m[1], driver_name, "middle", dy=-3)
    label(m[0], m[1], f"cone {gap:.0f} mm off the pad", "middle", dy=11)
    label(out_pt[0] - 8, out_pt[1] - 13, "straight out", "end", dy=4)
    leader((-7, 49), (-40, 74))
    label(-40, 74, "pocket cut in the rear plate", "end", dx=-3, dy=4)
    label(30, -17, "back from the driver, late", "start", dy=4)
    zl = port_x + 15
    rl = 0.5 * (rw + sd.wall_at(wall, zl)) - 4
    leader((port_x + 2.5, rw - 1), (zl - 1, rl))
    label(zl, rl, f"{hole:.0f} mm port, {duct:.0f} mm duct", "start", dy=4)
    blk = pt(0.36 * frame, -2.5)
    label(blk[0], blk[1], "pad", "middle", dy=4)
    label(zmax - 3, 0.2 * r_top, "to the mouth", "end", dy=4)
    return f'<svg viewBox="0 0 {W} {height}" role="img" aria-label="Section with the two sound paths">{"".join(o)}</svg>'


def network() -> str:
    """Block diagram of the model: what is lumped, what the solver gives, and what was added in this round."""
    bw, bh = 126, 44
    H = 300
    o = ['<defs><marker id="ah3" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="6" markerHeight="6" orient="auto"><path d="M0,0.5 L7.5,4 L0,7.5 z" fill="var(--ink2)"/></marker></defs>']

    def box(x, y, title, sub, colour, w=bw, dash=False):
        o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{bh}" rx="6" fill="{colour}" fill-opacity="0.14" stroke="{colour}" stroke-width="1.4"{" stroke-dasharray=\'5 3\'" if dash else ""}/>')
        o.append(f'<text x="{x + w / 2}" y="{y + 18}" text-anchor="middle" class="lab" style="font-weight:600">{esc(title)}</text>')
        o.append(f'<text x="{x + w / 2}" y="{y + 33}" text-anchor="middle">{esc(sub)}</text>')

    def arrow(x1, y1, x2, y2):
        o.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="var(--ink2)" stroke-width="1.3" marker-end="url(#ah3)"/>')

    y1, y2, y3 = 26, 128, 230
    xs = [6, 6 + 138, 6 + 276, 6 + 406]
    o.append(f'<text x="6" y="14" class="lab">Midrange way, one of two</text>')
    box(xs[0], y1, "Driver", "motor, cone, rear cup", C1)
    box(xs[1], y1, "Chamber", "3 mm of air: a spring", C1)
    box(xs[2], y1, "Port and duct", "a mass; lossy if loud", C1)
    for i in range(3):
        arrow(xs[i] + bw, y1 + bh / 2, xs[i + 1] - 2, y1 + bh / 2) if i < 2 else None
    # Horn in the middle, wide.
    hx, hw = xs[3] + 6, 196
    o.append(f'<rect x="{hx}" y="{y1}" width="{hw}" height="{y3 + bh - y1}" rx="6" fill="{C2}" fill-opacity="0.12" stroke="{C2}" stroke-width="1.4"/>')
    o.append(f'<text x="{hx + hw / 2}" y="{y2 + 4}" text-anchor="middle" class="lab" style="font-weight:600">Horn, solved in 3D</text>')
    o.append(f'<text x="{hx + hw / 2}" y="{y2 + 20}" text-anchor="middle">pressure at each opening</text>')
    o.append(f'<text x="{hx + hw / 2}" y="{y2 + 34}" text-anchor="middle">and at 2 m, per unit of flow</text>')
    arrow(xs[2] + bw, y1 + bh / 2, hx - 2, y1 + bh / 2)
    arrow(hx + hw, y2 + 12, hx + hw + 34, y2 + 12)
    o.append(f'<text x="{hx + hw + 40}" y="{y2 + 16}" class="lab">listener</text>')
    o.append(f'<text x="6" y="{y3 - 12}" class="lab">Compression driver way: its inside is new in this round</text>')
    box(xs[0], y3, "Diaphragm", "mass, spring, motor", C4, dash=True)
    box(xs[1], y3, "Phase plug", "slots and air gap", C4, dash=True)
    box(xs[2], y3, "Exit tube, bore", "30 mm + 18 mm long", C4, dash=True)
    arrow(xs[0] + bw, y3 + bh / 2, xs[1] - 2, y3 + bh / 2)
    arrow(xs[1] + bw, y3 + bh / 2, xs[2] - 2, y3 + bh / 2)
    arrow(xs[2] + bw, y3 + bh / 2, hx - 2, y3 + bh / 2)
    # The coupling the study is about.
    cx = xs[2] + bw / 2
    o.append(f'<path d="M{cx},{y1 + bh + 3} L{cx},{y3 - 30}" fill="none" stroke="{C3}" stroke-width="1.6" stroke-dasharray="5 3"/>')
    o.append(f'<text x="{cx - 8}" y="{y2 + 2}" text-anchor="end" class="lab">each way loads the other</text>')
    o.append(f'<text x="{cx - 8}" y="{y2 + 17}" text-anchor="end">through the horn: the ports notch the</text>')
    o.append(f'<text x="{cx - 8}" y="{y2 + 31}" text-anchor="end">driver; the driver reflects the midrange</text>')
    return f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Block diagram of the model">{"".join(o)}</svg>'
