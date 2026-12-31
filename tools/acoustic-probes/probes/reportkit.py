"""Report kit: a study's report as sections of blocks, split into pages that fit, and checked before it is shown.

A report script used to carry its own page shell, its own grouping of sections into pages (redone by hand
whenever a page grew past what the chat can show), and texts whose numbers were typed in. The kit takes
those over:

    rep = Report(HERE, out=paths.MID, name="report2")      # texts from HERE/text.json
    rep.value("notch_db", 1.74)                            # a number the texts may quote as {notch_db:.1f}
    s = rep.section("response")                            # title and lead from text["response"]
    s.add(line_chart(...))                                 # a chart from probes.charts, or any HTML
    s.table(head, rows)
    s.heading("The three finalists")
    s.image(path, "Cut through the plane of the midranges", crop=(39, 18.5))
    s.text("response_after")                               # text["response_after"]
    rep.cli()                                              # write, check, print; --strict fails on a problem

What `write()` produces, in `out`:

    <name>.html             the whole report, standalone: its own light and dark colours, images embedded
    <name>-<n>-<key>.html   one page per group of sections, each no taller than `limit`, for showing inline
    <name>.pages.json       the pages in order, with title and measured height, and the problems found

What it checks (each is a line in the output, and a failure under `--strict`):

    texts       a section or text key that text.json does not have; a key of text.json nothing used;
                a {placeholder} with no value bound to it
    pages       a block taller than a page; a page wider than the frame; an image that did not load
    labels      two SVG texts that overlap, or a text outside its drawing, in any chart or diagram

Heights and label boxes are measured in headless Chromium when one is on the machine (`$PROBES_BROWSER`, else
a Playwright download under ~/.cache/ms-playwright). Without it, heights are rough estimates and the label
check is skipped; the output says so. Fonts differ between that browser and the reader's, so `limit` leaves a
margin under the 2000 px a page may be.
"""

from __future__ import annotations

import argparse
import base64
import json
import math
import mimetypes
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .charts import EXTRA_STYLE, SCRIPT, STYLE, esc
from .charts import table as _table

WIDTH = 728  # the frame a page is shown in, CSS pixels
GUTTER = 8  # the host's side gutter, so content is WIDTH - 2 * GUTTER wide
LIMIT = 1900  # tallest page to make; the host's own limit is 2000

IMAGE_STYLE = """
.crop{overflow:hidden;border:1px solid var(--line);border-radius:var(--radius,8px)}
.crop img{display:block;width:100%;height:auto;border:0;border-radius:0}
figure.img>figcaption{font:12px/1.4 var(--font-sans,system-ui);color:var(--ink2);font-weight:400;margin:4px 0 0}
figure.img img{display:block;width:100%;height:auto}
"""
PAGE_STYLE = STYLE + EXTRA_STYLE + IMAGE_STYLE

# The whole report opens on its own, so it brings the colours the host would otherwise supply.
STANDALONE_STYLE = """
:root{--background:#ffffff;--foreground:#18181b;--muted-foreground:#6b6b73;--border:#e4e4e7;--card:#fafafa;--popover:#ffffff;
--chart-1:#2f62e0;--chart-2:#0f9f8c;--chart-3:#c98a04;--chart-4:#9a55e6;--radius:8px;--font-sans:system-ui,-apple-system,"Segoe UI",sans-serif}
@media (prefers-color-scheme:dark){:root{--background:#0b0b0c;--foreground:#f4f4f5;--muted-foreground:#8b8b93;--border:#2a2a2e;--card:#141416;--popover:#141416;
--chart-1:#5b8cff;--chart-2:#2dd4bf;--chart-3:#fbbf24;--chart-4:#c084fc}}
body{margin:0;background:var(--background);color:var(--foreground)}
main{max-width:712px;margin:0 auto;padding:28px 16px 48px}
"""

PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)(?::([^{}]*))?\}")

# Runs in the page once its images have loaded: where every block starts, how tall and wide the page is, and what is wrong with its drawings.
MEASURE = """
window.addEventListener('load', () => {
  const out = {height: document.documentElement.scrollHeight, width: document.documentElement.scrollWidth, tops: [], labels: [], images: []};
  for (const b of document.querySelectorAll('[data-b]')) out.tops.push(b.getBoundingClientRect().top + window.scrollY);
  for (const img of document.images) if (!img.complete || img.naturalWidth === 0) out.images.push(img.getAttribute('alt') || img.getAttribute('src'));
  for (const svg of document.querySelectorAll('svg')) {
    const box = svg.getBoundingClientRect(), fig = svg.closest('figure');
    const name = (fig && fig.querySelector('figcaption') || {textContent: svg.getAttribute('aria-label') || 'drawing'}).textContent;
    const ts = [...svg.querySelectorAll('text')].map(t => ({r: t.getBoundingClientRect(), s: t.textContent.trim()})).filter(t => t.r.width > 0 && t.s);
    for (const t of ts) if (t.r.left < box.left - 2 || t.r.right > box.right + 2 || t.r.top < box.top - 2 || t.r.bottom > box.bottom + 2) out.labels.push({figure: name, kind: 'outside', a: t.s});
    for (let i = 0; i < ts.length; i++) for (let j = i + 1; j < ts.length; j++) {
      const a = ts[i].r, b = ts[j].r, w = Math.min(a.right, b.right) - Math.max(a.left, b.left), h = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
      if (w > 2 && h > 4) out.labels.push({figure: name, kind: 'overlap', a: ts[i].s, b: ts[j].s});
    }
  }
  document.body.setAttribute('data-measure', JSON.stringify(out));
});
"""


