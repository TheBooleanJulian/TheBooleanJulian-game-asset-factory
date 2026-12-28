"""Image processing: fitting views into fixed boxes, composing the reference sheet, fingerprints."""

from __future__ import annotations

import hashlib
import io
from collections.abc import Mapping, Sequence

from PIL import Image, ImageDraw, ImageFont

RGB = tuple[int, int, int]


def hex_to_rgb(value: str) -> RGB:
    return (int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16))


def fit_to_box(image: Image.Image, box: tuple[int, int], background: RGB) -> Image.Image:
    """Scale the image to fit inside `box` keeping its aspect ratio, centred on a background of the exact box size."""
    source = image.convert("RGB")
    width, height = box
    scale = min(width / source.width, height / source.height)
    fitted_size = (max(1, round(source.width * scale)), max(1, round(source.height * scale)))
    fitted = source.resize(fitted_size, Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", box, background)
    canvas.paste(fitted, ((width - fitted_size[0]) // 2, (height - fitted_size[1]) // 2))
    return canvas


def compose_sheet(
    views: Mapping[str, Image.Image],
    order: Sequence[str],
    *,
    canvas: tuple[int, int],
    margin: int,
    columns: int,
    rows: int,
    label_height: int,
    background: RGB,
) -> Image.Image:
    """Lay the views out on a fixed grid, each with a fixed label underneath."""
    sheet = Image.new("RGB", canvas, background)
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=max(12, label_height // 2))
    text_colour = (0, 0, 0) if _luminance(background) > 128 else (255, 255, 255)

    cell_width = (canvas[0] - margin * (columns + 1)) // columns
    cell_height = (canvas[1] - margin * (rows + 1)) // rows
    box = (cell_width, cell_height - label_height)

    for index, name in enumerate(order):
        column, row = index % columns, index // columns
        x = margin + column * (cell_width + margin)
        y = margin + row * (cell_height + margin)
        sheet.paste(fit_to_box(views[name], box, background), (x, y))
        draw.text(
            (x + cell_width // 2, y + box[1] + label_height // 2),
            name.replace("_", " ").upper(),
            fill=text_colour,
            font=font,
            anchor="mm",
        )
    return sheet


def png_bytes(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def fingerprint(image: Image.Image) -> str:
    """Hash of the pixel data. Two views with the same fingerprint are the same picture."""
    return hashlib.sha256(image.convert("RGB").tobytes()).hexdigest()


def _luminance(colour: RGB) -> float:
    red, green, blue = colour
    return 0.299 * red + 0.587 * green + 0.114 * blue
