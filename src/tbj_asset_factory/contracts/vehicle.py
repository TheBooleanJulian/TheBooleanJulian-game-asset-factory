"""Vehicle specification contract: the input to the vehicle pipeline."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import Field, model_validator

from tbj_asset_factory.contracts.common import Deliverable, SourceKind, SourceReference, StrictModel
from tbj_asset_factory.core.ids import ASSET_ID_PATTERN, PROFILE_ID_PATTERN, slugify


class BodyType(StrEnum):
    hatchback = "hatchback"
    sedan = "sedan"
    mpv = "mpv"
    suv = "suv"
    estate = "estate"
    coupe = "coupe"
    convertible = "convertible"
    pickup = "pickup"
    van = "van"
    other = "other"


class ReferenceView(StrEnum):
    front_ortho = "front_ortho"
    rear_ortho = "rear_ortho"
    left_ortho = "left_ortho"
    right_ortho = "right_ortho"
    top_ortho = "top_ortho"
    perspective = "perspective"


class MaterialSlot(StrEnum):
    body_paint = "body_paint"
    glass = "glass"
    rubber = "rubber"
    headlight = "headlight"
    taillight = "taillight"
    chrome_trim = "chrome_trim"
    interior = "interior"


REQUIRED_REFERENCE_VIEWS = frozenset(ReferenceView)
REQUIRED_MATERIAL_SLOTS = frozenset({MaterialSlot.body_paint, MaterialSlot.glass, MaterialSlot.rubber})
DIMENSION_FIELDS = ("length", "width", "height", "wheelbase", "track_width")


class YearRange(StrictModel):
    start: int = Field(ge=1886, le=2100)
    end: int | None = Field(default=None, ge=1886, le=2100)

    @model_validator(mode="after")
    def _ordered(self) -> YearRange:
        if self.end is not None and self.end < self.start:
            raise ValueError("year_range.end is before start")
        return self


class Measurement(StrictModel):
    """One researched value in metres. A null value must be marked unknown; it is never invented."""

    value: float | None = Field(default=None, gt=0)
    confidence: Literal["high", "medium", "low", "unknown"] = "unknown"
    source_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _provenance_required(self) -> Measurement:
        if self.value is None:
            if self.confidence != "unknown":
                raise ValueError("a null measurement must have confidence 'unknown'")
        else:
            if self.confidence == "unknown":
                raise ValueError("a known measurement needs a confidence rating")
            if not self.source_ids:
                raise ValueError("a known measurement needs at least one source_id")
        return self


class VehicleDimensions(StrictModel):
    length: Measurement
    width: Measurement
    height: Measurement
    wheelbase: Measurement
    track_width: Measurement

    @model_validator(mode="after")
    def _plausible(self) -> VehicleDimensions:
        if self.length.value is not None and self.wheelbase.value is not None:
            if self.wheelbase.value >= self.length.value:
                raise ValueError("wheelbase must be shorter than length")
        if self.width.value is not None and self.track_width.value is not None:
            if self.track_width.value > self.width.value:
                raise ValueError("track_width must not exceed width")
        return self


class SymmetryRule(StrictModel):
    axis: Literal["X"] = "X"
    required: bool = True
    exceptions: list[str] = Field(default_factory=list)


class WheelConfiguration(StrictModel):
    count: int = Field(default=4, ge=2, le=16)
    drive: Literal["FWD", "RWD", "AWD", "4WD", "unknown"] = "unknown"


class GameScale(StrictModel):
    units: Literal["metres"] = "metres"
    up_axis: Literal["Y"] = "Y"
    forward_axis: Literal["-Z"] = "-Z"


class VehicleSpec(StrictModel):
    schema_version: Literal["1.0"] = "1.0"
    asset_id: str = Field(pattern=ASSET_ID_PATTERN, max_length=128)
    manufacturer: str = Field(min_length=1, max_length=80)
    model: str = Field(min_length=1, max_length=80)
    generation: str | None = Field(default=None, min_length=1, max_length=40)
    year_range: YearRange | None = None
    body_type: BodyType
    sources: list[SourceReference] = Field(min_length=1)
    dimensions_m: VehicleDimensions
    geometry_profile: str = Field(default="vehicle-default", pattern=PROFILE_ID_PATTERN, max_length=64)
    symmetry: SymmetryRule = Field(default_factory=SymmetryRule)
    wheels: WheelConfiguration = Field(default_factory=WheelConfiguration)
    reference_views: list[ReferenceView] = Field(default_factory=lambda: list(ReferenceView))
    material_slots: list[MaterialSlot] = Field(min_length=1)
    game_scale: GameScale = Field(default_factory=GameScale)
    export_targets: list[Deliverable] = Field(min_length=1)
    notes: list[str] = Field(default_factory=list)
    unresolved_questions: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _consistent(self) -> VehicleSpec:
        parts = [self.manufacturer, self.model] + ([self.generation] if self.generation else [])
        expected = "_".join(["vehicle", *(slugify(part) for part in parts)])
        if self.asset_id != expected:
            raise ValueError(f"asset_id should be '{expected}' for this manufacturer, model and generation")

        if len(set(self.reference_views)) != len(self.reference_views) or set(self.reference_views) != REQUIRED_REFERENCE_VIEWS:
            raise ValueError("reference_views must list each of the six required views exactly once")

        if len(set(self.material_slots)) != len(self.material_slots):
            raise ValueError("material_slots must be unique")
        missing = REQUIRED_MATERIAL_SLOTS - set(self.material_slots)
        if missing:
            names = ", ".join(sorted(slot.value for slot in missing))
            raise ValueError(f"material_slots is missing required slot(s): {names}")

        if len(set(self.export_targets)) != len(self.export_targets):
            raise ValueError("export_targets must be unique")

        by_id: dict[str, SourceReference] = {}
        for source in self.sources:
            if source.source_id in by_id:
                raise ValueError(f"duplicate source_id '{source.source_id}'")
            by_id[source.source_id] = source

        for name in DIMENSION_FIELDS:
            for source_id in getattr(self.dimensions_m, name).source_ids:
                source = by_id.get(source_id)
                if source is None:
                    raise ValueError(f"{name} cites unknown source '{source_id}'")
                if source.kind is SourceKind.generated:
                    raise ValueError(
                        f"{name} cites generated source '{source_id}'; generated images are not factual references"
                    )
        return self

    def unknown_dimensions(self) -> list[str]:
        """Dimension names left null, so reviewers can see what still needs research."""
        return [name for name in DIMENSION_FIELDS if getattr(self.dimensions_m, name).value is None]
