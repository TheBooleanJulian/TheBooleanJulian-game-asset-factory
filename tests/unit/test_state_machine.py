import pytest

from tbj_asset_factory.contracts.common import AssetStatus as S
from tbj_asset_factory.core.dag import GraphError, Stage, order_stages
from tbj_asset_factory.core.state import SETTLED, InvalidTransition, check_transition


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (S.queued, S.researching),
        (S.researching, S.generating),
        (S.generating, S.validating),
        (S.validating, S.awaiting_approval),
        (S.validating, S.revision_required),
        (S.awaiting_approval, S.approved),
        (S.awaiting_approval, S.revision_required),
        (S.approved, S.publishing),
        (S.failed, S.queued),
        (S.generating, S.queued),
        (S.generating, S.generating),
    ],
)
def test_allowed_moves(current: S, target: S) -> None:
    check_transition(current, target)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (S.queued, S.approved),  # no skipping QA
        (S.researching, S.awaiting_approval),  # no skipping generation or validation
        (S.generating, S.approved),  # approval needs awaiting_approval
        (S.validating, S.approved),
        (S.revision_required, S.approved),
        (S.published, S.queued),
        (S.cancelled, S.queued),
        (S.approved, S.queued),
    ],
)
def test_refused_moves(current: S, target: S) -> None:
    with pytest.raises(InvalidTransition):
        check_transition(current, target)


def test_failure_is_reachable_from_every_running_state() -> None:
    for state in (S.queued, S.researching, S.generating, S.validating):
        check_transition(state, S.failed)


def test_settled_states_are_the_finished_ones() -> None:
    assert S.awaiting_approval in SETTLED
    assert S.revision_required in SETTLED
    assert S.researching not in SETTLED


def _noop() -> None:
    return None


def test_stages_are_ordered_by_dependency() -> None:
    stages = [
        Stage("review", S.validating, _noop, ("reference",)),
        Stage("reference", S.generating, _noop, ("research", "geometry")),
        Stage("geometry", S.generating, _noop),
        Stage("research", S.researching, _noop),
    ]
    names = [stage.name for stage in order_stages(stages)]
    assert names.index("research") < names.index("reference")
    assert names.index("geometry") < names.index("reference")
    assert names.index("reference") < names.index("review")


def test_unknown_dependency_is_refused() -> None:
    with pytest.raises(GraphError, match="unknown stage"):
        order_stages([Stage("review", S.validating, _noop, ("missing",))])


def test_cycle_is_refused() -> None:
    with pytest.raises(GraphError, match="cycle"):
        order_stages([Stage("a", S.researching, _noop, ("b",)), Stage("b", S.researching, _noop, ("a",))])


def test_duplicate_stage_is_refused() -> None:
    with pytest.raises(GraphError, match="duplicate"):
        order_stages([Stage("a", S.researching, _noop), Stage("a", S.researching, _noop)])
