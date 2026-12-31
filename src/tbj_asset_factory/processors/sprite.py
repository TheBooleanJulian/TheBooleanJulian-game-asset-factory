"""2D image processing: transparent background removal, canvas composition and thumbnails (Pillow only)."""

from __future__ import annotations

from PIL import Image, ImageDraw

from tbj_asset_factory.pipelines.sprite.specification import SpriteProfile

RGBA = tuple[int, int, int, int]


def remove_border_background(image: Image.Image, tolerance: int = 32) -> Image.Image:
    """Make the background connected to the image border transparent.

    The corner colour is the background. Pixels reachable from the border within `tolerance` of it on each RGB
    channel become fully transparent. Interior pixels of a similar colour stay opaque, so flat-coloured subjects
    keep their fill.
    """
    rgba = image.convert("RGBA")
    width, height = rgba.size
    pixels = rgba.load()
    corner = pixels[0, 0][:3]

    def matches(pixel: tuple[int, int, int, int]) -> bool:
        return (
            abs(pixel[0] - corner[0]) <= tolerance
            and abs(pixel[1] - corner[1]) <= tolerance
            and abs(pixel[2] - corner[2]) <= tolerance
        )

    visited = bytearray(width * height)
    stack: list[int] = []

    def push(x: int, y: int) -> None:
        index = y * width + x
        if visited[index]:
            return
        visited[index] = 1
        if matches(pixels[x, y]):
            stack.append(index)

    for x in range(width):
        push(x, 0)
        push(x, height - 1)
    for y in range(height):
        push(0, y)
        push(width - 1, y)

    cleared: RGBA = (0, 0, 0, 0)
    while stack:
        index = stack.pop()
        x, y = index % width, index // width
        pixels[x, y] = cleared
        if x > 0:
            push(x - 1, y)
        if x + 1 < width:
            push(x + 1, y)
        if y > 0:
            push(x, y - 1)
        if y + 1 < height:
            push(x, y + 1)
    return rgba


def compose_sprite(source: Image.Image, profile: SpriteProfile, *, remove_background: bool = False) -> Image.Image:
    """Scale the source into the profile's padded content area and place it on the profile canvas.

    Transparent profiles produce RGBA on a fully transparent canvas. Opaque profiles produce RGB on the profile's
    background colour. Aspect ratio is always preserved and the content is centred.
    """
    width, height = profile.canvas
    box = profile.content_box

    if profile.transparent:
        rgba = source.convert("RGBA")
        if remove_background:
            rgba = remove_border_background(rgba)
        bbox = rgba.getchannel("A").getbbox()
        if bbox is None:
            raise ValueError("the source image has no visible pixels after background removal")
        content = rgba.crop(bbox)
        fitted = _fit_rgba(content, box)
        canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        canvas.alpha_composite(fitted, ((width - fitted.width) // 2, (height - fitted.height) // 2))
        return canvas

    background = profile.background_rgb
    opaque = Image.new("RGBA", source.size, (*background, 255))
    opaque.alpha_composite(source.convert("RGBA"))
    rgb = opaque.convert("RGB")
    size = _fit_size(rgb.size, box)
    fitted = rgb.resize(size, Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", (width, height), background)
    canvas.paste(fitted, ((width - fitted.width) // 2, (height - fitted.height) // 2))
    return canvas


def make_thumbnail(source: Image.Image, size: int) -> Image.Image:
    """Square thumbnail on a transparent or sampled background, preserving aspect ratio."""
    has_alpha = source.mode in ("RGBA", "LA") or (source.mode == "P" and "transparency" in source.info)
    if has_alpha:
        rgba = source.convert("RGBA")
        bbox = rgba.getchannel("A").getbbox()
        if bbox is not None:
            rgba = rgba.crop(bbox)
        fitted = _fit_rgba(rgba, (size, size))
        canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        canvas.alpha_composite(fitted, ((size - fitted.width) // 2, (size - fitted.height) // 2))
        return canvas

    rgb = source.convert("RGB")
    background = rgb.getpixel((0, 0))
    fitted = rgb.resize(_fit_size(rgb.size, (size, size)), Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", (size, size), background)
    canvas.paste(fitted, ((size - fitted.width) // 2, (size - fitted.height) // 2))
    return canvas


def _fit_size(source: tuple[int, int], box: tuple[int, int]) -> tuple[int, int]:
    scale = min(box[0] / source[0], box[1] / source[1])
    width = max(1, round(source[0] * scale))
    height = max(1, round(source[1] * scale))
    return (min(width, box[0]), min(height, box[1]))


def _fit_rgba(image: Image.Image, box: tuple[int, int]) -> Image.Image:
    return image.resize(_fit_size(image.size, box), Image.Resampling.LANCZOS)


def placeholder_icon(size: tuple[int, int]) -> Image.Image:
    """Neutral grey test glyph on a transparent background for the mock provider."""
    width, height = size
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle(
        [0.14 * width, 0.12 * height, 0.86 * width, 0.88 * height],
        radius=max(2, int(0.10 * width)),
        fill=(72, 72, 72, 255),
    )
    draw.ellipse([0.30 * width, 0.28 * height, 0.70 * width, 0.68 * height], fill=(196, 196, 196, 255))
    draw.polygon(
        [(0.42 * width, 0.74 * height), (0.58 * width, 0.74 * height), (0.50 * width, 0.82 * height)],
        fill=(140, 140, 140, 255),
    )
    return image
