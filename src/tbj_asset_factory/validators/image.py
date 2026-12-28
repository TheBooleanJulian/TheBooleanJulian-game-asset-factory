"""Deterministic image checks for reference views and sheets."""

from __future__ import annotations

from collections.abc import Mapping

from PIL import Image, ImageStat

from tbj_asset_factory.contracts.review import ReviewFinding
from tbj_asset_factory.processors.image import fingerprint

# Greyscale standard deviation below this means the image is effectively a flat colour.
BLANK_STDDEV = 4.0


def check_views(views: Mapping[str, Image.Image], box: tuple[int, int]) -> list[ReviewFinding]:
    findings: list[ReviewFinding] = []

    for name, image in views.items():
        if image.size != box:
            findings.append(
                ReviewFinding(
                    severity="error",
                    component=name,
                    issue=f"view is {image.size[0]}x{image.size[1]}, expected {box[0]}x{box[1]}",
                    suggested_correction="re-normalise the view to the fixed view box",
                )
            )
        spread = ImageStat.Stat(image.convert("L")).stddev[0]
        if spread < BLANK_STDDEV:
            findings.append(
                ReviewFinding(
                    severity="error",
                    component=name,
                    issue="view looks blank or flat",
                    evidence=f"greyscale standard deviation {spread:.1f}",
                    suggested_correction="re-render this view",
                )
            )

    first_seen: dict[str, str] = {}
    for name, image in views.items():
        digest = fingerprint(image)
        if digest in first_seen:
            findings.append(
                ReviewFinding(
                    severity="error",
                    component=name,
                    issue=f"view is identical to {first_seen[digest]}",
                    suggested_correction="re-render this view; each orthographic view must show a different projection",
                )
            )
        else:
            first_seen[digest] = name

    return findings


def check_sheet(sheet: Image.Image, canvas: tuple[int, int]) -> list[ReviewFinding]:
    if sheet.size != canvas:
        return [
            ReviewFinding(
                severity="error",
                component="reference_sheet",
                issue=f"sheet is {sheet.size[0]}x{sheet.size[1]}, expected {canvas[0]}x{canvas[1]}",
                suggested_correction="re-compose the sheet on the fixed canvas",
            )
        ]
    return []
