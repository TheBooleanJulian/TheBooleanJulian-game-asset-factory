"""Publication records. Rows are appended, never updated or deleted (enforced by triggers)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Engine, select
from sqlalchemy.orm import sessionmaker

from tbj_asset_factory.core.clock import utc_now
from tbj_asset_factory.storage.tables import AssetVersionRow, ProjectRow, PublicationRow


class PublicationStoreError(RuntimeError):
    """A publication could not be recorded."""


@dataclass(frozen=True)
class PublicationRecord:
    id: int
    asset_id: str
    version_number: int
    project: str
    destination_path: str
    bundle_digest: str
    manifest_sha256: str
    destination_ref: str | None
    published_at: str


class PublicationStore:
    def __init__(self, engine: Engine) -> None:
        self._sessions = sessionmaker(bind=engine, expire_on_commit=False)

    def record(
        self,
        *,
        asset_id: str,
        version_number: int,
        project_slug: str,
        destination_path: str,
        bundle_digest: str,
        manifest_sha256: str,
        destination_ref: str | None,
    ) -> PublicationRecord:
        with self._sessions.begin() as session:
            version = session.scalars(
                select(AssetVersionRow).where(
                    AssetVersionRow.asset_id == asset_id,
                    AssetVersionRow.version_number == version_number,
                )
            ).first()
            if version is None:
                raise PublicationStoreError(f"no version {version_number} for asset '{asset_id}'")
            if session.get(ProjectRow, project_slug) is None:
                raise PublicationStoreError(f"project '{project_slug}' is not registered")
            row = PublicationRow(
                asset_version_id=version.id,
                project_slug=project_slug,
                destination_path=destination_path,
                bundle_digest=bundle_digest,
                manifest_sha256=manifest_sha256,
                destination_ref=destination_ref,
                published_at=utc_now(),
            )
            session.add(row)
            session.flush()
            return _record(row, asset_id, version_number)

    def find(self, asset_id: str, version_number: int, project_slug: str) -> PublicationRecord | None:
        with self._sessions() as session:
            row = session.scalars(
                select(PublicationRow)
                .join(AssetVersionRow, PublicationRow.asset_version_id == AssetVersionRow.id)
                .where(
                    AssetVersionRow.asset_id == asset_id,
                    AssetVersionRow.version_number == version_number,
                    PublicationRow.project_slug == project_slug,
                )
                .order_by(PublicationRow.id.desc())
                .limit(1)
            ).first()
            return None if row is None else _record(row, asset_id, version_number)

    def list_for_asset(self, asset_id: str) -> list[PublicationRecord]:
        with self._sessions() as session:
            rows = session.scalars(
                select(PublicationRow)
                .join(AssetVersionRow, PublicationRow.asset_version_id == AssetVersionRow.id)
                .where(AssetVersionRow.asset_id == asset_id)
                .order_by(PublicationRow.id)
            ).all()
            records: list[PublicationRecord] = []
            for row in rows:
                version = session.get(AssetVersionRow, row.asset_version_id)
                records.append(_record(row, asset_id, version.version_number if version else 0))
            return records


def _record(row: PublicationRow, asset_id: str, version_number: int) -> PublicationRecord:
    return PublicationRecord(
        id=row.id,
        asset_id=asset_id,
        version_number=version_number,
        project=row.project_slug,
        destination_path=row.destination_path,
        bundle_digest=row.bundle_digest,
        manifest_sha256=row.manifest_sha256,
        destination_ref=row.destination_ref,
        published_at=_iso(row.published_at),
    )


def _iso(value: datetime) -> str:
    return value.isoformat(timespec="seconds") + "Z"
