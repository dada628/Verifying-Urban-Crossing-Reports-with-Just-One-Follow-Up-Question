"""R11 production cutoffs, diagnostics, and persistence checks."""
import pytest

from backend.app.offline import replay
from backend.app.snapshots import Snapshots
from backend.app.t02.gate import observer_drill


@pytest.mark.parametrize("scene,winner", [("public", None), ("verified", "q_location"), ("east", "q_location")])
def test_auditable_winner(scene, winner):
    store = Snapshots()
    r = observer_drill(store) if scene == "verified" else store.initial(5598799 if scene == "public" else "CN-01")
    audit = {}
    p = replay(r, audit=audit)
    rank = audit["plan"]["ranking"]
    assert rank["winner"] == winner == p.decision.question_id
    assert rank["full_actions"] == p.decision.pending_actions == ["L0","LN","T","R"]
    assert rank["total_cost"] == 4 and r.asked_count == 0
    assert audit["t02"]["fixture_calls"] == int(bool(winner))
    assert not p.decision.withdrawn_action_ids
    if winner:
        q, = rank["scores"]
        assert q["min_informative_gain"] == 1
        assert [x["gain"] for x in q["branch_matrix"]] == [1,1,0,0,0,0,0]
    else:
        assert rank["scores"] == [] and rank["reason"] == "RESPONDER_CAPABILITY_UNKNOWN"
