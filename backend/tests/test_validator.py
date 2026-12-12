"""Round 08. Guard invariants independent of model compliance."""
import json
import time

import pytest

from backend.app.offline import replay
from backend.app.schemas import Handoff, LockReceipt, ReviewPacket
from backend.app.snapshots import ROOT, Snapshots
from backend.app.schemas import TextExtraction, canonical_json, input_fingerprint, ReviewInput
from backend.app.validator import Rejected, bind, certify, text_input, visual_input, check_run
from backend.app.t05 import VisualReport
from backend.app.offline import EXAMPLES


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
    assert packet.extraction.obstruction_signal


def candidate():
    return json.loads((ROOT/"fixtures/t01/4927158-A.json").read_bytes())["output"]


@pytest.mark.parametrize("field,value,code,stage", [
    ("note_id", 5587611, "CROSS_NOTE_REF", 2),
    ("cutoff_utc", "2026-09-23T17:57:24Z", "CUTOFF_MISMATCH", 2),
    ("state", "DIRECT", "DECISION_FIELD_FORBIDDEN", 5),
    ("unknowns", ["x"*321], "SCHEMA_INVALID", 1),
    ("scope", [], "SCHEMA_INVALID", 1),
    ("question_id", "id", "DECISION_FIELD_FORBIDDEN", 5),
    ("observations", [], "MISSING_EVENT", 5),
])
def test_scope_and_structure(field, value, code, stage):
    with pytest.raises(Rejected) as e:
        text_input(Snapshots().initial(4927158), canonical_json({**candidate(), field:value}))
    assert (e.value.code, e.value.stage) == (code, stage)


@pytest.mark.parametrize("raw", ['{"x":NaN}', "null", "[]", "not json", '{"a":1,"a":2}',
                                " "*65537, "["*1100, '{"note_id":1e999}'])
def test_strict_json(raw):
    with pytest.raises(Rejected, match="SCHEMA_INVALID"):
        text_input(Snapshots().initial(4927158), raw)


@pytest.mark.parametrize("mutation,code", [
    ("quote","QUOTE_MISMATCH"), ("future","SEGMENT_NOT_VISIBLE_AT_CUTOFF"),
    ("id","DUPLICATE_OBS_ID"), ("decision","DECISION_FIELD_FORBIDDEN"),
    ("upgrade","SOURCE_ESCALATION"), ("empty","QUOTE_MISMATCH"),
    ("lost","INCOMPLETE_PROJECTION"),
])
def test_rejection_leaves_a_unchanged(mutation, code):
    from backend.app.validator import normalize
    a = Snapshots().initial(4927158)
    before = replay(a).model_dump_json()
    data = candidate()
    rows = data["observations"]
    if mutation == "quote":
        rows[0]["refs"][0]["quote"] = "Crossing island gone"
    if mutation == "future":
        rows[0]["refs"][0]["quote"] = "invalid too"
        rows[-1]["refs"][0]["segment_id"] = "b2"
    if mutation == "id":
        rows[1]["id"] = "o1"
    if mutation == "decision":
        rows[0]["state"] = "ASK"
    if mutation == "upgrade":
        rows[0]["source_level"] = "VERIFIED_MATERIAL"
    if mutation == "empty":
        rows[-1]["refs"][0]["quote"] = ""
    if mutation == "lost":
        del rows[2]
    with pytest.raises(Rejected) as e:
        normalize(a, text_input(a, canonical_json(data)))
    assert e.value.code == code
    assert before == replay(a).model_dump_json()


@pytest.mark.parametrize("field,code", [
    ("note_id","CROSS_NOTE_REF"), ("object_refs","OBJECT_MISMATCH"), ("coordinates","COORDINATE_DRIFT"),
    ("attachment_refs","ATTACHMENT_MISMATCH"), ("allowed_segments","FINGERPRINT_MISMATCH"),
    ("source_tag","SOURCE_MISMATCH")])
def test_recomputing_fingerprint_cannot_reauthorize(field, code):
    s = Snapshots().initial(5598799)
    raw = s.model_dump(mode="json")
    raw.update({field:dict(note_id=5587611, object_refs=["node/8373690824"], coordinates={"lat":52,"lon":0},
               attachment_refs=[], allowed_segments=[], source_tag="SYNTHETIC_DRILL")[field]})
    changed = ReviewInput.model_validate(dict(raw, input_fingerprint=input_fingerprint(raw)))
    with pytest.raises(Rejected, match=code):
        bind(s, changed)
    with pytest.raises(ValueError):
        replay(changed)


def test_neighbor_distance_and_future_time():
    review = Snapshots().initial(5587611)
    assert 0 < bind(review, review) < 1
    data = review.model_dump(mode="json")
    data["coordinates"]["lat"] += 0.001
    moved = ReviewInput.model_validate(dict(data, input_fingerprint=input_fingerprint(data)))
    with pytest.raises(Rejected, match="OUTSIDE_NEIGHBORHOOD"):
        bind(moved,moved)
    changed = review.model_copy(deep=True)
    changed.allowed_segments[0].visible_at_utc = "2026-12-11T23:00:00Z"
    with pytest.raises(Rejected, match="SEGMENT_NOT_VISIBLE_AT_CUTOFF"):
        bind(review,changed)


