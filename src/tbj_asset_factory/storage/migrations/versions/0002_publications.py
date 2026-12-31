"""Publication records: where an approved version was published, with append-only guards.

Revision ID: 0002_publications
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_publications"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "publications",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "asset_version_id",
            sa.Integer(),
            sa.ForeignKey("asset_versions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "project_slug",
            sa.String(64),
            sa.ForeignKey("projects.slug", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("destination_path", sa.String(512), nullable=False),
        sa.Column("bundle_digest", sa.String(64), nullable=False),
        sa.Column("manifest_sha256", sa.String(64), nullable=False),
        sa.Column("destination_ref", sa.String(128), nullable=True),
        sa.Column("published_at", sa.DateTime(), nullable=False),
    )
    op.execute(
        "CREATE TRIGGER publications_no_update BEFORE UPDATE ON publications "
        "BEGIN SELECT RAISE(ABORT, 'publications is append-only'); END"
    )
    op.execute(
        "CREATE TRIGGER publications_no_delete BEFORE DELETE ON publications "
        "BEGIN SELECT RAISE(ABORT, 'publications is append-only'); END"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS publications_no_update")
    op.execute("DROP TRIGGER IF EXISTS publications_no_delete")
    op.drop_table("publications")
