"""Job records: queue state, stage checkpoints, append-only events and human approvals.

Every state change goes through `check_transition`, so the asset and its job always move together and only along
the allowed paths. Events and approvals are appended, never updated.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from tbj_asset_factory.contracts.common import AssetStatus
from tbj_asset_factory.core.clock import utc_now
from tbj_asset_factory.core.state import SETTLED, check_transition
from tbj_asset_factory.storage.tables import ApprovalRow, AssetRow, AssetVersionRow, JobEventRow, JobRow, JobStageRow


class JobStoreError(RuntimeError):
    """A job operation was refused: missing record, or wrong state for the action."""


@dataclass(frozen=True)
class JobRecord:
    id: int
    asset_id: str
    version_number: int
    state: str
    input_hash: str

    @property
    def settled(self) -> bool:
        return AssetStatus(self.state) in SETTLED


@dataclass(frozen=True)
class StageSummary:
    name: str
    attempt: int
    status: str
    error: str | None


@dataclass(frozen=True)
class JobOverview:
    job: JobRecord
    stages: tuple[StageSummary, ...] = field(default_factory=tuple)


class JobStore:
    def __init__(self, engine: Engine) -> None:
        self._sessions = sessionmaker(bind=engine, expire_on_commit=False)

    def open_job(self, asset_id: str, version_number: int, input_hash: str) -> JobRecord:
        """Return the job for this version and input hash, creating it if needed. Same inputs resume the same job."""
        with self._sessions.begin() as session:
            version = _version(session, asset_id, version_number)
            asset = session.get(AssetRow, asset_id)
            job = session.scalars(
                select(JobRow)
                .where(JobRow.asset_version_id == version.id, JobRow.input_hash == input_hash)
                .order_by(JobRow.id.desc())
                .limit(1)
            ).first()
            if job is None:
                now = utc_now()
                job = JobRow(
                    asset_version_id=version.id,
                    state=AssetStatus.queued.value,
                    input_hash=input_hash,
                    created_at=now,
                    updated_at=now,
                )
                session.add(job)
                session.flush()
                _event(session, job.id, None, "job_created", {"version": version_number, "input_hash": input_hash})
                if asset.status != AssetStatus.queued.value:
                    _event(session, job.id, None, "asset_requeued", {"from": asset.status})
                    asset.status = AssetStatus.queued.value
                    asset.updated_at = now
            return _record(job, asset_id, version_number)

    def move(self, job_id: int, target: AssetStatus) -> None:
        """Move the job and its asset to `target`, if the state machine allows it."""
        with self._sessions.begin() as session:
            job = session.get(JobRow, job_id)
            if job is None:
                raise JobStoreError(f"no job {job_id}")
            version = session.get(AssetVersionRow, job.asset_version_id)
            asset = session.get(AssetRow, version.asset_id)
            check_transition(job.state, target)
            check_transition(asset.status, target)
            if job.state == target.value and asset.status == target.value:
                return
            now = utc_now()
            _event(session, job.id, None, "state_changed", {"from": job.state, "to": target.value})
            job.state = target.value
            job.updated_at = now
            asset.status = target.value
            asset.updated_at = now

    def reused(self, job_id: int, stage_name: str, input_hash: str) -> bool:
        with self._sessions.begin() as session:
            return (
                session.scalars(
                    select(JobStageRow.id).where(
                        JobStageRow.job_id == job_id,
                        JobStageRow.stage_name == stage_name,
                        JobStageRow.input_hash == input_hash,
                        JobStageRow.status == "succeeded",
                    )
                ).first()
                is not None
            )

    def begin_stage(self, job_id: int, stage_name: str, input_hash: str) -> int:
        with self._sessions.begin() as session:
            attempts = session.scalars(
                select(JobStageRow.attempt).where(JobStageRow.job_id == job_id, JobStageRow.stage_name == stage_name)
            ).all()
            stage = JobStageRow(
                job_id=job_id,
                stage_name=stage_name,
                attempt=max(attempts, default=0) + 1,
                status="running",
                input_hash=input_hash,
                started_at=utc_now(),
            )
            session.add(stage)
            session.flush()
            _event(session, job_id, stage.id, "stage_started", {"stage": stage_name, "attempt": stage.attempt})
            return stage.id

    def finish_stage(self, stage_id: int, error: str | None) -> None:
        with self._sessions.begin() as session:
            stage = session.get(JobStageRow, stage_id)
            stage.status = "failed" if error else "succeeded"
            stage.finished_at = utc_now()
            stage.error_json = json.dumps({"message": error}) if error else None
            _event(
                session,
                stage.job_id,
                stage.id,
                "stage_failed" if error else "stage_succeeded",
                {"stage": stage.stage_name, "error": error},
            )

    def event(self, job_id: int, event_type: str, payload: dict[str, Any]) -> None:
        with self._sessions.begin() as session:
            _event(session, job_id, None, event_type, payload)

    def decide(
        self,
        asset_id: str,
        version_number: int,
        decision: Literal["approved", "rejected"],
        actor: str,
        reason: str | None,
    ) -> str:
        """Record a human decision on a version that is awaiting approval. Returns the new asset state."""
        if not actor.strip():
            raise JobStoreError("an approval needs an actor name")
        if decision == "rejected" and not (reason and reason.strip()):
            raise JobStoreError("a rejection needs a reason")
        with self._sessions.begin() as session:
            version = _version(session, asset_id, version_number)
            job = _latest_job(session, version.id)
            if job is None or job.state != AssetStatus.awaiting_approval.value:
                state = job.state if job else "no job"
                raise JobStoreError(f"{asset_id} v{version_number} is not awaiting approval (state: {state})")
            session.add(
                ApprovalRow(
                    asset_version_id=version.id,
                    decision=decision,
                    actor=actor.strip(),
                    reason=reason.strip() if reason else None,
                    created_at=utc_now(),
                )
            )
            target = AssetStatus.approved if decision == "approved" else AssetStatus.revision_required
            asset = session.get(AssetRow, asset_id)
            check_transition(job.state, target)
            check_transition(asset.status, target)
            now = utc_now()
            _event(session, job.id, None, "decision", {"decision": decision, "actor": actor.strip()})
            job.state = target.value
            job.updated_at = now
            asset.status = target.value
            asset.updated_at = now
            return target.value

    def overview(self, asset_id: str) -> JobOverview | None:
        """The latest job of the asset's latest version, with its latest attempt of each stage."""
        with self._sessions.begin() as session:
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
            job = _latest_job(session, version.id)
            if job is None:
                return None
            stages = session.scalars(
                select(JobStageRow).where(JobStageRow.job_id == job.id).order_by(JobStageRow.id)
            ).all()
            latest: dict[str, JobStageRow] = {}
            for row in stages:
                latest[row.stage_name] = row
            summaries = tuple(
                StageSummary(
                    name=row.stage_name,
                    attempt=row.attempt,
                    status=row.status,
                    error=json.loads(row.error_json)["message"] if row.error_json else None,
                )
                for row in latest.values()
            )
            return JobOverview(job=_record(job, asset_id, version.version_number), stages=summaries)


def _version(session: Session, asset_id: str, version_number: int) -> AssetVersionRow:
    version = session.scalars(
        select(AssetVersionRow).where(
            AssetVersionRow.asset_id == asset_id, AssetVersionRow.version_number == version_number
        )
    ).first()
    if version is None:
        raise JobStoreError(f"no version {version_number} for asset '{asset_id}'")
    return version


def _latest_job(session: Session, version_id: int) -> JobRow | None:
    return session.scalars(
        select(JobRow).where(JobRow.asset_version_id == version_id).order_by(JobRow.id.desc()).limit(1)
    ).first()


def _record(job: JobRow, asset_id: str, version_number: int) -> JobRecord:
    return JobRecord(
        id=job.id,
        asset_id=asset_id,
        version_number=version_number,
        state=job.state,
        input_hash=job.input_hash,
    )


def _event(session: Session, job_id: int, stage_id: int | None, event_type: str, payload: dict[str, Any]) -> None:
    session.add(
        JobEventRow(
            job_id=job_id,
            stage_id=stage_id,
            event_type=event_type,
            payload_json=json.dumps(payload, sort_keys=True),
            created_at=utc_now(),
        )
    )
