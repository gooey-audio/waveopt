"""HTML gallery of a reference-matrix run: each horn's 3D body next to its score.

    python -m waveopt_studio matrix --gallery <label>   # -> runs/matrix/<label>.html

The page is self-contained apart from three.js (CDN): meshes are decimated
for display and embedded, quantized, as base64. It holds third-party
geometry, so keep it private (it lives in runs/, which is gitignored).
"""

from __future__ import annotations

import base64
import html
import json
from pathlib import Path

import numpy as np

from . import references

DISPLAY_FACES = 24000
THREE = "https://cdn.jsdelivr.net/npm/three@0.170.0"


def _display_mesh(ref: dict) -> dict:
    """Decimated, quantized body for the viewer (uint16 positions in its bbox)."""
    import pymeshlab as ml

    t = references._load_body(ref)
    v, f = np.asarray(t.vertices, float), np.asarray(t.faces, np.int64)
    if len(f) > DISPLAY_FACES:
        ms = ml.MeshSet()
        ms.add_mesh(ml.Mesh(v, f.astype(np.int32)))
        ms.meshing_decimation_quadric_edge_collapse(targetfacenum=DISPLAY_FACES, planarquadric=True, preservenormal=True, qualitythr=0.3)
        m = ms.current_mesh()
        v, f = m.vertex_matrix(), m.face_matrix().astype(np.int64)
    lo, hi = v.min(axis=0), v.max(axis=0)
    q = np.round((v - lo) / np.maximum(hi - lo, 1e-9) * 65535).astype("<u2")
    idx = f.astype("<u2" if len(v) < 65536 else "<u4")
    return {
        "lo": lo.round(3).tolist(),
        "hi": hi.round(3).tolist(),
        "pos": base64.b64encode(q.tobytes()).decode(),
        "idx": base64.b64encode(idx.tobytes()).decode(),
        "idx32": idx.dtype.itemsize == 4,
    }


def build(record: dict, out: Path, progress=print) -> Path:
    cat = references.catalog(refresh=True)
    items = []
    for rid, r in sorted(record["results"].items(), key=lambda kv: -kv[1]["score"]):
        ref = cat.get(rid)
        if ref is None:
            progress(f"  {rid}: not in the catalog any more, skipped")
            continue
        progress(f"  mesh {rid}")
        items.append(
            {
                "id": rid,
                **{k: r[k] for k in ("name", "mount", "throat_mm", "size_mm", "score", "verdict", "freqs", "beamwidth_h", "beamwidth_v", "di_2_10k_db", "lobing_db", "triangles", "solve_s", "median_bw")},
                "author": ref.get("author", ""),
                "license": ref.get("license", ""),
                "source_url": ref.get("source_url", ""),
                "description": ref.get("description", ""),
                "mesh": _display_mesh(ref),
            }
        )
    meta = {
        "label": record["label"],
        "created": record["created"],
        "backend": record["backend_label"],
        "tier": record["tier"],
        "commit": record["git"].get("commit"),
        "failed": record.get("failed", {}),
    }
    page = TEMPLATE.replace("__THREE__", THREE).replace("__TITLE__", html.escape(f"Reference horns · {record['label']}"))
    page = page.replace("__DATA__", json.dumps({"meta": meta, "items": items}).replace("</", "<\\/"))
    out.write_text(page)
    return out


TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
.viz-root {
  color-scheme: light;
  --page: #f9f9f7; --surface-1: #fcfcfb; --text-primary: #0b0b0b; --text-secondary: #52514e;
  --muted: #898781; --grid: #e1e0d9; --axis: #c3c2b7; --border: rgba(11,11,11,0.10);
  --series-1: #2a78d6; --series-2: #eb6834; --model: #b9c3cf;
  --good: #0ca30c; --warning: #fab219; --serious: #ec835a; --critical: #d03b3b;
}
@media (prefers-color-scheme: dark) {
  :root:where(:not([data-theme="light"])) .viz-root {
    color-scheme: dark;
    --page: #0d0d0d; --surface-1: #1a1a19; --text-primary: #ffffff; --text-secondary: #c3c2b7;
    --muted: #898781; --grid: #2c2c2a; --axis: #383835; --border: rgba(255,255,255,0.10);
    --series-1: #3987e5; --series-2: #d95926; --model: #9aa5b1;
  }
}
:root[data-theme="dark"] .viz-root {
  color-scheme: dark;
  --page: #0d0d0d; --surface-1: #1a1a19; --text-primary: #ffffff; --text-secondary: #c3c2b7;
  --muted: #898781; --grid: #2c2c2a; --axis: #383835; --border: rgba(255,255,255,0.10);
  --series-1: #3987e5; --series-2: #d95926; --model: #9aa5b1;
}
* { box-sizing: border-box; }
body { margin: 0; }
.viz-root { background: var(--page); color: var(--text-primary); font: 14px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; min-height: 100vh; }
header { position: sticky; top: 0; z-index: 5; background: var(--page); border-bottom: 1px solid var(--border); padding: 12px 24px; display: flex; gap: 16px; align-items: center; flex-wrap: wrap; }
header h1 { font-size: 16px; margin: 0; font-weight: 600; }
header .meta { color: var(--text-secondary); font-size: 12px; }
header .filters { margin-left: auto; display: flex; gap: 6px; }
header button { font: inherit; font-size: 12px; padding: 4px 10px; border-radius: 6px; border: 1px solid var(--border); background: var(--surface-1); color: var(--text-secondary); cursor: pointer; }
header button[aria-pressed="true"] { color: var(--text-primary); border-color: var(--text-secondary); }
main { max-width: 1280px; margin: 0 auto; padding: 16px 24px 64px; display: flex; flex-direction: column; gap: 16px; }
.card { background: var(--surface-1); border: 1px solid var(--border); border-radius: 10px; display: grid; grid-template-columns: minmax(320px, 1fr) minmax(360px, 1.15fr); overflow: hidden; }
.card[hidden] { display: none; }
.view { position: relative; min-height: 380px; border-right: 1px solid var(--border); }
.view canvas { position: absolute; inset: 0; width: 100% !important; height: 100% !important; display: block; cursor: grab; }
.view .hint { position: absolute; left: 12px; bottom: 10px; color: var(--muted); font-size: 11px; pointer-events: none; }
.view .rank { position: absolute; left: 12px; top: 10px; color: var(--muted); font-size: 12px; font-variant-numeric: tabular-nums; }
.info { padding: 16px 20px; display: flex; flex-direction: column; gap: 12px; min-width: 0; }
.title { display: flex; align-items: baseline; gap: 12px; }
.title h2 { font-size: 17px; margin: 0; font-weight: 600; flex: 1; }
.score { text-align: right; }
.score .num { font-size: 34px; font-weight: 600; line-height: 1; }
.score .verdict { font-size: 12px; color: var(--text-secondary); display: inline-flex; gap: 5px; align-items: center; margin-top: 4px; }
.score .verdict i { width: 9px; height: 9px; border-radius: 50%; display: inline-block; }
.sub { color: var(--text-secondary); font-size: 12px; }
.sub a { color: inherit; }
table.bw { border-collapse: collapse; font-size: 12px; font-variant-numeric: tabular-nums; width: 100%; }
table.bw th { color: var(--muted); font-weight: 500; text-align: right; padding: 2px 6px; }
table.bw td { text-align: right; padding: 2px 6px; border-top: 1px solid var(--grid); }
table.bw th:first-child, table.bw td:first-child { text-align: left; }
.chart { position: relative; }
.chart svg { display: block; width: 100%; height: auto; overflow: visible; }
.legend { display: flex; gap: 14px; font-size: 12px; color: var(--text-secondary); }
.legend span { display: inline-flex; align-items: center; gap: 6px; }
.legend b { width: 14px; height: 2px; display: inline-block; border-radius: 1px; }
.tip { position: absolute; pointer-events: none; background: var(--surface-1); border: 1px solid var(--border); border-radius: 6px; padding: 6px 8px; font-size: 12px; box-shadow: 0 2px 8px rgba(0,0,0,.12); white-space: nowrap; font-variant-numeric: tabular-nums; }
.tip .row { display: flex; gap: 8px; align-items: center; }
.tip .row b { font-weight: 600; min-width: 34px; text-align: right; }
.tip .sw { width: 10px; height: 2px; display: inline-block; }
details { font-size: 12px; color: var(--text-secondary); }
details table { border-collapse: collapse; font-variant-numeric: tabular-nums; margin-top: 6px; }
details td, details th { padding: 1px 8px; text-align: right; }
@media (max-width: 860px) { .card { grid-template-columns: 1fr; } .view { border-right: 0; border-bottom: 1px solid var(--border); } }
</style>
<script type="importmap">{"imports": {"three": "__THREE__/build/three.module.js", "three/addons/": "__THREE__/examples/jsm/"}}</script>
</head>
<body>
<div class="viz-root">
<header>
  <h1>Reference horns</h1>
  <span class="meta" id="meta"></span>
  <div class="filters" role="group" aria-label="Mount">
    <button data-mount="all" aria-pressed="true">All</button>
    <button data-mount="baffle" aria-pressed="false">Baffle</button>
    <button data-mount="free" aria-pressed="false">Free-standing</button>
  </div>
