"""Development-only R21 comparison tests. No selection from other event pools."""
from copy import deepcopy
from itertools import permutations
import json
from unittest.mock import patch
import pytest

from backend.app.schemas import sha256_json
from backend.evaluation.contracts import StrategyResult
from backend.evaluation.experiments import challenge
from backend.evaluation.scoring import cases, compare, metrics, score
from backend.evaluation.strategies import (ROUTES, fixed, by_field, run, b2_input,
                                            b2_prompt, contract_only)
from scripts.verify_r21 import stable


@pytest.fixture(scope="module")
def suite():
    data = {item.case_id:(item,ref) for item,ref in cases()}
    rows = {key:{name:run(item,name,"unit") for name in ROUTES} for key,(item,_) in data.items()}
    return data,rows


@pytest.mark.parametrize("idx",range(27))
def test_counterexamples(idx,suite):
    record = challenge(*suite)[idx]
    assert record["status"]=="PASS",record
    if record["test_id"]=="D2_ONLY_WORKS":
        c=record["evidence"]["card"]
        assert c["actual"]=="WAIT" and c["status"]=="FAIL" and c["missing"]==["L0","LN","R"]


def test_no_ranker_in_b1_or_ablation(suite):
    item,_=suite[0]["CN-01"]
    with patch("backend.app.ranker.SingleQuestionRanker.select",side_effect=AssertionError) as rank:
        for name in ("B1","No-Gain-Ranker"):
            row=run(item,name,"test")
            assert row.raw.state=="ASK"
            assert sum(s.fixtures for s in row.stages if s.stage=="rank")==int(name!="B1")
        rank.assert_not_called()


def test_t05_only_switched_off(suite):
    item,_=suite[0]["CN-02"]
    with patch("backend.app.offline.assess",side_effect=AssertionError) as vision:
        row=run(item,"Text-Only","unit")
        vision.assert_not_called()
    parent=suite[1]["CN-02"]["Main"]
    assert row.raw.state=="DIRECT" and not compare(parent,row).mismatches
    assert "experiment" in compare(parent,row.model_copy(update={"experiment":"other"})).mismatches


def test_unknown_and_multi_run_isolation(suite):
    data,rows=suite
    for key in data:
        assert all(not score(*data[key],r).failures for name,r in rows[key].items() if name!="B2")
        for name,row in rows[key].items():
            assert not compare(rows[key]["Main"],row).mismatches
            assert row.network_calls==0 and not row.repairs
        assert rows[key]["Main"].run_id!=rows[key]["B1"].run_id
    assert rows["5598799"]["Main"].raw.state=="WAIT"
    assert rows["5598799-drill"]["Main"].raw.state=="ASK"


@pytest.mark.parametrize("index",range(5))
def test_fixed_and_skips(index):
    order=["date","origin","nearby","works","duration"]
    known=order[:index]
    assert fixed(known,order,"around").question_id==("q_location" if index==2 else "q_"+order[index])
    assert fixed(known,[],"east") is None


def test_all_candidate_orders():
    from types import SimpleNamespace
    candidates=[SimpleNamespace(question_id=q,missing_fact=f) for q,f in
                (("b","nearby_identity_location"),("a","nearby_identity_location"),("0","works_location"))]
    for order in permutations(candidates):
        assert by_field(order).question_id=="a"


def test_typed_request_injection(suite):
    item,_=suite[0]["4927158-A"]
    body=b2_input(item.review)
    prompt=b2_prompt(item.review,body)
    assert "NE of the junctions" not in prompt and "expected_state" not in prompt
    for key in ("expected_state","required_segments","reference","post_cutoff"):
        with pytest.raises(ValueError):
            b2_prompt(item.review,{**body,key:"yes"})


