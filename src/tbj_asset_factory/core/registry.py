"""Asset registry: validates a submission, resolves its style and records an immutable version."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from tbj_asset_factory.config import Settings
from tbj_asset_factory.contracts.common import AssetRecord
from tbj_asset_factory.contracts.sprite import SpriteSpec
from tbj_asset_factory.contracts.vehicle import VehicleSpec
from tbj_asset_factory.core import vehicle_jobs
from tbj_asset_factory.core.exporting import CollectedExport, ExportInput
from tbj_asset_factory.core.ids import category_of
from tbj_asset_factory.core.jobs import JobContext, JobPlan
from tbj_asset_factory.core.style_resolver import ResolvedStyle
from tbj_asset_factory.core.styles import global_style_hash, load_global_style, resolve_for
from tbj_asset_factory.pipelines.sprite import export as sprite_export
from tbj_asset_factory.pipelines.sprite import jobs as sprite_jobs
from tbj_asset_factory.pipelines.sprite import specification as sprite
from tbj_asset_factory.pipelines.vehicle import export as vehicle_export
from tbj_asset_factory.pipelines.vehicle import reference as vehicle_reference
from tbj_asset_factory.pipelines.vehicle import specification as vehicle
from tbj_asset_factory.storage.repository import AssetRepository, RegistrationResult, VersionSubmission


class RegistryError(ValueError):
    """The submission cannot be registered."""


class UnknownCategoryError(RegistryError):
    """No pipeline is registered for the asset's category."""


class SpecValidationError(RegistryError):
    def __init__(self, problems: list[str]) -> None:
        self.problems = list(problems)
        super().__init__("; ".join(self.problems))


@dataclass(frozen=True)
class CategoryBinding:
    """What the orchestration core needs from a category. Adding a category means adding one of these."""

    pipeline: str
    spec_model: type[BaseModel]
    check: Callable[[Any, ResolvedStyle], list[str]]
    check_style: Callable[[ResolvedStyle], list[str]]
    to_record: Callable[[Any, str | None, ResolvedStyle], AssetRecord]
    describe: Callable[[Any, ResolvedStyle], list[str]]
    plan_job: Callable[[JobContext], JobPlan] | None = None
    collect_export: Callable[[ExportInput], CollectedExport] | None = None


def _vehicle_style_checks(style: ResolvedStyle) -> list[str]:
    return [*vehicle.check_style_profiles(style), *vehicle_reference.check_layout(style)]


BINDINGS: dict[str, CategoryBinding] = {
    vehicle.CATEGORY: CategoryBinding(
        pipeline=vehicle.PIPELINE,
        spec_model=VehicleSpec,
        check=vehicle.check_against_style,
        check_style=_vehicle_style_checks,
        to_record=vehicle.to_asset_record,
        describe=vehicle.describe,
        plan_job=vehicle_jobs.plan_vehicle_job,
        collect_export=vehicle_export.collect_export,
    ),
    sprite.CATEGORY: CategoryBinding(
        pipeline=sprite.PIPELINE,
        spec_model=SpriteSpec,
        check=sprite.check_against_style,
        check_style=sprite.check_style_profiles,
        to_record=sprite.to_asset_record,
        describe=sprite.describe,
        plan_job=sprite_jobs.plan_sprite_job,
        collect_export=sprite_export.collect_export,
    ),
}


@dataclass(frozen=True)
class ValidatedAsset:
    category: str
    spec: BaseModel
    style: ResolvedStyle
    record: AssetRecord
    pipeline_version: str
    notes: tuple[str, ...]


def validate_submission(settings: Settings, data: Mapping[str, Any], project: str | None = None) -> ValidatedAsset:
    asset_id = data.get("asset_id")
    if not isinstance(asset_id, str):
        raise SpecValidationError(["asset_id is required"])

    category = category_of(asset_id)
    binding = BINDINGS.get(category)
    if binding is None:
        raise UnknownCategoryError(f"no pipeline is registered for category '{category}' (asset_id {asset_id})")

    spec = binding.spec_model.model_validate(dict(data))
    style = resolve_for(settings, category, project)

    problems = binding.check(spec, style)
    if problems:
        raise SpecValidationError(problems)

    return ValidatedAsset(
        category=category,
        spec=spec,
        style=style,
        record=binding.to_record(spec, project, style),
        pipeline_version=settings.pipeline_version(binding.pipeline),
        notes=tuple(binding.describe(spec, style)),
    )


def register_submission(
    settings: Settings,
    repository: AssetRepository,
    data: Mapping[str, Any],
    project: str | None = None,
) -> RegistrationResult:
    validated = validate_submission(settings, data, project)
    submission = VersionSubmission(
        record=validated.record,
        spec_json=validated.spec.model_dump(mode="json"),
        pipeline_version=validated.pipeline_version,
        style_content_hash=global_style_hash(load_global_style(settings)),
        resolved_style_hash=validated.style.content_hash,
    )
    return repository.register_asset(submission)


__all__ = [
    "BINDINGS",
    "RegistryError",
    "SpecValidationError",
    "UnknownCategoryError",
    "register_submission",
    "validate_submission",
]
