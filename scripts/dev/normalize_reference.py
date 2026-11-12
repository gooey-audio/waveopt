"""Convert downloaded horn/waveguide STLs into the reference standard format
and (optionally) upload them to the private blob store.

Standard format (see python/waveopt_studio/references.py): one closed STL of
the whole horn, mm, throat centre at the origin, throat plane z = 0, +Z to
the mouth, X horizontal, Y vertical.

    python/.venv/bin/python scripts/dev/normalize_reference.py soma-sb26-4in \
        "4 vB_nops.stl" --units in --mount baffle --name "..." --upload
    python/.venv/bin/python scripts/dev/normalize_reference.py my-lip-horn lip.stl \
        --frame x,z,-y --align-x center --align-y max --mirror y \
        --throat-z 0 --throat-d 25.4 --symmetry xy --name "..." --upload

`--frame` maps studio X,Y,Z to source axes (e.g. `x,z,-y`). Parts and the
bodies inside a file are unioned. X/Y are centred on the throat bore by
default, and the throat plane is the narrowest bore section in the rear
half (`--throat-z` overrides). `--mount baffle` (flush waveguides) keeps
only the solid under the front-visible surface, plugging screw holes, since
the box covers the back. Writes references/<id>/body.stl (gitignored) and
prints the manifest entry; `--upload` stores body + originals under
waveopt/references/<id>/ and merges the entry into manifest.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))

from waveopt_studio import blob  # noqa: E402
from waveopt_studio.normalize import UNITS, load_parts, normalize  # noqa: E402
from waveopt_studio.references import BLOB_PREFIX  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("id")
    ap.add_argument("inputs", nargs="+", type=Path, help="STL file(s); several are unioned")
    ap.add_argument("--units", default="mm", choices=list(UNITS))
    ap.add_argument("--frame", default="x,y,z")
    ap.add_argument("--align-x", default="throat", choices=["throat", "center", "min", "max", "none"])
    ap.add_argument("--align-y", default="throat", choices=["throat", "center", "min", "max", "none"])
    ap.add_argument("--throat-z", default="auto", help="source plane height above the rearmost point (mm), or auto: narrowest bore")
    ap.add_argument("--swap-xy", action="store_true", help="rotate 90° about the axis (X must be the horizontal)")
    ap.add_argument("--fill-back", action="store_true", help="replace the part by the solid under its front-visible surface (implied by --mount baffle; repairs broken free-standing meshes at the cost of the rear shape)")
    ap.add_argument("--largest", action="store_true", help="keep only the largest connected body")
    ap.add_argument("--mount", default="free", choices=["free", "baffle"], help="free-standing with a driver plug, or flush in a box baffle")
    ap.add_argument("--baffle", type=float, nargs=3, metavar=("W", "H", "D"), help="box size (mm); default max(260×320, flange + 60) × 240")
    ap.add_argument("--mirror", choices=["x", "y"], help="union with the mirror image about this plane (half models)")
    ap.add_argument("--throat-d", type=float, help="throat diameter (mm); measured if omitted")
    ap.add_argument("--symmetry", default="auto", choices=["auto", "xy", "x", "off"])
    ap.add_argument("--sym-tol", type=float, default=1.0, help="mm; asymmetry allowed for auto symmetry")
    ap.add_argument("--plug-r", type=float, help="driver plug radius (mm); default max(50, throat+10)")
    ap.add_argument("--plug-len", type=float, default=60.0)
    for k in ("name", "description", "author", "source-url", "license"):
        ap.add_argument(f"--{k}", default="")
    ap.add_argument("--upload", action="store_true")
    a = ap.parse_args()

    # A flush part only needs its front-visible surface (see fill_back).
    files = [(p.read_bytes(), p.name) for p in a.inputs]
    try:
        t, _ = load_parts(files, a.units, a.largest, allow_open=a.mount == "baffle" or a.fill_back)
        t, fields, notes = normalize(
            t,
            frame=a.frame,
            swap_xy=a.swap_xy,
            align_x=a.align_x,
            align_y=a.align_y,
            mirror=a.mirror,
            throat_z=None if a.throat_z == "auto" else float(a.throat_z),
            throat_d=a.throat_d,
            mount=a.mount,
            baffle=a.baffle,
            fill=a.fill_back,
            symmetry=a.symmetry,
            sym_tol=a.sym_tol,
            plug_r=a.plug_r,
            plug_len=a.plug_len,
        )
    except ValueError as exc:
        raise SystemExit(str(exc))

    out_dir = ROOT / "references" / a.id
    out_dir.mkdir(parents=True, exist_ok=True)
    data = t.export(file_type="stl")
    (out_dir / "body.stl").write_bytes(data)
    entry = {
        "id": a.id,
        "name": a.name or a.id,
        "description": a.description,
        "author": a.author,
        "source_url": a.source_url,
        "license": a.license,
        "file": f"{a.id}/body.stl",
        "sha256": hashlib.sha256(data).hexdigest(),
        **fields,
        "sources": [p.name for p in a.inputs],
    }
    print(json.dumps(entry, indent=2))
    for note in notes:
        print(f"note: {note}", file=sys.stderr)

    if a.upload:
        blob.put(BLOB_PREFIX + entry["file"], data, "model/stl")
        for p in a.inputs:
            blob.put(f"{BLOB_PREFIX}{a.id}/source/{p.name}", p.read_bytes(), "model/stl")
        try:
            manifest = json.loads(blob.get(BLOB_PREFIX + "manifest.json", fresh=True))
        except FileNotFoundError:
            manifest = {"format": 1, "references": []}
        refs = [r for r in manifest["references"] if r["id"] != a.id] + [entry]
        manifest["references"] = sorted(refs, key=lambda r: r["name"].lower())
        blob.put(BLOB_PREFIX + "manifest.json", json.dumps(manifest, indent=2).encode(), "application/json")
        print(f"uploaded {BLOB_PREFIX}{a.id}/ and updated manifest ({len(refs)} references)", file=sys.stderr)


if __name__ == "__main__":
    main()
