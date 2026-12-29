"""Blender script: build the vehicle, save model.blend, export model.glb and write a stats report.

Run by blender/runner.py:
    blender -b --factory-startup --python-exit-code 1 --python build_vehicle.py -- --params <file>

The parameters file is JSON: package_root, library_path, dimensions (metres), wheel_radius, wheel_width,
wheel_segments, blend_path, glb_path and result_path. Geometry comes from tbj_asset_factory.blender.modules; this
script only assembles, assigns materials and measures. Checks happen on the Python side (validators/geometry.py).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import bpy
from mathutils import Vector, kdtree

ARGS = sys.argv[sys.argv.index("--") + 1 :]
PARAMS = json.loads(Path(ARGS[ARGS.index("--params") + 1]).read_text(encoding="utf-8"))

sys.path.insert(0, PARAMS["package_root"])

from tbj_asset_factory.blender.modules import body, details, wheels  # noqa: E402


def make_materials(library: dict) -> dict:
    materials = {}
    for name, values in library.items():
        if name.startswith("_"):
            continue
        material = bpy.data.materials.new(name)
        material.use_nodes = True
        principled = material.node_tree.nodes["Principled BSDF"]
        colour = (*values["colour"], 1.0)
        principled.inputs["Base Color"].default_value = colour
        principled.inputs["Roughness"].default_value = values["roughness"]
        principled.inputs["Metallic"].default_value = values["metallic"]
        material.diffuse_color = colour
        materials[name] = material
    return materials


def add_object(name: str, bm, materials: list) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    for material in materials:
        mesh.materials.append(material)
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def triangle_count(obj: bpy.types.Object) -> int:
    obj.data.calc_loop_triangles()
    return len(obj.data.loop_triangles)


def used_material_names(obj: bpy.types.Object) -> set[str]:
    indexes = {polygon.material_index for polygon in obj.data.polygons}
    return {obj.data.materials[index].name for index in indexes}


bpy.ops.wm.read_factory_settings(use_empty=True)

library = json.loads(Path(PARAMS["library_path"]).read_text(encoding="utf-8"))
materials = make_materials(library)
dims = PARAMS["dimensions"]
length, width, height = dims["length"], dims["width"], dims["height"]
radius = PARAMS["wheel_radius"]
tyre_width = PARAMS["wheel_width"]
segments = PARAMS["wheel_segments"]

objects = [
    add_object("body", body.build_body(length, width, height), [materials["body_paint"]]),
    add_object("cabin", body.build_cabin(length, width, height), [materials["body_paint"], materials["glass"]]),
]
for name, centre in wheels.wheel_centres(dims["track_width"], dims["wheelbase"], radius).items():
    objects.append(
        add_object(f"tyre_{name}", wheels.build_tyre(centre, radius, tyre_width, segments), [materials["rubber"]])
    )
    objects.append(
        add_object(f"rim_{name}", wheels.build_rim(centre, radius, tyre_width, segments), [materials["chrome_trim"]])
    )
for name, centre in details.light_centres(length, width, height).items():
    if name == "grille":
        material = materials["chrome_trim"]
    elif name.startswith("headlight"):
        material = materials["headlight"]
    else:
        material = materials["taillight"]
    objects.append(add_object(name, details.box(centre, details.light_size(name, width)), [material]))

vertices = [vertex.co.copy() for obj in objects for vertex in obj.data.vertices]
low = Vector((min(v.x for v in vertices), min(v.y for v in vertices), min(v.z for v in vertices)))
high = Vector((max(v.x for v in vertices), max(v.y for v in vertices), max(v.z for v in vertices)))

tree = kdtree.KDTree(len(vertices))
for index, co in enumerate(vertices):
    tree.insert(co, index)
tree.balance()
symmetry_error = max(tree.find(Vector((-co.x, co.y, co.z)))[2] for co in vertices)

blend_path = Path(PARAMS["blend_path"])
glb_path = Path(PARAMS["glb_path"])
blend_path.parent.mkdir(parents=True, exist_ok=True)
bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))
bpy.ops.export_scene.gltf(filepath=str(glb_path), export_format="GLB", use_selection=False)

result = {
    "blender_version": bpy.app.version_string,
    "objects": [{"name": obj.name, "triangles": triangle_count(obj), "vertices": len(obj.data.vertices)} for obj in objects],
    "triangles_total": sum(triangle_count(obj) for obj in objects),
    "wheel_count": sum(1 for obj in objects if obj.name.startswith("tyre_")),
    "size": [high.x - low.x, high.y - low.y, high.z - low.z],
    "bounds_min": [low.x, low.y, low.z],
    "bounds_max": [high.x, high.y, high.z],
    "symmetry_max_error": symmetry_error,
    "materials_used": sorted(set().union(*(used_material_names(obj) for obj in objects))),
}
Path(PARAMS["result_path"]).write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