</header>
<main id="cards"></main>
</div>
<script type="application/json" id="data">__DATA__</script>
<script type="module">
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";

const { meta, items } = JSON.parse(document.getElementById("data").textContent);
const css = (name) => getComputedStyle(document.querySelector(".viz-root")).getPropertyValue(name).trim();
const el = (tag, attrs = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) k === "class" ? (e.className = v) : e.setAttribute(k, v);
  for (const k of kids) e.append(k);
  return e;
};
const SVG = "http://www.w3.org/2000/svg";
const svg = (tag, attrs = {}) => {
  const e = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  return e;
};
const STATUS = { Excellent: ["--good", "✓"], Good: ["--good", "✓"], Fair: ["--warning", "!"], Problematic: ["--critical", "×"] };
const interp = (f, y, at) => {
  const lx = f.map(Math.log), a = Math.log(at);
  if (a <= lx[0]) return y[0];
  for (let i = 1; i < lx.length; i++) if (a <= lx[i]) return y[i - 1] + ((a - lx[i - 1]) / (lx[i] - lx[i - 1])) * (y[i] - y[i - 1]);
  return y[y.length - 1];
};

document.getElementById("meta").textContent =
  `${items.length} horns · ${meta.backend} · ${meta.tier} tier · run ${meta.label}` + (Object.keys(meta.failed).length ? ` · ${Object.keys(meta.failed).length} failed` : "");

// ------------------------------------------------------------- beamwidth chart
const YMAX = 200;
function chart(it) {
  const W = 560, H = 210, m = { l: 36, r: 54, t: 8, b: 26 };
  const f0 = Math.log(it.freqs[0]), f1 = Math.log(it.freqs[it.freqs.length - 1]);
  const x = (f) => m.l + ((Math.log(f) - f0) / (f1 - f0)) * (W - m.l - m.r);
  const y = (v) => m.t + (1 - Math.min(v, YMAX) / YMAX) * (H - m.t - m.b);
  const root = el("div", { class: "chart" });
  const s = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `${it.name}: −6 dB beamwidth versus frequency, horizontal and vertical` });
  for (const v of [0, 45, 90, 135, 180]) {
    s.append(svg("line", { x1: m.l, x2: W - m.r, y1: y(v), y2: y(v), stroke: v === 0 ? "var(--axis)" : "var(--grid)", "stroke-width": 1 }));
    const t = svg("text", { x: m.l - 6, y: y(v) + 4, "text-anchor": "end", "font-size": 11, fill: "var(--muted)" });
    t.textContent = v + "°";
    s.append(t);
  }
  for (const f of [500, 1000, 2000, 4000, 8000, 16000]) {
    if (f < it.freqs[0] || f > it.freqs[it.freqs.length - 1]) continue;
    const t = svg("text", { x: x(f), y: H - 8, "text-anchor": "middle", "font-size": 11, fill: "var(--muted)" });
    t.textContent = f >= 1000 ? f / 1000 + "k" : f;
    s.append(t);
  }
  const series = [["H", it.beamwidth_h, "var(--series-1)"], ["V", it.beamwidth_v, "var(--series-2)"]];
  for (const [name, ys, color] of series) {
    const d = it.freqs.map((f, i) => `${i ? "L" : "M"}${x(f).toFixed(1)},${y(ys[i]).toFixed(1)}`).join("");
    s.append(svg("path", { d, fill: "none", stroke: color, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }));
    const last = ys[ys.length - 1];
    const lab = svg("text", { x: W - m.r + 6, y: y(last) + (name === "H" ? -3 : 11), "font-size": 11, fill: "var(--text-secondary)" });
    lab.textContent = `${name} ${Math.round(last)}°`;
    s.append(lab);
  }
  const cross = svg("line", { y1: m.t, y2: H - m.b, stroke: "var(--axis)", "stroke-width": 1, visibility: "hidden" });
  const dots = series.map(([, , color]) => svg("circle", { r: 4, fill: color, stroke: "var(--surface-1)", "stroke-width": 2, visibility: "hidden" }));
  s.append(cross, ...dots);
  const hit = svg("rect", { x: m.l, y: 0, width: W - m.l - m.r, height: H - m.b, fill: "transparent" });
  s.append(hit);
  const tip = el("div", { class: "tip", hidden: "" });
  const move = (ev) => {
    const r = s.getBoundingClientRect();
    const px = ((ev.clientX - r.left) / r.width) * W;
    let i = 0;
    it.freqs.forEach((f, j) => { if (Math.abs(x(f) - px) < Math.abs(x(it.freqs[i]) - px)) i = j; });
    const fx = x(it.freqs[i]);
    cross.setAttribute("x1", fx); cross.setAttribute("x2", fx); cross.setAttribute("visibility", "visible");
    series.forEach(([, ys], k) => { dots[k].setAttribute("cx", fx); dots[k].setAttribute("cy", y(ys[i])); dots[k].setAttribute("visibility", "visible"); });
    tip.replaceChildren(el("div", { class: "sub" }, `${Math.round(it.freqs[i])} Hz`));
    for (const [name, ys, color] of series) {
      const sw = el("span", { class: "sw" }); sw.style.background = color;
      const v = ys[i] >= 359 ? "no −6 dB" : `${Math.round(ys[i])}°`;
      tip.append(el("div", { class: "row" }, sw, el("b", {}, v), name === "H" ? "horizontal" : "vertical"));
    }
    tip.hidden = false;
    const left = (fx / W) * r.width;
    tip.style.left = Math.min(left + 12, r.width - 150) + "px";
    tip.style.top = "8px";
  };
  const leave = () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); dots.forEach((d) => d.setAttribute("visibility", "hidden")); };
  hit.addEventListener("pointermove", move);
  hit.addEventListener("pointerleave", leave);
  const legend = el("div", { class: "legend" });
  for (const [name, , color] of series) {
    const b = el("b"); b.style.background = color;
    legend.append(el("span", {}, b, name === "H" ? "Horizontal" : "Vertical"));
  }
  legend.append(el("span", {}, "−6 dB beamwidth (capped at 200°)"));
  root.append(legend, s, tip);
  return root;
}

