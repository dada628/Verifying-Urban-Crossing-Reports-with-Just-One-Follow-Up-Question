"""Round 09. Real replay invariants, separate from synthetic rule exercises."""
import pytest

from backend.app.offline import replay
from backend.app.policy import EXAMPLES
from backend.app.snapshots import Snapshots
from backend.tests.test_validator import later
from backend.app import action_costs as costs


@pytest.mark.parametrize("m,expected", [(0,"L0"), (4.99,"L0"), (5,"L0"), (5.00001,"LN"),
                                        (29.99,"LN"), (30,"LN"), (30.00001,None)])
def test_distance(m, expected):
    assert costs.spatial_action(m) == expected


@pytest.mark.parametrize("m", [-1, float("nan"), float("inf"), True, "5"])
def test_distance_invalid(m):
    with pytest.raises(ValueError, match="INVALID_DISTANCE"):
        costs.spatial_action(m)


@pytest.mark.parametrize("original,altered", [('cost": 1','cost": 0'), ('max_m": 5','max_m": 9'),
                                              ('1.1','1.2'), ('"L0"','"LX"')])
def test_cost_freeze(tmp_path, monkeypatch, original, altered):
    path = tmp_path/"action_costs.json"
    path.write_bytes(costs.FILE.read_bytes().replace(original.encode(), altered.encode()))
    monkeypatch.setattr(costs,"FILE",path)
    with pytest.raises(ValueError, match="ACTION_RULES_MISMATCH"):
        costs.load_rules()


def test_cost_union():
    assert costs.cost(["L0","LN","T","T","R","R"]) == 4
    assert costs.cost([]) == 0
    with pytest.raises(ValueError, match="UNKNOWN_ACTION"):
        costs.cost(["L0","X"])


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
