"""Export rules shared by every category: what files go into a game bundle.

Pipelines supply a `collect_export` function through their CategoryBinding in core/registry.py. It receives an
ExportInput (recorded artifacts plus the resolved project export settings) and returns the game-facing files.
Common metadata (specification, QA report, export manifest) is added by core/publishing.py.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any

from tbj_asset_factory.config import Settings
from tbj_asset_factory.core.project_profiles import ExportConfig
from tbj_asset_factory.core.style_resolver import ResolvedStyle
from tbj_asset_factory.storage.repository import ArtifactRecord, AssetRepository, StoredVersion


class ExportError(RuntimeError):
    """The recorded outputs cannot be turned into a valid export bundle."""


@dataclass(frozen=True)
class GameFile:
    name: str
    kind: str
    data: bytes

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.data).hexdigest()

    @property
    def size_bytes(self) -> int:
        return len(self.data)


@dataclass(frozen=True)
class CollectedExport:
    files: tuple[GameFile, ...]
    validation: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ExportInput:
    settings: Settings
    repository: AssetRepository
    asset_id: str
    version_number: int
    category: str
    project: str
    stored: StoredVersion
    style: ResolvedStyle
    export: ExportConfig
    artifacts: tuple[ArtifactRecord, ...]

    def find_artifacts(self, kind: str, suffix: str | None = None) -> list[ArtifactRecord]:
        found = [
            item
            for item in self.artifacts
            if item.kind == kind and (suffix is None or item.relative_path.endswith(suffix))
        ]
        return sorted(found, key=lambda item: item.relative_path)

    def read_artifact(self, kind: str, suffix: str | None = None) -> tuple[ArtifactRecord, bytes]:
        """Read a recorded artifact after checking the file is still inside output/ and matches its checksum."""
        candidates = self.find_artifacts(kind, suffix)
        if not candidates:
            raise ExportError(f"{self.asset_id} v{self.version_number} has no recorded '{kind}' artifact")
        record = candidates[0]
        output_root = self.settings.output_dir.resolve()
        path = (self.settings.output_dir / record.relative_path).resolve()
        if not path.is_relative_to(output_root) or not path.is_file():
            raise ExportError(f"recorded artifact is missing: {record.relative_path}")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != record.sha256:
            raise ExportError(f"recorded artifact changed since it was recorded: {record.relative_path}")
        return record, data
