import json
import struct

import pytest

from tbj_asset_factory.integrations.godot import GlbError, godot_resource_root, inspect_glb, parse_glb


def make_glb(
    document: dict,
    binary: bytes = b"\x00\x00\x00\x00",
    *,
    magic: bytes = b"glTF",
    container_version: int = 2,
    include_json: bool = True,
    include_bin: bool = True,
) -> bytes:
    parts: list[bytes] = []
    if include_json:
        encoded = json.dumps(document).encode("utf-8")
        encoded += b" " * ((4 - len(encoded) % 4) % 4)
        parts.append(struct.pack("<I4s", len(encoded), b"JSON") + encoded)
    if include_bin:
        padded = binary + b"\x00" * ((4 - len(binary) % 4) % 4)
        parts.append(struct.pack("<I4s", len(padded), b"BIN\x00") + padded)
    body = b"".join(parts)
    return struct.pack("<4sII", magic, container_version, 12 + len(body)) + body


def minimal_document() -> dict:
    return {
        "asset": {"version": "2.0", "generator": "unit-test"},
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": "body"}],
        "meshes": [{"name": "body", "primitives": [{"attributes": {"POSITION": 0}, "indices": 1, "material": 0}]}],
        "materials": [{"name": "body_paint"}, {"name": "glass"}],
        "accessors": [
            {"componentType": 5126, "count": 3, "type": "VEC3", "min": [-1.0, 0.0, -2.0], "max": [1.0, 1.5, 2.0]},
            {"componentType": 5123, "count": 3, "type": "SCALAR"},
        ],
        "buffers": [{"byteLength": 4}],
    }


def test_valid_glb_reports_counts_materials_and_bounds(tmp_path) -> None:
    path = tmp_path / "model.glb"
    path.write_bytes(make_glb(minimal_document()))

    report = inspect_glb(path)

    assert report.gltf_version == "2.0"
    assert report.generator == "unit-test"
    assert report.byte_length == path.stat().st_size
    assert (report.scene_count, report.node_count, report.mesh_count) == (1, 1, 1)
    assert (report.primitive_count, report.material_count, report.triangle_count) == (1, 2, 1)
    assert report.material_names == ("body_paint", "glass")
    assert report.bounds_min == (-1.0, 0.0, -2.0)
    assert report.bounds_max == (1.0, 1.5, 2.0)
    assert report.to_dict()["triangles"] == 1


def test_non_indexed_primitives_count_triangles_from_positions() -> None:
    document = minimal_document()
    del document["meshes"][0]["primitives"][0]["indices"]
    document["accessors"][0]["count"] = 9
    assert parse_glb(make_glb(document)).triangle_count == 3


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda doc, kw: kw.update(magic=b"nope"), "bad magic"),
        (lambda doc, kw: kw.update(container_version=1), "container version"),
        (lambda doc, kw: kw.update(include_json=False), "first chunk is not JSON"),
        (lambda doc, kw: kw.update(include_bin=False), "no embedded BIN chunk"),
        (lambda doc, kw: doc.update(meshes=[]), "no meshes"),
        (lambda doc, kw: doc.update(materials=[]), "no materials"),
        (lambda doc, kw: doc["asset"].update(version="1.0"), "unsupported glTF version"),
        (lambda doc, kw: doc["buffers"][0].update(uri="model.bin"), "external URI"),
        (lambda doc, kw: doc["meshes"][0]["primitives"][0]["attributes"].update(POSITION=99), "missing accessor"),
    ],
)
def test_invalid_glb_is_refused(mutate, message: str) -> None:
    document = minimal_document()
    kwargs: dict = {}
    mutate(document, kwargs)
    data = make_glb(document, **kwargs)
    if message == "first chunk is not JSON":
        # Put a BIN chunk first instead of the JSON chunk.
        padded = b"\x00\x00\x00\x00"
        body = struct.pack("<I4s", len(padded), b"BIN\x00") + padded + struct.pack("<I4s", 2, b"JSON") + b"{}"
        data = struct.pack("<4sII", b"glTF", 2, 12 + len(body)) + body
    with pytest.raises(GlbError, match=message):
        parse_glb(data)


def test_truncated_and_length_mismatched_files_are_refused() -> None:
    valid = make_glb(minimal_document())
    with pytest.raises(GlbError, match="too short"):
        parse_glb(valid[:8])
    with pytest.raises(GlbError, match="does not match file size"):
        parse_glb(valid[:-4])
    with pytest.raises(GlbError, match="extends past the end"):
        body = struct.pack("<I4s", len(valid), b"JSON") + b"{}"
        data = struct.pack("<4sII", b"glTF", 2, 12 + len(body)) + body
        parse_glb(data)


def test_corrupt_json_chunk_is_refused() -> None:
    broken_json = b"{not json" + b" " * 3
    body = struct.pack("<I4s", len(broken_json), b"JSON") + broken_json
    data = struct.pack("<4sII", b"glTF", 2, 12 + len(body)) + body
    with pytest.raises(GlbError, match="not valid JSON"):
        parse_glb(data)


def test_godot_resource_paths() -> None:
    assert (
        godot_resource_root("res://assets/factory/", "vehicle", "vehicle_testmaker_block", 2)
        == "res://assets/factory/vehicle/vehicle_testmaker_block/v2"
    )
