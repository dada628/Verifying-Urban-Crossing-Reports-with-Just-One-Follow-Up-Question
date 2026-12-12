"""R14 fault injection uses fresh local migrations and production handlers."""
from contextlib import closing
import json
import sqlite3
from unittest.mock import patch
import pytest
from fastapi import HTTPException

from backend.app import t03
from backend.app.action_costs import cost
from backend.app.schemas import sha256_json
from backend.app.workflow.machine import state_machine,Command
from backend.tests.test_workbench import local_db
from scripts.verify_r14 import (KEY,CN,H,OTHER,FULL,EAST,start,apply,read,rejected,command,
                                parallel,tables,interrupt)
from scripts.check_r14 import verify


@pytest.fixture
def example(local_db):
    lock=start()
    a=command(lock,"ANSWER",H[0])
    p=apply(a)
    b=command(lock,"SUPPLEMENT",OTHER)
    f=apply(b)
    return a,p,b,f


def test_deterministic_no_io(example):
    a,p,b,f=example
    one=f.model_dump_json()
    prev=f.initial
    with patch.object(sqlite3,"connect",side_effect=AssertionError),patch.object(t03,"analyze",side_effect=AssertionError):
        for t in f.steps:
            assert t==state_machine(prev,t.event)==state_machine(prev,t.event)
            prev=t.state
    assert f.model_dump_json()==one
    assert cost(["LN","LN","L0"])==2
    verify(f.model_dump(mode="json"))


@pytest.mark.parametrize("what",["budget","history","cost","phase","question","priority","discharged","refs",
                                 "duplicate","missing","branch","evidence","ordinal","terminal"])
def test_forged_state_or_event(example,what):
    _,_,_,v=example
    s=v.steps[2].state
    e=v.steps[3].event
    if what=="budget": s.asked_count=0
    if what=="history": s.history.pop()
    if what=="cost": s.total_cost=4
    if what=="phase": s.phase="AWAITING_REPLY"
    if what=="question": s.question_id="q_location"
    if what=="priority": s.priority_id="old"
    if what=="discharged": s.discharged_actions=[]
    if what=="refs": s.evidence_refs=["forged"]
    if what=="duplicate": s.pending_actions.append("T")
    if what=="missing": s.matrix.pop()
    if what=="branch": s.matrix[0].remaining_actions=["LN","T","R"]
    if what=="evidence": e.reply.envelope.segments[0].text="伪造"
    if what=="ordinal": e.version+=1
    if what=="terminal": s=v.steps[-1].state
    with pytest.raises(ValueError):
        state_machine(s,e)


@pytest.mark.parametrize("what",["candidate","quote","claim","class","match","input","denominator","source",
                                 "foreign","origin","date","object","grade","version","qid","prompt","exclusion"])
def test_redigested_reply_cannot_advance(example,what):
    a,v,_,_=example
    e=v.steps[2].event
    r=e.reply.result
    if what=="prompt": r.prompt_hash=None
    if what=="exclusion": r.exclusion="INCLUDED"
    if what=="candidate": r.candidate.kind="PARTIAL"
    if what=="quote": r.spans[0].quote="伪造"
    if what=="claim": r.candidate.claims=[x for x in r.candidate.claims if x.attribute!="date"]
    if what=="class": r.kind="BOUNDED_NEGATIVE"
    if what=="match": r.semantic_matches_question=False
    if what=="input": r.input_hash="sha256:"+"0"*64
    if what=="denominator": r.in_denominator=True
    if what=="source": e.reply.envelope.source="REAL_THREAD_REPLY"
    if what=="foreign": r.candidate.claims[0].refs[0].segment_id="foreign"
    if what=="origin": e.reply.envelope.lock.note_id=5587611
    if what=="date": e.reply.envelope.as_of=a.lock.timeout_at
    if what=="object": e.command.object_refs=["wrong"]
    if what=="grade": r.kind="UNKNOWN"
    if what=="version": e.command.lock.question_version="forged"
    if what=="qid": e.reply.envelope.question_id="q_date"
    e.reply.digest=sha256_json(r)
    with pytest.raises(ValueError):
        state_machine(v.steps[1].state,e)


@pytest.mark.parametrize("index",[0,1,2,3])
def test_replay_prefix_only(example,index):
    _,_,_,v=example
    req=v.steps[index].event.command
    before=tables()
    with patch.object(t03,"analyze",side_effect=AssertionError):
        assert apply(req).steps==v.steps[:index+1]
        assert rejected(req.model_copy(update=dict(text="changed")))=="EVENT_ID_CONFLICT"
        assert read(KEY,req.workflow_id)==v
        assert rejected(command(req.lock,req.action,req.text))=="VERSION_CONFLICT"
        assert rejected(command(req.lock,req.action,req.text).model_copy(update=dict(expected_version=4)))=="TRANSITION_FORBIDDEN"
    assert tables()==before


