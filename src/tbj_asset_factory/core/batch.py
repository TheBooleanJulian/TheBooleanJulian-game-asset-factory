"""Batch submission: many specifications in one run. A failing item is recorded and the batch carries on."""

from __future__ import annotations

import json
import time
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any

from pydantic import Field, ValidationError

from tbj_asset_factory.config import ConfigError, Settings, read_yaml
from tbj_asset_factory.contracts.common import StrictModel
from tbj_asset_factory.core.clock import utc_now
from tbj_asset_factory.core.ids import SLUG_PATTERN
from tbj_asset_factory.core.production import ItemResult, ProductionError, produce_submission
from tbj_asset_factory.core.registry import RegistryError
from tbj_asset_factory.core.styles import StyleFileError
from tbj_asset_factory.pipelines.vehicle.reference import OutputConflictError
from tbj_asset_factory.providers.base import ProviderError
from tbj_asset_factory.providers.registry import ProviderSet
from tbj_asset_factory.storage.repository import AssetRepository, RepositoryError

STATUSES = ("generated", "cached", "review_failed", "failed")

# Errors that describe one item's problem. Anything else is a bug and is allowed to stop the batch.
ITEM_ERRORS = (
    ConfigError,
    OSError,
    ProductionError,
    ProviderError,
    OutputConflictError,
    RegistryError,
    RepositoryError,
    StyleFileError,
    ValidationError,
    json.JSONDecodeError,
)


class BatchItem(StrictModel):
    spec: str = Field(min_length=1, max_length=260)


class BatchManifest(StrictModel):
    batch_id: str = Field(pattern=SLUG_PATTERN, max_length=64)
    project: str | None = Field(default=None, pattern=SLUG_PATTERN, max_length=64)
    items: list[BatchItem] = Field(min_length=1, max_length=200)


def load_manifest(path: Path) -> BatchManifest:
    return BatchManifest.model_validate(read_yaml(path))


def run_batch(
    *,
    settings: Settings,
    repository: AssetRepository,
    providers: ProviderSet,
    manifest: BatchManifest,
    base_dir: Path,
) -> dict[str, Any]:
    base = base_dir.resolve()
    results: list[ItemResult] = []

    for item in manifest.items:
        started = time.perf_counter()
        try:
            result = _run_item(settings, repository, providers, manifest, base, item.spec)
        except ITEM_ERRORS as exc:
            result = ItemResult(status="failed", spec=item.spec, message=str(exc))
        results.append(replace(result, elapsed_seconds=round(time.perf_counter() - started, 3)))

    counts = Counter(result.status for result in results)
    report = {
        "batch_id": manifest.batch_id,
        "project": manifest.project,
        "generated_at": utc_now().isoformat(timespec="seconds") + "Z",
        "counts": {status: counts.get(status, 0) for status in STATUSES},
        "items": [result.to_dict() for result in results],
    }

    report_path = settings.output_dir / "batches" / f"{manifest.batch_id}.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report


def _run_item(
    settings: Settings,
    repository: AssetRepository,
    providers: ProviderSet,
    manifest: BatchManifest,
    base: Path,
    spec: str,
) -> ItemResult:
    path = (base / spec).resolve()
    if not path.is_relative_to(base):
        raise ProductionError("spec path must stay inside the batch folder")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ProductionError("the specification must be a JSON object")

    asset_id, version, status, files = produce_submission(settings, repository, providers, data, manifest.project)
    return ItemResult(status=status, spec=spec, asset_id=asset_id, version=version, files=files)
