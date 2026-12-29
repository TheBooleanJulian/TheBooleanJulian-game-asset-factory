"""Real vehicle job with Blender. Skipped unless Blender is configured with TBJ_BLENDER or is on PATH."""

import os
import shutil
from pathlib import Path

import pytest

from tbj_asset_factory.blender.runner import BlenderRunner
from tbj_asset_factory.cli.main import main
from tbj_asset_factory.config import Settings
from tbj_asset_factory.core.vehicle_jobs import run_vehicle_job
from tbj_asset_factory.providers.registry import load_providers
from tbj_asset_factory.storage.database import create_sqlite_engine
from tbj_asset_factory.storage.jobs import JobStore
from tbj_asset_factory.storage.repository import AssetRepository

pytestmark = pytest.mark.skipif(
    not (os.environ.get("TBJ_BLENDER") or shutil.which("blender")),
    reason="Blender not configured (set TBJ_BLENDER to the blender executable)",
)

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "vehicles" / "testmaker_block.json"
ASSET = "vehicle_testmaker_block"


def test_vehicle_job_runs_to_approval_then_is_settled(factory_root: Path) -> None:
    root = ["--root", str(factory_root)]
    spec_path = factory_root / "testmaker_block.json"
    spec_path.write_text(FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
    assert main([*root, "init"]) == 0
    assert main([*root, "asset", "register", str(spec_path), "--project", "straits_run"]) == 0

    settings = Settings.load(factory_root)
    repository = AssetRepository(create_sqlite_engine(settings.database_path))
    providers = load_providers(settings)
    runner = BlenderRunner.locate()

    first = run_vehicle_job(settings, repository, providers, runner, ASSET)
    assert first.state == "awaiting_approval", first.message
    assert first.ran == ("research", "geometry", "reference", "review")
    assert (settings.output_dir / ASSET / "v1" / "qa_report.json").is_file()

    again = run_vehicle_job(settings, repository, providers, runner, ASSET)
    assert again.state == "awaiting_approval"
    assert again.ran == ()
    assert "already finished" in again.message

    assert JobStore(repository.engine).decide(ASSET, 1, "approved", "tester", "checked renders") == "approved"
