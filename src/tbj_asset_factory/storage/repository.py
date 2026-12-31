"""Persistence for projects, style versions, assets and immutable asset versions."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import Engine, func, inspect, select
from sqlalchemy.orm import Session, sessionmaker

from tbj_asset_factory.contracts.common import AssetRecord
from tbj_asset_factory.core.canonical import canonical_json, content_hash
from tbj_asset_factory.core.clock import utc_now
from tbj_asset_factory.storage.tables import (
    ApprovalRow,
    ArtifactRow,
    AssetRow,
    AssetVersionRow,
    ProjectRow,
    StyleVersionRow,
)


class RepositoryError(ValueError):
    """A write was refused because it would break a storage rule."""


class StyleVersionConflictError(RepositoryError):
    """A style version was reused with different content. Bump the version instead."""


class AssetConflictError(RepositoryError):
    """An existing asset id was submitted with a different identity."""


class ProjectNotRegisteredError(RepositoryError):
    """The asset names a project that is not in the database yet."""


@dataclass(frozen=True)
class ProjectSnapshot:
    slug: str
    display_name: str
    export: Mapping[str, Any]


@dataclass(frozen=True)
class VersionSubmission:
    record: AssetRecord
    spec_json: Mapping[str, Any]
    pipeline_version: str
    style_content_hash: str
    resolved_style_hash: str


@dataclass(frozen=True)
class RegistrationResult:
    asset_id: str
    version_number: int
    spec_hash: str
    asset_created: bool
    version_created: bool


@dataclass(frozen=True)
class VersionView:
    version_number: int
    style_id: str
    style_version: str
    pipeline_version: str
    spec_hash: str
    resolved_style_hash: str
    created_at: str


@dataclass(frozen=True)
class AssetView:
    asset_id: str
    name: str
    category: str
    subcategory: str | None
    project: str | None
    status: str
    pipeline: str
    priority: str
    autonomy: str
    metadata: dict[str, Any]
    created_at: str
    versions: tuple[VersionView, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "asset_id": self.asset_id,
            "name": self.name,
            "category": self.category,
            "subcategory": self.subcategory,
            "project": self.project,
            "status": self.status,
            "production": {"pipeline": self.pipeline, "priority": self.priority, "autonomy": self.autonomy},
            "metadata": self.metadata,
            "created_at": self.created_at,
            "versions": [
                {
                    "version": version.version_number,
                    "style": {"profile": version.style_id, "version": version.style_version},
                    "pipeline_version": version.pipeline_version,
                    "spec_hash": version.spec_hash,
                    "resolved_style_hash": version.resolved_style_hash,
                    "created_at": version.created_at,
                }
                for version in self.versions
            ],
        }


@dataclass(frozen=True)
class StoredVersion:
    asset_id: str
    version_number: int
    spec: dict[str, Any]
    resolved_style_hash: str
    project: str | None


@dataclass(frozen=True)
class ArtifactRecord:
    kind: str
    relative_path: str
    sha256: str
    size_bytes: int


@dataclass(frozen=True)
class AssetSummary:
    asset_id: str
    name: str
    category: str
    project: str | None
    status: str
    latest_version: int | None


class AssetRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine
        self._sessions = sessionmaker(bind=engine, expire_on_commit=False)

    @property
    def engine(self) -> Engine:
        return self._engine

    def schema_ready(self) -> bool:
        return inspect(self._engine).has_table("asset_versions")

    def sync_projects(self, projects: Iterable[ProjectSnapshot]) -> int:
        now = utc_now()
        count = 0
        with self._sessions.begin() as session:
            for project in projects:
                export_json = canonical_json(dict(project.export))
                row = session.get(ProjectRow, project.slug)
                if row is None:
                    session.add(
                        ProjectRow(
                            slug=project.slug,
                            display_name=project.display_name,
                            export_json=export_json,
                            created_at=now,
                            updated_at=now,
                        )
                    )
                else:
                    row.display_name = project.display_name
                    row.export_json = export_json
                    row.updated_at = now
                count += 1
        return count

    def register_asset(self, submission: VersionSubmission) -> RegistrationResult:
        """Record a new asset version, or return the existing one when nothing has changed.

        Identical inputs (same spec, resolved style and pipeline version) never create a duplicate version.
        """
        record = submission.record
        spec_json = dict(submission.spec_json)
        spec_hash = content_hash(spec_json)
        now = utc_now()

        with self._sessions.begin() as session:
            self._ensure_style_version(
                session, record.style.profile, record.style.version, submission.style_content_hash
            )

            if record.project is not None and session.get(ProjectRow, record.project) is None:
                raise ProjectNotRegisteredError(
                    f"project '{record.project}' is not registered; run `tbj-assets init` after adding it to projects/"
                )

            asset = session.get(AssetRow, record.asset_id)
            asset_created = asset is None
            if asset is None:
                session.add(
                    AssetRow(
                        asset_id=record.asset_id,
                        name=record.name,
                        category=record.category,
                        subcategory=record.subcategory,
                        project_slug=record.project,
                        status=record.status.value,
                        pipeline=record.production.pipeline,
                        priority=record.production.priority.value,
                        autonomy=record.production.autonomy.value,
                        metadata_json=canonical_json(record.metadata),
                        created_at=now,
                        updated_at=now,
                    )
                )
                session.flush()
            else:
                _check_identity(asset, record)

            latest = session.scalars(
                select(AssetVersionRow)
                .where(AssetVersionRow.asset_id == record.asset_id)
                .order_by(AssetVersionRow.version_number.desc())
                .limit(1)
            ).first()

            if latest is not None and (
                latest.spec_hash,
                latest.resolved_style_hash,
                latest.pipeline_version,
            ) == (spec_hash, submission.resolved_style_hash, submission.pipeline_version):
                return RegistrationResult(
                    asset_id=record.asset_id,
                    version_number=latest.version_number,
                    spec_hash=spec_hash,
                    asset_created=False,
                    version_created=False,
                )

            number = 1 if latest is None else latest.version_number + 1
            session.add(
                AssetVersionRow(
                    asset_id=record.asset_id,
                    version_number=number,
                    spec_json=canonical_json(spec_json),
                    spec_hash=spec_hash,
                    style_id=record.style.profile,
                    style_version=record.style.version,
                    style_content_hash=submission.style_content_hash,
                    resolved_style_hash=submission.resolved_style_hash,
                    pipeline_version=submission.pipeline_version,
                    created_at=now,
                )
            )

        return RegistrationResult(
            asset_id=record.asset_id,
            version_number=number,
            spec_hash=spec_hash,
            asset_created=asset_created,
            version_created=True,
        )

    def get_asset(self, asset_id: str) -> AssetView | None:
        with self._sessions() as session:
            row = session.get(AssetRow, asset_id)
            if row is None:
                return None
            versions = session.scalars(
                select(AssetVersionRow)
                .where(AssetVersionRow.asset_id == asset_id)
                .order_by(AssetVersionRow.version_number)
            ).all()
            return AssetView(
                asset_id=row.asset_id,
                name=row.name,
                category=row.category,
                subcategory=row.subcategory,
                project=row.project_slug,
                status=row.status,
                pipeline=row.pipeline,
                priority=row.priority,
                autonomy=row.autonomy,
                metadata=json.loads(row.metadata_json),
                created_at=_iso(row.created_at),
                versions=tuple(
                    VersionView(
                        version_number=version.version_number,
                        style_id=version.style_id,
                        style_version=version.style_version,
                        pipeline_version=version.pipeline_version,
                        spec_hash=version.spec_hash,
                        resolved_style_hash=version.resolved_style_hash,
                        created_at=_iso(version.created_at),
                    )
                    for version in versions
                ),
            )

    def list_assets(self) -> list[AssetSummary]:
        with self._sessions() as session:
            rows = session.scalars(select(AssetRow).order_by(AssetRow.asset_id)).all()
            summaries = []
            for row in rows:
                latest = session.scalar(
                    select(func.max(AssetVersionRow.version_number)).where(AssetVersionRow.asset_id == row.asset_id)
                )
                summaries.append(
                    AssetSummary(
                        asset_id=row.asset_id,
                        name=row.name,
                        category=row.category,
                        project=row.project_slug,
                        status=row.status,
                        latest_version=latest,
                    )
                )
            return summaries

    def latest_version(self, asset_id: str) -> StoredVersion | None:
        with self._sessions() as session:
            asset = session.get(AssetRow, asset_id)
            if asset is None:
                return None
            version = session.scalars(
                select(AssetVersionRow)
                .where(AssetVersionRow.asset_id == asset_id)
                .order_by(AssetVersionRow.version_number.desc())
                .limit(1)
            ).first()
            if version is None:
                return None
            return StoredVersion(
                asset_id=asset_id,
                version_number=version.version_number,
                spec=json.loads(version.spec_json),
                resolved_style_hash=version.resolved_style_hash,
                project=asset.project_slug,
            )

    def version_approved(self, asset_id: str, version_number: int) -> bool:
        """True when this exact version has an approval record. A later version does not remove it."""
        with self._sessions() as session:
            row = session.scalars(
                select(ApprovalRow.id)
                .join(AssetVersionRow, ApprovalRow.asset_version_id == AssetVersionRow.id)
                .where(
                    AssetVersionRow.asset_id == asset_id,
                    AssetVersionRow.version_number == version_number,
                    ApprovalRow.decision == "approved",
                )
                .limit(1)
            ).first()
            return row is not None

    def record_artifacts(self, asset_id: str, version_number: int, artifacts: Iterable[ArtifactRecord]) -> int:
        """Attach output files to a version. Re-recording identical files is a no-op; changed content is refused."""
        now = utc_now()
        added = 0
        with self._sessions.begin() as session:
            version_id = self._version_id(session, asset_id, version_number)
            for artifact in artifacts:
                existing = session.scalars(
                    select(ArtifactRow).where(
                        ArtifactRow.asset_version_id == version_id,
                        ArtifactRow.relative_path == artifact.relative_path,
                    )
                ).first()
                if existing is not None:
                    if existing.sha256 != artifact.sha256:
                        raise RepositoryError(
                            f"{artifact.relative_path} is already recorded for {asset_id} v{version_number} "
                            "with different content; outputs are immutable"
                        )
                    continue
                session.add(
                    ArtifactRow(
                        asset_version_id=version_id,
                        job_id=None,
                        kind=artifact.kind,
                        relative_path=artifact.relative_path,
                        sha256=artifact.sha256,
                        size_bytes=artifact.size_bytes,
                        created_at=now,
                    )
                )
                added += 1
        return added

    def list_artifacts(self, asset_id: str, version_number: int) -> list[ArtifactRecord]:
        with self._sessions() as session:
            version_id = self._version_id(session, asset_id, version_number)
            rows = session.scalars(
                select(ArtifactRow).where(ArtifactRow.asset_version_id == version_id).order_by(ArtifactRow.relative_path)
            ).all()
            return [
                ArtifactRecord(
                    kind=row.kind,
                    relative_path=row.relative_path,
                    sha256=row.sha256,
                    size_bytes=row.size_bytes,
                )
                for row in rows
            ]

    def _version_id(self, session: Session, asset_id: str, version_number: int) -> int:
        version = session.scalars(
            select(AssetVersionRow).where(
                AssetVersionRow.asset_id == asset_id,
                AssetVersionRow.version_number == version_number,
            )
        ).first()
        if version is None:
            raise RepositoryError(f"no version {version_number} for asset '{asset_id}'")
        return version.id

    def _ensure_style_version(self, session: Session, style_id: str, version: str, content_hash_value: str) -> None:
        row = session.get(StyleVersionRow, (style_id, version))
        if row is None:
            session.add(
                StyleVersionRow(
                    style_id=style_id,
                    version=version,
                    content_hash=content_hash_value,
                    registered_at=utc_now(),
                )
            )
            session.flush()
        elif row.content_hash != content_hash_value:
            raise StyleVersionConflictError(
                f"style {style_id} {version} is already registered with different content; "
                "bump the style version before changing it"
            )


def _check_identity(row: AssetRow, record: AssetRecord) -> None:
    expected = {
        "name": (row.name, record.name),
        "category": (row.category, record.category),
        "subcategory": (row.subcategory, record.subcategory),
        "project": (row.project_slug, record.project),
        "pipeline": (row.pipeline, record.production.pipeline),
    }
    for label, (stored, incoming) in expected.items():
        if stored != incoming:
            raise AssetConflictError(
                f"{record.asset_id} already exists with {label} '{stored}'; asset identity cannot change"
            )


def _iso(value: datetime) -> str:
    return value.isoformat(timespec="seconds") + "Z"
