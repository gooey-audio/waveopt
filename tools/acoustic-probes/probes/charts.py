"""Chart and page primitives of the probe reports: inline SVG charts with hover readouts, tables and the
page's style sheet.

A page built from these is self-contained (inline SVG, a few lines of script for the hover readouts) and takes
its colours from the host's theme variables, with fallbacks so it also opens on its own in a browser.

    STYLE, EXTRA_STYLE, SCRIPT          the style sheet, the mid-entry reports' additions to it, the hover script
    Frame, figure                       plot area with scales and axes; the <figure> wrapper
    line_chart, scatter_chart, bar_chart, table
    lines, clip_line_chart, xy_chart    curves clipped to the frame (not clamped), on a log or a linear x axis
"""

import html
import json
import math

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


# ---------------------------------------------------------------- the mid-entry reports
EXTRA_STYLE = """
.probe h3{font:600 14px/1.3 var(--font-sans,system-ui);margin:22px 0 6px;color:var(--ink)}
.probe ul{font:14px/1.5 var(--font-sans,system-ui);margin:0 0 12px;padding-left:20px;color:var(--ink2);max-width:66ch}
.probe li{margin:0 0 4px}
.probe li b{color:var(--ink);font-weight:600}
.probe a{color:var(--c1)}
.probe table{margin-bottom:16px}
.probe td.l,.probe th.l{text-align:left}
.probe td{vertical-align:top}
.head h1{font:600 21px/1.25 var(--font-sans,system-ui);margin:0 0 4px;color:var(--ink)}
.head p{font:13px/1.5 var(--font-sans,system-ui);margin:0 0 24px;color:var(--ink2)}
"""


_CLIP = [0]


def lines(title, sub, series, xlabel, unit, yrange, xticks, height=250, xlog=True, zero=None, xunit="Hz", dots=False):
    """series: [(name, colour, xs, ys)], all on the same xs. Curves are clipped to the frame, not clamped."""
    xs = series[0][2]
    f = Frame(xs[0], xs[-1], yrange[0], yrange[1], height, xlog=xlog)
    ax, _ = f.axes(xticks, nice_ticks(*yrange), xlabel, unit, xfmt=hz if xlog else fmt_tick, zero=zero)
    _CLIP[0] += 1
    cid = f"clip{_CLIP[0]}"
    o = [f'<clipPath id="{cid}"><rect x="{f.l}" y="{f.t}" width="{f.r-f.l}" height="{f.b-f.t}"/></clipPath>', ax]
    lo, hi = yrange[0] - 5 * (yrange[1] - yrange[0]), yrange[1] + 5 * (yrange[1] - yrange[0])
    for name, colour, x, y in series:
        pts = " ".join(f"{f.px(a):.1f},{f.py(min(max(b, lo), hi)):.1f}" for a, b in zip(x, y))
        o.append(f'<polyline clip-path="url(#{cid})" points="{pts}" fill="none" stroke="{colour}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>')
        if dots:
            for a, b in zip(x, y):
                if yrange[0] <= b <= yrange[1]:
                    o.append(f'<circle cx="{f.px(a):.1f}" cy="{f.py(b):.1f}" r="3" fill="{colour}" stroke="var(--surf)" stroke-width="1"/>')
    o.append(f'<line class="cross" x1="0" x2="0" y1="{f.t}" y2="{f.b}" stroke="var(--ink2)" stroke-width="1" style="display:none"/>')
    o.append(f'<rect x="{f.l}" y="{f.t}" width="{f.r-f.l}" height="{f.b-f.t}" fill="transparent"/>')
    meta = f.meta("line", unit=unit, xfmt=f"% {xunit}", series=[{"name": n, "color": c, "x": [round(v, 1) for v in x], "y": [round(v, 2) for v in y]} for n, c, x, y in series])
    legend = [(n, c, False) for n, c, _, _ in series] if len(series) > 1 else []
    return figure(title, sub, legend, "".join(o), meta, height)


def clip_line_chart(title, sub, series, xlabel, unit, yrange, xticks, height=250, zero=None):
    return lines(title, sub, series, xlabel, unit, yrange, xticks, height, True, zero)


def xy_chart(title, sub, series, xlabel, unit, yrange, xticks, height=250, xunit="mm", zero=None):
    return lines(title, sub, series, xlabel, unit, yrange, xticks, height, False, zero, xunit, dots=True)
