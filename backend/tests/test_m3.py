"""R12: the matrix displayed, approved and saved must be the same object by value."""
import pytest
from backend.app.offline import replay
from backend.app.snapshots import Snapshots
from backend.app.t02.gate import observer_drill


@pytest.mark.parametrize("scene",["around","east"])
def test_complete_winner_contract(scene):
    s=Snapshots()
    r=observer_drill(s) if scene=="around" else s.initial("CN-01")
    audit={}
    p=replay(r,audit=audit)
    rank=audit["plan"]["ranking"]
    rows=rank["scores"][0]["branch_matrix"]
    assert p.decision.model_dump(mode="json")["branch_matrix"]==rows
    for b in rows:
        assert b["name"] and b["condition"] and b["strategy"]
        assert b["full_actions"]==p.decision.pending_actions and b["total_cost"]==4
        assert b["rule_version"]==rank["rule_version"] and b["question_id"]==p.decision.question_id
        assert b["evidence_refs"]==p.candidate.evidence_refs
        assert b["remaining_cost"]+b["gain"]==b["total_cost"]
