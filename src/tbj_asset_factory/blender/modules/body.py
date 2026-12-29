"""Body shell and cabin as lofted cross-sections of a superellipse.

Every station is a closed ring; rings are joined into bands of quads, capped, then triangulated. The shape is
symmetric about X, which the symmetry check relies on.
"""

from __future__ import annotations

import math
from itertools import pairwise

import bmesh

# Body: stations along the length (0 = rear, 1 = front), with width and height factors per station.
BODY_STATIONS = (0.0, 0.06, 0.2, 0.5, 0.8, 0.94, 1.0)
BODY_WIDTH = (0.78, 0.95, 1.0, 1.0, 1.0, 0.95, 0.78)
BODY_TOP = (0.8, 0.9, 1.0, 1.0, 1.0, 0.9, 0.8)
BODY_RING_POINTS = 12
GROUND_CLEARANCE_FRACTION = 0.2
BODY_TOP_FRACTION = 0.62

# Cabin: sits on the body and rises to the full height.
CABIN_STATIONS = (0.28, 0.45, 0.62, 0.78)
CABIN_WIDTH = (0.7, 1.0, 1.0, 0.7)
CABIN_RING_POINTS = 10
CABIN_BOTTOM_FRACTION = 0.5
CABIN_WIDTH_FRACTION = 0.86

SUPERELLIPSE_EXPONENT = 4.0


def ring_points(half_width: float, half_height: float, centre_z: float, count: int) -> list[tuple[float, float]]:
    """(x, z) points of a superellipse centred on the X axis at height centre_z. Includes the extreme points."""
    points = []
    for index in range(count):
        angle = 2.0 * math.pi * index / count
        cos_a, sin_a = math.cos(angle), math.sin(angle)
        x = half_width * math.copysign(abs(cos_a) ** (2.0 / SUPERELLIPSE_EXPONENT), cos_a)
        z = centre_z + half_height * math.copysign(abs(sin_a) ** (2.0 / SUPERELLIPSE_EXPONENT), sin_a)
        points.append((x, z))
    return points


def _loft(bm: bmesh.types.BMesh, rings: list[list[bmesh.types.BMVert]]) -> None:
    count = len(rings[0])
    for front, back in pairwise(rings):
        for index in range(count):
            nxt = (index + 1) % count
            bm.faces.new((front[index], front[nxt], back[nxt], back[index]))
    bm.faces.new(list(reversed(rings[0])))
    bm.faces.new(rings[-1])


def _finish(bm: bmesh.types.BMesh) -> bmesh.types.BMesh:
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    return bm


def _ring_at(bm: bmesh.types.BMesh, y: float, points: list[tuple[float, float]]) -> list[bmesh.types.BMVert]:
    return [bm.verts.new((x, y, z)) for x, z in points]


def build_body(length: float, width: float, height: float) -> bmesh.types.BMesh:
    bm = bmesh.new()
    rings = []
    bottom = GROUND_CLEARANCE_FRACTION * height
    for station, width_factor, top_factor in zip(BODY_STATIONS, BODY_WIDTH, BODY_TOP, strict=True):
        y = -length / 2.0 + station * length
        top = bottom + (BODY_TOP_FRACTION * height - bottom) * top_factor
        points = ring_points(
            half_width=width / 2.0 * width_factor,
            half_height=(top - bottom) / 2.0,
            centre_z=(top + bottom) / 2.0,
            count=BODY_RING_POINTS,
        )
        rings.append(_ring_at(bm, y, points))
    _loft(bm, rings)
    return _finish(bm)


def build_cabin(length: float, width: float, height: float) -> bmesh.types.BMesh:
    """Returns the cabin mesh. Faces facing mostly sideways or forwards get material index 1 (glass)."""
    bm = bmesh.new()
    rings = []
    bottom = CABIN_BOTTOM_FRACTION * height
    for station, width_factor in zip(CABIN_STATIONS, CABIN_WIDTH, strict=True):
        y = -length / 2.0 + station * length
        points = ring_points(
            half_width=width / 2.0 * CABIN_WIDTH_FRACTION * width_factor,
            half_height=(height - bottom) / 2.0,
            centre_z=(height + bottom) / 2.0,
            count=CABIN_RING_POINTS,
        )
        rings.append(_ring_at(bm, y, points))
    _loft(bm, rings)
    _finish(bm)
    for face in bm.faces:
        face.material_index = 0 if face.normal.z > 0.5 else 1
    return bm


def body_top_height(height: float) -> float:
    """Height of the body's upper edge at mid-length, for placing details on the body surface."""
    return BODY_TOP_FRACTION * height
