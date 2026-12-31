"""Sprite export rule: final PNG plus a square thumbnail, validated before leaving the factory."""

from __future__ import annotations

import io

from PIL import Image

from tbj_asset_factory.core.exporting import CollectedExport, ExportError, ExportInput, GameFile
from tbj_asset_factory.processors.image import png_bytes
from tbj_asset_factory.processors.sprite import make_thumbnail


def collect_export(client: ExportInput) -> CollectedExport:
    if "png" not in client.export.formats:
        raise ExportError(
            f"project '{client.project}' does not accept png exports; add png to its export.formats"
        )
    _, data = client.read_artifact("sprite", suffix=".png")
    try:
        with Image.open(io.BytesIO(data)) as image:
            image.load()
            image_format = image.format
            size = image.size
            mode = image.mode
            thumbnail = make_thumbnail(image, client.export.thumbnail_px)
    except Exception as exc:  # Pillow raises several error types for bad image data
        raise ExportError(f"sprite image is not readable: {exc}") from exc
    if image_format != "PNG":
        raise ExportError(f"sprite artifact is {image_format}, expected PNG")

    files = (
        GameFile(name=f"{client.asset_id}.png", kind="sprite", data=data),
        GameFile(name="thumbnail.png", kind="thumbnail", data=png_bytes(thumbnail)),
    )
    validation = {"image": {"width": size[0], "height": size[1], "mode": mode, "format": image_format}}
    return CollectedExport(files=files, validation=validation)
