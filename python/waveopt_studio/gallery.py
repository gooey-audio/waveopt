"""HTML gallery of horns: each 3D body next to its score.

    python -m waveopt_studio matrix --gallery <label>   # -> runs/matrix/<label>.html
    python -m waveopt_studio search --gallery <label>   # -> runs/search/<label>/gallery.html

The page is self-contained apart from three.js (CDN): meshes are decimated
for display and embedded, quantized, as base64. It holds third-party
geometry, so keep it private (it lives in runs/, which is gitignored).
"""

from __future__ import annotations

import base64
import copy
import html
import json
from pathlib import Path

import numpy as np

from . import geometry, references

DISPLAY_FACES = 24000
THREE = "https://cdn.jsdelivr.net/npm/three@0.170.0"


def _display_mesh(ref: dict) -> dict:
    t = references._load_body(ref)
    return display_mesh(t.vertices, t.faces)


def display_mesh(vertices, faces) -> dict:
    """Decimated, quantized body for the viewer (uint16 positions in its bbox)."""
    import pymeshlab as ml

    v, f = np.asarray(vertices, float), np.asarray(faces, np.int64)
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
    meta["heading"] = "Reference horns"
    meta["facets"] = {"key": "mount", "options": [["all", "All"], ["baffle", "Baffle"], ["free", "Free-standing"]]}
    return render(meta, items, f"Reference horns · {record['label']}", out)


def render(meta: dict, items: list[dict], title: str, out: Path) -> Path:
    """Write the page. `meta` may carry `heading`, `facets` (a filter on an
    item field), `intro` and `table` (a summary table linking to the cards);
    items may carry `subtitle`, `stats`, `hint`, `subscores`, `params`,
    `links` and `notes` in place of the reference-horn fields."""
    page = TEMPLATE.replace("__THREE__", THREE).replace("__TITLE__", html.escape(title))
    page = page.replace("__DATA__", json.dumps({"meta": meta, "items": items}).replace("</", "<\\/"))
    out.write_text(page)
    return out


SUBSCORE_LABELS = {
    "pattern_control": "Pattern control",
    "constant_directivity": "Constant beamwidth",
    "lobing": "Clean polars",
    "di_smoothness": "Smooth DI",
    "impedance": "Smooth throat load",
}


def _verdict(score: float) -> str:
    return "Excellent" if score >= 80 else "Good" if score >= 65 else "Fair" if score >= 50 else "Problematic"


def _describe(d: dict, sym: str) -> list[list[str]]:
    p, rim, m = d["profile"], d["rim"], d["morph"]
    cov = f"manual {p['coverage_h_deg']:g}° H × {p['coverage_v_deg']:g}° V" if p["coverage_mode"] == "manual" else f"auto, guide fraction {p['guide_fraction']:g}"
    rim_desc = {
        "rectangle": f"rectangle {rim['width']:g} × {rim['height']:g} mm, corner r {rim['corner_radius']:g}",
        "oval": f"oval {rim['width']:g} × {rim['height']:g} mm",
        "superellipse": f"superellipse {rim['width']:g} × {rim['height']:g} mm, exponent {rim.get('exponent', 4):g}",
    }[rim.get("shape", "rectangle")]
    rows = [
        ["Rim", rim_desc],
        ["Depth", f"{d['depth']:g} mm"],
        ["Coverage", cov],
        ["OS-SE", f"k {p['os_k']:g} · s {p['term_s']:g} (+{p['term_s_hv']:g} cos²θ) · n {p['term_n']:g} · q {p['term_q']:g}"
                  + (f" · tilt {p['tilt_deg']:+g}°" if p.get("tilt_deg") else "")],
        ["Morph", f"fixed {m['fixed_part']:g} · rate {m['rate']:g}"],
    ]
    for i, c in enumerate(d["creases"]):
        rows.append([f"Crease {i + 1}", f"{c['kind']} m={c['harmonic']} · {c['amplitude_deg']:+g}° · sharpness {c['sharpness']:g} · phase {c['phase_deg']:g}°"])
    if d.get("crease_twist_deg"):
        rows.append(["Twist", f"{d['crease_twist_deg']:+g}° over the depth"])
    fl = d.get("flutes", {})
    if fl.get("count") and fl.get("depth"):
        rows.append(["Flutes", f"{fl['count']} × {fl['depth']:+g} mm · sharpness {fl['sharpness']:g} · {fl['start']:g}–{fl['end']:g} · phase {fl['phase_deg']:g}°"
                     + (f" · spiral {fl['twist_deg']:+g}°" if fl.get("twist_deg") else "")])
    lb = d.get("lobes", {})
    if lb.get("count") and lb.get("depth"):
        rows.append(["Lobes", f"{lb['count']} × {lb['depth']:+g} mm · sharpness {lb['sharpness']:g} · grow {lb['start']:g}–{lb['end']:g} · phase {lb['phase_deg']:g}°"
                     + (f" · swirl {lb['twist_deg']:+g}°" if lb.get("twist_deg") else "")])
    rows.append(["Throat", f"{d['throat']['diameter']:g} mm, {d['throat']['angle_deg']:g}° exit"])
    rows.append(["BEM model", {"xy": "quarter (xy symmetry)", "x": "half (x symmetry)", "off": "full (no symmetry)"}.get(sym, sym)])
    return rows


