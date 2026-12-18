"""R25 drill, excluded from both international pools."""
import json
from itertools import permutations
import pytest
from backend.app import t02
from backend.app.offline import replay
from backend.app.t02.gate import competition_drill
from backend.evaluation import strategies as s
from backend.evaluation.development import development

IDS = ("q_crossing_coverage", "q_location", "q_works_scope")


def drill():
    return next(development()).model_copy(update=dict(case_id="competition", pool="synthetic",
        review=competition_drill(), event_group_id="competition"))


def candidates():
    packet = replay(competition_drill())
    gate = t02.AnswerabilityGate.check(packet.review, packet.extraction, "CONTINUE")
    data, _ = t02.messages(gate, packet.extraction)
    return data, json.loads(t02.fixture(data))


def test_fixed_order():
    data, body = candidates()
    qs, _ = t02.validate(json.dumps(body), data)
    for q in qs:
        assert s.by_field([q]) == q
    assert s.by_field([]) is None


@pytest.mark.parametrize("ids", [p for n in (1,2,3) for p in permutations(IDS,n)])
def test_strategy_drill(ids, monkeypatch):
    _, body = candidates()
    index = {q["question_id"]:q for q in body["candidates"]}
    body["candidates"] = [index[k] for k in ids]
    monkeypatch.setattr(t02, "fixture", lambda _:json.dumps(body))
    rows = [s.run(drill(), name, "drill") for name in ("Main","No-Gain-Ranker","Text-Only","B1")]
    for row in rows:
        assert not row.violations, (row.strategy, row.violations)
        assert row.guarded.state == "ASK" and row.total_cost == 4
    assert rows[1].guarded.question.question_id == next(k for k in IDS if k in ids)
    assert rows[0].guarded.question == rows[2].guarded.question
    assert rows[0].guarded.question.question_id == next(k for k in (IDS[0],IDS[2],IDS[1]) if k in ids)
    assert len({next(c.payload.encode() for c in row.pre_rank if c.field=="pre_rank_payload") for row in rows[:2]})==1


@pytest.mark.parametrize("bad",["q_date","q_alias","q_works_scope"])
def test_alias_rejected(bad):
    row=s.run(drill(),"Main","drill")
    raw=row.raw.model_copy(deep=True)
    raw.question.question_id=bad
    assert "UNREVIEWED_QUESTION" in s.guard(raw,drill().review,row.gate,
        type("Signals",(),{"direct_action":None}))


@pytest.mark.parametrize("field,bad", [
    ("en","When was your visit?"), ("missing_fact","works_scope"), ("catalog_id","cat_works_scope_1.0"),
    ("question_id","q_date"),("evidence_refs",["future"]),("fallback_branches",["NO_REPLY"]),
    ("gain",2),("source_level","VERIFIED_MATERIAL"),("state","ASK")])
def test_t02_rejected_before_ranking(field,bad):
    data, body=candidates()
    q=next(c for c in body["candidates"] if c["question_id"]=="q_location")
    qs, checks=t02.validate(json.dumps(dict(body,candidates=[dict(q,**{field:bad})])),data)
    assert not qs and checks[0].code!="ACCEPTED"


def test_duplicate_and_scope():
    data, body=candidates()
    q=body["candidates"][0]
    for change in [dict(candidates=[q,q]),dict(note_id=10001)]:
        assert not t02.validate(json.dumps(dict(body,**change)),data)[0]
    qs,_=t02.validate(json.dumps(body),data)
    for item in [qs[0],qs[0].model_copy(update={"question_id":"q_alias"})]:
        with pytest.raises(ValueError,match="INVALID_FIELD_BINDING"):
            s.rank_validated([qs[0],item])
    assert not t02.validate(json.dumps(body),dict(data,unknowns=[]))[0]
    assert not t02.validate(json.dumps(body),dict(data,actions=[]))[0]

