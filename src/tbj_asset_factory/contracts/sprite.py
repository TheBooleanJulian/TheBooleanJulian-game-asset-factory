"""Sprite specification contract: the input to the 2D sprite pipeline."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from tbj_asset_factory.contracts.common import Deliverable, SourceReference, StrictModel
from tbj_asset_factory.contracts.vehicle import ReferenceView
from tbj_asset_factory.core.ids import ASSET_ID_PATTERN, PROFILE_ID_PATTERN, is_slug


class DerivedFrom(StrictModel):
    """Take the source picture from an approved 3D asset version instead of an image provider."""

    asset_id: str = Field(pattern=ASSET_ID_PATTERN, max_length=128)
    version: int = Field(ge=1)
    view: ReferenceView = ReferenceView.perspective


class SpriteSpec(StrictModel):
    schema_version: Literal["1.0"] = "1.0"
    asset_id: str = Field(pattern=ASSET_ID_PATTERN, max_length=128)
    name: str = Field(min_length=1, max_length=80)
    profile: str = Field(default="icon", pattern=PROFILE_ID_PATTERN, max_length=64)
    description: str = Field(min_length=1, max_length=500)
    sources: list[SourceReference] = Field(min_length=1)
    derived_from: DerivedFrom | None = None
    tags: list[str] = Field(default_factory=list)
    export_targets: list[Deliverable] = Field(min_length=1)
    notes: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _consistent(self) -> SpriteSpec:
        if not self.asset_id.startswith("sprite_"):
            raise ValueError("a sprite asset_id must start with 'sprite_'")
        if len(set(self.tags)) != len(self.tags):
            raise ValueError("tags must be unique")
        for tag in self.tags:
            if not is_slug(tag):
                raise ValueError(f"tag '{tag}' must be lowercase letters, digits and underscores")
        if len(set(self.export_targets)) != len(self.export_targets):
            raise ValueError("export_targets must be unique")
        if self.derived_from is not None and self.derived_from.asset_id == self.asset_id:
            raise ValueError("derived_from cannot point at the sprite itself")
        return self