@pytest.mark.parametrize("field,code", [
    ("visual","VISUAL_PROJECTION_MISMATCH"), ("state","DECISION_OVERRIDE"),
    ("support","SUPPORT_CHAIN_BROKEN"), ("draft","EVIDENCE_PROJECTION_MISMATCH"),
    ("actions","ACTION_SET_MISMATCH"), ("extraction","EXTRACTION_MISMATCH"),
    ("promote","DECISION_OVERRIDE"), ("target","HANDOFF_OVERRIDE"),
    ("unknowns","HANDOFF_OVERRIDE"), ("reason","DECISION_OVERRIDE")])
def test_chain_guard_cannot_be_bypassed(field, code):
    review = Snapshots().initial("CN-02")
    audit = {}
    packet = replay(review,audit=audit)
    if field == "visual":
        packet.decision.visual_support_refs.clear()
        packet.handoff.visual_evidence.clear()
    if field == "state":
        packet.decision.state = packet.handoff.state = "WAIT"
    if field == "support":
        packet.decision.support_refs = ["v1"]
    if field == "draft":
        packet.handoff.evidence.clear()
    if field == "actions":
        packet.decision.next_actions = packet.handoff.next_actions = ["直接结束"]
    if field == "extraction":
        packet.extraction.observations[0].refs[0].quote = "伪引文"
    if field == "promote":
        packet.signals.direct_action = "LN"
    if field == "target":
        packet.handoff.target = "不相关区域"
    if field == "unknowns":
        packet.handoff.unknowns = ["已全部查明"]
    if field == "reason":
        packet.decision.reason_codes.append("UNTRUSTED")
        packet.handoff.reason_codes.append("UNTRUSTED")
    with pytest.raises(Rejected, match=code):
        certify(review,packet,text=TextExtraction.model_validate(audit["output"]),
                visual=VisualReport.model_validate(audit["vision"]["report"]),
                actions=EXAMPLES["CN-02"].actions, direct="L0")


@pytest.mark.parametrize("field", ["note_id","cutoff_utc","input_fingerprint","run_id"])
def test_no_stale_write(field):
    s = Snapshots().initial(5598799)
    audit = {}
    replay(s,audit=audit)
    run = audit["run_id"]
    audit[field] = "stale"
    with pytest.raises(Rejected,match="STALE_RUN"):
        check_run(run,s,audit)


def test_no_repair_for_non_format_evidence_error(monkeypatch):
    bad = candidate()
    bad["observations"][0]["refs"][0]["segment_id"] = "b2"
    monkeypatch.setattr("backend.app.t01.fixture",lambda _:canonical_json(bad))
    audit = {}
    packet = replay(Snapshots().initial(4927158),audit=audit)
    assert len(audit["attempts"]) == 1 and audit["error"] == "SEGMENT_NOT_VISIBLE_AT_CUTOFF"
    assert packet.handoff.evidence == ["n1","n2"] and packet.handoff.state == "WAIT"
    assert "b2" not in canonical_json(audit["proof"])


def test_repair_can_succeed_once(monkeypatch):
    responses = iter(["bad",canonical_json(candidate())])
    monkeypatch.setattr("backend.app.t01.fixture",lambda _:next(responses))
    audit = {}
    packet = replay(Snapshots().initial(4927158),audit=audit)
    assert len(audit["attempts"]) == 2 and not audit["proof"]["manual"]
    assert packet.decision.support_refs == ["o1","o2"] and audit["result"] == "ACCEPTED"


def test_deadline_is_shared_and_late_result_is_discarded(monkeypatch):
    calls = []
    def delayed(model, prompt, log, *, timeout):
        calls.append(timeout)
        time.sleep(.10)
        return "bad" if len(calls)==1 else canonical_json(candidate())
    monkeypatch.setattr("backend.app.offline.TEXT_BUDGET",.16)
    monkeypatch.setattr("backend.app.t01.request_completion", delayed)
    audit = {}
    packet = replay(Snapshots().initial(4927158),audit=audit,live_text=True)
    snapshot = canonical_json(audit)
    time.sleep(.18)
    assert len(calls) == 2 and calls[1] < calls[0] - .08
    assert packet.handoff.state=="WAIT" and audit["error"]=="MODEL_TIMEOUT"
    assert canonical_json(audit) == snapshot


def test_conflicting_image_cannot_clear_reported_obstruction(monkeypatch):
    from backend.app.t05.assets import drill
    from backend.app.t05.validation import LIMITS, CAPTIONS
    obj = json.loads((ROOT/"fixtures/t05/scaffold.json").read_bytes())["output"]
    obj.update(overall_obstruction_detected=False,image_limitations=[LIMITS[0]])
    obj["visual_cues"][0].update(finding_kind="CLEAR_VIEW",summary=CAPTIONS["CLEAR_VIEW"],
                                 obstruction_detected=False)
    monkeypatch.setattr("backend.app.t05.offline_result",lambda *_:canonical_json(obj))
    packet = replay(drill(Snapshots()))
    assert packet.handoff.state == "WAIT" and packet.handoff.reason_codes == ["EVIDENCE_CONFLICT"]
    assert packet.extraction.obstruction_signal and len(packet.decision.pending_actions)==4
    assert "现场核对图文差异" in packet.handoff.next_actions[-1]
