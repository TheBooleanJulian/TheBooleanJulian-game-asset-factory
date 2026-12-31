"""A new asset category is one binding plus its style/config files; the core orchestration is unchanged."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import yaml
from pydantic import Field

from tbj_asset_factory.cli.main import main
from tbj_asset_factory.config import Settings
from tbj_asset_factory.contracts.common import (
    AssetRecord,
    AssetStatus,
    Deliverable,
    ProductionPolicy,
    StrictModel,
    StyleRef,
)
from tbj_asset_factory.contracts.review import ReviewReport
from tbj_asset_factory.core import registry
from tbj_asset_factory.core.canonical import content_hash
from tbj_asset_factory.core.dag import Stage
from tbj_asset_factory.core.exporting import CollectedExport, ExportInput, GameFile
from tbj_asset_factory.core.jobs import JobContext, JobOutcome, JobPlan
from tbj_asset_factory.core.publishing import publish_asset
from tbj_asset_factory.core.registry import CategoryBinding
from tbj_asset_factory.core.style_resolver import ResolvedStyle
from tbj_asset_factory.storage.database import create_sqlite_engine
from tbj_asset_factory.storage.repository import ArtifactRecord, AssetRepository

CATEGORY = "plaque"
ASSET = "plaque_test_mark"


class PlaqueSpec(StrictModel):
    asset_id: str = Field(pattern=r"^plaque_[a-z0-9_]+$")
    name: str = Field(min_length=1, max_length=120)


def _write_artifact(
    settings: Settings,
    repository: AssetRepository,
    asset_id: str,
    version: int,
    kind: str,
    name: str,
    data: bytes,
) -> None:
    relative = f"{asset_id}/v{version}/{name}"
    path = settings.output_dir / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_bytes() != data:
        raise RuntimeError(f"{relative} already exists with different content")
    path.write_bytes(data)
    repository.record_artifacts(
        asset_id,
        version,
        [ArtifactRecord(kind=kind, relative_path=relative, sha256=hashlib.sha256(data).hexdigest(), size_bytes=len(data))],
    )


def _plaque_binding() -> CategoryBinding:
    def check(spec: PlaqueSpec, style: ResolvedStyle) -> list[str]:
        return []

    def to_record(spec: PlaqueSpec, project: str | None, style: ResolvedStyle) -> AssetRecord:
        return AssetRecord(
            asset_id=spec.asset_id,
            name=spec.name,
            category=CATEGORY,
            subcategory="test",
            project=project,
            style=StyleRef(profile=style.style_id, version=style.version),
            production=ProductionPolicy(pipeline=CATEGORY),
            deliverables=[Deliverable.image],
        )

    def plan_job(context: JobContext) -> JobPlan:
        def draft() -> None:
            payload = json.dumps({"asset_id": context.asset_id, "version": context.version_number}).encode("utf-8")
            _write_artifact(context.settings, context.repository, context.asset_id, context.version_number, "plaque", "plaque.json", payload)

        def review() -> None:
            report = ReviewReport(asset_id=context.asset_id, version_number=context.version_number, status="pass", findings=[])
            data = (json.dumps(report.model_dump(mode="json"), indent=2, sort_keys=True) + "\n").encode("utf-8")
            _write_artifact(context.settings, context.repository, context.asset_id, context.version_number, "qa_report", "qa_report.json", data)

        def finish() -> JobOutcome:
            return JobOutcome(AssetStatus.awaiting_approval, "plaque ready for approval")

        return JobPlan(
            input_hash=content_hash(context.spec.model_dump(mode="json")),
            stages=(
                Stage("draft", AssetStatus.researching, draft),
                Stage("compose", AssetStatus.generating, lambda: None, ("draft",)),
                Stage("review", AssetStatus.validating, review, ("compose",)),
            ),
            finish=finish,
        )

    def collect_export(client: ExportInput) -> CollectedExport:
        _, data = client.read_artifact("plaque", suffix="plaque.json")
        return CollectedExport(files=(GameFile(name=f"{client.asset_id}.json", kind="plaque", data=data),))

    return CategoryBinding(
        pipeline=CATEGORY,
        spec_model=PlaqueSpec,
        check=check,
        check_style=lambda style: [],
        to_record=to_record,
        describe=lambda spec, style: [],
        plan_job=plan_job,
        collect_export=collect_export,
    )


def test_new_category_runs_through_register_job_approve_and_publish(
    factory_root: Path, tmp_path: Path, monkeypatch, capsys
) -> None:
    config_path = factory_root / "config" / "factory.yaml"
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    config["pipelines"][CATEGORY] = {"version": "0.1.0"}
    config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")

    (factory_root / "standards" / "categories" / f"{CATEGORY}.yaml").write_text(
        'layer: category\nname: plaque\ndimension: "2d"\nsections: {}\n', encoding="utf-8"
    )
    monkeypatch.setitem(registry.BINDINGS, CATEGORY, _plaque_binding())

    root = ["--root", str(factory_root)]
    assert main([*root, "init"]) == 0
    spec_path = factory_root / "plaque.json"
    spec_path.write_text(json.dumps({"asset_id": ASSET, "name": "Test Plaque"}), encoding="utf-8")
    assert main([*root, "asset", "validate", str(spec_path)]) == 0
    assert main([*root, "asset", "register", str(spec_path), "--project", "straits_run"]) == 0
    assert main([*root, "job", "run", ASSET]) == 0
    assert "awaiting_approval: plaque_test_mark v1" in capsys.readouterr().out
    assert main([*root, "asset", "approve", ASSET, "--actor", "tester"]) == 0

    settings = Settings.load(factory_root)
    repository = AssetRepository(create_sqlite_engine(settings.database_path))
    destination = tmp_path / "game-checkout"
    destination.mkdir()
    (destination / ".git").mkdir()

    result = publish_asset(settings, repository, ASSET, destination=destination)

    assert result.status == "published" and result.project == "straits_run"
    version_dir = destination / "public" / "assets" / "factory" / CATEGORY / ASSET / "v1"
    assert json.loads((version_dir / f"{ASSET}.json").read_text(encoding="utf-8"))["asset_id"] == ASSET
    assert json.loads((version_dir / "qa_report.json").read_text(encoding="utf-8"))["status"] == "pass"
    index = json.loads((destination / "public" / "assets" / "factory" / "index.json").read_text(encoding="utf-8"))
    assert index["assets"][ASSET]["category"] == CATEGORY
    assert repository.get_asset(ASSET).status == "published"
