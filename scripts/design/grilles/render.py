"""blender -b -t 4 -P render.py -- OUTPUT (imports OUTPUT/stl/*.stl)."""

import sys
from pathlib import Path

import bpy
from mathutils import Vector

root = Path(sys.argv[-1]).resolve()
(root / "views").mkdir(exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.engine = "CYCLES"
scene.cycles.samples = 10
scene.cycles.use_denoising = False
scene.cycles.max_bounces = 3
scene.render.resolution_x = scene.render.resolution_y = 1050
scene.render.resolution_percentage = 100
scene.world = bpy.data.worlds.new("Studio")
scene.world.color = (0.48, 0.52, 0.60)
scene.view_settings.view_transform = "AgX"


def finish(name, color, metal):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    bsdf = m.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (*color, 1)
    bsdf.inputs["Metallic"].default_value = metal
    bsdf.inputs["Roughness"].default_value = 0.34
    return m


def aim(ob, loc):
    ob.location = loc
    ob.rotation_euler = (
        (Vector((0, 0, 1.5)) - ob.location).to_track_quat("-Z", "Y").to_euler()
    )


for pos, power, size in [
    ((-60, 65, 110), 210000, 80),
    ((90, 35, 50), 96000, 55),
    ((-80, -100, 45), 58000, 80),
]:
    bpy.ops.object.light_add(type="AREA")
    lamp = bpy.context.object
    aim(lamp, pos)
    lamp.data.energy = power
    lamp.data.size = size
bpy.ops.mesh.primitive_plane_add(size=600, location=(0, 0, -0.5))
bpy.context.object.data.materials.append(finish("paper", (0.67, 0.71, 0.73), 0))
bpy.ops.object.camera_add()
cam = bpy.context.object
scene.camera = cam
cam.data.type = "ORTHO"
cam.data.ortho_scale = 101
metal = finish("anodised", (0.035, 0.19, 0.215), 0.57)
for path in sorted((root / "stl").glob("*.stl")):
    bpy.ops.wm.stl_import(filepath=str(path))
    obj = bpy.context.object
    obj.data.materials.append(metal)
    for view, loc in [("face", (0, 0, 155)), ("angle", (65, -115, 112))]:
        aim(cam, loc)
        scene.render.filepath = str(root / "views" / f"{path.stem}-{view}.png")
        bpy.ops.render.render(write_still=True)
    bpy.data.objects.remove(obj, do_unlink=True)
