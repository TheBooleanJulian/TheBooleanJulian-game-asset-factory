"""Blender script: render the reference views from a saved model.

Run by blender/runner.py:
    blender -b --factory-startup --python-exit-code 1 --python render_views.py -- --params <file>

Parameters (JSON): blend_path, out_dir, views (list of view names), width, height, background (sRGB 0-1 triplet),
result_path. Cycles on the CPU with a sun and a flat background. Five orthographic cameras and one perspective
camera; each view is written as <view>.png at the requested size.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import bpy
from mathutils import Vector

ARGS = sys.argv[sys.argv.index("--") + 1 :]
PARAMS = json.loads(Path(ARGS[ARGS.index("--params") + 1]).read_text(encoding="utf-8"))

# Directions from the model centre towards each camera. Front is +Y, left is -X, up is +Z.
DIRECTIONS = {
    "front_ortho": (0.0, 1.0, 0.0),
    "rear_ortho": (0.0, -1.0, 0.0),
    "left_ortho": (-1.0, 0.0, 0.0),
    "right_ortho": (1.0, 0.0, 0.0),
    "top_ortho": (0.0, 0.0, 1.0),
    "perspective": (-0.55, 0.8, 0.45),
}
PERSPECTIVE_LENS_MM = 50.0
PERSPECTIVE_DISTANCE_FACTOR = 2.0
ORTHO_DISTANCE_FACTOR = 4.0
ORTHO_MARGIN = 1.2
SAMPLES = 32
SUN_ENERGY = 3.0


def srgb_to_linear(channel: float) -> float:
    return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4


bpy.ops.wm.open_mainfile(filepath=PARAMS["blend_path"])
scene = bpy.context.scene

corners = [obj.matrix_world @ Vector(corner) for obj in scene.objects if obj.type == "MESH" for corner in obj.bound_box]
low = Vector((min(c.x for c in corners), min(c.y for c in corners), min(c.z for c in corners)))
high = Vector((max(c.x for c in corners), max(c.y for c in corners), max(c.z for c in corners)))
centre = (low + high) / 2.0
extent = max(high.x - low.x, high.y - low.y, high.z - low.z)

world = bpy.data.worlds.new("render_world")
world.use_nodes = True
background = world.node_tree.nodes["Background"]
background.inputs["Color"].default_value = (*[srgb_to_linear(c) for c in PARAMS["background"]], 1.0)
background.inputs["Strength"].default_value = 1.0
scene.world = world

sun_data = bpy.data.lights.new("sun", "SUN")
sun_data.energy = SUN_ENERGY
sun = bpy.data.objects.new("sun", sun_data)
sun.rotation_mode = "QUATERNION"
sun.rotation_quaternion = Vector((-1.0, -1.0, -2.0)).normalized().to_track_quat("-Z", "Y")
scene.collection.objects.link(sun)


def add_camera(view: str) -> bpy.types.Object:
    direction = Vector(DIRECTIONS[view]).normalized()
    data = bpy.data.cameras.new(view)
    data.clip_start = 0.01
    data.clip_end = extent * 10.0
    if view == "perspective":
        data.lens = PERSPECTIVE_LENS_MM
    else:
        data.type = "ORTHO"
        data.ortho_scale = extent * ORTHO_MARGIN
    camera = bpy.data.objects.new(view, data)
    factor = PERSPECTIVE_DISTANCE_FACTOR if view == "perspective" else ORTHO_DISTANCE_FACTOR
    camera.location = centre + direction * extent * factor
    camera.rotation_mode = "QUATERNION"
    camera.rotation_quaternion = (-direction).to_track_quat("-Z", "Y")
    scene.collection.objects.link(camera)
    return camera


scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = SAMPLES
scene.cycles.use_denoising = False
scene.render.resolution_x = PARAMS["width"]
scene.render.resolution_y = PARAMS["height"]
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.render.film_transparent = False
scene.view_settings.view_transform = "Standard"

out_dir = Path(PARAMS["out_dir"])
out_dir.mkdir(parents=True, exist_ok=True)
rendered = []
for view in PARAMS["views"]:
    scene.camera = add_camera(view)
    path = out_dir / f"{view}.png"
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    rendered.append({"view": view, "path": str(path)})

Path(PARAMS["result_path"]).write_text(
    json.dumps({"blender_version": bpy.app.version_string, "samples": SAMPLES, "renders": rendered}, indent=2, sort_keys=True)
    + "\n",
    encoding="utf-8",
)
