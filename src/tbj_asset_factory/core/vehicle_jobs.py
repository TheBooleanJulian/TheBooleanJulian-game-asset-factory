"""Vehicle job: research, geometry, reference and review as one orchestrated run per version.

The run ends in 'awaiting_approval' when every check passes, and in 'revision_required' when QA finds errors. A stage
that raises leaves the job 'failed'; running again resumes it from the first stage that did not succeed, without
running the stages that already succeeded.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from tbj_asset_factory.blender.runner import BlenderRunner
from tbj_asset_factory.config import Settings
from tbj_asset_factory.contracts.common import AssetStatus
from tbj_asset_factory.contracts.research import ResearchResult
from tbj_asset_factory.contracts.review import ReviewFinding, ReviewReport
from tbj_asset_factory.contracts.vehicle import VehicleSpec
from tbj_asset_factory.core.canonical import content_hash
from tbj_asset_factory.core.dag import Stage, execute_stages
from tbj_asset_factory.core.production import ProductionError, produce_geometry
from tbj_asset_factory.core.registry import validate_submission
from tbj_asset_factory.pipelines.vehicle.reference import generate_reference, load_layout
from tbj_asset_factory.pipelines.vehicle.research import run_research
from tbj_asset_factory.pipelines.vehicle.specification import load_profile
from tbj_asset_factory.providers.registry import ProviderSet
from tbj_asset_factory.providers.render import RenderedViewProvider
from tbj_asset_factory.storage.jobs import JobStore
from tbj_asset_factory.storage.repository import ArtifactRecord, AssetRepository

@dataclass(frozen=True)
class JobResult:
    asset_id: str
    version_number: int
    state: str
    message: str
    ran: tuple[str, ...] = ()
    reused: tuple[str, ...] = ()


def run_vehicle_job(
    settings: Settings,
    repository: AssetRepository,
    providers: ProviderSet,
    runner: BlenderRunner,
    asset_id: str,
) -> JobResult:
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
        raise ProductionError("only vehicle specifications have a job pipeline so far")

    version = stored.version_number
    layout = load_layout(validated.style)
    profile = load_profile(validated.style, spec.geometry_profile)
    version_dir = settings.output_dir / asset_id / f"v{version}"
    job_hash = content_hash(
        {
            "spec": content_hash(spec.model_dump(mode="json")),
            "style": validated.style.content_hash,
            "profile": profile.model_dump(mode="json"),
            "layout": layout.model_dump(mode="json"),
            "pipeline_version": validated.pipeline_version,
            "research": f"{providers.research.name}:{providers.research.model}",
            "renderer": "blender-render",
        }
    )

    store = JobStore(repository.engine)
    job = store.open_job(asset_id, version, job_hash)
    if job.settled:
        return JobResult(asset_id, version, job.state, f"already finished ({job.state}); nothing to run")
    store.move(job.id, AssetStatus.queued)

    def research() -> None:
        result = run_research(providers.research, spec, providers.retry)
        version_dir.mkdir(parents=True, exist_ok=True)
        (version_dir / "research.json").write_text(_pretty(result.model_dump(mode="json")), encoding="utf-8")

    def geometry() -> None:
        # Review decides whether a failed geometry check blocks approval; the stage itself has run.
        produce_geometry(settings, repository, runner, asset_id)

    def reference() -> None:
        research_result = ResearchResult.model_validate(
            json.loads((version_dir / "research.json").read_text(encoding="utf-8"))
        )
        geometry_dir = version_dir / "geometry"
        blender_version = json.loads((geometry_dir / "geometry_report.json").read_text(encoding="utf-8"))["blender_version"]
        outcome = generate_reference(
            output_root=settings.output_dir,
            asset_id=asset_id,
            version_number=version,
            spec=spec,
            research=research_result,
            style=validated.style,
            layout=layout,
            pipeline_version=validated.pipeline_version,
            image_provider=RenderedViewProvider(geometry_dir / "renders", blender_version=blender_version),
            retry=providers.retry,
        )
        repository.record_artifacts(
            asset_id,
            version,
            [
                ArtifactRecord(kind=item.kind, relative_path=item.relative_path, sha256=item.sha256, size_bytes=item.size_bytes)
                for item in outcome.files
            ],
        )

    def review() -> None:
        geometry_report = json.loads((version_dir / "geometry" / "geometry_report.json").read_text(encoding="utf-8"))
        manifest = json.loads((version_dir / "manifest.json").read_text(encoding="utf-8"))
        findings = [ReviewFinding.model_validate(item) for item in (*geometry_report["findings"], *manifest["findings"])]
        status = "fail" if any(finding.severity == "error" for finding in findings) else "pass"
        report = ReviewReport(asset_id=asset_id, version_number=version, status=status, findings=findings)
        path = version_dir / "qa_report.json"
        path.write_text(_pretty(report.model_dump(mode="json")), encoding="utf-8")
        repository.record_artifacts(asset_id, version, [_artifact("qa_report", path, settings.output_dir)])

    stages = [
        Stage("research", AssetStatus.researching, research),
        Stage("geometry", AssetStatus.generating, geometry),
        Stage("reference", AssetStatus.generating, reference, ("research", "geometry")),
        Stage("review", AssetStatus.validating, review, ("reference",)),
    ]
    run = execute_stages(store, job.id, stages, input_hash=job_hash)

    if run.failed_stage is not None:
        return JobResult(
            asset_id, version, AssetStatus.failed.value,
            f"stage '{run.failed_stage}' failed: {run.error}", run.ran, run.reused,
        )

    qa_status = json.loads((version_dir / "qa_report.json").read_text(encoding="utf-8"))["status"]
    target = AssetStatus.awaiting_approval if qa_status == "pass" else AssetStatus.revision_required
    store.move(job.id, target)
    message = (
        "ready for approval: asset approve <asset_id> --actor <name>"
        if target is AssetStatus.awaiting_approval
        else f"QA found errors; see {version_dir / 'qa_report.json'}"
    )
    return JobResult(asset_id, version, target.value, message, run.ran, run.reused)


def _pretty(data: object) -> str:
    return json.dumps(data, indent=2, sort_keys=True) + "\n"


def _artifact(kind: str, path: Path, output_root: Path) -> ArtifactRecord:
    data = path.read_bytes()
    return ArtifactRecord(
        kind=kind,
        relative_path=path.relative_to(output_root).as_posix(),
        sha256=hashlib.sha256(data).hexdigest(),
        size_bytes=len(data),
    )
