"""Vehicle export rule: inspected GLB, editable .blend, optional reference sheet PNG and a square thumbnail."""

from __future__ import annotations

import io

from PIL import Image

from tbj_asset_factory.core.exporting import CollectedExport, ExportError, ExportInput, GameFile
from tbj_asset_factory.integrations.godot import GlbError, parse_glb
from tbj_asset_factory.processors.image import png_bytes
from tbj_asset_factory.processors.sprite import make_thumbnail


def collect_export(client: ExportInput) -> CollectedExport:
    if "glb" not in client.export.formats:
        raise ExportError(
            f"project '{client.project}' does not accept glb exports; add glb to its export.formats"
        )
    _, glb_data = client.read_artifact("model_glb", suffix=".glb")
    try:
        report = parse_glb(glb_data)
    except GlbError as exc:
        raise ExportError(f"GLB export validation failed: {exc}") from exc

    _, blend_data = client.read_artifact("model_blend", suffix=".blend")
    files = [
        GameFile(name=f"{client.asset_id}.glb", kind="model_glb", data=glb_data),
        GameFile(name=f"{client.asset_id}.blend", kind="model_blend", data=blend_data),
    ]
    if "png" in client.export.formats:
        _, sheet = client.read_artifact("reference_sheet", suffix="reference_sheet.png")
        files.append(GameFile(name=f"{client.asset_id}_reference_sheet.png", kind="reference_sheet", data=sheet))

    try:
        _, thumb_source = client.read_artifact("render", suffix="/renders/perspective.png")
    except ExportError:
        _, thumb_source = client.read_artifact("reference_sheet", suffix="reference_sheet.png")
    try:
        with Image.open(io.BytesIO(thumb_source)) as image:
            image.load()
            thumbnail = make_thumbnail(image, client.export.thumbnail_px)
    except Exception as exc:
        raise ExportError(f"thumbnail source is not readable: {exc}") from exc
    files.append(GameFile(name="thumbnail.png", kind="thumbnail", data=png_bytes(thumbnail)))

    return CollectedExport(files=tuple(files), validation={"glb": report.to_dict()})
