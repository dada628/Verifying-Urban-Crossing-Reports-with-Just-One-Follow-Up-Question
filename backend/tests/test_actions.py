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

def synthetic(text, quote, *, blocked=False, kind="WORKS_CLUE", number=5522687):
    """New observation under a separate test scope, never register it in Snapshots."""
    from backend.tests.test_t01 import drill
    from backend.app.schemas import ReviewInput, canonical_json, input_fingerprint
    from backend.app.validator import text_input
    from backend.app.t01.validation import SUMMARIES, merge
    from backend.app.routing import route
    data = drill(text).model_dump(mode="json")
    data.update(note_id=number, object_refs=[], responder_context={"observation_capability":"verified"})
    review = ReviewInput.model_validate(dict(data, input_fingerprint=input_fingerprint(data)))
    obs = dict(id="o1", source_level="REPORTER_CLAIM", kind=kind,
               summary=SUMMARIES[kind], refs=[dict(segment_id="n1",quote=quote)])
    raw = dict(note_id=number, cutoff_utc=review.cutoff_utc, scope="CROSSING",
               observations=[obs], unknowns=[], obstruction_hint=blocked)
    facts = merge(text_input(review, canonical_json(raw)))
    return review, facts, route(review, facts)[2]


@pytest.mark.parametrize("source,quote", [
    ("new asphalt", "new asphalt"), ("Road works nearby.", "Road works"),
    ("附近正在施工", "施工"), ("No scaffolding.", "scaffolding"),
    ("Is there a construction barrier?", "construction barrier"),
    ("脚手架已经拆除", "脚手架"), ("没有施工围挡", "施工围挡"),
    ("Scaffolding has been removed.", "Scaffolding"),
    ("围挡已拆除，施工结束。","围挡"), ("There is no longer any scaffolding.", "scaffolding"),
    ("施工围挡并未遮挡视线。", "施工围挡"),
])
def test_non_blockers(source, quote):
    _, _, plan = synthetic(source,quote)
    assert not plan.high_obstruction_risk and plan.gate == "CONTINUE"


@pytest.mark.parametrize("source,category", [
    ("施工围挡","BARRIER"), ("临时人行通道","TEMPORARY_PATH"),
    ("temporary pedestrian paths","TEMPORARY_PATH"), ("scaffolding","SCAFFOLD"),
    ("视线受阻","SIGHT_BLOCKED"), ("view is blocked","SIGHT_BLOCKED"),
    ("视线被遮挡","SIGHT_BLOCKED"), ("施工围挡遮住原点","BARRIER")])
def test_blockers(source,category):
    _, _, plan = synthetic(source,source,blocked=True)
    assert plan.gate == "OBSTRUCTION" and plan.reason == "HIGH_OBSTRUCTION_RISK"
    assert category in [r.reason for r in plan.risks] and plan.total_cost == 4


def test_change_id_and_change_evidence():
    offset = "Crossing set back from junction"
    a, _, first = synthetic(offset,offset,kind="POSITION_CLUE")
    b, _, second = synthetic(offset,offset,kind="POSITION_CLUE",number=5587611)
    assert a.note_id != b.note_id and a.input_fingerprint != b.input_fingerprint
    assert first.lines == second.lines and first.state == second.state == "DIRECT"
    assert first.lines[0].action == "LN" and not second.high_obstruction_risk
    c, _, third = synthetic("脚手架","脚手架",blocked=True)
    assert a.note_id == c.note_id and third.state == "WAIT" and third.total_cost == 4
    for s in (a,b,c):
        with pytest.raises(ValueError):
            replay(s)


@pytest.mark.parametrize("text", ["No crossing set back from junction.",
                                  "Possibly a crossing set back from junction.",
                                  "Is the crossing set back from junction?"])
def test_do_not_direct_an_uncertain_location(text):
    q = "crossing set back from junction"
    _, _, plan = synthetic(text,q,kind="POSITION_CLUE")
    assert plan.state == "WAIT" and not plan.direct_refs


def test_gate_before_eligible_question_and_full_e2_fallback():
    from backend.app.routing import route
    from backend.app.schemas import canonical_json
    from backend.app.t01.validation import merge, SUMMARIES
    from backend.app.validator import text_input
    p = replay(Snapshots().initial("CN-01"))
    from backend.app.schemas import ReviewInput, input_fingerprint
    data = p.review.model_dump(mode="json")
    data["allowed_segments"][0]["text"] += "施工围挡遮住原点，行人沿临时人行通道绕行。"
    data["source_tag"] = "SYNTHETIC_DRILL"
    s = ReviewInput.model_validate(dict(data, input_fingerprint=input_fingerprint(data)))
    raw = p.extraction.model_dump(exclude={"visual_cues","obstruction_signal"})
    raw["observations"].append(dict(id="o4", source_level="REPORTER_CLAIM", kind="WORKS_CLUE",
        summary=SUMMARIES["WORKS_CLUE"], refs=[dict(segment_id="n1",quote="施工围挡遮住原点，行人沿临时人行通道绕行")]))
    facts = merge(text_input(s, canonical_json(dict(raw, obstruction_hint=True))))
    signals,q,plan = route(s,facts)
    assert s.asked_count == 0 and s.responder_context.observation_capability == "verified"
    assert p.decision.state == "ASK" and q is None and signals.high_obstruction_risk
    assert plan.reason == "HIGH_OBSTRUCTION_RISK" and plan.state == "WAIT"
    assert [line.action for line in plan.lines] == ["L0","LN","T","R"] and plan.total_cost == 4
    assert {r.reason for r in plan.risks} == {"BARRIER","TEMPORARY_PATH"}
