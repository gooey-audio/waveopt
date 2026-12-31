#!/usr/bin/env python3
"""Charts of the probe runs: reads runs/probes/*/rows.jsonl, writes one HTML page.

    python3 tools/acoustic-probes/report.py [--runs runs/probes] [--out runs/probes/report.html]

The page is self-contained (inline SVG, a few lines of script for the hover
readouts) and takes its colours from the host's theme variables, with
fallbacks so it also opens on its own in a browser.
"""

import argparse
import html
import json
import math
from pathlib import Path

W = 712  # drawing width in CSS pixels

STYLE = """
:root{--c1:var(--chart-1,#346bf1);--c2:var(--chart-2,#2dd4bf);--c3:var(--chart-3,#fbbf24);--c4:var(--chart-4,#c084fc);
--ink:var(--foreground,#f5f5f5);--ink2:var(--muted-foreground,#818181);--line:var(--border,#2a2a2a);--surf:var(--background,#0a0a0a);--box:var(--card,#111)}
.probe{margin:0 0 36px}
.probe h2{font:600 17px/1.3 var(--font-sans,system-ui);margin:0 0 4px;color:var(--ink)}
.probe p{font:14px/1.5 var(--font-sans,system-ui);margin:0 0 12px;color:var(--ink2);max-width:66ch}
.probe p b{color:var(--ink);font-weight:600}
figure{margin:0 0 20px;position:relative}
figcaption{font:600 13px/1.4 var(--font-sans,system-ui);color:var(--ink);margin:0 0 2px}
.sub{font:12px/1.4 var(--font-sans,system-ui);color:var(--ink2);margin:0 0 6px}
.legend{display:flex;flex-wrap:wrap;gap:4px 14px;font:12px/1.4 var(--font-sans,system-ui);color:var(--ink2);margin:0 0 4px}
.legend i{display:inline-block;width:14px;height:0;border-top:2px solid;vertical-align:middle;margin-right:5px}
.legend i.dot{width:8px;height:8px;border:0;border-radius:50%}
svg{display:block;width:100%;height:auto;overflow:visible}
svg text{font:11px var(--font-sans,system-ui);fill:var(--ink2);font-variant-numeric:tabular-nums}
svg .lab{fill:var(--ink);font-size:11.5px}
.tip{position:absolute;pointer-events:none;background:var(--popover,var(--box));border:1px solid var(--line);border-radius:6px;padding:6px 8px;
font:12px/1.45 var(--font-sans,system-ui);color:var(--ink2);white-space:nowrap;display:none;z-index:2}
.tip b{color:var(--ink);font-weight:600}
.tip i{display:inline-block;width:10px;border-top:2px solid;vertical-align:middle;margin-right:5px}
table{border-collapse:collapse;font:12.5px/1.4 var(--font-sans,system-ui);color:var(--ink);margin:0 0 6px;width:100%}
th,td{padding:4px 8px 4px 0;text-align:right;border-bottom:1px solid var(--line);font-variant-numeric:tabular-nums}
th{color:var(--ink2);font-weight:500}
th:first-child,td:first-child{text-align:left}
.note{font:12px/1.45 var(--font-sans,system-ui);color:var(--ink2);margin:2px 0 0}
"""

SCRIPT = """
for (const fig of document.querySelectorAll('figure[data-chart]')) {
  const d = JSON.parse(fig.dataset.chart), svg = fig.querySelector('svg'), tip = fig.querySelector('.tip');
  const cross = svg.querySelector('.cross'), ring = svg.querySelector('.ring');
  const sx = v => d.xlog ? Math.log(v) : v;
  const px = v => d.l + (sx(v) - sx(d.x0)) / (sx(d.x1) - sx(d.x0)) * (d.r - d.l);
  const py = v => d.b - (v - d.y0) / (d.y1 - d.y0) * (d.b - d.t);
  const row = (color, value, name) => {
    const el = document.createElement('div');
    if (color) { const k = document.createElement('i'); k.style.borderColor = color; el.append(k); }
    const b = document.createElement('b'); b.textContent = value; el.append(b, ' ' + name); return el;
  };
  const place = (x, y, box) => {
    tip.style.display = 'block';
    const w = tip.offsetWidth, left = x + 14 + w > box.width ? x - 14 - w : x + 14;
    tip.style.left = Math.max(0, left) + 'px'; tip.style.top = Math.max(0, y - 10) + 'px';
  };
  svg.addEventListener('pointerleave', () => { tip.style.display = 'none'; if (cross) cross.style.display = 'none'; if (ring) ring.style.display = 'none'; });
  svg.addEventListener('pointermove', e => {
    const box = svg.getBoundingClientRect(), k = d.w / box.width, mx = (e.clientX - box.left) * k, my = (e.clientY - box.top) * k;
    tip.replaceChildren();
    if (d.kind === 'line') {
      const xs = d.series[0].x; let best = 0;
      xs.forEach((x, i) => { if (Math.abs(px(x) - mx) < Math.abs(px(xs[best]) - mx)) best = i; });
      cross.style.display = ''; cross.setAttribute('x1', px(xs[best])); cross.setAttribute('x2', px(xs[best]));
      tip.append(row(null, d.xfmt.replace('%', Math.round(xs[best]).toLocaleString('en-US')), ''));
      for (const s of d.series) tip.append(row(s.color, s.y[best].toFixed(1) + ' ' + d.unit, s.name));
      place(px(xs[best]) / k, my / k, box);
    } else {
      let best = null, bd = 1e9;
      for (const p of d.points) { const dd = Math.hypot(px(p.x) - mx, py(p.y) - my); if (dd < bd) { bd = dd; best = p; } }
      if (!best || bd > 28) { tip.style.display = 'none'; ring.style.display = 'none'; return; }
      ring.style.display = ''; ring.setAttribute('cx', px(best.x)); ring.setAttribute('cy', py(best.y));
      tip.append(row(null, best.name, ''));
      for (const [name, value] of best.rows) tip.append(row(null, value, name));
      place(px(best.x) / k, py(best.y) / k, box);
    }
  });
}
"""