@pytest.mark.parametrize("text",[H[2],H[3],H[4],H[5],"首报有误，同一时间原点仍有同一处过街点。","不清楚"])
def test_late_weak_evidence_withdraws(local_db,text):
    l=start()
    p=apply(command(l,"ANSWER",H[1]))
    f=apply(command(l,"SUPPLEMENT",text))
    last=f.steps[-1]
    assert last.state.phase=="WAIT" and last.state.pending_actions==FULL
    assert last.withdrawal.priority_id==p.steps[-1].state.priority_id
    assert last.restored_action_ids==["LN"] and last.state.asked_count==1
    assert last.draft[-1]=="本次原文 · "+text and H[1] not in str(last.draft)
    assert last.state.priority_id is None and last.state.question_id is None


@pytest.mark.parametrize("text",[EAST.replace("以东","以西"),EAST.replace("30","31"),
    EAST.replace("无遮挡","北侧有遮挡"),"2026年12月10日，我在标注点以西10米处找到同一处过街点。",
    "2026年12月11日，我在标注点以东10米处找到同一处过街点。"])
def test_cn_no_widening(local_db,text):
    l=start(CN)
    s=apply(command(l,"ANSWER",text),CN).steps[-1].state
    assert s.phase=="WAIT" and s.total_cost==4 and s.pending_actions==FULL


@pytest.mark.parametrize("fault",["{","timeout","model_state","wrong_kind"])
def test_model_has_no_state_authority(local_db,monkeypatch,fault):
    cmd=command(start(),"ANSWER",H[0])
    original=t03.fixture
    def broken(event):
        if fault=="timeout": raise TimeoutError
        if fault=="{": return fault
        data=json.loads(original(event))
        if fault=="model_state": data.update(phase="DIRECT",pending_actions=[])
        else: data["kind"]="PARTIAL"
        return json.dumps(data)
    monkeypatch.setattr(t03,"fixture",broken)
    step=apply(cmd).steps[-1]
    assert step.state.phase=="WAIT" and step.state.reason=="UNKNOWN"
    assert step.state.pending_actions==FULL and step.draft[-1].endswith(H[0])


@pytest.mark.parametrize("sql",[
    "UPDATE workflow_states SET version=0+2",
    "UPDATE workflow_drafts SET changes_json='{}'",
    "UPDATE workflow_events SET request_hash='bad'",
    "UPDATE reply_inputs SET input_hash='bad'",
    "UPDATE t03_runs SET kind='PARTIAL'",
    "UPDATE reply_locks SET lock_hash='bad'",
    "DELETE FROM workflow_drafts"])
def test_corrupt_persistence_detected(example,local_db,sql):
    with closing(sqlite3.connect(local_db)) as db, db:
        db.execute(sql)
    with pytest.raises(HTTPException) as err:
        read(KEY,example[0].workflow_id)
    assert err.value.status_code==409


def test_cas_and_duplicate_race(local_db):
    lock=start()
    a,b=[command(lock,"ANSWER",t) for t in H[:2]]
    with patch.object(t03,"fixture",wraps=t03.fixture) as model:
        outcomes=parallel(a,b)
        assert sorted(outcomes)==["ACCEPTED","VERSION_CONFLICT"]
        ok=(a,b)[outcomes.index("ACCEPTED")]
        before=tables()
        assert parallel(ok,ok)==["ACCEPTED","ACCEPTED"]
        assert tables()==before and model.call_count==1
    assert len(read(KEY,lock.lock_id).steps)==3


def test_rollback_and_retry_restore(local_db):
    l=start()
    apply(command(l,"ANSWER",H[0]))
    b=command(l,"SUPPLEMENT",OTHER)
    before=tables()
    interrupt(True)
    try:
        assert rejected(b)=="AUDIT_UNAVAILABLE"
    finally:
        interrupt(False)
    assert before==tables()
    assert apply(b).steps[-1].restored_action_ids==["LN"]


def test_cross_case_or_untrusted_source(local_db):
    c=command(start(),"ANSWER",H[0])
    before=tables()
    assert rejected(c,CN)==rejected(c,"5598799")=="WORKFLOW_MISMATCH"
    assert rejected(c.model_copy(update=dict(lock=c.lock.model_copy(update=dict(source="REAL_THREAD_REPLY")))))=="SOURCE_MISMATCH"
    assert before==tables()
    with pytest.raises(ValueError):
        Command.model_validate(dict(c.model_dump(),kind="LOCATED"))
