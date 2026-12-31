"""Static inspection of binary glTF (GLB) files, so exports are validated without a Godot install.

This re-opens the exported file and checks the container and the parts Godot needs: a 2.0 asset, an embedded
buffer, nodes/scenes, at least one mesh with primitives and at least one material. It does not replace a real
Godot import; it catches truncated or empty exports before they reach a game repository.
"""

from __future__ import annotations

import hashlib
import json
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any

GLB_MAGIC = b"glTF"
JSON_CHUNK = b"JSON"
BIN_CHUNK = b"BIN\x00"
TRIANGLES_MODE = 4


class GlbError(ValueError):
    """The file is not a valid, self-contained GLB suitable for import."""


@dataclass(frozen=True)
class GlbReport:
    container_version: int
    gltf_version: str
    generator: str | None
    byte_length: int
    scene_count: int
    node_count: int
    mesh_count: int
    primitive_count: int
    material_count: int
    triangle_count: int
    material_names: tuple[str, ...]
    bounds_min: tuple[float, float, float] | None
    bounds_max: tuple[float, float, float] | None
    sha256: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "container_version": self.container_version,
            "gltf_version": self.gltf_version,
            "generator": self.generator,
            "byte_length": self.byte_length,
            "scenes": self.scene_count,
            "nodes": self.node_count,
            "meshes": self.mesh_count,
            "primitives": self.primitive_count,
            "materials": self.material_count,
            "triangles": self.triangle_count,
            "material_names": list(self.material_names),
            "bounds_min": list(self.bounds_min) if self.bounds_min is not None else None,
            "bounds_max": list(self.bounds_max) if self.bounds_max is not None else None,
            "sha256": self.sha256,
        }


def inspect_glb(path: Path) -> GlbReport:
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise GlbError(f"cannot read {path}: {exc}") from exc
    return parse_glb(data)


