from PIL import Image, ImageDraw

from tbj_asset_factory.pipelines.sprite.specification import SpriteProfile
from tbj_asset_factory.processors.sprite import compose_sprite, make_thumbnail, remove_border_background
from tbj_asset_factory.validators.sprite import check_sprite


def _profile(**overrides) -> SpriteProfile:
    data = {"width": 256, "height": 256, "background": "transparent", "padding_percent": 12}
    data.update(overrides)
    return SpriteProfile.model_validate(data)


def _source(size=(128, 128)) -> Image.Image:
    image = Image.new("RGBA", size, (200, 200, 200, 255))
    draw = ImageDraw.Draw(image)
    draw.rectangle([24, 24, 104, 104], fill=(30, 60, 120, 255))
    draw.ellipse([44, 44, 84, 84], fill=(210, 210, 210, 255))
    return image


def _issues(image: Image.Image, profile: SpriteProfile) -> list[str]:
    return [finding.issue for finding in check_sprite(image, profile)]


def test_transparent_compose_fits_padding_and_passes_review() -> None:
    profile = _profile()
    result = compose_sprite(_source(), profile)

    assert result.size == (256, 256)
    assert result.mode == "RGBA"
    assert [result.getpixel(point)[3] for point in ((0, 0), (255, 0), (0, 255), (255, 255))] == [0, 0, 0, 0]
    bbox = result.getchannel("A").getbbox()
    assert bbox is not None
    assert bbox[0] >= profile.content_rect[0] - 1
    assert bbox[1] >= profile.content_rect[1] - 1
    assert bbox[2] <= profile.content_rect[2] + 1
    assert bbox[3] <= profile.content_rect[3] + 1
    assert _issues(result, profile) == []


def test_opaque_compose_is_rgb_on_the_profile_background() -> None:
    profile = _profile(width=128, height=128, background="#808080", padding_percent=0)
    source = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(source)
    draw.rectangle([16, 16, 48, 48], fill=(30, 60, 120, 255))
    result = compose_sprite(source, profile)

    assert result.size == (128, 128)
    assert result.mode == "RGB"
    assert result.getpixel((0, 0)) == (128, 128, 128)
    assert result.getpixel((64, 64)) == (30, 60, 120)
    assert _issues(result, profile) == []


def test_background_removal_clears_border_colour_but_keeps_enclosed_similar_pixels() -> None:
    render = Image.new("RGB", (200, 200), (128, 128, 128))
    draw = ImageDraw.Draw(render)
    draw.rectangle([40, 40, 160, 160], fill=(40, 80, 150))
    draw.rectangle([80, 80, 120, 120], fill=(128, 128, 128))  # same grey as the background, enclosed

    cleared = remove_border_background(render)

    assert cleared.getpixel((5, 5))[3] == 0
    assert cleared.getpixel((60, 60))[3] == 255
    assert cleared.getpixel((100, 100))[3] == 255


def test_derived_render_composes_to_a_transparent_icon() -> None:
    render = Image.new("RGB", (200, 120), (128, 128, 128))
    draw = ImageDraw.Draw(render)
    draw.rectangle([40, 20, 160, 100], fill=(40, 80, 150))
    profile = _profile()
    result = compose_sprite(render, profile, remove_background=True)

    assert result.mode == "RGBA"
    assert result.getpixel((0, 0))[3] == 0
    bbox = result.getchannel("A").getbbox()
    assert bbox is not None and bbox[2] - bbox[0] > 100
    assert _issues(result, profile) == []


def test_validator_reports_wrong_size_blank_corners_and_padding() -> None:
    profile = _profile()
    assert any("expected 256x256" in issue for issue in _issues(Image.new("RGBA", (64, 64), (0, 0, 0, 0)), profile))

    blank = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    assert any("blank" in issue for issue in _issues(blank, profile))

    opaque_corner = _source((256, 256))
    opaque_corner.putpixel((0, 0), (255, 0, 0, 255))
    assert any("corners" in issue for issue in _issues(opaque_corner, profile))

    outside_padding = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    ImageDraw.Draw(outside_padding).rectangle([2, 2, 60, 60], fill=(30, 60, 120, 255))
    assert any("padded area" in issue for issue in _issues(outside_padding, profile))


def test_validator_reports_flat_image_and_wrong_mode_for_opaque_profiles() -> None:
    transparent = _profile()
    flat = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    # A single mid-grey square matches the neutral review backdrop, so the spread check sees a flat image.
    ImageDraw.Draw(flat).rectangle([40, 40, 216, 216], fill=(128, 128, 128, 255))
    assert any("flat" in issue for issue in _issues(flat, transparent))

    opaque = _profile(width=128, height=128, background="#808080", padding_percent=0)
    wrong_mode = Image.new("RGBA", (128, 128), (120, 60, 30, 255))
    ImageDraw.Draw(wrong_mode).rectangle([10, 10, 90, 90], fill=(20, 40, 90, 255))
    assert any("expected RGB" in issue for issue in _issues(wrong_mode, opaque))


def test_thumbnails_preserve_transparency_or_background() -> None:
    transparent = make_thumbnail(_source((64, 32)), 128)
    assert transparent.size == (128, 128) and transparent.mode == "RGBA"
    assert transparent.getpixel((0, 0))[3] == 0

    opaque_source = Image.new("RGB", (100, 50), (128, 128, 128))
    ImageDraw.Draw(opaque_source).rectangle([10, 10, 90, 40], fill=(40, 80, 150))
    opaque = make_thumbnail(opaque_source, 128)
    assert opaque.size == (128, 128) and opaque.mode == "RGB"
    assert opaque.getpixel((0, 0)) == (128, 128, 128)
