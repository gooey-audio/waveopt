#!/usr/bin/env python3
"""Design library for the /findings explorer: a compact row per solved design and a tiny 3D thumbnail of it.

Works from the published findings only (web/public/findings/<run>/run.json and its points files), so it covers every
run, including ones whose raw results live elsewhere. For each run it writes

    <run>/library.json          one row per design, columns per run kind (COLUMNS_BY_KIND): for waveguides run, build,
                                family, shape, front, mount, scores, size; for enclosures box type, drivers, ports,
                                braces, Vb, Fb, F3, scores, size; and the thumbnail tile
    <run>/thumbs/<build>-N.webp  sprite sheets of THUMB px tiles, COLS x COLS per sheet

Thumbnails come from the *current* WaveOpt geometry, seen from the front-right and flat-shaded: the printable body
of a waveguide (horn-cli `wg print`, preview tier) or the cabinet preview of an enclosure (horn-cli `box preview`,
geometry.cabinet_preview), whose cones and ports keep the studio's colours. Renders are cached by design hash under
runs/.thumbcache. A run's kind is its run.json `kind` (missing = waveguide); library.json carries `kind` only when it
is not a waveguide, as index.json does.

    python/.venv/bin/python scripts/search/library.py [--run wgs2 wgs3] [--force]
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

WAVEOPT = Path(__file__).resolve().parents[2]
FINDINGS = WAVEOPT / "web" / "public" / "findings"
CACHE = WAVEOPT / "runs" / ".thumbcache"
os.environ.setdefault("WAVEOPT_HORN_CLI", str(WAVEOPT / "target" / "release" / "horn-cli"))
sys.path.insert(0, str(WAVEOPT / "python"))

THUMB = 96  # px per tile (shown at 48 CSS px, so sharp on 2x screens)
COLS = 16  # tiles per sheet row; sheets hold COLS x COLS
SS = 3  # supersampling
VIEW = np.array([0.9, 0.45, 1.0])  # camera direction from the part: front-right, a little above (WaveOpt +z = mouth)
LIGHT = np.array([-0.35, 0.75, 0.6])
BASE_RGB = np.array([176, 172, 165], float)  # concrete grey
COLUMNS = ["id", "build", "family", "origin", "score", "cov", "h", "v", "full_score", "full_cov", "shape", "front",
           "front_mm", "mount", "w", "hgt", "depth", "organic", "sheet", "tile"]
# Enclosure rows: `tier` is the highest tier the design reached (lumped screen or the BEM tier), `err` its target
# error (dB), `full_*` the rescore tier of a finalist; w, hgt, depth are the outer cabinet size (mm).
ENCLOSURE_COLUMNS = ["id", "build", "family", "origin", "tier", "score", "score_pref", "err", "full_score", "full_err",
                     "box_type", "n_drivers", "port_count", "port_d", "braces", "fill", "vb", "fb", "f3", "w", "hgt",
                     "depth", "sheet", "tile"]
COLUMNS_BY_KIND = {"waveguide": COLUMNS, "enclosure": ENCLOSURE_COLUMNS}
# Per-triangle colours by mesh tag (horn-mesh TAG_CONE 6, TAG_PORT 7: the studio's cone blue and port orange) and the
# body colour of each kind (concrete grey castings, MDF cabinets).
BODY_RGB = {"waveguide": BASE_RGB, "enclosure": np.array([178, 160, 132], float)}
TAG_RGB = {"waveguide": {}, "enclosure": {6: np.array([57, 135, 229], float), 7: np.array([217, 89, 38], float)}}
THUMB_NOTE = {"waveguide": "printable body from the WaveOpt geometry at library build time (see waveopt_commit)",
              "enclosure": "cabinet preview from the WaveOpt geometry at library build time (see waveopt_commit)"}


def kind_of(x: dict) -> str:
    """"enclosure" for an enclosure design or run, else "waveguide" (every run published before the enclosure search)."""
    return "enclosure" if x.get("kind") == "enclosure" else "waveguide"


def print_mesh(design: dict) -> dict:
    """A waveguide's printable body (preview tier)."""
    from waveopt_studio import geometry

    return geometry.print_body(design, "preview")["mesh"]


def cabinet_mesh(design: dict) -> dict:
    """An enclosure's cabinet preview (rounded box with cone and port disks)."""
    from waveopt_studio import geometry

    return geometry.cabinet_preview(design)["mesh"]


MESH_BY_KIND = {"waveguide": print_mesh, "enclosure": cabinet_mesh}


def _unit(v):
    v = np.asarray(v, float)
    return v / np.linalg.norm(v)