def _family_name(d: dict) -> str:
    parts = []
    for c in d["creases"]:
        m = c["harmonic"]
        if c["kind"] == "peaks":
            parts.append(f"{2 * m} creases")
        else:
            parts.append(f"{m}-fold {'ridges' if c['amplitude_deg'] < 0 else 'bulges'}")
    if d.get("crease_twist_deg"):
        parts.append(f"{d['crease_twist_deg']:+g}° twist")
    fl = d.get("flutes", {})
    if fl.get("count") and fl.get("depth"):
        parts.append(f"{fl['count']} {'spiral ' if fl.get('twist_deg') else ''}{'grooves' if fl['depth'] < 0 else 'flutes'}")
    lb = d.get("lobes", {})
    if lb.get("count") and lb.get("depth"):
        parts.append(f"{lb['count']} {'swirled ' if lb.get('twist_deg') else ''}{'scallops' if lb['depth'] < 0 else 'petals'}")
    if d.get("profile", {}).get("tilt_deg"):
        parts.append(f"{d['profile']['tilt_deg']:+g}° tilt")
    name = " + ".join(parts) or "plain OS-SE"
    shape = d.get("rim", {}).get("shape", "rectangle")
    return name if shape == "rectangle" else f"{shape} · {name}"


def build_search(label: str, studio_url: str = "http://127.0.0.1:8765/", progress=print) -> Path:
    """Gallery of a design search: the selected designs (accepted, distinct),
    topped up with the best unaccepted ones when fewer than `want` passed."""
    import base64 as b64
    import hashlib
    import re

    from . import export
    from .search import SEARCH_DIR, Search, SearchConfig, distance

    root = SEARCH_DIR / label
    state = json.loads((root / "state.json").read_text())
    cfg = SearchConfig(**state["config"])
    s = Search(label, None, cfg, progress=lambda *_: None)
    s.load()
    validated = any(v.get("fine") is not None for v in s.accepted.values())
    chosen = [(gid, True) for gid in s.selection(require_fine=validated, fresh=True)]
    if len(chosen) < cfg.want:
        judged = sorted((gid for gid, g in s.groups.items() if "verdict" in g and gid not in dict(chosen)), key=lambda gid: -s.groups[gid]["verdict"]["full"])
        for gid in judged:
            if len(chosen) >= cfg.want:
                break
            if all(distance(s.records[gid].genome, s.records[o].genome, s.dims) >= cfg.min_distance for o, _ in chosen):
                chosen.append((gid, False))
    for sub_dir, pattern in (("stl", "*.stl"), ("designs", "*.json")):
        (root / sub_dir).mkdir(exist_ok=True)
        for old in (root / sub_dir).glob(pattern):  # from earlier builds
            old.unlink()
    items, rows = [], []
    for rank, (gid, ok) in enumerate(chosen, 1):
        q = s.records[gid]
        v = s.groups[gid]["verdict"]
        full = s.records[v["full_id"]]
        fine = s.records[v["fine_id"]] if v.get("fine_id") is not None else None
        head = fine if fine is not None and fine.score is not None else full
        det = head.detail
        d = copy.deepcopy(q.design)
        slug = f"{rank:02d}-{re.sub(r'[^a-z0-9]+', '-', q.family.lower()).strip('-')}"
        d["name"] = f"Search {label} #{rank} ({q.family})"
        progress(f"  #{rank} {q.family}: full {full.score} · exporting STL")
        solid, pb = export.build_solid(d)
        (root / "stl" / f"{slug}.stl").write_bytes(export.stl_bytes(solid))
        (root / "designs" / f"{slug}.json").write_text(json.dumps(d, indent=1))
        m = solid.to_mesh()
        mesh = display_mesh(np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts))
        rep = pb["report"]
        relief = (q.desc or {}).get("relief_rms_mm")
        if relief is None:
            relief = geometry.check(d)["shape"]["relief_rms_mm"]
        enc = b64.b64encode(json.dumps(d).encode()).decode()
        w, h, depth = d["rim"]["width"], d["rim"]["height"], d["depth"]
        plate = (w + 2 * d["faceplate"]["margin"], h + 2 * d["faceplate"]["margin"])
        sub = head.sub
        notes = [["good", n] for n in det["notes_good"]] + [["bad", n] for n in det["notes_bad"]]
        if det.get("underresolved"):
            notes.append(["bad", "Full-tier mesh is coarser than 6 elements/wavelength near 20 kHz (a guideline): treat the top octave as indicative."])
        status = "accepted" if ok else "not accepted (best remaining)"
        items.append(
            {
                "id": slug,
                "name": f"{_family_name(d)} · {w:g} × {h:g} × {depth:g} mm",
                "score": head.score,
                "verdict": _verdict(head.score),
                "freqs": det["freqs"],
                "beamwidth_h": det["beamwidth_h"],
                "beamwidth_v": det["beamwidth_v"],
                "median_bw": det["median_bw"],
                "di_2_10k_db": det["di_2_10k_db"],
                "lobing_db": det["lobing_db"],
                "triangles": head.triangles,
                "solve_s": head.wall_s,
                "mount": "baffle",
                "symmetry": q.sym,
                "subtitle": (
                    (f"Fine mesh {fine.score:.1f} · " if fine is not None and fine.score is not None else "")
                    + f"Full {full.score:.1f} · Quick {q.score:.1f} · perturbed median {v['perturb_median']:.1f} ({', '.join(f'{x:.0f}' for x in v['perturb'])}) · {status}"
                ),
                "subscores": [[SUBSCORE_LABELS[k], sub[k], wt] for k, wt in (("pattern_control", 25), ("constant_directivity", 25), ("lobing", 20), ("di_smoothness", 15), ("impedance", 15))],
                "stats": (
                    f"Plate {plate[0]:g} × {plate[1]:g} mm · print {' × '.join(f'{x:.0f}' for x in rep.get('size_mm', []))} mm, ≈ {rep.get('est_grams', 0):.0f} g"
                    f"{'' if rep.get('fits_bed') else ' (larger than a 256 mm bed)'} · DI 2–10 kHz {det['di_2_10k_db']:.1f} dB · lobing {det['lobing_db']:.2f} dB · "
                    f"pattern control from {det['pattern_control_hz'][0]:.0f} / {det['pattern_control_hz'][1]:.0f} Hz (H/V) · {head.triangles:,} BEM triangles ({'fine' if head is fine else 'Full'} mesh)"
                ),
                "hint": "Printable part (exported STL) · drag to orbit",
                "params": _describe(d, q.sym),
                "links": [["Download STL", f"stl/{slug}.stl"], ["Design JSON", f"designs/{slug}.json"], ["Open in Studio", f"{studio_url}#d={enc}"]],
                "notes": notes,
                "mesh": mesh,
            }
        )
        rows.append([
            f"#{rank}", _family_name(d), f"{w:g}×{h:g}×{depth:g}", f"{plate[0]:g}×{plate[1]:g}", f"{relief:.1f}",
            f"{fine.score:.1f}" if fine is not None and fine.score is not None else "–", f"{full.score:.1f}", f"{q.score:.1f}", f"{v['perturb_median']:.1f}",
            *[f"{sub[k] * wt:.1f}" for k, wt in (("pattern_control", 25), ("constant_directivity", 25), ("lobing", 20), ("di_smoothness", 15), ("impedance", 15))],
            f"{det['median_bw'][0]:.0f}°×{det['median_bw'][1]:.0f}°", q.sym, "✓" if ok else "–",
        ])
    n_quick = sum(1 for r in s.records if r.tier == "quick")
    fams = {r.family for r in s.records}
    meta = {
        "heading": f"Waveguide search · {label}",
        "line": f"{len(items)} designs · {len(s.records):,} BEM solves ({n_quick:,} Quick) · {len(fams)} structural families · ${state.get('spent_usd', 0):.2f} GPU",
        "intro": ([
            f"Shape exploration (MAP-Elites): the search keeps the best design for every look, a cell of relief size × lobe count around the wall × twist × "
            f"top/bottom tilt × rim shape × depth proportion × aspect, within a plate ≤ {cfg.max_plate_w / 25.4:g}″ × {cfg.max_plate_h / 25.4:g}″. "
            "Free: rim shape (rectangle, oval, superellipse) and size, depth, OS-SE profile, morph, two crease layers with phase and twist, flutes with spiral, bold lobes with swirl, and top/bottom tilt. "
            "Throat fixed at 1″ / 0°. Flush in a closed baffle box.",
            f"Accepted = Full-tier score ≥ {cfg.target:g} (decent rather than best), |Quick − Full| ≤ {cfg.max_tier_gap:g}, and the median of {cfg.n_perturb} perturbed Quick solves ≥ {cfg.target - cfg.robust_margin:g}. "
            "The designs below are the most different-looking accepted ones: farthest-point picks over the sampled wall shape (normalized), size and proportions, starting from the best score. "
            + (f"Each was re-solved on a refined mesh and scores ≥ {cfg.target:g} there too, within {cfg.max_tier_gap:g} of Full; the headline score is that fine-mesh score. " if validated else "")
            + f"Scores are the Studio's screening heuristic (metric v5), not a standard. Solver: {state.get('solver') or 'BEAT CUDA on RunPod GPUs'}.",
        ] if cfg.mode == "diverse" else [
            f"Batch search over the Studio parameter space: wide rectangular rim (rim width ≥ {cfg.min_aspect:g} × height, plate ≤ {cfg.max_plate_w / 25.4:g}″ × {cfg.max_plate_h / 25.4:g}″), "
            "free depth, OS-SE profile, morph, up to two crease layers with phase and spiral twist, and flutes. Throat fixed at 1″ / 0°. Flush in a closed baffle box.",
            f"Accepted = Full-tier score ≥ {cfg.target:g}, |Quick − Full| ≤ {cfg.max_tier_gap:g}, and the median of {cfg.n_perturb} slightly perturbed Quick solves (±{100 * cfg.perturb_u:g} % of each range) "
            f"≥ {cfg.target - cfg.robust_margin:g}. Designs listed are pairwise distinct (another crease/flute family, or ≥ {cfg.min_distance:g} apart in normalized parameters), at most {cfg.max_per_family} per crease/flute family and {cfg.max_per_style} per style (plain, creases, ridges, twist, flutes). "
            + (f"Finalists were re-solved on a refined mesh (about 2× the Full-tier triangles) and must score ≥ {cfg.target:g} there too, within {cfg.max_tier_gap:g} of Full; the headline score is that fine-mesh score. " if validated else "")
            + f"Scores are the Studio's screening heuristic (metric v5), not a standard. Solver: {state.get('solver') or 'BEAT CUDA on RunPod GPUs'}.",
        ]),
        "table": {
            "left": 3,
            "columns": ["Rank", "Shape", "Rim W×H×D mm", "Plate mm", "Relief mm", "Fine", "Full", "Quick", "Perturbed", "Pattern /25", "Constant /25", "Polars /20", "DI /15", "Throat /15", "Median BW H×V", "BEM model", "Accepted"],
            "rows": rows,
        },
        "label": label,
    }
    out = render(meta, items, f"Waveguide search · {label}", root / "gallery.html")
    digest = hashlib.sha256(out.read_bytes()).hexdigest()[:8]
    progress(f"gallery {out} ({digest})")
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
.intro { color: var(--text-secondary); font-size: 13px; max-width: 980px; }
.intro p { margin: 0 0 6px; }
.tablewrap { overflow-x: auto; background: var(--surface-1); border: 1px solid var(--border); border-radius: 10px; }
table.summary { border-collapse: collapse; font-size: 12px; font-variant-numeric: tabular-nums; width: 100%; }
table.summary th { color: var(--muted); font-weight: 500; text-align: right; padding: 6px 8px; white-space: nowrap; border-bottom: 1px solid var(--border); }
table.summary td { text-align: right; padding: 5px 8px; border-top: 1px solid var(--grid); white-space: nowrap; }
table.summary th.l, table.summary td.l { text-align: left; }
table.summary tr:hover td { background: var(--page); }
table.summary a { color: var(--text-primary); }
.subs { display: grid; grid-template-columns: max-content 1fr max-content; gap: 3px 10px; font-size: 12px; align-items: center; }
.subs .bar { height: 6px; background: var(--grid); border-radius: 3px; overflow: hidden; }
.subs .bar i { display: block; height: 100%; background: var(--series-1); }
.subs span { color: var(--text-secondary); }
.subs b { font-weight: 500; font-variant-numeric: tabular-nums; text-align: right; }
table.params { border-collapse: collapse; font-size: 12px; width: 100%; }
table.params td { padding: 2px 6px; border-top: 1px solid var(--grid); vertical-align: top; }
table.params td:first-child { color: var(--muted); white-space: nowrap; width: 1%; }
.links { display: flex; gap: 12px; font-size: 12px; flex-wrap: wrap; }
.links a { color: var(--series-1); }
ul.notes { margin: 0; padding-left: 18px; font-size: 12px; color: var(--text-secondary); }
ul.notes li.bad::marker { content: "− "; }
ul.notes li.good::marker { content: "+ "; }
@media (max-width: 860px) { .card { grid-template-columns: 1fr; } .view { border-right: 0; border-bottom: 1px solid var(--border); } }
</style>
<script type="importmap">{"imports": {"three": "__THREE__/build/three.module.js", "three/addons/": "__THREE__/examples/jsm/"}}</script>
</head>
<body>
<div class="viz-root">
<header>
  <h1 id="heading"></h1>
  <span class="meta" id="meta"></span>
  <div class="filters" id="filters" role="group"></div>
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

