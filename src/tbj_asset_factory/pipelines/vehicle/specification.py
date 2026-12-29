"""Vehicle pipeline, specification stage.

Checks a vehicle spec against the resolved style (geometry profile and budgets) and builds the
category-independent asset record. Geometry, rendering and export come in later milestones.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import Field, ValidationError, model_validator

from tbj_asset_factory.contracts.common import AssetRecord, ProductionPolicy, StrictModel, StyleRef
from tbj_asset_factory.contracts.vehicle import VehicleSpec
from tbj_asset_factory.core.style_resolver import ResolvedStyle

CATEGORY = "vehicle"
PIPELINE = "vehicle"


class TriangleBudget(StrictModel):
    min: int = Field(ge=1)
    target: int = Field(ge=1)
    max: int = Field(ge=1)

    @model_validator(mode="after")
    def _ordered(self) -> TriangleBudget:
        if not self.min <= self.target <= self.max:
            raise ValueError("triangle budget must satisfy min <= target <= max")
        return self


class WheelProfile(StrictModel):
    count: int = Field(default=4, ge=2, le=16)
    radial_segments: int = Field(default=8, ge=3, le=64)
    separate_meshes: bool = True


class GeometryProfile(StrictModel):
    triangle_budget: TriangleBudget
    wheels: WheelProfile = Field(default_factory=WheelProfile)
    flat_shading: bool = True
    # Modelling proportions, not researched facts. Confirm before relying on them for a real vehicle.
    wheel_radius_fraction_of_height: float = Field(gt=0, lt=1)
    wheel_width_fraction_of_radius: float = Field(gt=0, le=1)


def _profiles(style: ResolvedStyle) -> Mapping[str, Any]:
    geometry = style.sections.get("geometry")
    profiles = geometry.get("profiles") if isinstance(geometry, dict) else None
    return profiles if isinstance(profiles, dict) else {}


def load_profile(style: ResolvedStyle, profile_id: str) -> GeometryProfile:
    """Validated geometry profile. Raises KeyError if absent, ValidationError if malformed."""
    return GeometryProfile.model_validate(_profiles(style)[profile_id])


def check_style_profiles(style: ResolvedStyle) -> list[str]:
    """Every geometry profile in the resolved style must be well formed."""
    problems = []
    for profile_id in _profiles(style):
        try:
            load_profile(style, profile_id)
        except ValidationError as exc:
            problems.append(f"geometry profile '{profile_id}' is invalid: {exc.errors()[0]['msg']}")
    return problems


def check_against_style(spec: VehicleSpec, style: ResolvedStyle) -> list[str]:
    profiles = _profiles(style)
    if spec.geometry_profile not in profiles:
        known = ", ".join(sorted(profiles)) or "none"
        return [f"geometry_profile '{spec.geometry_profile}' is not defined in the resolved style (known: {known})"]
    try:
        load_profile(style, spec.geometry_profile)
    except ValidationError as exc:
        return [f"geometry profile '{spec.geometry_profile}' is invalid: {exc.errors()[0]['msg']}"]
    return []


def describe(spec: VehicleSpec, style: ResolvedStyle) -> list[str]:
    profile = load_profile(style, spec.geometry_profile)
    budget = profile.triangle_budget
    lines = [
        f"geometry profile {spec.geometry_profile}: {budget.min}-{budget.max} triangles (target {budget.target})",
    ]
    unknown = spec.unknown_dimensions()
    if unknown:
        lines.append(f"unknown dimensions (kept null): {', '.join(unknown)}")
    if spec.unresolved_questions:
        lines.append(f"unresolved questions: {len(spec.unresolved_questions)}")
    return lines


def to_asset_record(spec: VehicleSpec, project: str | None, style: ResolvedStyle) -> AssetRecord:
    name = " ".join(part for part in (spec.manufacturer, spec.model, spec.generation) if part)
    return AssetRecord(
        asset_id=spec.asset_id,
        name=name,
        category=CATEGORY,
        subcategory=spec.body_type.value,
        project=project,
        style=StyleRef(profile=style.style_id, version=style.version),
        production=ProductionPolicy(pipeline=PIPELINE),
        deliverables=list(spec.export_targets),
        metadata={
            "manufacturer": spec.manufacturer,
            "model": spec.model,
            "generation": spec.generation,
            "geometry_profile": spec.geometry_profile,
        },
        provenance=list(spec.sources),
    )
