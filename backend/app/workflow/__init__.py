"""Local drill event store. The write reservation also prevents duplicate inference on retries."""
import json
from uuid import uuid4

from .. import t03
from ..schemas import canonical_json, sha256_json
from ..schemas.decision import MatrixRow
from ..snapshots import Snapshots
from ..t03.binding import authorize, parent, check, Blocked
from ..t03.contracts import LockedQuestion
from .machine import (Command, WorkflowEvent, WorkflowView, initial, state_machine, envelope,
                      scheduled, precheck)


def command(lock,action,text=None,*,event_id=None):
    """CLI adapter. Browser sends the equivalent typed command."""
    version={"LOCK":0,"SIMULATE_SEND":1,"ANSWER":2,"TIMEOUT":2,"SUPPLEMENT":3}[action]
    stamp=scheduled(lock,action)
    refs=Snapshots().initial(lock.note_id).object_refs
    return Command(workflow_id=lock.lock_id,event_id=event_id or uuid4().hex,lock=lock,object_refs=refs,
                   action=action,expected_version=version,occurred_at_utc=stamp,visible_at_utc=stamp,text=text)


def seed(db,review,lock):
    row=db.execute("SELECT lock_json,lock_hash,run_id FROM reply_locks WHERE lock_id=?",(lock.lock_id,)).fetchone()
    check(row,"LOCK_REQUIRED")
    check(row==(canonical_json(lock),sha256_json(lock),lock.run_id),"LOCK_MISMATCH")
    ctx=parent(db,review,lock,lock.run_id)
    check(all(getattr(lock,k)==v for k,v in ctx.items()),"STALE_CONTEXT")
    data=db.execute("SELECT decision_json FROM evidence_runs WHERE run_id=?",(lock.run_id,)).fetchone()
    matrix=[MatrixRow.model_validate(b) for b in json.loads(data[0])["branch_matrix"]]
    return initial(lock,review.object_refs,matrix)


def audit_reply(db,view):
    r=view.result
    row=db.execute("""SELECT i.lock_id,i.input_json,i.input_hash,i.source,t.result_json,t.digest,
                      t.kind,t.included,t.fixture_calls,t.network_calls
                      FROM reply_inputs i JOIN t03_runs t USING(reply_id) WHERE i.reply_id=?""",
                   (r.reply_id,)).fetchone()
    check(row==(view.envelope.lock.lock_id,canonical_json(view.envelope),r.input_hash,view.envelope.source,
                canonical_json(r),view.digest,r.kind,0,r.fixture_calls,0),"REPLY_AUDIT_MISMATCH")
    if r.candidate:
        t03.parse(canonical_json(r.candidate),view.envelope)


def changes(step):
    return canonical_json(step.model_dump(mode="json",include={
        "withdrawal","discharged_action_ids","restored_action_ids","before_cost","gain","before_hash","state_hash"}))


def response(first,steps):
    return WorkflowView(initial=first,steps=steps,digest=sha256_json([s.model_dump(mode="json") for s in steps]))


def rebuild(db,review,wid):
    row=db.execute("SELECT lock_json FROM reply_locks WHERE lock_id=?",(wid,)).fetchone()
    check(row,"LOCK_REQUIRED")
    first=state=seed(db,review,LockedQuestion.model_validate_json(row[0]))
    steps=[]
    rows=db.execute("""SELECT e.event_id,e.version,e.request_hash,e.event_json,e.reply_id,e.result_hash,
                       d.draft_json,d.draft_hash,d.changes_json FROM workflow_events e
                       LEFT JOIN workflow_drafts d USING(event_id) WHERE workflow_id=? ORDER BY version""",(wid,))
    for eid,version,fingerprint,raw,rid,digest,draft,dh,delta in rows:
        event=WorkflowEvent.model_validate_json(raw)
        check(event.version==version and event.command.event_id==eid
              and sha256_json(event.command)==fingerprint,"EVENT_AUDIT_MISMATCH")
        check(rid==(event.reply.result.reply_id if event.reply else None),"REPLY_LINK_MISMATCH")
        if event.reply:
            audit_reply(db,event.reply)
        step=state_machine(state,event)
        check(sha256_json(step)==digest and canonical_json(step.draft)==draft and step.draft_hash==dh
              and changes(step)==delta,"EVENT_REPLAY_MISMATCH")
        steps.append(step)
        state=step.state
    snapshot=db.execute("SELECT version,state_json,state_hash FROM workflow_states WHERE workflow_id=?",
                        (wid,)).fetchone()
    check(steps and snapshot==(state.version,canonical_json(state),sha256_json(state)),"SNAPSHOT_MISMATCH")
    return response(first,steps)


def apply(db,review,request):
    c=Command.model_validate(request)
    check(c.workflow_id==c.lock.lock_id and c.lock.note_id==review.note_id
          and c.lock.input_fingerprint==review.input_fingerprint,"WORKFLOW_MISMATCH")
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("BEGIN IMMEDIATE")
    # Scope first, identical payload before version, order, expiry or model invocation.
    uid=c.workflow_id
    fingerprint=sha256_json(c)
    prior=db.execute("SELECT workflow_id,request_hash,version FROM workflow_events WHERE event_id=?",
                     (c.event_id,)).fetchone()
    if prior:
        check(prior[:2]==(uid,fingerprint),"EVENT_ID_CONFLICT")
        replay=rebuild(db,review,uid)
        return response(replay.initial,replay.steps[:prior[2]])
    lock=authorize(db,review,c.lock)
    version=db.execute("SELECT version FROM workflow_states WHERE workflow_id=?",(uid,)).fetchone()
    check(c.expected_version==(version[0] if version else 0),"VERSION_CONFLICT")
    if version:
        replay=rebuild(db,review,uid)
        first,steps=replay.initial,replay.steps
    else:
        first,steps=seed(db,review,lock),[]
    s=steps[-1].state if steps else first
    precheck(s,c)
    reply=None
    if c.action in ("ANSWER","SUPPLEMENT","TIMEOUT"):
        trusted=envelope(c)
        reply=t03.analyze(trusted.model_copy(deep=True),trusted)
        if reply.result.candidate:
            t03.parse(canonical_json(reply.result.candidate),trusted)
    event=WorkflowEvent(command=c,version=s.version+1,reply=reply)
    step=state_machine(s,event)
    if reply:
        t03.persist(db,reply)
        audit_reply(db,reply)
    params=(step.state.version,canonical_json(step.state),step.state_hash,uid)
    if version:
        write=db.execute("""UPDATE workflow_states SET version=?,state_json=?,state_hash=?
                            WHERE workflow_id=? AND version=? AND state_hash=?""",(*params,c.expected_version,step.before_hash))
        check(write.rowcount==1,"VERSION_CONFLICT")
    else:
        db.execute("INSERT INTO workflow_states(version,state_json,state_hash,workflow_id) VALUES (?,?,?,?)",params)
    db.execute("INSERT INTO workflow_events VALUES (?,?,?,?,?,?,?)",
               (c.event_id,uid,event.version,fingerprint,canonical_json(event),
                reply.result.reply_id if reply else None,sha256_json(step)))
    db.execute("INSERT INTO workflow_drafts VALUES (?,?,?,?)",
               (c.event_id,canonical_json(step.draft),step.draft_hash,changes(step)))
    return response(first,[*steps,step])
