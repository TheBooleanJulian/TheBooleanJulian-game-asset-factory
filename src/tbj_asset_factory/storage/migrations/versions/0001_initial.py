"""Initial schema: the ten tables from the implementation brief, plus append-only guards.

Revision ID: 0001_initial
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None

# Frozen copies of the vocabularies at the time of this migration. Do not edit after release.
ASSET_STATUSES = (
    "queued",
    "researching",
    "specifying",
    "generating",
    "validating",
    "awaiting_approval",
    "approved",
    "publishing",
    "published",
    "revision_required",
    "failed",
    "cancelled",
)
JOB_STAGE_STATUSES = ("pending", "running", "succeeded", "failed", "skipped")
APPROVAL_DECISIONS = ("approved", "rejected")
APPEND_ONLY_TABLES = ("asset_versions", "job_events", "approvals")


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


def upgrade() -> None:
    op.create_table(
        "projects",
        sa.Column("slug", sa.String(64), primary_key=True),
        sa.Column("display_name", sa.String(120), nullable=False),
        sa.Column("export_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )

    op.create_table(
        "style_versions",
        sa.Column("style_id", sa.String(64), nullable=False),
        sa.Column("version", sa.String(32), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("registered_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("style_id", "version"),
    )

    op.create_table(
        "assets",
        sa.Column("asset_id", sa.String(128), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("category", sa.String(64), nullable=False),
        sa.Column("subcategory", sa.String(64), nullable=True),
        sa.Column("project_slug", sa.String(64), sa.ForeignKey("projects.slug", ondelete="RESTRICT"), nullable=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("pipeline", sa.String(64), nullable=False),
        sa.Column("priority", sa.String(16), nullable=False),
        sa.Column("autonomy", sa.String(16), nullable=False),
        sa.Column("metadata_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(f"status IN ({_in(ASSET_STATUSES)})", name="ck_assets_status"),
        sa.CheckConstraint("priority IN ('low', 'normal', 'high')", name="ck_assets_priority"),
        sa.CheckConstraint("autonomy IN ('assisted', 'supervised', 'autonomous')", name="ck_assets_autonomy"),
    )

    op.create_table(
        "asset_versions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("asset_id", sa.String(128), sa.ForeignKey("assets.asset_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("spec_json", sa.Text(), nullable=False),
        sa.Column("spec_hash", sa.String(64), nullable=False),
        sa.Column("style_id", sa.String(64), nullable=False),
        sa.Column("style_version", sa.String(32), nullable=False),
        sa.Column("style_content_hash", sa.String(64), nullable=False),
        sa.Column("resolved_style_hash", sa.String(64), nullable=False),
        sa.Column("pipeline_version", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("asset_id", "version_number", name="uq_asset_versions_number"),
        sa.ForeignKeyConstraint(
            ["style_id", "style_version"],
            ["style_versions.style_id", "style_versions.version"],
            name="fk_asset_versions_style",
        ),
        sa.CheckConstraint("version_number >= 1", name="ck_asset_versions_number"),
    )

    op.create_table(
        "jobs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "asset_version_id",
            sa.Integer(),
            sa.ForeignKey("asset_versions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("state", sa.String(32), nullable=False),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(f"state IN ({_in(ASSET_STATUSES)})", name="ck_jobs_state"),
    )

    op.create_table(
        "job_stages",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("job_id", sa.Integer(), sa.ForeignKey("jobs.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("stage_name", sa.String(64), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("error_json", sa.Text(), nullable=True),
        sa.UniqueConstraint("job_id", "stage_name", "attempt", name="uq_job_stages_attempt"),
        sa.CheckConstraint("attempt >= 1", name="ck_job_stages_attempt"),
    )

    op.create_table(
        "job_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("job_id", sa.Integer(), sa.ForeignKey("jobs.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("stage_id", sa.Integer(), sa.ForeignKey("job_stages.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )

    op.create_table(
        "artifacts",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "asset_version_id",
            sa.Integer(),
            sa.ForeignKey("asset_versions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("job_id", sa.Integer(), sa.ForeignKey("jobs.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("kind", sa.String(64), nullable=False),
        sa.Column("relative_path", sa.String(512), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("asset_version_id", "relative_path", name="uq_artifacts_path"),
        sa.CheckConstraint("size_bytes >= 0", name="ck_artifacts_size"),
    )

    op.create_table(
        "approvals",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "asset_version_id",
            sa.Integer(),
            sa.ForeignKey("asset_versions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("decision", sa.String(16), nullable=False),
        sa.Column("actor", sa.String(120), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(f"decision IN ({_in(APPROVAL_DECISIONS)})", name="ck_approvals_decision"),
    )

    op.create_table(
        "providers",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(64), nullable=False, unique=True),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("config_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )

    # Append-only guards: history can be added but never rewritten or removed.
    for table in APPEND_ONLY_TABLES:
        op.execute(
            f"CREATE TRIGGER {table}_no_update BEFORE UPDATE ON {table} "
            f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END"
        )
        op.execute(
            f"CREATE TRIGGER {table}_no_delete BEFORE DELETE ON {table} "
            f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END"
        )


def downgrade() -> None:
    for table in APPEND_ONLY_TABLES:
        op.execute(f"DROP TRIGGER IF EXISTS {table}_no_update")
        op.execute(f"DROP TRIGGER IF EXISTS {table}_no_delete")
    for table in (
        "providers",
        "approvals",
        "artifacts",
        "job_events",
        "job_stages",
        "jobs",
        "asset_versions",
        "assets",
        "style_versions",
        "projects",
    ):
        op.drop_table(table)