def esc(s):
    return html.escape(str(s), quote=True)


def nice_ticks(lo, hi, n=5):
    span = hi - lo
    step = 10 ** math.floor(math.log10(span / n))
    for m in (1, 2, 2.5, 5, 10):
        if span / (step * m) <= n + 0.5:
            step *= m
            break
    first = math.ceil(lo / step - 1e-9) * step
    out = []
    v = first
    while v <= hi + 1e-9:
        out.append(round(v, 6))
        v += step
    return out


def fmt_tick(v):
    return f"{v:g}"


def hz(v):
    return f"{v/1000:g}k" if v >= 1000 else f"{v:g}"


class Frame:
    """Plot area, scales and the shared axes drawing."""

    def __init__(self, x0, x1, y0, y1, height=250, xlog=False, left=44, right=14, top=10, bottom=34):
        self.x0, self.x1, self.y0, self.y1, self.h, self.xlog = x0, x1, y0, y1, height, xlog
        self.l, self.r, self.t, self.b = left, W - right, top, height - bottom

    def sx(self, v):
        return math.log(v) if self.xlog else v

    def px(self, v):
        return self.l + (self.sx(v) - self.sx(self.x0)) / (self.sx(self.x1) - self.sx(self.x0)) * (self.r - self.l)

    def py(self, v):
        return self.b - (v - self.y0) / (self.y1 - self.y0) * (self.b - self.t)

    def axes(self, xticks, yticks, xlabel, ylabel, xfmt=fmt_tick, zero=None):
        o = []
        for v in yticks:
            y = self.py(v)
            o.append(f'<line x1="{self.l}" x2="{self.r}" y1="{y:.1f}" y2="{y:.1f}" stroke="var(--line)" stroke-width="1"/>')
            o.append(f'<text x="{self.l-8}" y="{y+3.5:.1f}" text-anchor="end">{fmt_tick(v)}</text>')
        if zero is not None and self.y0 < zero < self.y1:
            y = self.py(zero)
            o.append(f'<line x1="{self.l}" x2="{self.r}" y1="{y:.1f}" y2="{y:.1f}" stroke="var(--ink2)" stroke-width="1"/>')
        for v in xticks:
            x = self.px(v)
            o.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{self.b}" y2="{self.b+4}" stroke="var(--line)" stroke-width="1"/>')
            o.append(f'<text x="{x:.1f}" y="{self.b+16}" text-anchor="middle">{xfmt(v)}</text>')
        o.append(f'<text x="{(self.l+self.r)/2:.1f}" y="{self.h-3}" text-anchor="middle">{esc(xlabel)}</text>')
        return "".join(o), ylabel

    def meta(self, kind, **extra):
        return {"kind": kind, "w": W, "l": self.l, "r": self.r, "t": self.t, "b": self.b, "x0": self.x0, "x1": self.x1, "y0": self.y0, "y1": self.y1, "xlog": self.xlog, **extra}


def figure(title, sub, legend, svg, meta, height):
    leg = "".join(f'<span><i class="{"dot" if dot else ""}" style="{"background" if dot else "border-color"}:{c}"></i>{esc(n)}</span>' for n, c, dot in legend)
    return (
        f'<figure data-chart="{esc(json.dumps(meta))}"><figcaption>{esc(title)}</figcaption><div class="sub">{esc(sub)}</div>'
        + (f'<div class="legend">{leg}</div>' if legend else "")
        + f'<svg viewBox="0 0 {W} {height}" role="img" aria-label="{esc(title)}">{svg}</svg><div class="tip"></div></figure>'
    )


