"""SQLAlchemy table definitions.

Schema changes must go through an Alembic migration in storage/migrations/versions/.
The migration copies these definitions; keep the two in step (a test compares them).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from tbj_asset_factory.contracts.common import AssetStatus, Autonomy, Priority


def _in(values: list[str]) -> str:
    return ", ".join(f"'{value}'" for value in values)


STATUS_SQL = _in([status.value for status in AssetStatus])
PRIORITY_SQL = _in([priority.value for priority in Priority])
AUTONOMY_SQL = _in([autonomy.value for autonomy in Autonomy])
JOB_STAGE_STATUSES = ("pending", "running", "succeeded", "failed", "skipped")
APPROVAL_DECISIONS = ("approved", "rejected")


class Base(DeclarativeBase):
    pass


class ProjectRow(Base):
    __tablename__ = "projects"

    slug: Mapped[str] = mapped_column(String(64), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(120))
    export_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime)


class StyleVersionRow(Base):
    __tablename__ = "style_versions"

    style_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    version: Mapped[str] = mapped_column(String(32), primary_key=True)
    content_hash: Mapped[str] = mapped_column(String(64))
    registered_at: Mapped[datetime] = mapped_column(DateTime)


class AssetRow(Base):
    __tablename__ = "assets"
    __table_args__ = (
        CheckConstraint(f"status IN ({STATUS_SQL})", name="ck_assets_status"),
        CheckConstraint(f"priority IN ({PRIORITY_SQL})", name="ck_assets_priority"),
        CheckConstraint(f"autonomy IN ({AUTONOMY_SQL})", name="ck_assets_autonomy"),
    )

    asset_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    category: Mapped[str] = mapped_column(String(64))
    subcategory: Mapped[str | None] = mapped_column(String(64), nullable=True)
    project_slug: Mapped[str | None] = mapped_column(
        ForeignKey("projects.slug", ondelete="RESTRICT"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(32))
    pipeline: Mapped[str] = mapped_column(String(64))
    priority: Mapped[str] = mapped_column(String(16))
    autonomy: Mapped[str] = mapped_column(String(16))
    metadata_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime)


class AssetVersionRow(Base):
    """One immutable production snapshot of an asset. Rows are never updated or deleted (see triggers)."""

    __tablename__ = "asset_versions"
    __table_args__ = (
        UniqueConstraint("asset_id", "version_number", name="uq_asset_versions_number"),
        ForeignKeyConstraint(
            ["style_id", "style_version"],
            ["style_versions.style_id", "style_versions.version"],
            name="fk_asset_versions_style",
        ),
        CheckConstraint("version_number >= 1", name="ck_asset_versions_number"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    asset_id: Mapped[str] = mapped_column(ForeignKey("assets.asset_id", ondelete="RESTRICT"))
    version_number: Mapped[int] = mapped_column(Integer)
    spec_json: Mapped[str] = mapped_column(Text)
    spec_hash: Mapped[str] = mapped_column(String(64))
    style_id: Mapped[str] = mapped_column(String(64))
    style_version: Mapped[str] = mapped_column(String(32))
    style_content_hash: Mapped[str] = mapped_column(String(64))
    resolved_style_hash: Mapped[str] = mapped_column(String(64))
    pipeline_version: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime)


class JobRow(Base):
    __tablename__ = "jobs"
    __table_args__ = (CheckConstraint(f"state IN ({STATUS_SQL})", name="ck_jobs_state"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    asset_version_id: Mapped[int] = mapped_column(ForeignKey("asset_versions.id", ondelete="RESTRICT"))
    state: Mapped[str] = mapped_column(String(32))
    input_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime)


class JobStageRow(Base):
    __tablename__ = "job_stages"
    __table_args__ = (
        UniqueConstraint("job_id", "stage_name", "attempt", name="uq_job_stages_attempt"),
        CheckConstraint("attempt >= 1", name="ck_job_stages_attempt"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="RESTRICT"))
    stage_name: Mapped[str] = mapped_column(String(64))
    attempt: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16))
    input_hash: Mapped[str] = mapped_column(String(64))
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    error_json: Mapped[str | None] = mapped_column(Text, nullable=True)


class JobEventRow(Base):
    """Append-only execution history."""

    __tablename__ = "job_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="RESTRICT"))
    stage_id: Mapped[int | None] = mapped_column(ForeignKey("job_stages.id", ondelete="RESTRICT"), nullable=True)
    event_type: Mapped[str] = mapped_column(String(64))
    payload_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime)


class ArtifactRow(Base):
    __tablename__ = "artifacts"
    __table_args__ = (
        UniqueConstraint("asset_version_id", "relative_path", name="uq_artifacts_path"),
        CheckConstraint("size_bytes >= 0", name="ck_artifacts_size"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    asset_version_id: Mapped[int] = mapped_column(ForeignKey("asset_versions.id", ondelete="RESTRICT"))
    job_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id", ondelete="RESTRICT"), nullable=True)
    kind: Mapped[str] = mapped_column(String(64))
    relative_path: Mapped[str] = mapped_column(String(512))
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime)


class ApprovalRow(Base):
    """Append-only human approval and rejection records."""

    __tablename__ = "approvals"
    __table_args__ = (
        CheckConstraint(f"decision IN ({_in(list(APPROVAL_DECISIONS))})", name="ck_approvals_decision"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    asset_version_id: Mapped[int] = mapped_column(ForeignKey("asset_versions.id", ondelete="RESTRICT"))
    decision: Mapped[str] = mapped_column(String(16))
    actor: Mapped[str] = mapped_column(String(120))
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)


class PublicationRow(Base):
    """Append-only record of an approved version published into a game project's destination."""

    __tablename__ = "publications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    asset_version_id: Mapped[int] = mapped_column(ForeignKey("asset_versions.id", ondelete="RESTRICT"))
    project_slug: Mapped[str] = mapped_column(ForeignKey("projects.slug", ondelete="RESTRICT"))
    destination_path: Mapped[str] = mapped_column(String(512))
    bundle_digest: Mapped[str] = mapped_column(String(64))
    manifest_sha256: Mapped[str] = mapped_column(String(64))
    destination_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    published_at: Mapped[datetime] = mapped_column(DateTime)


class ProviderRow(Base):
    """Provider references. Holds names of environment variables only, never secret values."""

    __tablename__ = "providers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    kind: Mapped[str] = mapped_column(String(32))
    config_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime)
