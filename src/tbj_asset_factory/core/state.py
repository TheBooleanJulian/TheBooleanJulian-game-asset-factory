"""State machine shared by assets and jobs. The states are the AssetStatus values (brief section 8).

A move that is not listed here is refused, so a bug cannot skip QA or approval. Re-entering the current state is a
no-op. In-progress states may return to 'queued' when a run is interrupted and resumed.
"""

from __future__ import annotations

from tbj_asset_factory.contracts.common import AssetStatus as S

TRANSITIONS: dict[S, frozenset[S]] = {
    S.queued: frozenset({S.researching, S.failed, S.cancelled}),
    S.specifying: frozenset({S.researching, S.generating, S.failed, S.cancelled, S.queued}),
    S.researching: frozenset({S.generating, S.queued, S.failed, S.cancelled}),
    S.generating: frozenset({S.validating, S.queued, S.failed, S.cancelled}),
    S.validating: frozenset({S.awaiting_approval, S.revision_required, S.queued, S.failed, S.cancelled}),
    S.awaiting_approval: frozenset({S.approved, S.revision_required, S.cancelled}),
    S.approved: frozenset({S.publishing, S.revision_required}),
    S.publishing: frozenset({S.published, S.failed}),
    S.published: frozenset(),
    S.revision_required: frozenset({S.queued, S.cancelled}),
    S.failed: frozenset({S.queued, S.cancelled}),
    S.cancelled: frozenset(),
}

# States where a job has finished and a rerun with the same inputs changes nothing.
SETTLED: frozenset[S] = frozenset({S.awaiting_approval, S.approved, S.publishing, S.published, S.revision_required, S.cancelled})


class InvalidTransition(RuntimeError):
    """A state change that the state machine does not allow."""


def check_transition(current: str | S, target: str | S) -> None:
    current_state, target_state = S(current), S(target)
    if current_state == target_state:
        return
    if target_state not in TRANSITIONS[current_state]:
        raise InvalidTransition(f"cannot move from {current_state.value} to {target_state.value}")
