"""Offline acceptance of the final handbook, round 02."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError
from pydantic_core import PydanticCustomError

from backend.app.schemas import (
    BranchEvaluation, Decision, Extraction, Handoff, LockReceipt, QuestionCandidate,
    QuestionCandidates, ReplayEvent, ReplyExtraction, ReviewInput, ReviewPacket,
    RuleSignals, RunAudit, TextExtraction, VisualCue, VisualExtraction, canonical_json,
    evaluate, input_fingerprint, min_informative_gain, resolve_state, sha256_json,
)
from scripts.sync_contracts import TARGET, render

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(__file__).parent / "data"
ALL = ["L0", "LN", "T", "R"]


def example(name):
    return json.loads((DATA / f"{name}.json").read_bytes())


def frozen(name):
    return ReviewInput.from_benchmark(json.loads((ROOT / f"fixtures/replay/{name}.json").read_bytes()))


def drill(name=5598799, asked=0):
    payload = frozen(name).model_dump(mode="json")
    payload.update(source_tag="SYNTHETIC_DRILL", asked_count=asked,
                   responder_context={"observation_capability": "verified"})
    return ReviewInput.model_validate(dict(payload, input_fingerprint=input_fingerprint(payload)))


def extraction(review, obstruction=False):
    observations = []
    for i, seg in enumerate(review.allowed_segments):
        observations.append(dict(id=f"o{i + 1}", kind="POSITION_CLUE", source_level="REPORTER_CLAIM",
                                 summary="需核对过街点位置", refs=[dict(segment_id=seg.segment_id, quote=seg.text)]))
    return Extraction(note_id=review.note_id, cutoff_utc=review.cutoff_utc, scope="CROSSING",
                      observations=observations, unknowns=["site_visibility"],
                      visual_cues=[], obstruction_signal=obstruction)


def signals(**changes):
    return RuleSignals.model_validate({"evidence_status": "usable", "high_obstruction_risk": False,
                                       "direct_action": None, "fallback_received": None, **changes})


def candidate(**changes):
    return QuestionCandidate.model_validate({**example("t02")["candidates"][0], **changes})


def packet(review, extracted, rules, question=None):
    state, reason = resolve_state(review, extracted, rules, question)
    public_question = None
    if state == "ASK":
        public_question = question.model_dump(include={"question_id", "zh", "en", "input_hints_zh", "input_hints_en"})
    pending = [rules.direct_action] if state == "DIRECT" else ALL
    shared = dict(note_id=review.note_id, cutoff_utc=review.cutoff_utc, state=state, reason_codes=[reason],
                  next_actions=["到场核查同一过街设施的位置并记录观察日期"])
    decision = Decision(**shared, input_fingerprint=review.input_fingerprint,
                        pending_actions=pending, withdrawn_action_ids=[],
                        question_id=question.question_id if public_question else None,
                        branch_matrix=evaluate(question) if question else [],
                        support_refs=[o.id for o in extracted.observations], visual_support_refs=[])
    draft = Handoff(**shared, evidence=[s.segment_id for s in review.allowed_segments], visual_evidence=[],
                    assignee_role="可到场编辑者", target="报错点及邻近位置", question=public_question,
                    completion_checks=["记录坐标、观察时间和可见范围"], unknowns=["现场位置与存在性待核验"],
                    reopen_when="取得可回查的位置后复核")
    return ReviewPacket(review=review, extraction=extracted, candidate=question, signals=rules,
                        decision=decision, handoff=draft)


def rejected(model, payload, code):
    with pytest.raises(ValidationError) as err:
        model.model_validate(payload)
    errors = err.value.errors(include_input=False)
    assert errors[0]["type"] == code, errors
    print("REJECT", code, errors[0]["loc"], errors[0]["msg"])


@pytest.mark.parametrize("file,model", [
    ("t01", TextExtraction), ("t02", QuestionCandidates), ("t03", ReplyExtraction),
    ("t04", Handoff), ("t05", VisualExtraction), ("lock", LockReceipt),
])
def test_handbook_templates(file, model):
    model.model_validate_json((DATA / f"{file}.json").read_bytes())


@pytest.mark.parametrize("name", ["4927158-A", 5598799, 5522687, 5587611, 5625401])
def test_round_one_frozen_inputs(name):
    review = frozen(name)
    assert review.source_tag == "OSM_BENCHMARK"
    assert review.input_fingerprint == input_fingerprint(review.model_dump(mode="json"))
    print(name, review.input_fingerprint)


def test_canonical_and_appendix_a():
    a = frozen("4927158-A")
    delta = example("delta")
    b = ReviewInput.model_validate({**a.model_dump(mode="json"), "cutoff_utc": delta["cutoff_utc"],
                                    "allowed_segments": [*a.allowed_segments, *delta["added_segments"]],
                                    "input_fingerprint": delta["input_fingerprint"]})
    draft = Handoff.model_validate(example("t04"))
    lock = LockReceipt.model_validate(example("lock"))
    lock.check_against(a, draft)
    assert lock.lock_id == delta["after_lock_id"]
    print("A", a.input_fingerprint, "B", b.input_fingerprint, "draft-A", draft.draft_fingerprint)
    assert canonical_json({"z": [{"b": "汉", "a": 1}], "a": False}) == '{"a":false,"z":[{"a":1,"b":"汉"}]}'
    assert sha256_json(dict(reversed(list(example("t04").items())))) == draft.draft_fingerprint
    changed = Handoff.model_validate({**example("t04"), "target": "其他地点"})
    with pytest.raises(PydanticCustomError) as err:
        lock.check_against(a, changed)
    assert err.value.type == "DRAFT_FINGERPRINT_MISMATCH"
    event = ReplayEvent(note_id=b.note_id, event_id="reopen", event="reopened", segment_ids=["b1"],
                        occurred_at_utc="2026-09-23T10:55:16Z", visible_at_utc="2026-09-23T10:55:16Z")
    event.check_against(b)
    with pytest.raises(PydanticCustomError) as err:
        event.check_against(a)
    assert err.value.type == "AFTER_CUTOFF"


def test_integral_coordinates_preserve_canonical_wire_numbers():
    payload = frozen(5598799).model_dump(mode="json")
    payload.update(coordinates={"lat": 51, "lon": 0}, source_tag="SYNTHETIC_DRILL")
    payload["input_fingerprint"] = input_fingerprint(payload)
    assert ReviewInput.model_validate_json(json.dumps(payload)).model_dump(mode="json") == payload


def test_empty_quote_only_on_empty_status_event():
    a = frozen("4927158-A")
    delta = example("delta")
    b = ReviewInput.model_validate({**a.model_dump(mode="json"), "cutoff_utc": delta["cutoff_utc"],
                                    "allowed_segments": [*a.allowed_segments, *delta["added_segments"]],
                                    "input_fingerprint": delta["input_fingerprint"]})
    status = dict(id="o3", kind="NOTE_STATUS_EVENT", source_level="STATUS_EVENT",
                  summary="重开事件", refs=[{"segment_id": "b1", "quote": ""}])
    raw = {**extraction(b).model_dump(), "observations": [status]}
    assert resolve_state(b, Extraction.model_validate(raw), signals(direct_action="L0"), None)[0] == "WAIT"
    status["refs"][0]["segment_id"] = "n2"
    with pytest.raises(PydanticCustomError) as err:
        Extraction.model_validate(raw).check_against(b)
    assert err.value.type == "QUOTE_NOT_VERBATIM"


@pytest.mark.parametrize("field,value,code", [
    ("source_tag", None, "missing"),
    ("coordinates", {"lat": 90.01, "lon": 0}, "less_than_equal"),
    ("coordinates", {"lat": 0, "lon": -181}, "greater_than_equal"),
    ("source_tag", "PUBLIC", "enum"),
    ("future_comments", [], "extra_forbidden"),
    ("cutoff_utc", "2026-09-23T09:34:44+00:00", "INVALID_UTC"),
    ("cutoff_utc", "2026-02-30T09:34:44Z", "INVALID_UTC"),
    ("source_tag", "OSM_HOLDOUT", "FINGERPRINT_MISMATCH"),
    ("asked_count", True, "int_type"),
])
def test_invalid_review_input(field, value, code):
    raw = frozen("4927158-A").model_dump(mode="json")
    if value is None:
        del raw[field]
    else:
        raw[field] = value
    rejected(ReviewInput, raw, code)


@pytest.mark.parametrize("note,action", [(5522687, "LN"), (5625401, "L0")])
def test_direct_is_human_handoff_not_site_confirmation(note, action):
    review = frozen(note)
    item = packet(review, extraction(review), signals(direct_action=action))
    assert item.handoff.state == "DIRECT"
    assert item.handoff.question is None and item.handoff.unknowns
    print(note, item.handoff.state, item.handoff.unknowns)
    rejected(Handoff, {**item.handoff.model_dump(), "state": "CONFIRMED"}, "literal_error")
    rejected(Handoff, {**item.handoff.model_dump(), "next_actions": ["已确认移除"]}, "UNSUPPORTED_VERDICT")
    assert resolve_state(review, item.extraction, signals(direct_action=action, evidence_status="conflict"),
                         None)[0] == "WAIT"


def test_conflict_before_direct_and_direct_before_question_gate():
    review = drill()
    facts = extraction(review, obstruction=True)
    for status in ("conflict", "degraded", "usable"):
        rules = signals(evidence_status=status, direct_action="LN", high_obstruction_risk=True)
        item = packet(review, facts, rules, candidate())
        assert item.handoff.question is None
        if status == "usable":
            assert item.decision.state == "DIRECT"
            assert item.decision.pending_actions == ["LN"]
        else:
            assert item.decision.state == "WAIT"
            assert item.decision.pending_actions == ALL


def test_q1_vs_date_only():
    review, q1 = drill(), candidate()
    item = packet(review, extraction(review), signals(), q1)
    rows = item.decision.branch_matrix
    assert [r.gain for r in rows] == [1, 1, 0, 0, 0, 0, 0]
    assert all(r.remaining_actions == ["L0", "T", "R"] for r in rows[:2])
    assert min_informative_gain(rows) == 1
    assert item.handoff.state == "ASK" and item.handoff.question.question_id == "q_location"
    q2 = candidate(question_id="q_date", catalog_id="cat_date_1.0", missing_fact="observation_date",
                   informative_branches=["DATE_ONLY"], zh="你是哪一天看到这个情况的？",
                   en="On what date did you observe this?")
    assert min_informative_gain(evaluate(q2)) == 0
    assert resolve_state(review, item.extraction, signals(), q2) == ("WAIT", "NO_INFORMATIVE_GAIN")
    print("Q1 INFORMATIVE min=1 ASK | DATE_ONLY min=0 WAIT")
    real = frozen(5598799)
    assert resolve_state(real, extraction(real), signals(), q1) == ("WAIT", "RESPONDER_UNVERIFIED")
    assert resolve_state(drill(asked=1), item.extraction, signals(), q1) == ("WAIT", "NO_ANSWER_BUDGET")


@pytest.mark.parametrize("kind", ["PARTIAL", "NO_REPLY", "WEAK_NEGATIVE", "WRONG_OBJECT", "CONFLICT"])
def test_actual_fallback_keeps_all_actions(kind):
    review = drill(asked=1)
    item = packet(review, extraction(review), signals(fallback_received=kind), candidate())
    row = next(row for row in item.decision.branch_matrix if row.branch_id == kind)
    assert row.tier == "DEGRADED_FALLBACK" and row.gain == 0
    assert row.remaining_actions == item.decision.pending_actions == ALL
    assert item.handoff.question is None and item.handoff.state == "WAIT"
    print(kind, "WAIT gain=0", item.decision.pending_actions)
    rejected(BranchEvaluation, {**row.model_dump(), "remaining_actions": ["L0", "T", "R"], "gain": 1},
             "UNSAFE_FALLBACK")
    payload = item.model_dump()
    payload["decision"]["pending_actions"].remove("LN")
    rejected(ReviewPacket, payload, "UNSAFE_FALLBACK")


def test_coverage_and_high_obstruction_even_when_gain_positive():
    raw = candidate().model_dump()
    raw["fallback_branches"].remove("PARTIAL")
    rejected(QuestionCandidate, raw, "MISSING_REQUIRED_BRANCH")
    raw["informative_branches"].append("PARTIAL")
    rejected(QuestionCandidate, raw, "MISSING_REQUIRED_BRANCH")
    works = candidate(catalog_id="cat_works_location_1.0", missing_fact="works_location",
                      informative_branches=["SAME_CROSSING_RELOCATED", "ORIGINAL_CROSSING_CONFIRMED"],
                      fallback_branches=["PARTIAL_SITE_OBSERVATION", "NO_REPLY", "WRONG_OR_UNRELATED",
                                         "UNVERIFIABLE", "CONFLICT"])
    raw = works.model_dump()
    raw["fallback_branches"].remove("PARTIAL_SITE_OBSERVATION")
    rejected(QuestionCandidate, raw, "MISSING_REQUIRED_BRANCH")
    review = drill(5587611)
    item = packet(review, extraction(review, True), signals(), works)
    assert min_informative_gain(item.decision.branch_matrix) == 1
    assert item.decision.reason_codes == ["HIGH_OBSTRUCTION_RISK"]
    assert item.handoff.state == "WAIT" and item.handoff.question is None
    assert item.decision.pending_actions == ALL
    assert resolve_state(review, extraction(review), signals(high_obstruction_risk=True), works)[0] == "WAIT"
    print("works min=1 HIGH_OBSTRUCTION_RISK WAIT", item.decision.pending_actions)


def test_fallback_cannot_be_relabeled_as_informative():
    rejected(BranchEvaluation, dict(branch_id="PARTIAL", tier="INFORMATIVE",
                                    remaining_actions=["T"], gain=3), "MISSING_REQUIRED_BRANCH")


@pytest.mark.parametrize("field,value,code", [
    ("source_level", "VERIFIED_MATERIAL", "literal_error"),
    ("state", "DIRECT", "extra_forbidden"),
    ("summary", "过街设施已永久拆除", "VISUAL_OVERREACH"),
    ("summary", "可以关闭工单", "VISUAL_OVERREACH"),
    ("summary", "The crossing is permanently removed.", "VISUAL_OVERREACH"),
    ("summary", "过街点不存在，建议结案", "VISUAL_OVERREACH"),
    ("summary", "The crossing has been removed permanently.", "VISUAL_OVERREACH"),
])
def test_vision_may_not_decide(field, value, code):
    rejected(VisualCue, {**example("t05")["visual_cues"][0], field: value}, code)


def test_vision_requires_verified_source_and_cannot_enable_direct():
    review = drill(5587611)
    cue = example("t05")["visual_cues"][0]
    raw = extraction(review, True).model_dump()
    raw.update(visual_cues=[cue], observations=[])
    vision_only = Extraction.model_validate(raw)
    with pytest.raises(PydanticCustomError) as err:
        vision_only.check_against(review)
    assert err.value.type == "UNVERIFIED_ATTACHMENT"
    payload = review.model_dump(mode="json")
    payload["attachment_refs"] = [{"url": cue["attachment_url"], "status": "verified"}]
    verified = ReviewInput.model_validate(dict(payload, input_fingerprint=input_fingerprint(payload)))
    assert resolve_state(verified, vision_only, signals(direct_action="L0"), None)[0] == "WAIT"
    assert resolve_state(verified, vision_only, signals(), candidate())[0] == "WAIT"
    raw["observations"] = extraction(verified).model_dump()["observations"]
    assert resolve_state(verified, Extraction.model_validate(raw), signals(), candidate())[1] == "HIGH_OBSTRUCTION_RISK"


def test_cross_note_cutoff_quote_and_projection():
    a = frozen("4927158-A")
    valid = packet(a, extraction(a), signals())
    raw = valid.model_dump()
    raw["extraction"]["note_id"] = 5598799
    rejected(ReviewPacket, raw, "NOTE_MISMATCH")
    raw = valid.model_dump()
    raw["extraction"]["observations"][0]["refs"][0]["segment_id"] = "b2"
    rejected(ReviewPacket, raw, "SEGMENT_NOT_VISIBLE_AT_CUTOFF")
    raw = valid.model_dump()
    raw["extraction"]["observations"][0]["refs"][0]["quote"] = "not a quote"
    rejected(ReviewPacket, raw, "QUOTE_NOT_VERBATIM")
    raw = valid.model_dump()
    raw["handoff"]["evidence"].reverse()
    rejected(ReviewPacket, raw, "EVIDENCE_PROJECTION_MISMATCH")
    assert valid.handoff.evidence == ["n1", "n2"]
    raw = a.model_dump(mode="json")
    raw["allowed_segments"].append(example("delta")["added_segments"][1])
    raw["input_fingerprint"] = input_fingerprint(raw)
    rejected(ReviewInput, raw, "AFTER_CUTOFF")


def test_ask_matrix_and_bilingual_projection_are_bound():
    review = drill()
    item = packet(review, extraction(review), signals(), candidate())
    raw = item.model_dump()
    raw["decision"]["branch_matrix"].pop()
    rejected(ReviewPacket, raw, "MATRIX_MISMATCH")
    raw = item.model_dump()
    raw["handoff"]["question"]["input_hints_zh"][0] = "替换提示"
    rejected(ReviewPacket, raw, "QUESTION_MISMATCH")


def test_audit_and_typescript():
    audit = RunAudit(run_id="test-02", model_mode="offline_replay", text_model_id=None,
                     vision_model_id=None, prompt_version="v2", rule_version="v2", data_snapshot="r01")
    rejected(RunAudit, {**audit.model_dump(), "model_mode": "mock"}, "literal_error")
    assert render() == TARGET.read_text(encoding="utf-8")
    labels = (TARGET.parent / "state-labels.ts").read_text(encoding="utf-8")
    assert 'DIRECT: "可直接派发人工核验"' in labels
    assert all(value not in labels for value in ("已确认移除", "已核实关闭"))
