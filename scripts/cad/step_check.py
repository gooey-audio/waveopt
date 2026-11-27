"""Reopen a CAD STEP in an independent reader (gmsh) and probe its cuts (docs/cad.md).

    pip install gmsh      # in a scratch venv; Linux needs libglu1-mesa
    python scripts/cad/step_check.py part.step design-params.json

Reports the solid count, bounding box, volume and B-rep face count as gmsh reads them,
then probes points that must be empty (throat bore, driver holes, mouth) or solid (between
holes, behind the flange), and samples the horn-wall radius on sections at several depths
(the radius where a ray from the axis first enters the solid).
"""

from __future__ import annotations

import json
import math
import sys

import gmsh


def main(step: str, params_path: str) -> None:
    p = json.load(open(params_path))
    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.model.occ.importShapes(step)
    gmsh.model.occ.synchronize()
    vols = gmsh.model.getEntities(3)
    faces = gmsh.model.getEntities(2)
    bbox = gmsh.model.getBoundingBox(-1, -1)
    volume = sum(gmsh.model.occ.getMass(3, t) for _, t in vols)

    def inside(x, y, z):
        return any(gmsh.model.isInside(3, t, [x, y, z]) for _, t in vols)

    tb, L = p["rearThickness"], p["depth"]
    r0 = p["throatDiameter"] / 2
    probes = []
    probes.append(("throat bore, z = -tb/2", (0.0, 0.0, -tb / 2), False))
    probes.append(("just outside the bore, z = -tb/2", (r0 + 0.5, 0.0, -tb / 2), True))
    for i in range(int(p["boltCount"])):
        a = math.radians(p["boltAngle"] + 360 * i / p["boltCount"])
        c = (p["boltCircle"] / 2 * math.cos(a), p["boltCircle"] / 2 * math.sin(a))
        floor = -tb + p["boltHoleDepth"]
        probes.append((f"driver hole {i + 1}, 0.5 mm above its floor", (c[0], c[1], floor - 0.5), False))
        probes.append((f"above driver hole {i + 1}, 0.5 mm past its floor", (c[0], c[1], floor + 0.5), True))
    probes.append(("mouth centre", (0.0, 0.0, L - 1), False))
    plate_r = p["mouthDiameter"] / 2 + p["faceMargin"]
    probes.append(("flange, 1 mm inside its edge", (plate_r - 1, 0.0, L - p["faceThickness"] / 2), True))
    probes.append(("outside the flange", (plate_r + 1, 0.0, L - p["faceThickness"] / 2), False))
    results = [{"probe": n, "point": pt, "want_solid": want, "solid": inside(*pt)} for n, pt, want in probes]

    sections = []
    for f in (0.1, 0.25, 0.5, 0.75, 0.95):
        z = f * L
        lo, hi = 0.0, plate_r
        if inside(lo, 0, z):
            continue
        # First radius along +X where the ray enters material (the horn wall), by bisection.
        hi = next((r for r in [k * 0.5 for k in range(1, int(2 * plate_r))] if inside(r, 0, z)), None)
        if hi is None:
            continue
        lo = hi - 0.5
        for _ in range(40):
            mid = 0.5 * (lo + hi)
            lo, hi = (lo, mid) if inside(mid, 0, z) else (mid, hi)
        sections.append({"z": round(z, 3), "wall_radius": round(hi, 5)})

    print(json.dumps({
        "reader": f"gmsh {gmsh.GMSH_API_VERSION} (OpenCascade STEP import)",
        "solids": len(vols),
        "faces": len(faces),
        "bbox": [round(v, 4) for v in bbox],
        "volume_mm3": round(volume, 2),
        "probes": results,
        "probes_ok": all(r["solid"] == r["want_solid"] for r in results),
        "wall_sections": sections,
    }, indent=2))
    gmsh.finalize()


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
