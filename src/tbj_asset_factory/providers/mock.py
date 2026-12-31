"""Offline providers for tests and local development.

They produce placeholders and make no factual claims. They never call a network service.
"""

from __future__ import annotations

import io

from PIL import Image, ImageDraw

from tbj_asset_factory.contracts.common import SourceKind, SourceReference
from tbj_asset_factory.contracts.research import ResearchRequest, ResearchResult
from tbj_asset_factory.providers.base import ImageRequest, ImageResult


class MockResearchProvider:
    name = "mock"
    model = "research-fixture-v1"

    def research(self, request: ResearchRequest) -> ResearchResult:
        sources = [
            SourceReference(source_id=f"request_url_{index}", kind=SourceKind.user_provided, url=url)
            for index, url in enumerate(request.reference_urls, start=1)
        ]
        if not sources:
            sources = [
                SourceReference(
                    source_id="request_only",
                    kind=SourceKind.user_provided,
                    note="No reference URLs supplied.",
                )
            ]
        return ResearchResult(
            asset_id=request.asset_id,
            provider=self.name,
            model=self.model,
            sources=sources,
            findings=[],
            unknowns=["mock provider performs no external research"],
            conflicts=[],
        )


class MockImageProvider:
    name = "mock"
    model = "placeholder-v1"

    def generate(self, request: ImageRequest) -> ImageResult:
        if request.transparent or request.view == "sprite":
            from tbj_asset_factory.processors.sprite import placeholder_icon

            image = placeholder_icon((request.width, request.height))
        else:
            image = draw_placeholder(request.view, (request.width, request.height))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return ImageResult(png=buffer.getvalue(), provider=self.name, model=self.model)


def draw_placeholder(view: str, size: tuple[int, int]) -> Image.Image:
    """A simple vehicle-shaped placeholder. Each view has a distinguishing mark so views never match."""
    width, height = size
    image = Image.new("RGB", (width, height), (150, 150, 150))
    draw = ImageDraw.Draw(image)
    line = max(2, width // 90)

    if view == "top_ortho":
        draw.rectangle([0.2 * width, 0.2 * height, 0.8 * width, 0.8 * height], outline=(30, 30, 30), width=line)
        draw.rectangle([0.32 * width, 0.32 * height, 0.68 * width, 0.68 * height], outline=(60, 60, 60), width=line)
    elif view == "perspective":
        draw.polygon(
            [(0.10 * width, 0.72 * height), (0.30 * width, 0.42 * height), (0.90 * width, 0.42 * height), (0.92 * width, 0.72 * height)],
            fill=(40, 40, 40),
        )
    else:
        draw.rectangle([0.08 * width, 0.45 * height, 0.92 * width, 0.72 * height], fill=(40, 40, 40))
        draw.rectangle([0.28 * width, 0.22 * height, 0.72 * width, 0.45 * height], fill=(60, 60, 60))
        radius = 0.09 * height
        for centre_x in (0.22 * width, 0.78 * width):
            draw.ellipse(
                [centre_x - radius, 0.72 * height - radius, centre_x + radius, 0.72 * height + radius],
                fill=(20, 20, 20),
            )

    if view == "front_ortho":
        draw.rectangle([0.45 * width, 0.55 * height, 0.55 * width, 0.65 * height], fill=(230, 230, 230))
    elif view == "rear_ortho":
        draw.rectangle([0.10 * width, 0.50 * height, 0.16 * width, 0.56 * height], fill=(200, 30, 30))
        draw.rectangle([0.84 * width, 0.50 * height, 0.90 * width, 0.56 * height], fill=(200, 30, 30))
    elif view == "left_ortho":
        draw.rectangle([0, 0.30 * height, 0.03 * width, 0.60 * height], fill=(40, 180, 60))
    elif view == "right_ortho":
        draw.rectangle([0.97 * width, 0.30 * height, width, 0.60 * height], fill=(40, 90, 220))

    draw.text((int(0.02 * width), int(0.02 * height)), view.replace("_", " "), fill=(0, 0, 0))
    return image
