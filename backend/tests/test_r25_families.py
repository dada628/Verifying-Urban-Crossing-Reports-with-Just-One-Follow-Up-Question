"""Exercise production generation, authorization, matrix selection and persistence."""
import json
import sqlite3
from contextlib import closing
from itertools import permutations
from types import SimpleNamespace

import pytest
from fastapi import Response

from backend import main
from backend.app import t02
from backend.app.offline import replay
from backend.app.t02.gate import competition_drill
from backend.app.t02.validation import COVERAGE, NEAR, SCOPE
from backend.app.t03 import binding
from backend.tests.test_workbench import local_db

ORDER = ["q_crossing_coverage", "q_works_scope", "q_location"]
WORK = ["L0", "LN", "T", "R"]


@pytest.fixture
def example():
    view = replay(competition_drill())
    gate = t02.AnswerabilityGate.check(view.review, view.extraction, "CONTINUE")
    data, _ = t02.messages(gate, view.extraction)
    return data, json.loads(t02.fixture(data))


@pytest.mark.parametrize("ids", list(permutations(ORDER)) + [tuple(ORDER[1:]), ("q_location",),
                                                          ("q_works_scope",), ("q_crossing_coverage",)])
def test_production_order_and_subsets(example, ids, monkeypatch):
    _, body = example
    index = {q["question_id"]: q for q in body["candidates"]}
    body["candidates"] = [index[k] for k in ids]
    monkeypatch.setattr(t02, "fixture", lambda payload: json.dumps(body))
    audit = {}
    result = replay(competition_drill(), audit=audit)
    rank, receipt = audit["plan"]["ranking"], audit["t02"]
    desired = [key for key in ORDER if key in ids]
    assert rank["order"] == desired and rank["winner"] == desired[0]
    assert all(c["code"] == "ACCEPTED" for c in receipt["checks"])
    assert rank["winner"] == result.handoff.question.question_id == result.decision.question_id
    assert result.decision.state == "ASK" and result.decision.pending_actions == WORK
    assert rank["total_cost"] == 4 and rank["full_actions"] == WORK
    assert not receipt["sent"] and not receipt["replies"] and not rank["asked_count"]
    assert receipt["fixture_calls"] == 1 and receipt["network_calls"] == 0
    assert "q_date" not in rank["order"]
    for score in rank["scores"]:
        offset = ORDER.index(score["question_id"])
        assert score["difficulty"] == [2, 2, 3][offset]
        assert score["normalized_from_order"] == WORK and score["min_informative_gain"] == 1
        assert len(score["branch_matrix"]) == 7 and score["fallback_safe"]
        for i, row in enumerate(score["branch_matrix"]):
            drop = ["L0", "T", "LN"][offset] if i < 2 else None
            assert row["remaining_actions"] == [unit for unit in WORK if unit != drop]
            assert row["gain"] == int(i < 2) and row["remaining_cost"] == 4 - row["gain"]
            assert row["handler"] == ("project" if i < 2 else "retain_all")


@pytest.mark.parametrize("field,value,allowed", [
    ("high_obstruction_risk", True, set()), ("verified_on_site", False, set()),
    ("asked_count", 1, set()), ("radius_m", 29, set()), ("origin_unbounded", False, {SCOPE, NEAR}),
    ("sector", "east", {NEAR, SCOPE}), ("actions", ["T", "R"], {SCOPE}),
    ("unknowns", ["site_visibility"], {COVERAGE}), ("unknowns", [], set()),
])
def test_family_requires_relevant_scope_and_task(example, field, value, allowed):
    data, _ = example
    assert set(t02.options(dict(data, **{field: value}))) == allowed


@pytest.mark.parametrize("quote", ["已完工", "无施工", "没有施工", "施工结束", "no construction", "road works ended"])
def test_closed_or_negative_works_does_not_trigger_scope(quote):
    result = replay(competition_drill())
    gate = t02.AnswerabilityGate.check(result.review, result.extraction, "CONTINUE")
    facts = result.extraction.model_copy(deep=True)
    facts.observations[1].refs[0].quote = quote
    assert not t02.project_features(gate, facts)[0][1]["open_boundary"]


@pytest.mark.parametrize("key", ORDER)
@pytest.mark.parametrize("field,value,code", [
    ("evidence_refs", ["o9"], "INVALID_EVIDENCE_REFS"),
    ("question_id", "q_alias", "QUESTION_ID_MISMATCH"),
    ("question_id", "q_date", "RESERVED_DIAGNOSTIC_ID"),
    ("en", "Is the facility permanent?", "BILINGUAL_PAIR_MISMATCH"),
    ("input_hints_zh", ["填写日期。", "另外请提交照片。"], "HINT_PAIR_MISMATCH"),
    ("responder_requirement", "已注册", "REQUIREMENT_MISMATCH"),
    ("fallback_branches", ["NO_REPLY"], "MISSING_REQUIRED_BRANCH"),
    ("informative_branches", ["PARTIAL"], "MISSING_REQUIRED_BRANCH"),
])
def test_invalid_family_is_not_promoted(example, key, field, value, code):
    data, body = example
    q = next(q for q in body["candidates"] if q["question_id"] == key)
    q[field] = value
    accepted, checks = t02.validate(json.dumps(dict(body, candidates=[q])), data)
    assert not accepted and checks[0].code == code


def test_sqlite_evidence_and_location_parser_isolation(local_db):
    view = main.handoff("CN-25-drill", Response())
    with closing(sqlite3.connect(local_db)) as db:
        raw, draft, decision, plan, receipt = db.execute("""SELECT ranking_json,draft_json,decision_json,
            plan_json,receipt_json FROM ranking_runs JOIN evidence_runs USING(run_id)
            JOIN action_runs USING(run_id) JOIN t02_runs USING(run_id)""").fetchone()
        assert json.loads(raw) == json.loads(plan)["ranking"] == view.plan.ranking.model_dump(mode="json")
        assert json.loads(raw)["order"] == ORDER and len(json.loads(receipt)["candidates"]) == 3
        assert json.loads(decision)["question_id"] == json.loads(draft)["question"]["question_id"] == ORDER[0]
        assert all(key not in draft for key in ORDER[1:])
        review = competition_drill()
        request = SimpleNamespace(input_fingerprint=review.input_fingerprint,
                                  draft_fingerprint=view.handoff.draft_fingerprint)
        with pytest.raises(binding.Blocked, match="UNSUPPORTED_REPLY_FAMILY"):
            binding.parent(db, review, request)