def render(design: dict, size: int = THUMB, mesh_of=None) -> bytes:
    """Flat-shaded PNG (RGBA, transparent background) of a design. `mesh_of(design)` returns the mesh to draw
    (`{vertices, triangles}` in mm, optional per-triangle `tags`, +z towards the listener); by default the
    printable body of a waveguide or the cabinet preview of an enclosure (MESH_BY_KIND)."""
    from PIL import Image, ImageDraw

    kind = kind_of(design)
    mesh = (mesh_of or MESH_BY_KIND[kind])(design)
    v = np.asarray(mesh["vertices"], float)
    t = np.asarray(mesh["triangles"], np.int64)
    base = np.repeat(BODY_RGB[kind][None, :], len(t), axis=0)
    decal = np.zeros(len(t), bool)  # tagged triangles; the disks among them are drawn after the body
    tags = mesh.get("tags")
    if tags is not None and len(tags) == len(t):
        tags = np.asarray(tags)
        for tag, rgb in TAG_RGB[kind].items():
            base[tags == tag] = rgb
            decal |= tags == tag
    c = _unit(VIEW)
    right = _unit(np.cross([0.0, 1.0, 0.0], c))
    up = np.cross(c, right)
    a, b, d = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    n = np.cross(b - a, d - a)
    ln = np.linalg.norm(n, axis=1)
    keep = ln > 1e-12
    n[keep] /= ln[keep, None]
    facing = keep & (n @ c > 0)  # closed solid: back faces are hidden
    disk = np.abs(n[:, 2]) > 0.99  # the cone and port disks lie on the baffle or the rear panel; port tubes do not
    if kind == "enclosure":
        # Only the outer shell: the preview also carries the inner walls and the port tubes (for section views),
        # whose triangles a painter's sort can draw over the large outer ones. On the convex box an outer face
        # looks away from the centre and a cavity face towards it.
        mid = 0.5 * (v.min(axis=0) + v.max(axis=0))
        facing &= (np.einsum("ij,ij->i", n, (a + b + d) / 3.0 - mid) > 0) & ~(decal & ~disk)
    decal &= disk
    t, n, base, decal = t[facing], n[facing], base[facing], decal[facing]
    px, py, depth = v @ right, v @ up, v @ c
    lo, hi = np.array([px.min(), py.min()]), np.array([px.max(), py.max()])
    span = max(hi - lo) * 1.08
    full = size * SS
    scale = full / span
    off = (full - (hi - lo) * scale) / 2
    sx = (px - lo[0]) * scale + off[0]
    sy = full - ((py - lo[1]) * scale + off[1])
    lam = np.clip(n @ _unit(LIGHT), 0, 1)
    shade = 0.22 + 0.72 * lam + 0.12 * np.clip(n @ c, 0, 1)
    rgb = np.clip(base * shade[:, None], 0, 255).astype(int)
    # Far to near; the disks on a face last (they sit a fraction of a mm proud of it, closer than any depth sort
    # can tell apart from the large body triangles around them).
    far = depth[t].mean(axis=1)
    order = np.lexsort((far, decal)) if decal.any() else np.argsort(far)
    img = Image.new("RGBA", (full, full), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    for i in order:
        tri = t[i]
        pts = [(sx[j], sy[j]) for j in tri]
        col = tuple(rgb[i]) + (255,)
        draw.polygon(pts, fill=col, outline=col)
    img = img.resize((size, size), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def design_key(d: dict) -> str:
    return hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()[:16]


def _thumb(args) -> tuple[str, bytes | None, str | None]:
    key, design = args
    path = CACHE / f"{key}-{THUMB}.png"
    if path.exists():
        return key, path.read_bytes(), None
    try:
        png = render(design)
    except Exception as exc:  # noqa: BLE001
        return key, None, str(exc)[:200]
    path.write_bytes(png)
    return key, png, None


def _sheets(pngs: list[bytes | None], out: Path, stem: str) -> list[str]:
    from PIL import Image

    per = COLS * COLS
    names = []
    for k in range(0, len(pngs), per):
        chunk = pngs[k:k + per]
        rows = (len(chunk) + COLS - 1) // COLS
        sheet = Image.new("RGBA", (COLS * THUMB, rows * THUMB), (0, 0, 0, 0))
        for i, png in enumerate(chunk):
            if png:
                sheet.paste(Image.open(io.BytesIO(png)), ((i % COLS) * THUMB, (i // COLS) * THUMB))
        name = f"thumbs/{stem}-{k // per}.webp"
        sheet.save(out / name, "WEBP", quality=76, method=6)
        names.append(name)
    return names


def _front(d: dict) -> tuple[str, float | None]:
    fp = d.get("faceplate") or {}
    if fp.get("style") == "roundover":
        return "lip", fp.get("lip_radius")
    return "flange", fp.get("margin")


def _r(x, nd=3):
    return None if x is None else round(float(x), nd)


def _waveguide_row(build: str, p: dict, f: dict | None) -> list:
    """COLUMNS up to `tile` for a waveguide point (`f`: its Full-tier finalist record, if any)."""
    d = p["design"]
    front, front_mm = _front(d)
    return [
        p["id"], build, p["family"], p.get("origin", "sample"), _r(p["score"], 1), _r(p["cov"]),
        _r(p["geo"][0], 0), _r(p["geo"][1], 0), _r(f["score"], 1) if f else None,
        _r(f["coverage"]["error_oct"]) if f else None, d["rim"]["shape"], front, _r(front_mm, 1),
        d["mount"]["mode"], _r(d["rim"]["width"], 1), _r(d["rim"]["height"], 1), _r(d["depth"], 1),
        bool((d.get("organic") or {}).get("enabled")),
    ]


def _enclosure_row(build: str, p: dict, f: dict | None) -> list:
    """ENCLOSURE_COLUMNS up to `tile` for an enclosure point (`f`: its rescore-tier finalist record, if any)."""
    d = p["design"]
    b, c = d.get("box") or {}, d.get("cabinet") or {}
    vented = b.get("type") == "vented"
    port = (b.get("port") or {}) if vented else {}
    return [
        p["id"], build, p["family"], p.get("origin", "sample"), p.get("tier"), _r(p["score"], 1),
        _r(p.get("score_pref"), 1), _r(p.get("err"), 2), _r(f["score"], 1) if f else None,
        _r(f["target_error_db"], 2) if f else None, b.get("type"), p.get("n_drivers", len(d.get("drivers") or [])),
        port.get("count", 0) if vented else 0, _r((port.get("shape") or {}).get("diameter"), 0),
        p.get("braces", len((d.get("structure") or {}).get("braces") or [])), b.get("fill"), _r(b.get("vb"), 1),
        _r(p.get("fb"), 1), _r(p.get("f3"), 1), _r(c.get("width"), 0), _r(c.get("height"), 0), _r(c.get("depth"), 0),
    ]


ROW_BY_KIND = {"waveguide": _waveguide_row, "enclosure": _enclosure_row}


def build_library(run_id: str, workers: int = 3, findings: Path | None = None) -> dict:
    """Write <findings>/<run_id>/library.json and its thumbnail sheets (findings: default web/public/findings)."""
    out = (findings or FINDINGS) / run_id
    run = json.loads((out / "run.json").read_text())
    kind = kind_of(run)
    row_of = ROW_BY_KIND[kind]
    (out / "thumbs").mkdir(exist_ok=True)
    for old in (out / "thumbs").glob("*.webp"):
        old.unlink()
    CACHE.mkdir(parents=True, exist_ok=True)
    rows, sheets, failures = [], {}, []
    for build, B in run["builds"].items():
        pts = json.loads((out / B["points"]).read_text())
        full = {f["id"]: f["full"] for f in B.get("finalists", [])}
        keys = [design_key(p["design"]) for p in pts]
        with ProcessPoolExecutor(workers) as ex:
            done = dict((k, (png, err)) for k, png, err in ex.map(_thumb, zip(keys, [p["design"] for p in pts]),
                                                                    chunksize=8))
        pngs = [done[k][0] for k in keys]
        failures += [{"id": p["id"], "error": done[k][1]} for p, k in zip(pts, keys) if done[k][1]]
        names = _sheets(pngs, out, build)
        sheets[build] = names
        for i, p in enumerate(pts):
            rows.append(row_of(build, p, full.get(p["id"])) + [i // (COLS * COLS) if pngs[i] else -1, i % (COLS * COLS)])
        print(f"{run_id}/{build}: {len(pts)} designs, {len(names)} sheets, "
              f"{sum(1 for x in pngs if x is None)} without thumbnail", flush=True)
    lib = {"run": run_id, "title": run["title"], "columns": COLUMNS_BY_KIND[kind], "rows": rows,
           "families": {k: v["name"] for k, v in run["families"].items()},
           "builds": {k: b["title"] for k, b in run["builds"].items()},
           "candidates": {k: [c["id"] for c in b.get("candidates", [])] for k, b in run["builds"].items()},
           "thumb": {"size": THUMB, "cols": COLS, "sheets": sheets, "note": THUMB_NOTE[kind]},
           "waveopt_commit": _head(), "failures": failures}
    if kind != "waveguide":
        lib = {**lib, "kind": kind}
    (out / "library.json").write_text(json.dumps(lib, separators=(",", ":")))
    return lib


def _head() -> str:
    import subprocess

    return subprocess.run(["git", "-C", str(WAVEOPT), "rev-parse", "HEAD"], capture_output=True,
                          text=True).stdout.strip()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", nargs="+", help="run ids (default: every run in findings/index.json)")
    ap.add_argument("--force", action="store_true", help="re-render cached thumbnails")
    ap.add_argument("--workers", type=int, default=3)
    a = ap.parse_args()
    if a.force and CACHE.exists():
        for p in CACHE.glob(f"*-{THUMB}.png"):
            p.unlink()
    runs = a.run or [r["id"] for r in json.loads((FINDINGS / "index.json").read_text())["runs"]]
    for r in runs:
        build_library(r, a.workers)


if __name__ == "__main__":
    main()
