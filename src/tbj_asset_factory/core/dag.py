"""Stage graph for one job: dependency order, execution with checkpoints, and resume after failure.

A stage that succeeded earlier in the same job, with the same input hash, is not run again. A failed job resumes
from its first stage that did not succeed. Stage functions must be safe to call again; the vehicle stages are,
because their outputs are idempotent per version.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from tbj_asset_factory.contracts.common import AssetStatus
from tbj_asset_factory.storage.jobs import JobStore


class GraphError(ValueError):
    """The stage graph is malformed: duplicate names, unknown dependencies or a cycle."""


@dataclass(frozen=True)
class Stage:
    name: str
    state: AssetStatus
    run: Callable[[], None]
    depends_on: tuple[str, ...] = ()


@dataclass(frozen=True)
class StageRun:
    ran: tuple[str, ...]
    reused: tuple[str, ...]
    failed_stage: str | None
    error: str | None


def order_stages(stages: Sequence[Stage]) -> list[Stage]:
    by_name: dict[str, Stage] = {}
    for stage in stages:
        if stage.name in by_name:
            raise GraphError(f"duplicate stage '{stage.name}'")
        by_name[stage.name] = stage
    for stage in stages:
        for dependency in stage.depends_on:
            if dependency not in by_name:
                raise GraphError(f"stage '{stage.name}' depends on unknown stage '{dependency}'")

    ordered: list[Stage] = []
    done: set[str] = set()
    visiting: set[str] = set()

    def visit(name: str) -> None:
        if name in done:
            return
        if name in visiting:
            raise GraphError(f"dependency cycle through stage '{name}'")
        visiting.add(name)
        for dependency in by_name[name].depends_on:
            visit(dependency)
        visiting.discard(name)
        done.add(name)
        ordered.append(by_name[name])

    for stage in stages:
        visit(stage.name)
    return ordered


def execute_stages(store: JobStore, job_id: int, stages: Sequence[Stage], input_hash: str) -> StageRun:
    ran: list[str] = []
    reused: list[str] = []
    for stage in order_stages(stages):
        store.move(job_id, stage.state)
        if store.reused(job_id, stage.name, input_hash):
            reused.append(stage.name)
            store.event(job_id, "stage_reused", {"stage": stage.name})
            continue

        stage_id = store.begin_stage(job_id, stage.name, input_hash)
        try:
            stage.run()
        except Exception as exc:  # the failure is recorded on the stage and the job; the job stops here
            message = f"{type(exc).__name__}: {exc}"
            store.finish_stage(stage_id, error=message)
            store.move(job_id, AssetStatus.failed)
            return StageRun(tuple(ran), tuple(reused), stage.name, message)
        store.finish_stage(stage_id, error=None)
        ran.append(stage.name)
    return StageRun(tuple(ran), tuple(reused), None, None)
