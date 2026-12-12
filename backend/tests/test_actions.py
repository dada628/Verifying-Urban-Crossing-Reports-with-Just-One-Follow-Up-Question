"""Round 09. Real replay invariants, separate from synthetic rule exercises."""
import pytest

from backend.app.offline import replay
from backend.app.policy import EXAMPLES
from backend.app.snapshots import Snapshots
from backend.tests.test_validator import later


def test_b_risk_matches_outcome():
    packet = replay(later())
    assert packet.decision.reason_codes == ["HIGH_OBSTRUCTION_RISK"]
    assert packet.signals.high_obstruction_risk


def test_catalog_has_no_decision_switches():
    for entry in EXAMPLES.values():
        assert not hasattr(entry, "direct") and not hasattr(entry, "obstruction")


def test_cost_breakdown_audited():
    audit = {}
    p = replay(Snapshots().initial(5522687), audit=audit)
    assert p.decision.pending_actions == ["LN"]
    assert audit["plan"]["total_cost"] == 1
    assert audit["plan"]["direct_refs"] == ["o1"]