def line_chart(title, sub, series, xlabel, unit, yrange, xticks, height=250, labels=None, zero=None, bands=()):
    """series: [(name, colour, xs, ys)], all on the same xs. labels: {name: (x, dy)} direct labels."""
    xs = series[0][2]
    f = Frame(xs[0], xs[-1], yrange[0], yrange[1], height, xlog=True)
    ax, _ = f.axes(xticks, nice_ticks(*yrange), xlabel, unit, xfmt=hz, zero=zero)
    o = []
    for lo, hi, text in bands:
        o.append(f'<rect x="{f.px(lo):.1f}" y="{f.t}" width="{f.px(hi)-f.px(lo):.1f}" height="{f.b-f.t}" fill="var(--ink2)" opacity="0.10"/>')
        o.append(f'<text x="{(f.px(lo)+f.px(hi))/2:.1f}" y="{f.t+12}" text-anchor="middle">{esc(text)}</text>')
    o.append(ax)
    for name, colour, x, y in series:
        pts = " ".join(f"{f.px(a):.1f},{f.py(min(max(b, yrange[0]), yrange[1])):.1f}" for a, b in zip(x, y))
        o.append(f'<polyline points="{pts}" fill="none" stroke="{colour}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>')
    for name, colour, x, y in series:
        if labels and name in labels:
            at, dy, text = labels[name]
            i = min(range(len(x)), key=lambda k: abs(math.log(x[k] / at)))
            o.append(f'<text x="{f.px(x[i]):.1f}" y="{f.py(y[i])+dy:.1f}" text-anchor="middle" class="lab" stroke="var(--surf)" stroke-width="3" paint-order="stroke">{esc(text)}</text>')
    o.append(f'<line class="cross" x1="0" x2="0" y1="{f.t}" y2="{f.b}" stroke="var(--ink2)" stroke-width="1" style="display:none"/>')
    o.append(f'<rect x="{f.l}" y="{f.t}" width="{f.r-f.l}" height="{f.b-f.t}" fill="transparent"/>')
    meta = f.meta("line", unit=unit, xfmt="% Hz", series=[{"name": n, "color": c, "x": [round(v, 1) for v in x], "y": [round(v, 2) for v in y]} for n, c, x, y in series])
    legend = [(n, c, False) for n, c, _, _ in series] if len(series) > 1 else []
    return figure(title, sub, legend, "".join(o), meta, height)


def scatter_chart(title, sub, groups, xlabel, ylabel, xrange, yrange, height=260, marks=(), zero=None, xzero=None, diagonal=None):
    """groups: [(name, colour, [(x, y, label, [(k, v)])], radius)]. marks: [(x, y, text, dx, dy)] direct labels."""
    f = Frame(xrange[0], xrange[1], yrange[0], yrange[1], height)
    ax, _ = f.axes(nice_ticks(*xrange, n=7), nice_ticks(*yrange), xlabel, ylabel, zero=zero)
    o = [ax]
    if diagonal is not None:
        (xa, ya), (xb, yb) = diagonal
        o.append(f'<line x1="{f.px(xa):.1f}" y1="{f.py(ya):.1f}" x2="{f.px(xb):.1f}" y2="{f.py(yb):.1f}" stroke="var(--ink2)" stroke-width="1"/>')
    if xzero is not None:
        o.append(f'<line x1="{f.px(xzero):.1f}" x2="{f.px(xzero):.1f}" y1="{f.t}" y2="{f.b}" stroke="var(--ink2)" stroke-width="1"/>')
    pts = []
    for name, colour, rows, radius in groups:
        for x, y, label, extra in rows:
            if not (xrange[0] <= x <= xrange[1] and yrange[0] <= y <= yrange[1]):
                continue
            o.append(f'<circle cx="{f.px(x):.1f}" cy="{f.py(y):.1f}" r="{radius}" fill="{colour}" stroke="var(--surf)" stroke-width="{2 if radius >= 4 else 1}"/>')
            pts.append({"x": x, "y": y, "name": label, "rows": extra})
    for x, y, text, dx, dy in marks:
        o.append(f'<text x="{f.px(x)+dx:.1f}" y="{f.py(y)+dy:.1f}" class="lab" text-anchor="{"end" if dx < 0 else "start"}" stroke="var(--surf)" stroke-width="3" paint-order="stroke">{esc(text)}</text>')
    o.append(f'<circle class="ring" r="7" fill="none" stroke="var(--ink)" stroke-width="1.5" style="display:none"/>')
    o.append(f'<rect x="{f.l}" y="{f.t}" width="{f.r-f.l}" height="{f.b-f.t}" fill="transparent"/>')
    legend = [(n, c, True) for n, c, _, _ in groups] if len(groups) > 1 else []
    return figure(title, sub, legend, "".join(o), f.meta("scatter", points=pts), height)


