"""Vehicle job: research, geometry, reference and review as one orchestrated run per version.

The plan is supplied to the generic runner in core/jobs.py. The run ends in 'awaiting_approval' when every check
passes, and in 'revision_required' when QA finds errors. A stage that raises leaves the job 'failed'; running again
resumes it from the first stage that did not succeed, without running the stages that already succeeded.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from tbj_asset_factory.blender.runner import BlenderRunner
from tbj_asset_factory.config import Settings
from tbj_asset_factory.contracts.common import AssetStatus
from tbj_asset_factory.contracts.research import ResearchResult
from tbj_asset_factory.contracts.review import ReviewFinding, ReviewReport
from tbj_asset_factory.contracts.vehicle import VehicleSpec
from tbj_asset_factory.core.canonical import content_hash
from tbj_asset_factory.core.dag import Stage
from tbj_asset_factory.core.jobs import JobContext, JobError, JobOutcome, JobPlan, JobResult, run_asset_job
from tbj_asset_factory.pipelines.vehicle.reference import generate_reference, load_layout
from tbj_asset_factory.pipelines.vehicle.research import run_research
from tbj_asset_factory.pipelines.vehicle.specification import load_profile
from tbj_asset_factory.providers.registry import ProviderSet
from tbj_asset_factory.providers.render import RenderedViewProvider
from tbj_asset_factory.storage.repository import ArtifactRecord, AssetRepository

__all__ = ["plan_vehicle_job", "run_vehicle_job", "JobResult"]


def run_vehicle_job(
    settings: Settings,
    repository: AssetRepository,
    providers: ProviderSet,
    runner: BlenderRunner,
    asset_id: str,
) -> JobResult:
    return run_asset_job(settings, repository, providers, asset_id, runner=runner)


def plan_vehicle_job(context: JobContext) -> JobPlan:
    settings = context.settings
    repository = context.repository
    providers = context.providers
    asset_id = context.asset_id
    version = context.version_number
    version_dir = context.version_dir
    spec = context.spec
    if not isinstance(spec, VehicleSpec):
        raise JobError("only vehicle specifications have a vehicle job pipeline")

    layout = load_layout(context.style)
    profile = load_profile(context.style, spec.geometry_profile)
    job_hash = content_hash(
        {
            "spec": content_hash(spec.model_dump(mode="json")),
            "style": context.style.content_hash,
            "profile": profile.model_dump(mode="json"),
            "layout": layout.model_dump(mode="json"),
            "pipeline_version": context.pipeline_version,
            "research": f"{providers.research.name}:{providers.research.model}",
            "renderer": "blender-render",
        }
    )

    def research() -> None:
        result = run_research(providers.research, spec, providers.retry)
        version_dir.mkdir(parents=True, exist_ok=True)
        (version_dir / "research.json").write_text(_pretty(result.model_dump(mode="json")), encoding="utf-8")

    def geometry() -> None:
        # Review decides whether a failed geometry check blocks approval; the stage itself has run.
        from tbj_asset_factory.core.production import produce_geometry

        runner = context.runner if context.runner is not None else BlenderRunner.locate()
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
            style=context.style,
            layout=layout,
            pipeline_version=context.pipeline_version,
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

    def finish() -> JobOutcome:
        qa_status = json.loads((version_dir / "qa_report.json").read_text(encoding="utf-8"))["status"]
        if qa_status == "pass":
            return JobOutcome(
                AssetStatus.awaiting_approval,
                "ready for approval: asset approve <asset_id> --actor <name>",
            )
        return JobOutcome(
            AssetStatus.revision_required,
            f"QA found errors; see {version_dir / 'qa_report.json'}",
        )

    stages = (
        Stage("research", AssetStatus.researching, research),
        Stage("geometry", AssetStatus.generating, geometry),
        Stage("reference", AssetStatus.generating, reference, ("research", "geometry")),
        Stage("review", AssetStatus.validating, review, ("reference",)),
    )
    return JobPlan(input_hash=job_hash, stages=stages, finish=finish)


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
