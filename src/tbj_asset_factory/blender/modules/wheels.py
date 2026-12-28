"""Wheels: tyre and rim as separate closed cylinders along the X axis, with a fixed radial segment count."""

from __future__ import annotations

import math

import bmesh

from tbj_asset_factory.blender.modules.body import _finish

RIM_RADIUS_FRACTION = 0.6
RIM_WIDTH_EXTRA = 0.01

WHEEL_NAMES = ("front_left", "front_right", "rear_left", "rear_right")


def wheel_centres(track: float, wheelbase: float, radius: float) -> dict[str, tuple[float, float, float]]:
    """Wheel centres: left is -X, front is +Y, and the wheels sit on the ground at Z = 0."""
    return {
        "front_left": (-track / 2.0, wheelbase / 2.0, radius),
        "front_right": (track / 2.0, wheelbase / 2.0, radius),
        "rear_left": (-track / 2.0, -wheelbase / 2.0, radius),
        "rear_right": (track / 2.0, -wheelbase / 2.0, radius),
    }


def _cylinder_along_x(
    bm: bmesh.types.BMesh,
    centre: tuple[float, float, float],
    radius: float,
    depth: float,
    segments: int,
) -> None:
    cx, cy, cz = centre
    rings = []
    for x in (cx - depth / 2.0, cx + depth / 2.0):
        rings.append(
            [
                bm.verts.new((x, cy + radius * math.cos(angle), cz + radius * math.sin(angle)))
                for angle in (2.0 * math.pi * index / segments for index in range(segments))
            ]
        )
    for index in range(segments):
        nxt = (index + 1) % segments
        bm.faces.new((rings[0][index], rings[0][nxt], rings[1][nxt], rings[1][index]))
    bm.faces.new(list(reversed(rings[0])))
    bm.faces.new(rings[1])


def build_tyre(centre: tuple[float, float, float], radius: float, width: float, segments: int) -> bmesh.types.BMesh:
    bm = bmesh.new()
    _cylinder_along_x(bm, centre, radius, width, segments)
    return _finish(bm)


def build_rim(centre: tuple[float, float, float], radius: float, width: float, segments: int) -> bmesh.types.BMesh:
    bm = bmesh.new()
    _cylinder_along_x(bm, centre, radius * RIM_RADIUS_FRACTION, width + RIM_WIDTH_EXTRA, segments)
    return _finish(bm)
