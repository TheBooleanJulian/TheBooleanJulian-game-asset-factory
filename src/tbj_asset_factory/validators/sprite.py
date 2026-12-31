"""Deterministic 2D checks: canvas size, alpha/background rules, padding and blank/flat detection."""

from __future__ import annotations

from PIL import Image, ImageStat

from tbj_asset_factory.contracts.review import ReviewFinding
from tbj_asset_factory.pipelines.sprite.specification import SpriteProfile

COMPONENT = "sprite"
BLANK_STDDEV = 4.0
PADDING_TOLERANCE_PX = 1


def check_sprite(image: Image.Image, profile: SpriteProfile) -> list[ReviewFinding]:
    findings: list[ReviewFinding] = []

    if image.size != profile.canvas:
        findings.append(
            ReviewFinding(
                severity="error",
                component=COMPONENT,
                issue=f"image is {image.size[0]}x{image.size[1]}, expected {profile.width}x{profile.height}",
                suggested_correction="re-run the compose stage on the profile canvas",
            )
        )
        return findings

    expected_mode = "RGBA" if profile.transparent else "RGB"
    if image.mode != expected_mode:
        findings.append(
            ReviewFinding(
                severity="error",
                component=COMPONENT,
                issue=f"image mode is {image.mode}, expected {expected_mode} for a "
                f"{'transparent' if profile.transparent else 'opaque'} profile",
                suggested_correction="convert the image in the compose stage",
            )
        )

    if profile.transparent and image.mode == "RGBA":
        alpha = image.getchannel("A")
        bbox = alpha.getbbox()
        if bbox is None:
            findings.append(
                ReviewFinding(
                    severity="error",
                    component=COMPONENT,
                    issue="sprite is fully transparent (blank)",
                    suggested_correction="check the source image and the image provider",
                )
            )
        else:
            corners = [
                alpha.getpixel((0, 0)),
                alpha.getpixel((profile.width - 1, 0)),
                alpha.getpixel((0, profile.height - 1)),
                alpha.getpixel((profile.width - 1, profile.height - 1)),
            ]
            if any(value != 0 for value in corners):
                findings.append(
                    ReviewFinding(
                        severity="error",
                        component=COMPONENT,
                        issue="background is not transparent at the canvas corners",
                        evidence=f"corner alpha values {corners}",
                        suggested_correction="compose on a fully transparent canvas",
                    )
                )
            left, top, right, bottom = profile.content_rect
            if (
                bbox[0] < left - PADDING_TOLERANCE_PX
                or bbox[1] < top - PADDING_TOLERANCE_PX
                or bbox[2] > right + PADDING_TOLERANCE_PX
                or bbox[3] > bottom + PADDING_TOLERANCE_PX
            ):
                findings.append(
                    ReviewFinding(
                        severity="error",
                        component=COMPONENT,
                        issue=f"content {bbox} leaves the padded area {(left, top, right, bottom)}",
                        suggested_correction="fit the content inside the profile's padding",
                    )
                )
    elif not profile.transparent:
        if "A" in image.getbands():
            findings.append(
                ReviewFinding(
                    severity="error",
                    component=COMPONENT,
                    issue="opaque profile image has an alpha channel",
                    suggested_correction="export the texture as RGB",
                )
            )

    spread_source = image
    if image.mode == "RGBA":
        flat = Image.new("RGBA", image.size, (128, 128, 128, 255))
        flat.alpha_composite(image)
        spread_source = flat.convert("RGB")
    spread = ImageStat.Stat(spread_source.convert("L")).stddev[0]
    if spread < BLANK_STDDEV:
        findings.append(
            ReviewFinding(
                severity="error",
                component=COMPONENT,
                issue="image looks blank or flat",
                evidence=f"greyscale standard deviation {spread:.1f}",
                suggested_correction="check the source image and the image provider",
            )
        )
    return findings