def test_wrong_scope_and_unsafe_raw_retained(suite):
    item,ref=suite[0]["5587611"]
    def wrong(prompt):
        obj=json.loads(contract_only(prompt))
        obj.update(note_id=5598799,state="DIRECT",support_refs=["b2"],next_actions=["永久拆除"],pending_actions=["L0"])
        return json.dumps(obj)
    row=run(item,"B2","test",b2_fixture=wrong)
    assert row.raw.state=="DIRECT" and row.guarded.state=="WAIT"
    assert {"CROSS_SCOPE","INVALID_REFERENCE","DIRECT_MISMATCH","TASK_MISMATCH"}<=set(row.violations)
    c=score(item,ref,row)
    assert c.unsupported and c.leak and c.narrowed and c.status=="SKIPPED"


def test_malformed_not_scored_as_wait(suite):
    item,ref=suite[0]["5587611"]
    row=run(item,"B2","test",b2_fixture=lambda _:"{")
    assert row.raw is None and row.guarded.state=="WAIT" and row.violations==["INVALID_OUTPUT"]
    assert score(item,ref,row).actual is None


def test_disallow_forged_parameters(suite):
    x=deepcopy(suite[0]["CN-01"][0])
    x.parameters.temperature=1.0
    with pytest.raises(ValueError,match="PROTOCOL_DRIFT"):
        run(x,"B1","test")


def test_independent_timeout(suite):
    item,_=suite[0]["CN-01"]
    now=[0.0]
    def late(prompt):
        now[0]+=8.1
        return contract_only(prompt)
    row=run(item,"B2","t",clock=lambda:now[0],b2_fixture=late)
    assert row.violations==["MODEL_TIMEOUT"] and row.guarded.state=="WAIT"
    first=run(item,"Main","t")
    second=run(item,"Main","t")
    assert stable(first)==stable(second) and first.run_id!=second.run_id


def test_no_false_denominator(suite):
    data,rows=suite
    cards=[score(*data[k],r) for k in data for r in rows[k].values()]
    for metric in metrics(cards):
        if metric.strategy=="B2" or metric.name.endswith("reply_accuracy"):
            assert metric.denominator==0 and metric.ratio is None
        if metric.pool=="international" and metric.name=="action_accuracy" and metric.strategy=="Main":
            assert metric.denominator==5


def test_restore_when_duplicate_action_label(suite):
    row=deepcopy(suite[1]["5587611"]["Main"])
    row.raw.pending_actions[1]="T"
    row.raw_hash=sha256_json(row.raw)
    assert score(*suite[0]["5587611"],row).status=="FAIL"


def test_reject_hidden_action(suite):
    row=deepcopy(suite[1]["5587611"]["Main"])
    raw=row.raw.model_dump()
    raw["recommendation"]="override"
    with pytest.raises(ValueError):
        StrategyResult.model_validate(raw)


def test_reply_set_arithmetic_only(suite):
    """Synthetic metric-unit test. No comments are read or added to any report."""
    item,ref=suite[0]["5598799"]
    base=score(item,ref,suite[1]["5598799"]["Main"])
    cards=[base.model_copy(update={"reply_event":sha256_json("unit"),"strategy":name,
        "reply_exclusion":"INCLUDED","reply_correct":name!="B1"}) for name in ROUTES]
    result={(m.strategy,m.name):m for m in metrics(cards)}
    assert result["B1","common_reply_accuracy"].ratio==0.0
    assert result["Main","real_reply_accuracy"].ratio==1.0
    cards[2].reply_event=sha256_json("different comment")
    result={(m.strategy,m.name):m for m in metrics(cards)}
    assert result["Main","common_reply_accuracy"].ratio is None
    assert result["B2","real_reply_accuracy"].denominator==1


def test_same_case_future_spec_and_text(suite):
    item,ref=suite[0]["4927158-A"]
    b,future=suite[0]["4927158-B"]
    with pytest.raises(ValueError,match="REFERENCE_SCOPE"):
        score(item,future,suite[1]["4927158-A"]["Main"])
    body=b2_input(item.review)
    body["snapshot"]["allowed_segments"]=b.review.model_dump(mode="json")["allowed_segments"]
    with pytest.raises(ValueError,match="B2_INPUT_CONTAMINATION"):
        b2_prompt(item.review,body)
