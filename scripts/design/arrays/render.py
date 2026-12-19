"""blender -b -t 3 -P render.py -- /path/to/study Fan ...
Uses the actual structural STL components including mounting cleats."""

import sys
from pathlib import Path

import bpy
from mathutils import Vector

args = sys.argv[sys.argv.index("--") + 1 :]
root = Path(args[0])
bpy.ops.wm.read_factory_settings(use_empty=True)
s = bpy.context.scene
s.render.engine = "CYCLES"
s.cycles.use_denoising = False
s.cycles.samples = 7
s.cycles.max_bounces = 3
s.render.resolution_x = 1200
s.render.resolution_y = 870
s.render.resolution_percentage = 100
s.render.film_transparent = True
s.world = bpy.data.worlds.new("Studio")
s.world.color = (0.65, 0.68, 0.76)
s.view_settings.view_transform = "AgX"


def material(name, rgb, metal):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    p = m.node_tree.nodes["Principled BSDF"]
    p.inputs["Base Color"].default_value = (*rgb, 1)
    p.inputs["Metallic"].default_value = metal
    p.inputs["Roughness"].default_value = 0.34
    return m


def aim(o, loc, c=(0, 0, 0)):
    o.location = loc
    o.rotation_euler = (Vector(c) - o.location).to_track_quat("-Z", "Y").to_euler()


for pt, power, size in [
    ((-65, 90, 125), 360000, 85),
    ((95, 45, -40), 220000, 65),
    ((75, -45, 75), 90000, 75),
]:
    bpy.ops.object.light_add(type="AREA")
    aim(bpy.context.object, pt)
    bpy.context.object.data.energy = power
    bpy.context.object.data.size = size
bpy.ops.object.camera_add()
cam = bpy.context.object
s.camera = cam
cam.data.type = "ORTHO"
mats = {
    "Blade": material("slate", (0.044, 0.098, 0.134), 0.38),
    "Frame": material("honey", (0.53, 0.23, 0.066), 0.2),
    "Post": material("brass", (0.59, 0.30, 0.08), 0.64),
    "Cleat": material("nickel", (0.32, 0.34, 0.36), 0.76),
}
for name in args[1:]:
    folder = root / name
    batch = []
    for path in sorted((folder / "parts").glob("*.stl")):
        bpy.ops.wm.stl_import(filepath=str(path))
        ob = bpy.context.object
        label = path.name.split("-")[0]
        ob.data.materials.append(mats[label])
        ob.scale = (0.1,) * 3
        batch.append((ob, label))
    assert batch
    fan = name in ["Fan", "Cascade"]
    for view in ["assembly", "exploded", "mounted"]:
        if (folder / (view + ".png")).exists():
            continue
        if view == "mounted":
            bpy.ops.wm.stl_import(filepath=str(root / "fixture-envelope.stl"))
            ob = bpy.context.object
            ob.data.materials.append(material("case", (0.105, 0.122, 0.13), 0.18))
            ob.scale = (0.1,) * 3
            batch.append((ob, "Cabinet"))
        for item, _ in batch:
            item.location = (0, 0, 0)
        for ob, label in batch:
            if view == "exploded":
                ctr = sum((Vector(t) for t in ob.bound_box), Vector()) / 8
                if fan:
                    if label == "Blade":
                        ob.location.x = ctr.x * 0.022
                        if name == "Cascade" and ctr.z > 85:
                            ob.location.z += 3.8
                    else:
                        ob.location.y = (1 if ctr.y > 0 else -1) * (
                            6.5 if label == "Frame" else 11.0
                        )
                else:
                    if label == "Blade":
                        ob.location.y = (ctr.y - 40) * 0.05
                    else:
                        ob.location.x = (1 if ctr.x > 0 else -1) * (
                            6 if label == "Post" else 9
                        )
        bpy.context.view_layer.update()
        pts = [ob.matrix_world @ Vector(t) for ob, _ in batch for t in ob.bound_box]
        # Camera faces the mouths. The vertical direction remains +Y.
        aim(cam, (87, 58, 140) if view == "assembly" else (-64, 54, 155))
        from mathutils import Matrix

        zaxis = cam.location.normalized()
        xaxis = Vector((0, 1, 0)).cross(zaxis).normalized()
        cam.rotation_euler = (
            Matrix((xaxis, zaxis.cross(xaxis), zaxis)).transposed().to_euler()
        )
        inv = cam.rotation_euler.to_matrix().inverted()
        pv = [inv @ p for p in pts]
        lo, hi = [Vector([fn(p[i] for p in pv) for i in range(3)]) for fn in [min, max]]
        cam.location += cam.rotation_euler.to_matrix() @ ((hi + lo) / 2)
        cam.data.ortho_scale = max(hi.x - lo.x, (hi.y - lo.y) * 1200 / 870) * 1.05
        s.render.filepath = str(folder / (view + ".png"))
        bpy.ops.render.render(write_still=True)
    for ob, _ in batch:
        bpy.data.objects.remove(ob, do_unlink=True)
