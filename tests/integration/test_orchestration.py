"""Job orchestration against the real database, with fake stages: retry, checkpoints, approval rules."""

from pathlib import Path

import pytest

from tbj_asset_factory.cli.main import main
from tbj_asset_factory.config import Settings
from tbj_asset_factory.contracts.common import AssetStatus as S
from tbj_asset_factory.core.dag import Stage, execute_stages
from tbj_asset_factory.storage.database import create_sqlite_engine
from tbj_asset_factory.storage.jobs import JobStore, JobStoreError
from tbj_asset_factory.storage.repository import AssetRepository

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "vehicles" / "testmaker_block.json"
ASSET = "vehicle_testmaker_block"


@pytest.fixture
def store(factory_root: Path) -> JobStore:
    root = ["--root", str(factory_root)]
    spec_path = factory_root / "testmaker_block.json"
    spec_path.write_text(FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
    assert main([*root, "init"]) == 0
    assert main([*root, "asset", "register", str(spec_path), "--project", "straits_run"]) == 0
    settings = Settings.load(factory_root)
    return JobStore(AssetRepository(create_sqlite_engine(settings.database_path)).engine)


def _stages(calls: dict, fail_reference: list[bool]) -> list[Stage]:
    def research() -> None:
        calls["research"] += 1

    def reference() -> None:
        calls["reference"] += 1
        if fail_reference and fail_reference.pop(0):
            raise RuntimeError("renderer crashed")

    def review() -> None:
        calls["review"] += 1

    return [
        Stage("research", S.researching, research),
        Stage("reference", S.generating, reference, ("research",)),
        Stage("review", S.validating, review, ("reference",)),
    ]


def test_failed_job_resumes_without_rerunning_successful_stages(store: JobStore) -> None:
    calls = {"research": 0, "reference": 0, "review": 0}
    job = store.open_job(ASSET, 1, "inputs-1")

    first = execute_stages(store, job.id, _stages(calls, [True]), "inputs-1")
    assert first.failed_stage == "reference"
    assert "renderer crashed" in (first.error or "")
    assert store.overview(ASSET).job.state == "failed"

    store.move(job.id, S.queued)  # what a rerun does before resuming
    second = execute_stages(store, job.id, _stages(calls, []), "inputs-1")

    assert second.failed_stage is None
    assert second.reused == ("research",)
    assert second.ran == ("reference", "review")
    assert calls == {"research": 1, "reference": 2, "review": 1}

    overview = store.overview(ASSET)
    stages = {stage.name: stage for stage in overview.stages}
    assert stages["reference"].attempt == 2
    assert stages["research"].attempt == 1


def test_new_inputs_open_a_new_job_instead_of_resuming(store: JobStore) -> None:
    first = store.open_job(ASSET, 1, "inputs-1")
    again = store.open_job(ASSET, 1, "inputs-1")
    other = store.open_job(ASSET, 1, "inputs-2")
    assert again.id == first.id
    assert other.id != first.id


def test_approval_requires_awaiting_approval_and_records_the_actor(store: JobStore) -> None:
    calls = {"research": 0, "reference": 0, "review": 0}
    job = store.open_job(ASSET, 1, "inputs-1")
    execute_stages(store, job.id, _stages(calls, []), "inputs-1")

    with pytest.raises(JobStoreError, match="not awaiting approval"):
        store.decide(ASSET, 1, "approved", "tester", None)

    store.move(job.id, S.awaiting_approval)
    with pytest.raises(JobStoreError, match="needs a reason"):
        store.decide(ASSET, 1, "rejected", "tester", "  ")
    with pytest.raises(JobStoreError, match="actor"):
        store.decide(ASSET, 1, "approved", " ", None)

    assert store.decide(ASSET, 1, "approved", "tester", "looks right") == "approved"
    assert store.overview(ASSET).job.state == "approved"

    with pytest.raises(JobStoreError, match="not awaiting approval"):
        store.decide(ASSET, 1, "rejected", "tester", "changed my mind")


def test_rejection_sends_the_version_back_for_revision(store: JobStore) -> None:
    calls = {"research": 0, "reference": 0, "review": 0}
    job = store.open_job(ASSET, 1, "inputs-1")
    execute_stages(store, job.id, _stages(calls, []), "inputs-1")
    store.move(job.id, S.awaiting_approval)

    assert store.decide(ASSET, 1, "rejected", "tester", "wheels look wrong") == "revision_required"
    assert store.overview(ASSET).job.state == "revision_required"


def test_stage_failure_message_is_visible_in_the_overview(store: JobStore) -> None:
    calls = {"research": 0, "reference": 0, "review": 0}
    job = store.open_job(ASSET, 1, "inputs-1")
    execute_stages(store, job.id, _stages(calls, [True]), "inputs-1")

    overview = store.overview(ASSET)
    reference = next(stage for stage in overview.stages if stage.name == "reference")
    assert reference.status == "failed"
    assert reference.error == "RuntimeError: renderer crashed"
