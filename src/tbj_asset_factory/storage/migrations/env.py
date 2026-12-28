"""Alembic environment. Runs through storage.database.migrate, which supplies the connection."""

from __future__ import annotations

from alembic import context

from tbj_asset_factory.storage.tables import Base

config = context.config
target_metadata = Base.metadata


def run_migrations() -> None:
    connection = config.attributes.get("connection")
    if connection is None:
        raise RuntimeError("run migrations through tbj_asset_factory.storage.database.migrate")

    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        render_as_batch=True,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


run_migrations()
