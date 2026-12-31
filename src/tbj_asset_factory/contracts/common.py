"""Contracts shared by every asset category."""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from tbj_asset_factory.core.ids import ASSET_ID_PATTERN, SEMVER_PATTERN, SLUG_PATTERN, category_of


class StrictModel(BaseModel):
    """Base for every contract. Unknown keys are errors so typos are caught early."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Confidence(StrEnum):
    high = "high"
    medium = "medium"
    low = "low"
    unknown = "unknown"


class AssetStatus(StrEnum):
    queued = "queued"
    researching = "researching"
    specifying = "specifying"
    generating = "generating"
    validating = "validating"
    awaiting_approval = "awaiting_approval"
    approved = "approved"
    publishing = "publishing"
    published = "published"
    revision_required = "revision_required"
    failed = "failed"
    cancelled = "cancelled"


class Autonomy(StrEnum):
    assisted = "assisted"
    supervised = "supervised"
    autonomous = "autonomous"


class Priority(StrEnum):
    low = "low"
    normal = "normal"
    high = "high"


class Deliverable(StrEnum):
    reference_sheet = "reference_sheet"
    image = "image"
    blend = "blend"
    glb = "glb"
    thumbnail = "thumbnail"
    specification = "specification"
    manifest = "manifest"
    qa_report = "qa_report"


class SourceKind(StrEnum):
    official = "official"
    catalogue = "catalogue"
    user_provided = "user_provided"
    web = "web"
    # AI-generated imagery: exploration only, never a factual reference.
    generated = "generated"


class SourceReference(StrictModel):
    source_id: str = Field(pattern=SLUG_PATTERN, max_length=64)
    kind: SourceKind
    url: str | None = Field(default=None, pattern=r"^https?://\S+$", max_length=2048)
    retrieved_on: date | None = None
    licence: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=1000)


class StyleRef(StrictModel):
    profile: str = Field(pattern=SLUG_PATTERN)
    version: str = Field(pattern=SEMVER_PATTERN)


class ProductionPolicy(StrictModel):
    pipeline: str = Field(pattern=SLUG_PATTERN)
    priority: Priority = Priority.normal
    autonomy: Autonomy = Autonomy.assisted


class AssetRecord(StrictModel):
    """The category-independent record of an asset. Every category produces one."""

    asset_id: str = Field(pattern=ASSET_ID_PATTERN, max_length=128)
    name: str = Field(min_length=1, max_length=120)
    category: str = Field(pattern=SLUG_PATTERN, max_length=64)
    subcategory: str | None = Field(default=None, pattern=SLUG_PATTERN, max_length=64)
    project: str | None = Field(default=None, pattern=SLUG_PATTERN, max_length=64)
    status: AssetStatus = AssetStatus.queued
    style: StyleRef
    production: ProductionPolicy
    deliverables: list[Deliverable] = Field(min_length=1)
    metadata: dict[str, Any] = Field(default_factory=dict)
    provenance: list[SourceReference] = Field(default_factory=list)

    @field_validator("deliverables")
    @classmethod
    def _unique_deliverables(cls, value: list[Deliverable]) -> list[Deliverable]:
        if len(set(value)) != len(value):
            raise ValueError("deliverables must be unique")
        return value

    @model_validator(mode="after")
    def _category_matches_id(self) -> AssetRecord:
        if category_of(self.asset_id) != self.category:
            raise ValueError(f"category '{self.category}' does not match asset_id prefix '{category_of(self.asset_id)}'")
        return self
