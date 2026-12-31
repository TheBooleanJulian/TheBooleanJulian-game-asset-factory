import io
import json
from collections.abc import Iterator

import pytest
from PIL import Image

from tbj_asset_factory.config import Settings
from tbj_asset_factory.core.production import ProductionError, produce_latest_reference, produce_submission
from tbj_asset_factory.providers.base import ImageRequest, ImageResult, RetryPolicy
from tbj_asset_factory.providers.mock import MockResearchProvider
from tbj_asset_factory.providers.registry import ProviderSet, load_providers
from tbj_asset_factory.storage.database import create_sqlite_engine, migrate
from tbj_asset_factory.storage.repository import AssetRepository, ProjectSnapshot

ASSET = "vehicle_honda_freed_gb"
VIEW_NAMES = ["front_ortho", "rear_ortho", "left_ortho", "right_ortho", "top_ortho", "perspective"]


@pytest.fixture
def repository(settings: Settings) -> Iterator[AssetRepository]:
    engine = create_sqlite_engine(settings.database_path)
    migrate(engine)
    repo = AssetRepository(engine)
    repo.sync_projects(
        [
            ProjectSnapshot(slug="straits_run", display_name="STRAITS RUN", export={}),
            ProjectSnapshot(slug="shin_sekai", display_name="SHIN SEKAI", export={}),
        ]
    )
    yield repo
    engine.dispose()


@pytest.fixture
def providers(settings: Settings) -> ProviderSet:
    return load_providers(settings)


class FlatImageProvider:
    """Returns the same grey picture for every view: the review must fail."""

    name = "flat-test"
    model = "flat-v1"

    def generate(self, request: ImageRequest) -> ImageResult:
        buffer = io.BytesIO()
        Image.new("RGB", (request.width, request.height), (120, 120, 120)).save(buffer, format="PNG")
        return ImageResult(png=buffer.getvalue(), provider=self.name, model=self.model)


def test_generates_sheet_views_manifest_and_records_artifacts(settings, repository, providers, honda_spec) -> None:
    asset, version, status, files = produce_submission(settings, repository, providers, honda_spec, "straits_run")

    assert (asset, version, status) == (ASSET, 1, "generated")
    assert files == 9  # research, six views, sheet, review

    version_dir = settings.output_dir / ASSET / "v1"
    for name in VIEW_NAMES:
        with Image.open(version_dir / "reference" / f"{name}.png") as view:
            assert view.size == (746, 692)
    with Image.open(version_dir / "reference" / "reference_sheet.png") as sheet:
        assert sheet.size == (2400, 1600)

    manifest = json.loads((version_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["review_status"] == "pass"
    assert manifest["style"]["version"] == "1.2.0"
    assert len(manifest["files"]) == 9

    recorded = repository.list_artifacts(ASSET, 1)
    assert len(recorded) == 9
    assert {artifact.kind for artifact in recorded} == {"research", "reference_view", "reference_sheet", "review"}


def test_rerun_with_same_inputs_is_cached_and_adds_nothing(settings, repository, providers, honda_spec) -> None:
    produce_submission(settings, repository, providers, honda_spec, "straits_run")
    before = repository.list_artifacts(ASSET, 1)

    _, _, status, _ = produce_latest_reference(settings, repository, providers, ASSET)

    assert status == "cached"
    assert repository.list_artifacts(ASSET, 1) == before


def test_style_change_since_registration_is_refused(settings, repository, providers, honda_spec) -> None:
    produce_submission(settings, repository, providers, honda_spec, "straits_run")

    layout_file = settings.standards_dir / "categories" / "vehicle.yaml"
    layout_file.write_text(layout_file.read_text(encoding="utf-8").replace("#808080", "#707070"), encoding="utf-8")

    with pytest.raises(ProductionError, match="register the specification again"):
        produce_latest_reference(settings, repository, providers, ASSET)


def test_failed_review_is_recorded_and_not_passed(settings, repository, honda_spec) -> None:
    providers = ProviderSet(
        research=MockResearchProvider(),
        image=FlatImageProvider(),
        retry=RetryPolicy(attempts=1, backoff_seconds=0),
    )

    asset, version, status, _ = produce_submission(settings, repository, providers, honda_spec, "straits_run")

    assert status == "review_failed"
    manifest = json.loads((settings.output_dir / asset / f"v{version}" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["review_status"] == "fail"
    assert any("blank" in finding["issue"] for finding in manifest["findings"])