def browser() -> str | None:
    """A headless Chromium to measure with, or None."""
    env = os.environ.get("PROBES_BROWSER")
    if env:
        return env if Path(env).exists() else None
    cache = Path.home() / ".cache" / "ms-playwright"
    for pattern in ("chromium_headless_shell-*/*/chrome-headless-shell", "chromium-*/*/chrome"):
        found = sorted(cache.glob(pattern))
        if found:
            return str(found[-1])
    return None


def measure(html: str, exe: str, width: int = WIDTH) -> dict:
    """Lay `html` out at `width` and return MEASURE's result."""
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "page.html"
        page.write_text(html.replace("</body>", f"<script>{MEASURE}</script></body>"))
        r = subprocess.run([exe, "--headless", "--no-sandbox", "--disable-gpu", "--hide-scrollbars", f"--window-size={width},50", "--allow-file-access-from-files", "--virtual-time-budget=3000", "--dump-dom", page.as_uri()],
                           capture_output=True, text=True, timeout=120)
    m = re.search(r'data-measure="([^"]*)"', r.stdout)
    if not m:
        raise RuntimeError("the browser returned no measurement: " + r.stderr[-300:])
    import html as _html

    return json.loads(_html.unescape(m.group(1)))


def estimate(block: str) -> float:
    """Rough height of a block when no browser is at hand: drawings by their view box, text by its length."""
    h = 0.0
    for w, hh in re.findall(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', block):
        h += float(hh) * (WIDTH - 2 * GUTTER) / float(w) + 60
    h += 30 * len(re.findall(r"<tr", block)) + 300 * len(re.findall(r"<img", block))
    words = re.sub(r"<svg.*?</svg>|<table.*?</table>|<[^>]+>|data-chart=\"[^\"]*\"", " ", block, flags=re.S)
    return h + 21 * math.ceil(len(words.strip()) / 80) + 24


def embed(html: str) -> str:
    """Local images as data URIs, so the page can be moved."""

    def sub(m):
        p = Path(m.group(2))
        if not p.is_absolute() or not p.exists():
            return m.group(0)
        kind = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        return f'{m.group(1)}data:{kind};base64,{base64.b64encode(p.read_bytes()).decode()}"'

    return re.sub(r'(<img[^>]*\ssrc=")([^"]+)"', sub, html)


@dataclass
class Section:
    report: "Report"
    key: str
    title: str
    blocks: list[str] = field(default_factory=list)
    new_page: bool = False

    def add(self, html: str) -> "Section":
        """A block: one chart, one table, one paragraph group. Pages break between blocks, never inside one."""
        if html:
            self.blocks.append(html)
        return self

    def text(self, key: str) -> "Section":
        return self.add(self.report.text(key))

    def heading(self, title: str, text_key: str | None = None) -> "Section":
        """A sub-heading, kept on the same page as the block that follows it."""
        self.report._glue.add((self.key, len(self.blocks)))
        return self.add(f"<h3>{esc(title)}</h3>" + (self.report.text(text_key) if text_key else ""))

    def table(self, head, rows) -> "Section":
        return self.add(_table(head, rows))

    def figure(self, title: str, sub: str, svg: str) -> "Section":
        """A drawing that is not a chart: a diagram as an SVG string."""
        return self.add(f'<figure><figcaption>{esc(title)}</figcaption><div class="sub">{sub}</div>{svg}</figure>')

    def image(self, path, caption: str, crop: tuple[float, float] | None = None) -> "Section":
        """An image file. `crop` cuts that share of the image's width off the top and the bottom."""
        path = Path(path)
        if not path.exists():
            self.report.problem("pages", f"section '{self.key}': image {path} does not exist")
            return self
        style = f' style="margin:-{crop[0]}% 0 -{crop[1]}%"' if crop else ""
        return self.add(f'<figure class="img"><div class="crop"><img src="{path}" alt="{esc(caption)}"{style}></div><figcaption>{esc(caption)}</figcaption></figure>')


class Report:
    def __init__(self, study, out, name: str = "report", text: dict | str | Path | None = None, limit: int = LIMIT, style: str = ""):
        self.study, self.out, self.name, self.limit, self.style = Path(study), Path(out), name, limit, style
        if text is None:
            text = self.study / "text.json"
        self.texts = text if isinstance(text, dict) else json.loads(Path(text).read_text())
        self.vals: dict[str, object] = {}
        self.sections: list[Section] = []
        self.problems: list[tuple[str, str]] = []
        self._used: set[str] = set()
        self._glue: set[tuple[str, int]] = set()

    # ---- texts and the numbers they quote
    def value(self, name: str, v) -> None:
        """Bind a number (or a string) that the texts may quote as {name} or {name:.1f}."""
        self.vals[name] = v

    def values(self, **kw) -> None:
        self.vals.update(kw)

    def problem(self, kind: str, what: str) -> None:
        if (kind, what) not in self.problems:
            self.problems.append((kind, what))

    def fill(self, s, key: str):
        if isinstance(s, list):
            return [self.fill(x, key) for x in s]
        if not isinstance(s, str):
            return s

        def sub(m):
            name, fmt = m.group(1), m.group(2)
            if name not in self.vals:
                self.problem("texts", f"text '{key}' quotes {{{name}}}, which has no value bound")
                return m.group(0)
            try:
                return format(self.vals[name], fmt or "")
            except (ValueError, TypeError):
                self.problem("texts", f"text '{key}': {{{name}:{fmt}}} does not format {self.vals[name]!r}")
                return m.group(0)

        return PLACEHOLDER.sub(sub, s)

    def text(self, key: str, default=None):
        """A text of text.json with its placeholders filled. A missing key is a problem, not an error."""
        self._used.add(key)
        if key not in self.texts:
            if default is None:
                self.problem("texts", f"text.json has no '{key}'")
            return default if default is not None else ""
        return self.fill(self.texts[key], key)

    # ---- sections
    def section(self, key: str, new_page: bool = False) -> Section:
        """A section whose title and lead are text[key] = [title, lead]."""
        t = self.text(key, default=[key, ""])
        title, lead = (t if isinstance(t, list) else [t, ""])[:2]
        s = Section(self, key, title, new_page=new_page)
        s.blocks.append(f"<h2>{esc(title)}</h2>{lead}")
        self._glue.add((key, 0))
        self.sections.append(s)
        return s

    # ---- pages
    def _head(self) -> str:
        if "head" not in self.texts:
            return ""
        title, lead = self.text("head")[:2]
        return f'<div class="head"><h1>{esc(title)}</h1>{lead}</div>'

    def _shell(self, body: str, title: str, standalone: bool = False) -> str:
        style = PAGE_STYLE + self.style + (STANDALONE_STYLE if standalone else "")
        body = f"<main>{body}</main>" if standalone else body
        return f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(title)}</title><style>{style}</style></head><body>{body}<script>{SCRIPT}</script></body></html>'

    def _pieces(self):
        """Every block in order: (section index or None for the head, block index, html)."""
        head = self._head()
        out = [(None, 0, head)] if head else []
        for i, s in enumerate(self.sections):
            out += [(i, j, b) for j, b in enumerate(s.blocks)]
        return out

    def _compose(self, pieces, mark: bool = False) -> str:
        """Blocks back into sections. A section continued from an earlier page gets its title again."""
        o, open_sec = [], None
        for sec, j, html in pieces:
            if sec != open_sec:
                if open_sec is not None:
                    o.append("</section>")
                if sec is not None:
                    o.append('<section class="probe">')
                    if j > 0:
                        o.append(f"<h2>{esc(self.sections[sec].title)} (continued)</h2>")
                open_sec = sec
            o.append(f"<div data-b>{html}</div>" if mark else html)
        if open_sec is not None:
            o.append("</section>")
        return "".join(o)

    def _heights(self, pieces, exe) -> list[float]:
        if not exe:
            return [estimate(html) for _, _, html in pieces]
        m = measure(self._shell(f'<style>body{{margin:0 {GUTTER}px}}</style>' + self._compose(pieces, mark=True), self.name), exe)
        tops = m["tops"] + [m["height"]]
        for lab in m["labels"]:
            self.problem("labels", f"'{lab['figure']}': " + (f"'{lab['a']}' and '{lab['b']}' overlap" if lab["kind"] == "overlap" else f"'{lab['a']}' is outside the drawing"))
        for img in m["images"]:
            self.problem("pages", f"image did not load: {img}")
        if m["width"] > WIDTH:
            self.problem("pages", f"the report is {m['width']} px wide; the frame is {WIDTH}")
        return [tops[i + 1] - tops[i] for i in range(len(pieces))]

    def _paginate(self, pieces, heights) -> list[list[int]]:
        """Greedy: keep a section whole where it fits, break between blocks where it does not."""
        pages, cur, used = [], [], 0.0
        allowance = 2 * GUTTER + 40  # the gutter, and a repeated title on a continued section

        def flush():
            nonlocal cur, used
            if cur:
                pages.append(cur)
            cur, used = [], 0.0

        i = 0
        while i < len(pieces):
            sec = pieces[i][0]
            j = i
            while j < len(pieces) and pieces[j][0] == sec:
                j += 1
            total = sum(heights[i:j])
            fresh = sec is not None and self.sections[sec].new_page
            if cur and (fresh or used + total + allowance > self.limit):
                # Start a page if the section then fits whole, or if this page is already half full.
                if fresh or total + allowance <= self.limit or used > 0.5 * self.limit:
                    flush()
            if used + total + allowance <= self.limit:
                cur += list(range(i, j))
                used += total
            else:  # the section is taller than what is left: break it between blocks
                k = i
                while k < j:
                    e = k + 1
                    while e < j and (pieces[k][0] is not None and (self.sections[sec].key, pieces[e - 1][1]) in self._glue):
                        e += 1  # a heading stays with the block after it
                    h = sum(heights[k:e])
                    if h + allowance > self.limit:
                        self.problem("pages", f"section '{self.sections[sec].key}': one block is {h:.0f} px tall, more than a page ({self.limit})")
                    if cur and used + h + allowance > self.limit:
                        flush()
                    cur += list(range(k, e))
                    used += h
                    k = e
            i = j
        flush()
        return pages

    def write(self, use_browser: bool = True) -> dict:
        """Write the whole report, its pages and the manifest. Returns the manifest."""
        exe = browser() if use_browser else None
        head_title = self.texts.get("head", [self.name])[0]
        pieces = self._pieces()
        heights = self._heights(pieces, exe)
        for key in self.texts:
            if key not in self._used:
                self.problem("texts", f"text.json has '{key}', which nothing in the report uses")
        self.out.mkdir(parents=True, exist_ok=True)
        for old in self.out.glob(f"{self.name}-*.html"):
            if re.fullmatch(rf"{re.escape(self.name)}-\d+-[a-z0-9_]+\.html", old.name):
                old.unlink()
        pages = []
        for n, idx in enumerate(self._paginate(pieces, heights), 1):
            part = [pieces[k] for k in idx]
            secs = [self.sections[s] for s in dict.fromkeys(p[0] for p in part if p[0] is not None)]
            path = self.out / f"{self.name}-{n}-{secs[0].key if secs else 'head'}.html"
            html = self._shell(self._compose(part), head_title)
            path.write_text(html)
            if exe:
                m = measure(html.replace("<body>", f'<body style="margin:0 {GUTTER}px">'), exe)
                height, measured = m["height"] + 2 * GUTTER, True
            else:
                height, measured = sum(heights[k] for k in idx) + 2 * GUTTER, False
            if height > 2000:
                self.problem("pages", f"{path.name} is {height:.0f} px tall; a page may be 2000")
            pages.append({"file": str(path), "title": f"{head_title}: " + ", ".join(s.title[0].lower() + s.title[1:] for s in secs) if secs else head_title,
                          "height": round(height), "measured": measured, "sections": [s.key for s in secs]})
        whole = self.out / f"{self.name}.html"
        whole.write_text(embed(self._shell(self._compose(pieces), head_title, standalone=True)))
        manifest = {"report": head_title, "whole": str(whole), "pages": pages, "measured_in_browser": bool(exe),
                    "problems": [{"kind": k, "what": w} for k, w in self.problems]}
        (self.out / f"{self.name}.pages.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False) + "\n")
        return manifest

    def cli(self, argv=None) -> None:
        """The command line every report script shares."""
        ap = argparse.ArgumentParser(description="Write the report, its pages and the manifest.")
        ap.add_argument("--strict", action="store_true", help="exit 1 if a check finds a problem")
        ap.add_argument("--no-browser", action="store_true", help="estimate heights and skip the label check")
        a = ap.parse_args(argv)
        m = self.write(use_browser=not a.no_browser)
        print(m["whole"])
        for p in m["pages"]:
            print(f"{p['file']}  {p['height']} px{'' if p['measured'] else ' (estimated)'}")
        if not m["measured_in_browser"]:
            print("no headless browser: heights are estimates and the label check was skipped")
        for p in m["problems"]:
            print(f"problem ({p['kind']}): {p['what']}")
        print(f"{len(m['pages'])} pages, {len(m['problems'])} problems")
        if a.strict and m["problems"]:
            raise SystemExit(1)
