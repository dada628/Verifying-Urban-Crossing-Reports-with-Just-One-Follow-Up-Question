"""The arithmetic accepts multisets. A signed matrix still needs exact canonical rows."""
from itertools import permutations
from unittest.mock import patch

import pytest

from backend.app import ranker
from backend.app.action_costs import FULL_ACTIONS, canonicalize_actions, cost
from backend.app.offline import replay
from backend.app.snapshots import Snapshots
from backend.app.t02.gate import observer_drill
from scripts.reprice_r11 import compute


def test_matrix_is_identical_except_original_order():
    q = replay(observer_drill(Snapshots())).candidate
    for seq in permutations(FULL_ACTIONS):
        actions = [seq[0], *seq]
        raw = actions.copy()
        [score], order = ranker.compare([q], actions, ["o1"])
        row = score.branch_matrix[0]
        assert order == ["q_location"] and actions == raw == score.normalized_from_order
        assert row.full_actions == list(FULL_ACTIONS)
        assert row.remaining_actions == ["L0", "T", "R"]
        assert cost(actions) == 4 and row.remaining_cost == 3
        check = compute([q.model_dump()], actions, ["o1"], matrix_version=row.matrix_version)
        assert [score.model_dump(mode="json")] == check["scores"]
        with pytest.raises(ValueError, match="MATRIX_MISMATCH"):
            type(row).model_validate(dict(row.model_dump(), full_actions=list(reversed(FULL_ACTIONS))))


@pytest.mark.parametrize("bad", [["L0", "UNKNOWN"], [None], [["T"]], [1], "T"])
def test_unknown_action_is_not_silently_discarded(bad):
    with pytest.raises(ValueError, match="UNKNOWN_ACTION"):
        canonicalize_actions(bad)
    with pytest.raises(ValueError, match="UNKNOWN_ACTION"):
        cost(bad)


def test_repeated_action_does_not_replace_missing_action():
    q = replay(observer_drill(Snapshots())).candidate
    with pytest.raises(ValueError, match="MATRIX_MISMATCH"):
        ranker.compare([q], ["T", "R", "L0", "L0"], ["o1"])
    with patch.dict(ranker.HANDLERS, retain_all=lambda full: list(full)[1:]):
        with pytest.raises(ValueError, match="UNSAFE_FALLBACK"):
            ranker.compare([q], list(reversed(FULL_ACTIONS)), ["o1"])