def bar_chart(title, sub, bars, unit, xmax, colour="var(--c1)", accent="var(--c2)"):
    """Horizontal bars: [(label, value, accent?)]."""
    row, top, left = 30, 6, 190
    height = top + row * len(bars) + 26
    scale = (W - left - 60) / xmax
    o = []
    for v in nice_ticks(0, xmax, n=5):
        x = left + v * scale
        o.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{top}" y2="{height-22}" stroke="var(--line)" stroke-width="1"/>')
        o.append(f'<text x="{x:.1f}" y="{height-8}" text-anchor="middle">{fmt_tick(v)}</text>')
    for i, (label, value, hot) in enumerate(bars):
        y = top + i * row + 6
        w = max(value * scale, 1)
        o.append(f'<text x="{left-10}" y="{y+13}" text-anchor="end" class="lab">{esc(label)}</text>')
        o.append(f'<path d="M{left},{y} h{w-4:.1f} a4,4 0 0 1 4,4 v10 a4,4 0 0 1 -4,4 h-{w-4:.1f} z" fill="{accent if hot else colour}"><title>{esc(label)}: {value:.2f} {esc(unit)}</title></path>')
        o.append(f'<text x="{left+w+6:.1f}" y="{y+13}" class="lab">{value:.2f}</text>')
    o.append(f'<text x="{W-4}" y="{height-8}" text-anchor="end">{esc(unit)}</text>')
    return f'<figure><figcaption>{esc(title)}</figcaption><div class="sub">{esc(sub)}</div><svg viewBox="0 0 {W} {height}" role="img" aria-label="{esc(title)}">{"".join(o)}</svg></figure>'


