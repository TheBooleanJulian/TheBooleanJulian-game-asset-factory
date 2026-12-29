"""Image adapter that serves the views rendered from the Blender model.

It does not call a service. The geometry stage writes one PNG per view; this adapter returns those files through the
same ImageProvider interface the reference stage already uses, so the rest of the pipeline does not change.
"""

from __future__ import annotations

from pathlib import Path

from tbj_asset_factory.providers.base import ImageRequest, ImageResult, ProviderError


class RenderedViewProvider:
    name = "blender-render"

    def __init__(self, renders_dir: Path, blender_version: str) -> None:
        self.renders_dir = renders_dir
        self.model = f"blender-{blender_version}"

    def generate(self, request: ImageRequest) -> ImageResult:
        path = self.renders_dir / f"{request.view}.png"
        if not path.is_file():
            raise ProviderError(
                f"no render for view '{request.view}' in {self.renders_dir}; run 'geometry build' first",
                provider=self.name,
                retryable=False,
            )
        return ImageResult(png=path.read_bytes(), provider=self.name, model=self.model)
