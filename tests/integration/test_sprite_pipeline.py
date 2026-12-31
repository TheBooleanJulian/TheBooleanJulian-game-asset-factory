"""2D sprite pipeline without Blender: register, job run, QA failure, approval and derived sprites."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from tbj_asset_factory.cli.main import main
from tbj_asset_factory.config import Settings
from tbj_asset_factory.contracts.common import AssetStatus as S
from tbj_asset_factory.core.jobs import run_asset_job
from tbj_asset_factory.core.publishing import PublishError, publish_asset
from tbj_asset_factory.processors.image import png_bytes
from tbj_asset_factory.providers.base import ImageRequest, ImageResult
from tbj_asset_factory.providers.registry import ProviderSet, load_providers
from tbj_asset_factory.storage.database import create_sqlite_engine
from tbj_asset_factory.storage.jobs import JobStore
from tbj_asset_factory.storage.repository import ArtifactRecord, AssetRepository

SPRITE_FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "sprites" / "testmaker_badge.json"
VEHICLE_FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "vehicles" / "testmaker_block.json"
ASSET = "sprite_testmaker_badge"


@pytest.fixture
def root(factory_root: Path) -> list[str]:
    args = ["--root", str(factory_root)]
    assert main([*args, "init"]) == 0
    return args


def _register(factory_root: Path, root: list[str], data: dict, project: str | None) -> None:
    path = factory_root / f"{data['asset_id']}.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    args = [*root, "asset", "register", str(path)]
    if project is not None:
        args.extend(["--project", project])
    assert main(args) == 0


def _sprite_data(**changes) -> dict:
    data = json.loads(SPRITE_FIXTURE.read_text(encoding="utf-8"))
    data.update(changes)
    return data


def _open(factory_root: Path) -> tuple[Settings, AssetRepository]:
    settings = Settings.load(factory_root)
    return settings, AssetRepository(create_sqlite_engine(settings.database_path))


class FlatGreySquareProvider:
    """Returns a transparent canvas with one mid-grey square: fits the padding but fails the flat image check."""

    name = "flat-test"
    model = "flat-v1"

    def generate(self, request: ImageRequest) -> ImageResult:
        image = Image.new("RGBA", (request.width, request.height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.rectangle(
            [request.width * 0.3, request.height * 0.3, request.width * 0.7, request.height * 0.7],
            fill=(128, 128, 128, 255),
        )
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return ImageResult(png=buffer.getvalue(), provider=self.name, model=self.model)


def test_sprite_job_runs_to_approval_without_blender(root: list[str], factory_root: Path, capsys) -> None:
    _register(factory_root, root, _sprite_data(), "straits_run")

    assert main([*root, "job", "run", ASSET]) == 0
    out = capsys.readouterr().out
    assert f"awaiting_approval: {ASSET} v1" in out
    assert "ran: concept, compose, review" in out

    settings, repository = _open(factory_root)
    version_dir = settings.output_dir / ASSET / "v1"
    with Image.open(version_dir / "sprite.png") as image:
        assert image.size == (256, 256)
        assert image.mode == "RGBA"
        assert [image.getpixel(point)[3] for point in ((0, 0), (255, 0), (0, 255), (255, 255))] == [0, 0, 0, 0]
    manifest = json.loads((version_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["profile"]["name"] == "icon"
    assert manifest["review_status"] == "pass"
    assert manifest["source"]["source"] == "provider"
    assert manifest["source"]["provider"] == "mock"
    assert json.loads((version_dir / "qa_report.json").read_text(encoding="utf-8"))["status"] == "pass"
    kinds = {artifact.kind for artifact in repository.list_artifacts(ASSET, 1)}
    assert kinds == {"concept", "concept_meta", "sprite", "qa_report"}

    assert main([*root, "job", "run", ASSET]) == 0
    assert "already finished (awaiting_approval)" in capsys.readouterr().out

    assert main([*root, "asset", "approve", ASSET, "--actor", "tester"]) == 0
    assert repository.get_asset(ASSET).status == "approved"


def test_texture_profile_produces_an_opaque_png(root: list[str], factory_root: Path) -> None:
    data = _sprite_data(asset_id="sprite_testmaker_texture", name="Testmaker Texture", profile="texture", tags=["test"])
    _register(factory_root, root, data, "shin_sekai")
    assert main([*root, "job", "run", "sprite_testmaker_texture"]) == 0

    settings, _ = _open(factory_root)
    with Image.open(settings.output_dir / "sprite_testmaker_texture" / "v1" / "sprite.png") as image:
        assert image.size == (1024, 1024)
        assert image.mode == "RGB"
    report = json.loads(
        (settings.output_dir / "sprite_testmaker_texture" / "v1" / "qa_report.json").read_text(encoding="utf-8")
    )
    assert report["status"] == "pass"


def test_failed_qa_ends_revision_required_and_cannot_be_approved(
    root: list[str], factory_root: Path, capsys
) -> None:
    _register(factory_root, root, _sprite_data(), "straits_run")
    settings, repository = _open(factory_root)
    providers = load_providers(settings)
    failing = ProviderSet(research=providers.research, image=FlatGreySquareProvider(), retry=providers.retry)

    result = run_asset_job(settings, repository, failing, ASSET)

    assert result.state == "revision_required", result.message
    assert result.ran == ("concept", "compose", "review")
    report_path = settings.output_dir / ASSET / "v1" / "qa_report.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["status"] == "fail"
    assert any("flat" in finding["issue"] for finding in report["findings"])

    assert main([*root, "asset", "approve", ASSET, "--actor", "tester"]) == 1
    assert "not awaiting approval" in capsys.readouterr().err
    with pytest.raises(PublishError, match="only approved versions can be published"):
        publish_asset(settings, repository, ASSET)


def test_derived_sprite_needs_an_approved_source_and_uses_its_recorded_render(
    root: list[str], factory_root: Path
) -> None:
    _register(factory_root, root, json.loads(VEHICLE_FIXTURE.read_text(encoding="utf-8")), "straits_run")
    derived_id = "sprite_testmaker_derived_badge"
    data = _sprite_data(
        asset_id=derived_id,
        name="Derived Badge",
        derived_from={"asset_id": "vehicle_testmaker_block", "version": 1, "view": "perspective"},
    )
    _register(factory_root, root, data, "straits_run")
    settings, repository = _open(factory_root)
    providers = load_providers(settings)

    first = run_asset_job(settings, repository, providers, derived_id)
    assert first.state == "failed"
    assert first.message.startswith("stage 'concept' failed:")
    assert "not an approved version" in first.message
    overview = JobStore(repository.engine).overview(derived_id)
    concept_stage = next(stage for stage in overview.stages if stage.name == "concept")
    assert concept_stage.status == "failed"
    assert "not an approved version" in (concept_stage.error or "")

    # Give the vehicle a synthetic approved state and a recorded perspective render.
    store = JobStore(repository.engine)
    job = store.open_job("vehicle_testmaker_block", 1, "synthetic-vehicle-inputs")
    for state in (S.researching, S.generating, S.validating, S.awaiting_approval):
        store.move(job.id, state)
    assert store.decide("vehicle_testmaker_block", 1, "approved", "tester", "synthetic") == "approved"
    render_rel = "vehicle_testmaker_block/v1/geometry/renders/perspective.png"
    render_path = settings.output_dir / render_rel
    render_path.parent.mkdir(parents=True, exist_ok=True)
    render = Image.new("RGB", (320, 180), (128, 128, 128))
    draw = ImageDraw.Draw(render)
    draw.rectangle([70, 50, 250, 130], fill=(40, 80, 150))
    draw.rectangle([100, 60, 220, 95], fill=(200, 220, 240))
    render_path.write_bytes(png_bytes(render))
    render_bytes = render_path.read_bytes()
    repository.record_artifacts(
        "vehicle_testmaker_block",
        1,
        [
            ArtifactRecord(
                kind="render",
                relative_path=render_rel,
                sha256=hashlib.sha256(render_bytes).hexdigest(),
                size_bytes=len(render_bytes),
            )
        ],
    )

    second = run_asset_job(settings, repository, providers, derived_id)

    assert second.state == "awaiting_approval", second.message
    assert second.ran == ("concept", "compose", "review")
    version_dir = settings.output_dir / derived_id / "v1"
    manifest = json.loads((version_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["source"]["source"] == "derived"
    assert manifest["source"]["asset_id"] == "vehicle_testmaker_block"
    assert manifest["source"]["version"] == 1
    assert manifest["source"]["view"] == "perspective"
    assert manifest["source"]["artifact_path"] == render_rel
    with Image.open(version_dir / "sprite.png") as image:
        assert image.mode == "RGBA"
        assert image.getpixel((0, 0))[3] == 0
        bbox = image.getchannel("A").getbbox()
        assert bbox is not None and bbox[2] - bbox[0] > 100
    assert json.loads((version_dir / "qa_report.json").read_text(encoding="utf-8"))["status"] == "pass"
