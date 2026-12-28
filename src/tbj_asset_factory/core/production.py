"""Production steps for one vehicle submission: register, research, reference, record outputs.

Used by the CLI and by batches. Business errors propagate as exceptions; batches decide what to do with them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from tbj_asset_factory.blender.runner import BlenderRunner
from tbj_asset_factory.config import Settings
from tbj_asset_factory.contracts.vehicle import VehicleSpec
from tbj_asset_factory.core.registry import ValidatedAsset, register_submission, validate_submission
from tbj_asset_factory.pipelines.vehicle.geometry import generate_geometry
from tbj_asset_factory.pipelines.vehicle.reference import generate_reference, load_layout
from tbj_asset_factory.pipelines.vehicle.specification import load_profile
from tbj_asset_factory.pipelines.vehicle.research import run_research
from tbj_asset_factory.providers.registry import ProviderSet
from tbj_asset_factory.storage.repository import ArtifactRecord, AssetRepository


class ProductionError(RuntimeError):
    """The stored asset cannot be produced as requested."""


@dataclass(frozen=True)
class ItemResult:
    status: str  # generated | cached | review_failed | failed
    spec: str
    asset_id: str | None = None
    version: int | None = None
    files: int = 0
    message: str = ""
    elapsed_seconds: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "spec": self.spec,
            "asset_id": self.asset_id,
            "version": self.version,
            "files": self.files,
            "message": self.message,
            "elapsed_seconds": self.elapsed_seconds,
        }


def produce_submission(
    settings: Settings,
    repository: AssetRepository,
    providers: ProviderSet,
    data: dict[str, Any],
    project: str | None,
) -> tuple[str, int, str, int]:
    """Register the specification (idempotent) and produce its reference outputs.

    Returns (asset_id, version_number, status, file_count), where status is
    'generated', 'cached' or 'review_failed'.
    """
    registration = register_submission(settings, repository, data, project)
    validated = validate_submission(settings, data, project)
    return _produce(settings, repository, providers, validated, registration.version_number)


def produce_latest_reference(
    settings: Settings,
    repository: AssetRepository,
    providers: ProviderSet,
    asset_id: str,
) -> tuple[str, int, str, int]:
    """Produce references for the latest stored version, refusing if the style has changed since it was registered."""
    stored = repository.latest_version(asset_id)
    if stored is None:
        raise ProductionError(f"no asset named '{asset_id}' (or it has no versions)")
    validated = validate_submission(settings, stored.spec, stored.project)
    if validated.style.content_hash != stored.resolved_style_hash:
        raise ProductionError(
            f"the style or layout has changed since {asset_id} v{stored.version_number} was registered; "
            "register the specification again to create a new version"
        )
    return _produce(settings, repository, providers, validated, stored.version_number)


def _produce(
    settings: Settings,
    repository: AssetRepository,
    providers: ProviderSet,
    validated: ValidatedAsset,
    version_number: int,
) -> tuple[str, int, str, int]:
    spec = validated.spec
    if not isinstance(spec, VehicleSpec):
        raise ProductionError("only vehicle specifications have a reference pipeline so far")

    research = run_research(providers.research, spec, providers.retry)
    outcome = generate_reference(
        output_root=settings.output_dir,
        asset_id=spec.asset_id,
        version_number=version_number,
        spec=spec,
        research=research,
        style=validated.style,
        layout=load_layout(validated.style),
        pipeline_version=validated.pipeline_version,
        image_provider=providers.image,
        retry=providers.retry,
    )
    repository.record_artifacts(
        spec.asset_id,
        version_number,
        [
            ArtifactRecord(kind=item.kind, relative_path=item.relative_path, sha256=item.sha256, size_bytes=item.size_bytes)
            for item in outcome.files
        ],
    )
    status = outcome.status if outcome.review_status == "pass" else "review_failed"
    return spec.asset_id, version_number, status, len(outcome.files)


def produce_geometry(
    settings: Settings,
    repository: AssetRepository,
    runner: BlenderRunner,
    asset_id: str,
) -> tuple[int, str, int]:
    """Build, export and check the model for the latest version, and record its outputs.

    Returns (version_number, status, file_count) where status is 'generated', 'cached' or 'review_failed'.
    """
    stored = repository.latest_version(asset_id)
    if stored is None:
        raise ProductionError(f"no asset named '{asset_id}' (or it has no versions)")
    validated = validate_submission(settings, stored.spec, stored.project)
    if validated.style.content_hash != stored.resolved_style_hash:
        raise ProductionError(
            f"the style or layout has changed since {asset_id} v{stored.version_number} was registered; "
            "register the specification again to create a new version"
        )
    spec = validated.spec
    if not isinstance(spec, VehicleSpec):
        raise ProductionError("only vehicle specifications have a geometry pipeline so far")

    layout = load_layout(validated.style)
    outcome = generate_geometry(
        runner=runner,
        output_root=settings.output_dir,
        asset_id=spec.asset_id,
        version_number=stored.version_number,
        spec=spec,
        profile=load_profile(validated.style, spec.geometry_profile),
        pipeline_version=validated.pipeline_version,
        box=layout.view_box,
        background=[channel / 255 for channel in layout.background_rgb],
        views=[view.value for view in layout.view_order],
    )
    repository.record_artifacts(
        spec.asset_id,
        stored.version_number,
        [
            ArtifactRecord(kind=item.kind, relative_path=item.relative_path, sha256=item.sha256, size_bytes=item.size_bytes)
            for item in outcome.files
        ],
    )
    status = outcome.status if outcome.review_status == "pass" else "review_failed"
    return stored.version_number, status, len(outcome.files)
