"""Lights and grille: small boxes placed on the body's front and rear surfaces."""

from __future__ import annotations

import bmesh

from tbj_asset_factory.blender.modules.body import _finish

HEADLIGHT_SIZE = (0.18, 0.03, 0.07)
TAILLIGHT_SIZE = (0.16, 0.03, 0.06)
GRILLE_SIZE_X_FRACTION = 0.5
GRILLE_SIZE = (0.0, 0.02, 0.1)  # X is set from the width; Y and Z are fixed
LIGHT_X_FRACTION = 0.55
LIGHT_HEIGHT_FRACTION = 0.4
SURFACE_INSET = 0.015


def box(centre: tuple[float, float, float], size: tuple[float, float, float]) -> bmesh.types.BMesh:
    bm = bmesh.new()
    result = bmesh.ops.create_cube(bm, size=1.0)
    for vertex in result["verts"]:
        vertex.co.x = centre[0] + vertex.co.x * size[0]
        vertex.co.y = centre[1] + vertex.co.y * size[1]
        vertex.co.z = centre[2] + vertex.co.z * size[2]
    return _finish(bm)


def light_centres(length: float, width: float, height: float) -> dict[str, tuple[float, float, float]]:
    """Positions for the four lights and the grille. Everything sits inside the body's outline."""
    light_z = LIGHT_HEIGHT_FRACTION * height
    front_y = length / 2.0 - SURFACE_INSET
    rear_y = -length / 2.0 + SURFACE_INSET
    side_x = LIGHT_X_FRACTION * width / 2.0
    return {
        "headlight_left": (-side_x, front_y, light_z),
        "headlight_right": (side_x, front_y, light_z),
        "taillight_left": (-side_x, rear_y, light_z),
        "taillight_right": (side_x, rear_y, light_z),
        "grille": (0.0, length / 2.0 - 0.01, 0.33 * height),
    }


def light_size(name: str, width: float) -> tuple[float, float, float]:
    if name.startswith("headlight"):
        return HEADLIGHT_SIZE
    if name.startswith("taillight"):
        return TAILLIGHT_SIZE
    return (GRILLE_SIZE_X_FRACTION * width, GRILLE_SIZE[1], GRILLE_SIZE[2])
