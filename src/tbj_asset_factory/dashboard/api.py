"""Read-only data for the dashboard. Nothing here writes to the database or the output folder."""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import Any

from tbj_asset_factory.storage.jobs import JobStore
from tbj_asset_factory.storage.repository import ArtifactRecord, AssetRepository

MIME_TYPES = {
    ".png": "image/png",
    ".json": "application/json; charset=utf-8",
    ".glb": "model/gltf-binary",
    ".blend": "application/octet-stream",
    ".md": "text/markdown; charset=utf-8",
}
PREVIEWABLE = frozenset({".png"})


def asset_list(repository: AssetRepository) -> list[dict[str, Any]]:
    return [
        {
            "asset_id": asset.asset_id,
            "name": asset.name,
            "category": asset.category,
            "project": asset.project,
            "status": asset.status,
            "latest_version": asset.latest_version,
        }
        for asset in repository.list_assets()
    ]


def asset_detail(repository: AssetRepository, asset_id: str) -> dict[str, Any] | None:
    view = repository.get_asset(asset_id)
    return None if view is None else view.to_dict()


def job_detail(store: JobStore, asset_id: str) -> dict[str, Any] | None:
    overview = store.overview(asset_id)
    if overview is None:
        return None
    job = overview.job
    return {
        "job_id": job.id,
        "version": job.version_number,
        "state": job.state,
        "input_hash": job.input_hash,
        "stages": [
            {"name": stage.name, "status": stage.status, "attempt": stage.attempt, "error": stage.error}
            for stage in overview.stages
        ],
    }


def version_files(repository: AssetRepository, asset_id: str) -> dict[str, Any] | None:
    view = repository.get_asset(asset_id)
    if view is None:
        return None
    versions = []
    for version in view.versions:
        files = [_file_entry(item) for item in repository.list_artifacts(asset_id, version.version_number)]
        versions.append({"version": version.version_number, "files": files})
    return {"asset_id": asset_id, "versions": versions}


def recorded_file(repository: AssetRepository, asset_id: str, relative_path: str) -> ArtifactRecord | None:
    """The artifact record for this path, if the path was recorded for one of the asset's versions."""
    view = repository.get_asset(asset_id)
    if view is None:
        return None
    for version in view.versions:
        for item in repository.list_artifacts(asset_id, version.version_number):
            if item.relative_path == relative_path:
                return item
    return None


def content_type(relative_path: str) -> str:
    return MIME_TYPES.get(PurePosixPath(relative_path).suffix.lower(), "application/octet-stream")


def _file_entry(item: ArtifactRecord) -> dict[str, Any]:
    suffix = PurePosixPath(item.relative_path).suffix.lower()
    return {
        "kind": item.kind,
        "path": item.relative_path,
        "size_bytes": item.size_bytes,
        "sha256": item.sha256,
        "url": f"/files/{item.relative_path}",
        "previewable": suffix in PREVIEWABLE,
    }