def table(head, rows):
    h = "".join(f"<th>{esc(c)}</th>" for c in head)
    b = "".join("<tr>" + "".join(f"<td>{esc(c)}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><thead><tr>{h}</tr></thead><tbody>{b}</tbody></table>"


def load(path):
    p = Path(path)
    return [json.loads(line) for line in p.read_text().splitlines() if line.strip()] if p.exists() else []


# ---------------------------------------------------------------- probes
def entry_section(runs):
    rows = load(runs / "entry" / "rows.jsonl")
    if not rows:
        return ""
    grid = [r for r in rows if r["origin"] == "grid"]
    v = sorted([r for r in grid if r["ports"]["vertical"]], key=lambda r: r["ports"]["x"])
    h = sorted([r for r in grid if not r["ports"]["vertical"]], key=lambda r: r["ports"]["x"])
    pick = [r for r in v if round(r["ports"]["x"]) in (14, 38, 57, 80)]
    cols = ["var(--c1)", "var(--c2)", "var(--c3)", "var(--c4)"]
    series = [(f'{r["ports"]["x"]:.0f} mm from the throat', cols[i], r["freqs"], r["mid_db"]) for i, r in enumerate(pick)]
    c1 = line_chart(
        "Midrange level through ports in the top and bottom walls",
        "On axis at 2 m, dB relative to the same ports on an infinite flat baffle. Shaded: the band the midrange has to cover.",
        series,
        "Frequency (Hz)",
        "dB",
        (-15, 15),
        [250, 500, 1000, 2000, 4000],
        zero=0,
        bands=[(500, 1600, "midrange band")],
    )

    def pts(rs, key):
        return [(r["ports"]["x"], r[key] if key != "mid_top_hz" else (r[key] or float("nan")) / 1000, f'{"top/bottom" if r["ports"]["vertical"] else "side"} walls, {r["ports"]["x"]:.0f} mm', [("gain 0.5–1.6 kHz", f'{r["mid_gain_db"]:+.1f} dB'), ("reaches", f'{(r["mid_top_hz"] or float("nan")):.0f} Hz'), ("offset to the tweeter", f'{r["offset_mm"]:+.1f} mm')]) for r in rs if r.get(key) is not None]

    c2 = scatter_chart(
        "How high the midrange reaches, by port position",
        "First frequency where the ports fall 6 dB below their 0.5–1 kHz level (kHz). The line marks a 1.6 kHz crossover.",
        [("Ports in the top and bottom walls", "var(--c1)", pts(v, "mid_top_hz"), 5), ("Ports in the side walls", "var(--c2)", pts(h, "mid_top_hz"), 5)],
        "Port centre, distance from the throat (mm)",
        "kHz",
        (10, 85),
        (0.8, 3.8),
        height=230,
        zero=1.6,
    )
    best = min(rows, key=lambda r: -r["mid_gain_db"] + 0.5 * r["mid_range_db"] + 20 * max(0, r["wall_fraction"] - 0.3) + 0.5 * max(0, 12 - r["port_area_cm2"]))
    t = table(
        ["Ports", "From throat", "Area (two)", "Share of wall", "Gain 0.5–1.6 kHz", "Reaches", "Offset to tweeter", "Sum loss at 1.25 kHz"],
        [
            [
                ("top/bottom" if r["ports"]["vertical"] else "side") + (" · best found" if r is best else ""),
                f'{r["ports"]["x"]:.0f} mm',
                f'{r["port_area_cm2"]:.0f} cm²',
                f'{100*r["wall_fraction"]:.0f} %',
                f'{r["mid_gain_db"]:+.1f} dB',
                f'{r["mid_top_hz"]:.0f} Hz' if r["mid_top_hz"] else "> 4 kHz",
                f'{r["offset_mm"]:+.1f} mm',
f'{min(r["sum_loss_db"][1], 0) + 0.0:.1f} dB'.replace("-0.0", "0.0"),
            ]
            for r in ([best] + [x for x in v if round(x["ports"]["x"]) in (22, 38, 57)] + [x for x in h if round(x["ports"]["x"]) in (38,)])
        ],
    )
    return c1 + c2 + t, rows, best


def wg_section(runs):
    rows = load(runs / "wg" / "rows.jsonl")
    if not rows:
        return ""
    ref = next((r for r in rows if r["origin"] == "reference"), None)
    sample = [r for r in rows if r["origin"] == "sample"]
    info = lambda r: [("depth", f'{r["design"]["depth"]:.0f} mm'), ("score", f'{r["score"]:.0f}'), ("beam", f'{r["beamwidth"][0]:.0f}° × {r["beamwidth"][1]:.0f}°'), ("delay position", f'{r["delay_xo_mm"]:.0f} mm'), ("it moves by", f'{r["delay_travel_mm"]:.0f} mm'), ("gain 1.5–3 kHz", f'{r["gain_lw_xo_db"]:+.1f} dB')]
    tl = [r for r in rows if r["origin"] == "time"]
    ll = [r for r in rows if r["origin"] == "level"]
    best_t = min(tl, key=lambda r: abs(r["delay_xo_mm"] + 30) / 5 + r["delay_travel_mm"] / 10 + r["astigmatism_mm"] / 10 + max(0, 80 - r["score"]) / 2) if tl else None
    lev = lambda r: -r["gain_lw_xo_db"] + max(0, 80 - r["score"]) / 2 + max(0, 100 - r["beamwidth"][0]) / 5
    best_l = min(ll, key=lev) if ll else None

    g1 = [("Sampled designs", "var(--c1)", [(r["design"]["depth"], -r["delay_xo_mm"], r["id"], info(r)) for r in sample], 3.5)]
    extra, marks = [], []
    if ref:
        extra.append((ref["design"]["depth"], -ref["delay_xo_mm"], "wgs4 winner", info(ref)))
        marks.append((ref["design"]["depth"], -ref["delay_xo_mm"], "wgs4 winner", -9, -6))
    if best_t:
        extra.append((best_t["design"]["depth"], -best_t["delay_xo_mm"], "time search", info(best_t)))
        marks.append((best_t["design"]["depth"], -best_t["delay_xo_mm"], "time search", 9, 15))
    g1.append(("Reference and search result", "var(--c3)", extra, 5.5))
    c1 = scatter_chart(
        "Where the dome appears to sit, against waveguide depth",
        "On-axis delay through 1.5–3 kHz as a distance behind the baffle (mm). The line is one-for-one with depth.",
        g1,
        "Waveguide depth (mm)",
        "mm behind the baffle",
        (10, 95),
        (0, 110),
        height=250,
        marks=marks,
        diagonal=((10, 10), (95, 95)),
    )
    beam = lambda r: math.sqrt(r["beamwidth"][0] * r["beamwidth"][1])
    ok = [r for r in sample if r["score"] >= 60]
    g2 = [
        ("Shallow guides, 15–40 mm deep", "var(--c1)", [(beam(r), r["gain_lw_xo_db"], r["id"], info(r)) for r in ok if r["design"]["depth"] < 40], 3.5),
        ("Deep guides, 40–90 mm", "var(--c2)", [(beam(r), r["gain_lw_xo_db"], r["id"], info(r)) for r in ok if r["design"]["depth"] >= 40], 3.5),
    ]
    extra, marks = [], []
    if ref:
        extra.append((beam(ref), ref["gain_lw_xo_db"], "wgs4 winner", info(ref)))
        marks.append((beam(ref), ref["gain_lw_xo_db"], "wgs4 winner", 9, 4))
    if best_l:
        extra.append((beam(best_l), best_l["gain_lw_xo_db"], "level search", info(best_l)))
        marks.append((beam(best_l), best_l["gain_lw_xo_db"], "level search", 9, 4))
    g2.append(("Reference and search result", "var(--c3)", extra, 5.5))
    c2 = scatter_chart(
        "Crossover-band level against beamwidth",
        "Listening-window level 1.5–3 kHz re the bare dome on an infinite baffle (dB). Sampled designs scoring 60 or more.",
        g2,
        "Beamwidth, mean of horizontal and vertical (degrees)",
        "dB",
        (40, 140),
        (0, 12),
        height=250,
        marks=marks,
    )
    head = ["Design", "Depth", "Score", "Beam H × V", "Delay position", "Moves 1.5–10 kHz", "H–V centre gap", "Gain 1.5–3 kHz", "Power gain"]
    line = lambda name, r: [name, f'{r["design"]["depth"]:.0f} mm', f'{r["score"]:.1f}', f'{r["beamwidth"][0]:.0f}° × {r["beamwidth"][1]:.0f}°', f'{r["delay_xo_mm"]:.0f} mm', f'{r["delay_travel_mm"]:.0f} mm', f'{r["astigmatism_mm"]:.0f} mm', f'{r["gain_lw_xo_db"]:+.1f} dB', f'{r["gain_power_xo_db"]:+.1f} dB']
    trows = ([line("wgs4 winner (reference)", ref)] if ref else []) + ([line("Time search result", best_t)] if best_t else []) + ([line("Level search result", best_l)] if best_l else [])
    return c1 + c2 + table(head, trows), rows, ref, best_t, best_l



def hd_section(runs):
    dome = load(runs / "hd-dome" / "rows.jsonl")
    horn = load(runs / "hd-de250" / "rows.jsonl")
    if not dome and not horn:
        return ""
    parts, trows = [], []
    guard = lambda r, beam: max(0, 80 - r["score"]) / 2 + max(0, beam - r["beamwidth"][0]) / 5
    info = lambda r: [("depth", f'{r["design"]["depth"]:.0f} mm'), ("score", f'{r["score"]:.0f}'), ("beam", f'{r["beamwidth"][0]:.0f}° × {r["beamwidth"][1]:.0f}°'), ("gain 1.5–3 kHz", f'{r["gain_xo_db"]:+.1f} dB'), ("driver HD2", f'{r["hd2_excursion_db"]:+.1f} dB'), ("driver HD3", f'{r["hd3_excursion_db"]:+.1f} dB'), ("air HD2", f'{r["hd2_air_pct"]:.2f} %')]
    line = lambda name, r: [name, f'{r["design"]["depth"]:.0f} mm', f'{r["score"]:.1f}', f'{r["beamwidth"][0]:.0f}° × {r["beamwidth"][1]:.0f}°', f'{r["gain_xo_db"]:+.1f} dB', f'{r["hd2_excursion_db"]:+.1f} dB', f'{r["hd3_excursion_db"]:+.1f} dB', f'{r["hd2_air_pct"]:.2f} %']
    for rows, label, beam, xr in ((dome, "SB26ADC dome in the 004 baffle", 100, (10, 95)), (horn, "DE250 on a free-standing ellipse", 80, (40, 210))):
        if not rows:
            continue
        ref = next((r for r in rows if r["origin"] == "reference"), None)
        sample = [r for r in rows if r["origin"] == "sample"]
        ex = [r for r in rows if r["origin"] == "excursion"]
        air = [r for r in rows if r["origin"] == "air"]
        best_e = min(ex, key=lambda r: 0.5 * (r["hd2_excursion_db"] + r["hd3_excursion_db"]) + guard(r, beam)) if ex else None
        best_a = min(air, key=lambda r: 20 * math.log10(r["hd2_air_pct"]) + guard(r, beam)) if air else None
        good = [r for r in sample if r["score"] >= 60]
        poor = [r for r in sample if r["score"] < 60]
        groups = [("Sampled, score 60 or more", "var(--c1)", [(r["design"]["depth"], r["hd3_excursion_db"], r["id"], info(r)) for r in good], 3.5), ("Sampled, score below 60", "var(--c4)", [(r["design"]["depth"], r["hd3_excursion_db"], r["id"], info(r)) for r in poor], 3.5)]
        extra, marks = [], []
        side = lambda x: -9 if x > xr[0] + 0.8 * (xr[1] - xr[0]) else 9
        if ref:
            extra.append((ref["design"]["depth"], ref["hd3_excursion_db"], "published design", info(ref)))
            marks.append((ref["design"]["depth"], ref["hd3_excursion_db"], "published design", side(ref["design"]["depth"]), -7))
        if best_e:
            extra.append((best_e["design"]["depth"], best_e["hd3_excursion_db"], "search result", info(best_e)))
            marks.append((best_e["design"]["depth"], best_e["hd3_excursion_db"], "search result", side(best_e["design"]["depth"]), 14))
        groups.append(("Published design and search result", "var(--c3)", extra, 5.5))
        ys = [r["hd3_excursion_db"] for r in rows]
        lo, hi = 5 * math.floor(min(ys) / 5), 5 * math.ceil(max(ys) / 5)
        parts.append(
            scatter_chart(
                f"Driver third harmonic against depth · {label}",
                "Change in the driver's own 3rd harmonic for fundamentals of 1.5–3 kHz at equal level, dB re the bare source on a flat baffle. Lower is cleaner.",
                groups,
                "Waveguide depth (mm)",
                "dB",
                xr,
                (lo, hi),
                height=240,
                marks=marks,
            )
        )
        if ref:
            trows.append(line(f"{label} · published", ref))
        if best_e:
            trows.append(line("… driver-distortion search", best_e))
        if best_a:
            trows.append(line("… air-distortion search", best_a))
    src = dome or horn
    ref = next((r for r in src if r["origin"] == "reference"), None)
    if ref:
        c = ref["curves"]
        series = [("Bare dome on a flat baffle", "var(--c1)", c["freqs"], c["hd2_air_bare_pct"]), ("Published waveguide", "var(--c2)", c["freqs"], c["hd2_air_pct"])]
        lowest = min((r for r in src if r["score"] >= 75), key=lambda r: r["hd2_air_pct"], default=None)
        highest = max((r for r in src if r["score"] >= 75), key=lambda r: r["hd2_air_pct"], default=None)
        if lowest and highest:
            series.append(("Lowest of the designs scoring 75 or more", "var(--c3)", lowest["curves"]["freqs"], lowest["curves"]["hd2_air_pct"]))
            series.append(("Highest of the designs scoring 75 or more", "var(--c4)", highest["curves"]["freqs"], highest["curves"]["hd2_air_pct"]))
        top = max(max(y) for _, _, _, y in series)
        parts.append(line_chart("Second harmonic generated in the air · " + ("SB26ADC dome" if dome else "DE250"), "At 94 dB at 2 m (100 dB at 1 m), percent of the fundamental. It doubles for every 6 dB of level.", series, "Frequency (Hz)", "%", (0, math.ceil(top * 2) / 2), [1000, 2000, 4000, 8000, 16000], height=230))
    head = ["Design", "Depth", "Score", "Beam H × V", "Gain 1.5–3 kHz", "Driver HD2", "Driver HD3", "Air HD2 4–12 kHz"]
    return "".join(parts) + table(head, trows), dome, horn


def rings_section(runs):
    runs_found = [(n, load(runs / f"rings{n}" / "rows.jsonl")) for n in (1, 2, 3)]
    runs_found = [(n, rows) for n, rows in runs_found if rows]
    if not runs_found:
        return ""
    base = {r["id"]: r for r in runs_found[0][1] if r["origin"] == "baseline"}
    real = lambda r: [x for x in r["baffle"]["rings"] if x["depth"] >= 3]
    best = [(n, min((r for r in rows if r["origin"] != "baseline" and len(real(r)) == n), key=lambda r: r["ripple_db"], default=None), rows) for n, rows in runs_found]
    best = [(n, b, rows) for n, b, rows in best if b]
    bars = [("Plain baffle, 3 mm edge", base["edge-3"]["ripple_db"], False), ("12 mm edge radius", base["edge-12"]["ripple_db"], False), ("25 mm edge radius", base["edge-25"]["ripple_db"], False), ("40 mm edge radius", base["edge-40"]["ripple_db"], False)]
    for n, b, _ in best:
        bars.append((f"3 mm edge + best {n}-ring layout", b["ripple_db"], True))
    c1 = bar_chart("Response ripple of a 1 in dome on a 220 mm round baffle", "RMS deviation from a smooth trend, 0.9–8 kHz, averaged over 0–45° off axis. Lower is flatter.", bars, "dB", max(v for _, v, _ in bars) * 1.15)
    cols = {1: "var(--c1)", 2: "var(--c2)", 3: "var(--c4)"}
    groups = []
    for n, rows in runs_found:
        pts = []
        for r in rows:
            rr = real(r)
            if r["origin"] == "baseline" or len(rr) != n:
                continue
            deepest = max(x["depth"] for x in rr)
            label = " · ".join(f'r {x["radius"]:.0f}, {x["width"]:.0f} wide, {x["depth"]:.0f} deep' for x in sorted(rr, key=lambda x: x["radius"]))
            pts.append((deepest, r["ripple_db"], label, [("ripple 0–45°", f'{r["ripple_db"]:.2f} dB'), ("on axis", f'{r["ripple_axis_db"]:.2f} dB'), ("at 60°", f'{r["ripple_60_db"]:.2f} dB')]))
        groups.append((f"{n} ring" + ("s" if n > 1 else ""), cols[n], pts, 3.5))
    plain = base["edge-3"]["ripple_db"]
    top = max(y for _, _, pts, _ in groups for _, y, _, _ in pts)
    c2 = scatter_chart(
        "Every ring layout solved, by trench depth",
        f"Ripple 0–45° (dB) against the depth of the deepest trench. The line is the plain baffle, {plain:.2f} dB: nothing lands below it.",
        groups,
        "Depth of the deepest trench (mm)",
        "dB",
        (0, 62),
        (0, math.ceil(top)),
        height=250,
        zero=plain,
    )
    n, b, _ = best[0]
    deep = min((r for _, rows in runs_found for r in rows if r["origin"] != "baseline" and len(real(r)) == 1 and 20 <= real(r)[0]["depth"] <= 45 and 50 <= real(r)[0]["radius"] <= 85), key=lambda r: r["ripple_db"], default=None)
    f = b["freqs"]
    series = [("Plain baffle, 3 mm edge", "var(--c1)", f, base["edge-3"]["level_db"][0]), ("40 mm edge radius", "var(--c2)", f, base["edge-40"]["level_db"][0])]
    if deep:
        x = real(deep)[0]
        series.append((f'Plain + one trench {x["depth"]:.0f} mm deep at r {x["radius"]:.0f} mm', "var(--c3)", f, deep["level_db"][0]))
    c3 = line_chart("On-axis response", "dB relative to the same piston on an infinite flat baffle, at 2 m.", series, "Frequency (Hz)", "dB", (-10, 10), [700, 1000, 2000, 4000, 8000], zero=0, height=230)
    head = ["Baffle", "Rings (radius / width / depth, mm)", "Ripple 0–45°", "On axis", "60°", "Power"]
    trows = [[label, "none", f'{base[k]["ripple_db"]:.2f} dB', f'{base[k]["ripple_axis_db"]:.2f}', f'{base[k]["ripple_60_db"]:.2f}', f'{base[k]["ripple_power_db"]:.2f}'] for label, k in (("Plain, 3 mm edge", "edge-3"), ("25 mm edge radius", "edge-25"), ("40 mm edge radius", "edge-40"))]
    for n, r, _ in best:
        rings = " · ".join(f'{x["radius"]:.0f} / {x["width"]:.0f} / {x["depth"]:.0f}' for x in sorted(real(r), key=lambda x: x["radius"]))
        trows.append([f"3 mm edge + best {n}-ring layout", rings, f'{r["ripple_db"]:.2f} dB', f'{r["ripple_axis_db"]:.2f}', f'{r["ripple_60_db"]:.2f}', f'{r["ripple_power_db"]:.2f}'])
    return c1 + c2 + c3 + table(head, trows), best, base


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", default="runs/probes")
    ap.add_argument("--out", default=None)
    ap.add_argument("--text", default=str(Path(__file__).with_name("report-text.json")), help="JSON file of section texts: {entry: [title, html], ...}")
    ap.add_argument("--only", default=None, help="one section: entry | hd | wg | rings")
    a = ap.parse_args()
    runs = Path(a.runs)
    text = json.loads(Path(a.text).read_text()) if a.text and Path(a.text).exists() else {}
    parts = []
    for key, fn in (("entry", entry_section), ("hd", hd_section), ("wg", wg_section), ("rings", rings_section)):
        if a.only and a.only != key:
            continue
        got = fn(runs)
        if not got:
            continue
        title, body = text.get(key, [key, ""])
        parts.append(f'<section class="probe">' + (f"<h2>{esc(title)}</h2>" if title else "") + f"{body}{got[0]}</section>")
    page = f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Acoustic probes</title><style>{STYLE}</style></head><body>' + "".join(parts) + f"<script>{SCRIPT}</script></body></html>"
    out = Path(a.out or runs / "report.html")
    out.write_text(page)
    print(out, len(page))


if __name__ == "__main__":
    main()
