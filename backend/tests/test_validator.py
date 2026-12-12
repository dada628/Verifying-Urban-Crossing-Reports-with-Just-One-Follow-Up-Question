"""Round 08. Guard invariants independent of model compliance."""
import json

import pytest

from backend.app.offline import replay
from backend.app.schemas import Handoff, LockReceipt, ReviewPacket
from backend.app.snapshots import ROOT, Snapshots


def later():
    data = ROOT / "backend/tests/data"
    return Snapshots().after_lock(LockReceipt.model_validate_json((data/"lock.json").read_bytes()),
                                  Handoff.model_validate_json((data/"t04.json").read_bytes()))


@pytest.mark.parametrize("is_b", [False, True])
def test_appendix_g_ids(is_b):
    packet = replay(later() if is_b else Snapshots().initial(4927158))
    assert packet.decision.support_refs == ["o1", "o2"] + (["o4", "o5"] if is_b else [])
    assert packet.handoff.evidence == ["n1", "n2"] + (["b2", "b3a", "b3"] if is_b else [])
    if is_b:
        history = next(o for o in packet.extraction.observations if o.id == "o3")
        assert history.timeline_only and history.refs[0].quote == ""
        o5 = next(o for o in packet.extraction.observations if o.id == "o5")
        assert [r.segment_id for r in o5.refs] == ["b3a", "b3"]


def test_removing_actions_on_wait_must_fail():
    raw = replay(Snapshots().initial(4927158)).model_dump()
    raw["decision"]["pending_actions"] = ["L0"]
    with pytest.raises(ValueError):
        ReviewPacket.model_validate(raw)


def test_dropping_support_and_evidence_together_must_fail():
    raw = replay(Snapshots().initial(5587611)).model_dump()
    raw["decision"]["support_refs"] = ["o1"]
    raw["handoff"]["evidence"] = ["n1"]
    with pytest.raises(ValueError):
        ReviewPacket.model_validate(raw)


def test_bad_json_exhaustion_returns_wait(monkeypatch):
    attempts = []

    def broken(payload):
        attempts.append(payload)
        return '{"note_id":5587611,"poison":"invented quote"'

    monkeypatch.setattr("backend.app.t01.fixture", broken)
    audit = {}
    packet = replay(Snapshots().initial(5587611), audit=audit)
    assert len(attempts) == 2 and attempts[0] == attempts[1]
    assert packet.handoff.state == "WAIT" and not packet.handoff.question
    assert packet.handoff.evidence == ["n1", "n2a", "n2b"]
    assert "MODEL_INVALID_OUTPUT_EXHAUSTED" in packet.decision.reason_codes
    assert "invented quote" not in json.dumps(audit)
