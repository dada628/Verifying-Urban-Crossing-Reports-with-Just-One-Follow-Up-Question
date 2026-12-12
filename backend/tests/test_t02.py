"""Round 10. No external calls or sends in this suite."""
import pytest

from backend.app.offline import replay
from backend.app.snapshots import Snapshots


@pytest.mark.parametrize("note,reason,count", [
    (5598799, "RESPONDER_CAPABILITY_UNKNOWN", 0),
    (4927158, "RESPONDER_CAPABILITY_UNKNOWN", 0),
    ("CN-01", "ELIGIBLE", 1),
])
def test_candidate_boundary(note, reason, count):
    audit = {}
    packet = replay(Snapshots().initial(note), audit=audit)
    assert bool(packet.candidate) == bool(count)
    receipt = audit["t02"]
    assert receipt["gate"]["reason"] == reason
    assert receipt["fixture_calls"] == len(receipt["candidates"]) == count
    assert receipt["network_calls"] == receipt["sent"] == receipt["replies"] == 0
    assert packet.decision.pending_actions == ["L0", "LN", "T", "R"]
    assert not packet.decision.withdrawn_action_ids