function dataTable(it) {
  const d = el("details", {}, el("summary", {}, "Data table"));
  const t = el("table", {}, el("tr", {}, el("th", {}, "Hz"), el("th", {}, "H °"), el("th", {}, "V °")));
  it.freqs.forEach((f, i) => t.append(el("tr", {}, el("td", {}, String(Math.round(f))), el("td", {}, String(Math.round(it.beamwidth_h[i]))), el("td", {}, String(Math.round(it.beamwidth_v[i]))))));
  d.append(t);
  return d;
}

// ------------------------------------------------------------- 3D viewers
const b64 = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0)).buffer;
function geometry(mesh) {
  const q = new Uint16Array(b64(mesh.pos));
  const pos = new Float32Array(q.length);
  for (let i = 0; i < q.length; i++) {
    const a = i % 3;
    pos[i] = mesh.lo[a] + (q[i] / 65535) * (mesh.hi[a] - mesh.lo[a]);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  g.setIndex(new THREE.BufferAttribute(mesh.idx32 ? new Uint32Array(b64(mesh.idx)) : new Uint16Array(b64(mesh.idx)), 1));
  g.computeVertexNormals();
  return g;
}

const live = new Map();
function startViewer(card, it) {
  const host = card.querySelector(".view");
  const renderer = new THREE.WebGLRenderer({ antialias: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  host.prepend(renderer.domElement);
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(css("--surface-1"));
  const g = it._geom || (it._geom = geometry(it.mesh));
  // Studio frame: +Z is the horn axis (mouth forward), Y up.
  const mat = new THREE.MeshStandardMaterial({ color: new THREE.Color(css("--model")), roughness: 0.65, metalness: 0.05, side: THREE.DoubleSide });
  const obj = new THREE.Mesh(g, mat);
  g.computeBoundingSphere();
  const { center, radius } = g.boundingSphere;
  obj.position.sub(center);
  scene.add(obj);
  scene.add(new THREE.HemisphereLight(0xffffff, 0x444444, 1.6));
  const key = new THREE.DirectionalLight(0xffffff, 1.6);
  key.position.set(1, 1.5, 2);
  scene.add(key);
  const camera = new THREE.PerspectiveCamera(35, 1, radius / 100, radius * 20);
  // Three-quarter view into the mouth, far enough for the bounding sphere to fit.
  const dist = radius / Math.sin(THREE.MathUtils.degToRad(35 / 2)) * 1.05;
  camera.position.set(0.5, 0.35, 1).normalize().multiplyScalar(dist);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.autoRotate = true;
  controls.autoRotateSpeed = 1.2;
  controls.addEventListener("start", () => (controls.autoRotate = false));
  const size = () => {
    const w = host.clientWidth, h = host.clientHeight;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  };
  size();
  const ro = new ResizeObserver(size);
  ro.observe(host);
  let raf = 0;
  const tick = () => { controls.update(); renderer.render(scene, camera); raf = requestAnimationFrame(tick); };
  tick();
  live.set(card, () => {
    cancelAnimationFrame(raf); ro.disconnect(); controls.dispose(); mat.dispose();
    renderer.dispose(); renderer.forceContextLoss(); renderer.domElement.remove();
  });
}
// Only cards near the viewport hold a WebGL context (browsers cap them).
const io = new IntersectionObserver((entries) => {
  for (const e of entries) {
    const card = e.target, it = items[+card.dataset.i];
    if (e.isIntersecting && !live.has(card)) startViewer(card, it);
    else if (!e.isIntersecting && live.has(card)) { live.get(card)(); live.delete(card); }
  }
}, { rootMargin: "200px 0px" });

// ------------------------------------------------------------- cards
const main = document.getElementById("cards");
items.forEach((it, i) => {
  const [statusVar, icon] = STATUS[it.verdict] || ["--muted", "·"];
  const dot = el("i"); dot.style.background = `var(${statusVar})`;
  const score = el("div", { class: "score" }, el("div", { class: "num" }, it.score.toFixed(1)), el("div", { class: "verdict" }, dot, `${icon} ${it.verdict}`));
  const size = it.size_mm ? it.size_mm.map((v) => Math.round(v)).join(" × ") + " mm" : "";
  const src = it.source_url ? el("a", { href: it.source_url, target: "_blank", rel: "noopener" }, "source") : "";
  const sub = el("div", { class: "sub" }, `${it.mount === "baffle" ? "Flush in baffle box" : "Free-standing"} · ${Math.round(it.throat_mm)} mm throat · ${size}`);
  const by = el("div", { class: "sub" }, [it.author, it.license].filter(Boolean).join(" · "), it.source_url ? " · " : "", src);
  const bw = el("table", { class: "bw" });
  const heads = ["", "1k", "2k", "4k", "8k", "16k", "Median"];
  bw.append(el("tr", {}, ...heads.map((h) => el("th", {}, h))));
  for (const [lab, ys, k] of [["H", it.beamwidth_h, 0], ["V", it.beamwidth_v, 1]]) {
    const cells = [1000, 2000, 4000, 8000, 16000].map((f) => el("td", {}, Math.round(interp(it.freqs, ys, f)) + "°"));
    bw.append(el("tr", {}, el("td", {}, lab === "H" ? "Horizontal" : "Vertical"), ...cells, el("td", {}, Math.round(it.median_bw[k]) + "°")));
  }
  const stats = el("div", { class: "sub" }, `DI 2–10 kHz ${it.di_2_10k_db.toFixed(1)} dB · lobing ${it.lobing_db.toFixed(2)} dB · ${it.triangles.toLocaleString()} BEM triangles · solved in ${it.solve_s ?? "?"} s`);
  const info = el("div", { class: "info" }, el("div", { class: "title" }, el("h2", {}, it.name), score), sub, by, bw, chart(it), stats, dataTable(it));
  const view = el("div", { class: "view" }, el("div", { class: "rank" }, `#${i + 1}`), el("div", { class: "hint" }, it.mount === "baffle" ? "Simulated body (back filled; sits in a 260×320 mm box) · drag to orbit" : "Simulated body · drag to orbit"));
  const card = el("section", { class: "card", "data-i": i, "data-mount": it.mount }, view, info);
  main.append(card);
  io.observe(card);
});

document.querySelectorAll("header button").forEach((b) =>
  b.addEventListener("click", () => {
    document.querySelectorAll("header button").forEach((o) => o.setAttribute("aria-pressed", String(o === b)));
    document.querySelectorAll(".card").forEach((c) => (c.hidden = b.dataset.mount !== "all" && c.dataset.mount !== b.dataset.mount));
  }),
);
</script>
</body>
</html>
"""
