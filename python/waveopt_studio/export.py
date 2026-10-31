"""Printable STL export: Rust solid + manifold3d booleans for mounting holes and the leg channel."""

from __future__ import annotations

import io
import struct
import zipfile

import numpy as np

from . import geometry


def _manifold_from(mesh: dict):
    import manifold3d as m3d

    verts = np.asarray(mesh["vertices"], dtype=np.float32)
    tris = np.asarray(mesh["triangles"], dtype=np.uint32)
    return m3d.Manifold(m3d.Mesh(vert_properties=verts, tri_verts=tris))


def _hole_solid(h: dict, segments: int = 32):
    import manifold3d as m3d

    r = 0.5 * h["diameter"]
    height = h["z1"] - h["z0"]
    solid = m3d.Manifold.cylinder(height, r, r, segments).translate((h["center"][0], h["center"][1], h["z0"]))
    if h.get("countersink"):
        top_d, depth = h["countersink"]
        cone = m3d.Manifold.cylinder(depth + 0.01, r, 0.5 * top_d, segments)
        # Cone ends flush with the front face (z1 is 1 mm above the plate).
        solid = solid + cone.translate((h["center"][0], h["center"][1], h["z1"] - 1.0 - depth))
    return solid


def build_body(design: dict, tier: str = "preview"):
    """Return (manifold print body before any holes are cut, print payload)."""
    pb = geometry.print_body(design, tier)
    body = _manifold_from(pb["mesh"])
    status = str(body.status())
    if "NoError" not in status:
        raise RuntimeError(f"print body is not a valid manifold: {status}")
    return body, pb


def build_solid(design: dict, tier: str = "preview"):
    """Return (manifold solid, print payload): holes and the leg channel cut."""
    body, pb = build_body(design, tier)
    cutters = [_hole_solid(h) for h in pb["holes"]] + [_manifold_from(c) for c in pb.get("cuts") or []]
    if cutters:
        import manifold3d as m3d

        body = body - m3d.Manifold.batch_boolean(cutters, m3d.OpType.Add)
    return body, pb


def stl_bytes(solid) -> bytes:
    mesh = solid.to_mesh()
    v = np.asarray(mesh.vert_properties)[:, :3].astype(np.float32)
    t = np.asarray(mesh.tri_verts, dtype=np.int64)
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    n = np.cross(b - a, c - a)
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-20)
    buf = io.BytesIO()
    buf.write(b"WaveOpt Studio waveguide (mm)".ljust(80, b" "))
    buf.write(struct.pack("<I", len(t)))
    rec = np.zeros(len(t), dtype=[("n", "<f4", 3), ("a", "<f4", 3), ("b", "<f4", 3), ("c", "<f4", 3), ("attr", "<u2")])
    rec["n"], rec["a"], rec["b"], rec["c"] = n, a, b, c
    buf.write(rec.tobytes())
    return buf.getvalue()


def build_part(part: dict):
    """A separate part as printed: solids joined, holes cut, floor down on the bed (z = 0)."""
    import manifold3d as m3d

    solid = m3d.Manifold.batch_boolean([_manifold_from(m) for m in part["solids"]], m3d.OpType.Add)
    if part.get("cuts"):
        solid = solid - m3d.Manifold.batch_boolean([_manifold_from(m) for m in part["cuts"]], m3d.OpType.Add)
    # +90 deg about x takes +y (up on the cabinet) to +z (up from the bed).
    return solid.rotate((90.0, 0.0, 0.0)).translate((0.0, 0.0, -part["floor_y"]))


def extra_files(pb: dict, stem: str) -> tuple[dict[str, bytes], dict]:
    """Files that go with the body: separate parts as STL and the bracket drawings."""
    files: dict[str, bytes] = {}
    reports: dict = {}
    for part in pb.get("parts") or []:
        solid = build_part(part)
        files[f"{stem}-{part['name']}.stl"] = stl_bytes(solid)
        lo, hi = np.asarray(solid.bounding_box()[:3]), np.asarray(solid.bounding_box()[3:])
        reports[part["name"]] = {
            "size_mm": (hi - lo).tolist(),
            "volume_cm3": solid.volume() / 1000.0,
            "genus": solid.genus(),
            "pieces": len(solid.decompose()),
            "triangles": solid.num_tri(),
        }
    br = pb.get("brackets")
    if br:
        files[f"{stem}-brackets.svg"] = br["svg"].encode()
        files[f"{stem}-brackets.dxf"] = br["dxf"].encode()
        reports["brackets"] = br["report"]
    return files, reports


def export_stl(design: dict, tier: str = "preview", stem: str = "waveguide") -> tuple[bytes, dict]:
    """One STL, or a kit zip (body STL plus the stand STL / bracket drawings) when the base has extras."""
    solid, pb = build_solid(design, tier)
    report = dict(pb["report"])
    report["final_volume_cm3"] = solid.volume() / 1000.0
    report["genus"] = solid.genus()
    report["triangles"] = solid.num_tri()
    report["holes"] = len(pb["holes"])
    files, extras = extra_files(pb, stem)
    if not files:
        return stl_bytes(solid), report
    report["extras"] = extras
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{stem}.stl", stl_bytes(solid))
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue(), report
