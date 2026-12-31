import copy

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tbj_asset_factory.config import Settings
from tbj_asset_factory.core.registry import RegistryError, register_submission, validate_submission
from tbj_asset_factory.core.styles import global_style_hash, load_global_style
from tbj_asset_factory.storage.database import create_sqlite_engine, migrate
from tbj_asset_factory.storage.repository import (
    AssetConflictError,
    AssetRepository,
    ProjectNotRegisteredError,
    ProjectSnapshot,
    StyleVersionConflictError,
    VersionSubmission,
)
from tbj_asset_factory.storage.tables import Base


@pytest.fixture
def engine(settings: Settings):
    engine = create_sqlite_engine(settings.database_path)
    migrate(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def repository(engine) -> AssetRepository:
    return AssetRepository(engine)


@pytest.fixture
def synced_repository(repository: AssetRepository) -> AssetRepository:
    repository.sync_projects(
        [ProjectSnapshot(slug="straits_run", display_name="STRAITS RUN", export={"formats": ["glb"]})]
    )
    return repository


def test_migrations_match_orm_metadata(engine) -> None:
    with engine.connect() as connection:
        differences = compare_metadata(MigrationContext.configure(connection), Base.metadata)
    assert differences == []


def test_all_eleven_tables_exist(engine) -> None:
    with engine.connect() as connection:
        names = {row[0] for row in connection.execute(text("SELECT name FROM sqlite_master WHERE type = 'table'"))}
    assert {
        "projects",
        "assets",
        "asset_versions",
        "jobs",
        "job_stages",
        "job_events",
        "artifacts",
        "approvals",
        "publications",
        "style_versions",
        "providers",
    } <= names


def test_register_retrieve_and_idempotent_resubmission(settings: Settings, synced_repository, honda_spec) -> None:
    honda_spec["asset_id"] = "vehicle_honda_freed_gb"
    first = register_submission(settings, synced_repository, honda_spec, project="straits_run")
    assert (first.version_number, first.asset_created, first.version_created) == (1, True, True)

    again = register_submission(settings, synced_repository, honda_spec, project="straits_run")
    assert (again.version_number, again.asset_created, again.version_created) == (1, False, False)

    view = synced_repository.get_asset("vehicle_honda_freed_gb")
    assert view is not None
    assert view.name == "Honda Freed GB"
    assert view.project == "straits_run"
    assert len(view.versions) == 1


def test_changed_specification_creates_new_immutable_version(settings, synced_repository, honda_spec) -> None:
    register_submission(settings, synced_repository, honda_spec, project="straits_run")

    changed = copy.deepcopy(honda_spec)
    changed["notes"] = ["Reference photos reviewed."]
    second = register_submission(settings, synced_repository, changed, project="straits_run")

    assert second.version_number == 2
    assert [v.version_number for v in synced_repository.get_asset(honda_spec["asset_id"]).versions] == [1, 2]


def test_approved_versions_cannot_be_updated_or_deleted(engine, settings, synced_repository, honda_spec) -> None:
    register_submission(settings, synced_repository, honda_spec, project="straits_run")

    with engine.begin() as connection:
        with pytest.raises(DBAPIError, match="append-only"):
            connection.execute(text("UPDATE asset_versions SET pipeline_version = '9.9.9'"))
    with engine.begin() as connection:
        with pytest.raises(DBAPIError, match="append-only"):
            connection.execute(text("DELETE FROM asset_versions"))


def test_style_version_cannot_change_content_silently(settings, synced_repository, honda_spec) -> None:
    register_submission(settings, synced_repository, honda_spec, project="straits_run")

    with pytest.raises(StyleVersionConflictError, match="bump the style version"):
        synced_repository.register_asset(
            _submission(settings, honda_spec, style_content_hash="0" * 64)
        )


def test_unregistered_project_is_refused(settings, repository, honda_spec) -> None:
    with pytest.raises(ProjectNotRegisteredError):
        register_submission(settings, repository, honda_spec, project="straits_run")


def test_asset_identity_cannot_move_between_projects(settings, repository, honda_spec) -> None:
    repository.sync_projects(
        [
            ProjectSnapshot(slug="straits_run", display_name="STRAITS RUN", export={}),
            ProjectSnapshot(slug="shin_sekai", display_name="SHIN SEKAI", export={}),
        ]
    )
    register_submission(settings, repository, honda_spec, project="straits_run")

    with pytest.raises(AssetConflictError, match="asset identity cannot change"):
        register_submission(settings, repository, honda_spec, project="shin_sekai")


def test_unknown_category_is_refused(settings, synced_repository, honda_spec) -> None:
    data = copy.deepcopy(honda_spec)
    data["asset_id"] = "prop_traffic_light_sg"
    with pytest.raises(RegistryError, match="no pipeline is registered"):
        register_submission(settings, synced_repository, data)


def _submission(settings: Settings, honda_spec: dict, style_content_hash: str) -> VersionSubmission:
    validated = validate_submission(settings, honda_spec, "straits_run")
    return VersionSubmission(
        record=validated.record,
        spec_json=validated.spec.model_dump(mode="json"),
        pipeline_version=validated.pipeline_version,
        style_content_hash=style_content_hash,
        resolved_style_hash=validated.style.content_hash,
    )


def test_global_style_hash_is_available_for_registration(settings: Settings) -> None:
    assert len(global_style_hash(load_global_style(settings))) == 64