def parse_glb(data: bytes) -> GlbReport:
    if len(data) < 12:
        raise GlbError("file is too short to be a GLB")
    magic, container_version, declared_length = struct.unpack_from("<4sII", data, 0)
    if magic != GLB_MAGIC:
        raise GlbError("not a binary glTF file (bad magic)")
    if container_version != 2:
        raise GlbError(f"unsupported GLB container version {container_version}")
    if declared_length != len(data):
        raise GlbError(f"header length {declared_length} does not match file size {len(data)}")

    offset = 12
    document: dict[str, Any] | None = None
    has_binary = False
    while offset < len(data):
        if offset + 8 > len(data):
            raise GlbError("truncated chunk header")
        chunk_length, chunk_type = struct.unpack_from("<I4s", data, offset)
        offset += 8
        end = offset + chunk_length
        if end > len(data):
            raise GlbError("chunk extends past the end of the file")
        chunk = data[offset:end]
        offset = end
        if document is None:
            if chunk_type != JSON_CHUNK:
                raise GlbError("first chunk is not JSON")
            try:
                loaded = json.loads(chunk.decode("utf-8").rstrip(" \t\r\n\x00"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise GlbError(f"JSON chunk is not valid JSON: {exc}") from exc
            if not isinstance(loaded, dict):
                raise GlbError("JSON chunk is not an object")
            document = loaded
        elif chunk_type == BIN_CHUNK:
            if has_binary:
                raise GlbError("multiple BIN chunks")
            has_binary = True
    if document is None:
        raise GlbError("GLB has no JSON chunk")

    asset = document.get("asset")
    if not isinstance(asset, dict):
        raise GlbError("glTF document has no asset block")
    gltf_version = str(asset.get("version", ""))
    if not gltf_version.startswith("2"):
        raise GlbError(f"unsupported glTF version {gltf_version!r}; expected 2.x")
    generator = asset.get("generator") if isinstance(asset.get("generator"), str) else None

    scenes = _list(document, "scenes")
    nodes = _list(document, "nodes")
    meshes = _list(document, "meshes")
    materials = _list(document, "materials")
    accessors = _list(document, "accessors")
    buffers = _list(document, "buffers")
    if not meshes:
        raise GlbError("GLB contains no meshes")
    if not materials:
        raise GlbError("GLB contains no materials")
    if not buffers:
        raise GlbError("GLB contains no buffers")
    for index, buffer in enumerate(buffers):
        if not isinstance(buffer, dict):
            raise GlbError(f"buffer {index} is not an object")
        if buffer.get("uri") is not None:
            raise GlbError(f"buffer {index} references an external URI; the GLB must be self-contained")
        if not (isinstance(buffer.get("byteLength"), int) and buffer["byteLength"] > 0):
            raise GlbError(f"buffer {index} has no byteLength")
    if not has_binary:
        raise GlbError("GLB has no embedded BIN chunk")

    primitive_count = 0
    triangle_count = 0
    material_names: list[str] = []
    for index, material in enumerate(materials):
        if not isinstance(material, dict):
            raise GlbError(f"material {index} is not an object")
        name = material.get("name")
        material_names.append(name if isinstance(name, str) and name else f"material_{index}")

    bounds_min: list[float] | None = None
    bounds_max: list[float] | None = None
    for mesh_index, mesh in enumerate(meshes):
        if not isinstance(mesh, dict):
            raise GlbError(f"mesh {mesh_index} is not an object")
        primitives = mesh.get("primitives")
        if not isinstance(primitives, list) or not primitives:
            raise GlbError(f"mesh {mesh_index} has no primitives")
        for primitive in primitives:
            if not isinstance(primitive, dict):
                raise GlbError(f"mesh {mesh_index} has a malformed primitive")
            primitive_count += 1
            attributes = primitive.get("attributes")
            if not isinstance(attributes, dict) or "POSITION" not in attributes:
                raise GlbError(f"mesh {mesh_index} has a primitive without a POSITION attribute")
            position = _accessor(accessors, attributes["POSITION"], f"mesh {mesh_index} POSITION")
            bounds_min, bounds_max = _extend_bounds(bounds_min, bounds_max, position, mesh_index)
            mode = primitive.get("mode", TRIANGLES_MODE)
            if mode == TRIANGLES_MODE:
                if "indices" in primitive:
                    indices = _accessor(accessors, primitive["indices"], f"mesh {mesh_index} indices")
                    triangle_count += int(indices.get("count", 0)) // 3
                else:
                    triangle_count += int(position.get("count", 0)) // 3

    return GlbReport(
        container_version=container_version,
        gltf_version=gltf_version,
        generator=generator,
        byte_length=len(data),
        scene_count=len(scenes),
        node_count=len(nodes),
        mesh_count=len(meshes),
        primitive_count=primitive_count,
        material_count=len(materials),
        triangle_count=triangle_count,
        material_names=tuple(material_names),
        bounds_min=tuple(bounds_min) if bounds_min is not None else None,
        bounds_max=tuple(bounds_max) if bounds_max is not None else None,
        sha256=hashlib.sha256(data).hexdigest(),
    )


def _list(document: dict[str, Any], key: str) -> list[Any]:
    value = document.get(key, [])
    if value is None:
        return []
    if not isinstance(value, list):
        raise GlbError(f"'{key}' must be a list")
    return value


def _accessor(accessors: list[Any], index: Any, label: str) -> dict[str, Any]:
    if not isinstance(index, int) or isinstance(index, bool) or not (0 <= index < len(accessors)):
        raise GlbError(f"{label} references a missing accessor")
    accessor = accessors[index]
    if not isinstance(accessor, dict):
        raise GlbError(f"{label} accessor is not an object")
    if not isinstance(accessor.get("count"), int) or accessor["count"] < 0:
        raise GlbError(f"{label} accessor has no valid count")
    return accessor


def _extend_bounds(
    current_min: list[float] | None,
    current_max: list[float] | None,
    accessor: dict[str, Any],
    mesh_index: int,
) -> tuple[list[float] | None, list[float] | None]:
    low = accessor.get("min")
    high = accessor.get("max")
    if low is None and high is None:
        return current_min, current_max
    if (
        not isinstance(low, list)
        or not isinstance(high, list)
        or len(low) != 3
        or len(high) != 3
        or not all(isinstance(value, (int, float)) for value in (*low, *high))
    ):
        raise GlbError(f"mesh {mesh_index} POSITION accessor has malformed min/max")
    low_values = [float(value) for value in low]
    high_values = [float(value) for value in high]
    if current_min is None or current_max is None:
        return low_values, high_values
    return (
        [min(a, b) for a, b in zip(current_min, low_values, strict=True)],
        [max(a, b) for a, b in zip(current_max, high_values, strict=True)],
    )
