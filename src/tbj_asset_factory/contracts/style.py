"""Style contracts: the global Style DNA and the layers that sit on top of it."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import Field, model_validator

from tbj_asset_factory.contracts.common import StrictModel
from tbj_asset_factory.core.ids import LAYER_NAME_PATTERN, SEMVER_PATTERN, SLUG_PATTERN

# Top-level keys of the global style file that are metadata rather than visual sections.
META_KEYS = frozenset({"style_id", "version", "override_policy"})


class VisualIdentity(StrictModel):
    realism: str = Field(min_length=1)
    geometry: str = Field(min_length=1)
    visual_noise: str = Field(min_length=1)
    proportions: str = Field(min_length=1)
    detailing: str = Field(min_length=1)


class Shading(StrictModel):
    default: str = Field(min_length=1)
    allow_smooth_surfaces: bool
    exaggerated_facets: bool


class Colour(StrictModel):
    saturation: str = Field(min_length=1)
    contrast: str = Field(min_length=1)


class Lighting(StrictModel):
    model: str = Field(min_length=1)
    default_environment: str = Field(min_length=1)
    shadows: str = Field(min_length=1)


class Presentation(StrictModel):
    background: str = Field(min_length=1)
    camera_consistency: str = Field(min_length=1)
    asset_centering: bool


class Quality(StrictModel):
    no_unnecessary_geometry: bool
    preserve_silhouette: bool
    consistent_scale: bool


class OverridePolicy(StrictModel):
    overridable_sections: list[str] = Field(default_factory=list)


class GlobalStyle(StrictModel):
    style_id: str = Field(pattern=SLUG_PATTERN, max_length=64)
    version: str = Field(pattern=SEMVER_PATTERN)
    override_policy: OverridePolicy = Field(default_factory=OverridePolicy)
    visual_identity: VisualIdentity
    shading: Shading
    colour: Colour
    lighting: Lighting
    presentation: Presentation
    quality: Quality

    @model_validator(mode="after")
    def _overridable_are_not_locked(self) -> GlobalStyle:
        locked = locked_sections()
        for section in self.override_policy.overridable_sections:
            if section in locked:
                raise ValueError(f"'{section}' is a global section and cannot also be listed as overridable")
        return self


def locked_sections() -> frozenset[str]:
    """Sections that belong to the global visual identity and cannot be overridden."""
    return frozenset(GlobalStyle.model_fields) - META_KEYS


class LayerKind(StrEnum):
    dimension = "dimension"
    category = "category"
    project = "project"


# Precedence, lowest first: later layers refine earlier ones.
PRECEDENCE: tuple[LayerKind, ...] = (LayerKind.dimension, LayerKind.category, LayerKind.project)


class LayerDocument(StrictModel):
    layer: LayerKind
    name: str = Field(pattern=LAYER_NAME_PATTERN, max_length=64)
    display_name: str | None = Field(default=None, max_length=120)
    dimension: str | None = Field(default=None, pattern=LAYER_NAME_PATTERN, max_length=32)
    sections: dict[str, dict[str, Any]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _dimension_only_for_categories(self) -> LayerDocument:
        if self.layer is LayerKind.category and self.dimension is None:
            raise ValueError("a category layer must declare its dimension, for example dimension: \"3d\"")
        if self.layer is not LayerKind.category and self.dimension is not None:
            raise ValueError("only category layers declare a dimension")
        return self
