"""Generic job runner shared by every category.

A category binding supplies a JobPlan: an input hash, an ordered stage graph and a finish function that decides
the final state from the stage outputs. This module knows nothing about vehicles, sprites or any category.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel

from tbj_asset_factory.blender.runner import BlenderRunner
from tbj_asset_factory.config import Settings
from tbj_asset_factory.contracts.common import AssetStatus
from tbj_asset_factory.core.dag import Stage, execute_stages
from tbj_asset_factory.core.style_resolver import ResolvedStyle
from tbj_asset_factory.providers.registry import ProviderSet
from tbj_asset_factory.storage.jobs import JobStore
from tbj_asset_factory.storage.repository import AssetRepository


class JobError(RuntimeError):
    """The asset cannot be run as a job."""


@dataclass(frozen=True)
class JobContext:
    settings: Settings
    repository: AssetRepository
    providers: ProviderSet
    runner: BlenderRunner | None
    asset_id: str
    version_number: int
    spec: BaseModel
    style: ResolvedStyle
    pipeline_version: str
    version_dir: Path


@dataclass(frozen=True)
class JobOutcome:
    state: AssetStatus
    message: str


@dataclass(frozen=True)
class JobPlan:
    input_hash: str
    stages: tuple[Stage, ...]
    finish: Callable[[], JobOutcome]


@dataclass(frozen=True)
class JobResult:
    asset_id: str
    version_number: int
    state: str
    message: str
    ran: tuple[str, ...] = ()
    reused: tuple[str, ...] = ()


def run_asset_job(
    settings: Settings,
    repository: AssetRepository,
    providers: ProviderSet,
    asset_id: str,
    runner: BlenderRunner | None = None,
) -> JobResult:
    """Run or resume the job for the asset's latest version, dispatching on the registered category binding."""
    from tbj_asset_factory.core.registry import BINDINGS, validate_submission

    stored = repository.latest_version(asset_id)
    if stored is None:
        raise JobError(f"no asset named '{asset_id}' (or it has no versions)")
    validated = validate_submission(settings, stored.spec, stored.project)
    if validated.style.content_hash != stored.resolved_style_hash:
        raise JobError(
            f"the style or layout has changed since {asset_id} v{stored.version_number} was registered; "
            "register the specification again to create a new version"
        )
    binding = BINDINGS.get(validated.category)
    if binding is None or binding.plan_job is None:
        raise JobError(f"no job pipeline is registered for category '{validated.category}'")

    version = stored.version_number
    context = JobContext(
        settings=settings,
        repository=repository,
        providers=providers,
        runner=runner,
        asset_id=asset_id,
        version_number=version,
        spec=validated.spec,
        style=validated.style,
        pipeline_version=validated.pipeline_version,
        version_dir=settings.output_dir / asset_id / f"v{version}",
    )
    plan = binding.plan_job(context)

    store = JobStore(repository.engine)
    job = store.open_job(asset_id, version, plan.input_hash)
    if job.settled:
        return JobResult(asset_id, version, job.state, f"already finished ({job.state}); nothing to run")
    store.move(job.id, AssetStatus.queued)

    run = execute_stages(store, job.id, plan.stages, input_hash=plan.input_hash)
    if run.failed_stage is not None:
        return JobResult(
            asset_id,
            version,
            AssetStatus.failed.value,
            f"stage '{run.failed_stage}' failed: {run.error}",
            run.ran,
            run.reused,
        )

    outcome = plan.finish()
    store.move(job.id, outcome.state)
    return JobResult(asset_id, version, outcome.state.value, outcome.message, run.ran, run.reused)