document.getElementById("heading").textContent = meta.heading || "Horns";
document.getElementById("meta").textContent = meta.line ||
  `${items.length} horns · ${meta.backend} · ${meta.tier} tier · run ${meta.label}` + (Object.keys(meta.failed || {}).length ? ` · ${Object.keys(meta.failed).length} failed` : "");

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
  // Three-quarter view into the mouth, far enough for the bounding sphere to
  // fit in both the vertical and the horizontal field of view.
  const viewDir = new THREE.Vector3(0.5, 0.35, 1).normalize();
  const fit = () => {
    const v = THREE.MathUtils.degToRad(camera.fov);
    const h = 2 * Math.atan(Math.tan(v / 2) * camera.aspect);
    camera.position.copy(viewDir).multiplyScalar((radius / Math.sin(Math.min(v, h) / 2)) * 1.05);
  };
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
  fit();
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
if (meta.intro) {
  const intro = el("div", { class: "intro" });
  for (const p of meta.intro) intro.append(el("p", {}, p));
  main.append(intro);
}
if (meta.table) {
  const t = el("table", { class: "summary" });
  t.append(el("tr", {}, ...meta.table.columns.map((c, k) => el("th", { class: k < (meta.table.left || 0) ? "l" : "" }, c))));
  meta.table.rows.forEach((row, r) => {
    const cells = row.map((v, k) => {
      const td = el("td", { class: k < (meta.table.left || 0) ? "l" : "" });
      if (k === 0) td.append(el("a", { href: `#item-${r}` }, String(v)));
      else td.append(String(v));
      return td;
    });
    t.append(el("tr", {}, ...cells));
  });
  main.append(el("div", { class: "tablewrap" }, t));
}
function subscores(it) {
  const box = el("div", { class: "subs" });
  for (const [label, frac, pts] of it.subscores) {
    const bar = el("div", { class: "bar" }), fill = el("i");
    fill.style.width = `${Math.round(100 * frac)}%`;
    bar.append(fill);
    box.append(el("span", {}, label), bar, el("b", {}, `${(frac * pts).toFixed(1)} / ${pts}`));
  }
  return box;
}
function params(it) {
  const d = el("details", {}, el("summary", {}, "Parameters"));
  const t = el("table", { class: "params" });
  for (const [k, v] of it.params) t.append(el("tr", {}, el("td", {}, k), el("td", {}, v)));
  d.append(t);
  return d;
}
items.forEach((it, i) => {
  const [statusVar, icon] = STATUS[it.verdict] || ["--muted", "·"];
  const dot = el("i"); dot.style.background = `var(${statusVar})`;
  const score = el("div", { class: "score" }, el("div", { class: "num" }, it.score.toFixed(1)), el("div", { class: "verdict" }, dot, `${icon} ${it.verdict}`));
  const size = it.size_mm ? it.size_mm.map((v) => Math.round(v)).join(" × ") + " mm" : "";
  const src = it.source_url ? el("a", { href: it.source_url, target: "_blank", rel: "noopener" }, "source") : "";
  const sub = el("div", { class: "sub" }, it.subtitle || `${it.mount === "baffle" ? "Flush in baffle box" : "Free-standing"} · ${Math.round(it.throat_mm)} mm throat · ${size}`);
  const by = el("div", { class: "sub" }, [it.author, it.license].filter(Boolean).join(" · "), it.source_url ? " · " : "", src);
  const extra = [];
  if (it.subscores) extra.push(subscores(it));
  const bw = el("table", { class: "bw" });
  const heads = ["", "1k", "2k", "4k", "8k", "16k", "Median"];
  bw.append(el("tr", {}, ...heads.map((h) => el("th", {}, h))));
  for (const [lab, ys, k] of [["H", it.beamwidth_h, 0], ["V", it.beamwidth_v, 1]]) {
    const cells = [1000, 2000, 4000, 8000, 16000].map((f) => el("td", {}, Math.round(interp(it.freqs, ys, f)) + "°"));
    bw.append(el("tr", {}, el("td", {}, lab === "H" ? "Horizontal" : "Vertical"), ...cells, el("td", {}, Math.round(it.median_bw[k]) + "°")));
  }
  const stats = el("div", { class: "sub" }, it.stats || `DI 2–10 kHz ${it.di_2_10k_db.toFixed(1)} dB · lobing ${it.lobing_db.toFixed(2)} dB · ${it.triangles.toLocaleString()} BEM triangles · solved in ${it.solve_s ?? "?"} s`);
  const tail = [];
  if (it.notes) {
    const ul = el("ul", { class: "notes" });
    for (const [kind, text] of it.notes) ul.append(el("li", { class: kind }, text));
    tail.push(ul);
  }
  if (it.params) tail.push(params(it));
  if (it.links) tail.push(el("div", { class: "links" }, ...it.links.map(([label, href]) => el("a", { href, target: "_blank", rel: "noopener" }, label))));
  const info = el("div", { class: "info" }, el("div", { class: "title" }, el("h2", {}, it.name), score), sub, ...(it.author || it.license || it.source_url ? [by] : []), ...extra, bw, chart(it), stats, ...tail, dataTable(it));
  const view = el("div", { class: "view" }, el("div", { class: "rank" }, `#${i + 1}`), el("div", { class: "hint" }, it.hint || (it.mount === "baffle" ? "Simulated body (back filled; sits in a 260×320 mm box) · drag to orbit" : "Simulated body · drag to orbit")));
  const card = el("section", { class: "card", id: `item-${i}`, "data-i": i, "data-facet": meta.facets ? String(it[meta.facets.key]) : "" }, view, info);
  main.append(card);
  io.observe(card);
});

if (meta.facets) {
  const box = document.getElementById("filters");
  for (const [value, label] of meta.facets.options) box.append(el("button", { "data-value": value, "aria-pressed": String(value === "all") }, label));
}
document.querySelectorAll("header button").forEach((b) =>
  b.addEventListener("click", () => {
    document.querySelectorAll("header button").forEach((o) => o.setAttribute("aria-pressed", String(o === b)));
    document.querySelectorAll(".card").forEach((c) => (c.hidden = b.dataset.value !== "all" && c.dataset.facet !== b.dataset.value));
  }),
);
</script>
</body>
</html>
"""
