"""Session-bound assessment journal. Only an authorized current lock may enter history."""
from contextlib import closing
from datetime import datetime,timezone
import sqlite3
from uuid import uuid4

from .. import action_costs,t01
from ..offline import replay
from ..routing import check_plan
from ..schemas import canonical_json as encode,sha256_json as digest
from ..snapshots import FIRST,Snapshots
from ..validator import Proof,check_run
from ..t03.binding import check,Blocked
from .contracts import (Assessment,AssessmentDraft,AssessmentLockRequest,AssessmentLockReceipt,
                        AssessmentView,EditAssessment,RevealRequest,RevealResult)
from . import history


def assess(store,review,*,later=False):
    run=uuid4().hex
    audit={}
    packet=replay(review,audit=audit,data_snapshot=store.manifest["version"],run_id=run)
    check_run(run,review,audit)
    proof=Proof.model_validate(audit["proof"])
    plan=check_plan(packet,audit,proof)
    check(not proof.manual and not proof.error and not audit["transport_attempted"],"EVIDENCE_INVALID")
    handoff=history.expand(packet,proof) if later else packet.handoff
    draft=AssessmentDraft(handoff=handoff,reviewer_note="")
    return Assessment(run_id=run,packet=packet,proof=proof,plan=plan,draft=draft,revision=1,
        rule_version=plan.rule_version,prompt_version=audit["prompt_version"],draft_fingerprint=digest(draft),
        text_attempts=len(audit["attempts"]),vision_status=audit["vision"]["report"]["status"],
        t02_fixture_calls=audit["t02"]["fixture_calls"])


def validate(a,review,*,later=False):
    p=a.packet
    check(a.rule_version==action_costs.VERSION and a.prompt_version==t01.VERSION,"VERSION_DRIFT")
    action_costs.load_rules()
    check(p.review==review and a.plan.input_fingerprint==review.input_fingerprint
          and a.draft_fingerprint==digest(a.draft),"FINGERPRINT_MISMATCH")
    check(p.decision.support_refs==a.proof.support_refs==a.plan.support_refs
          and p.decision.pending_actions==a.proof.pending_actions==[line.action for line in a.plan.lines]
          and a.plan.total_cost==action_costs.cost(a.proof.pending_actions)
          and not a.proof.manual and not a.proof.error,"EVIDENCE_INVALID")
    segments={s.segment_id:s for s in review.allowed_segments}
    quotes=[(o.id,r.segment_id,r.quote) for o in p.extraction.observations
            if o.id in p.decision.support_refs for r in o.refs]
    for link in a.proof.links:
        seg=segments.get(link.segment_id)
        check(seg and link.visible_at_utc==seg.visible_at_utc and link.quote and link.quote in seg.text,
              "SEGMENT_NOT_VISIBLE_AT_CUTOFF")
    check(quotes==[(l.observation_id,l.segment_id,l.quote) for l in a.proof.links],"INVALID_PROJECTION")
    check(a.draft.handoff==(history.expand(p,a.proof) if later else p.handoff),"INVALID_DRAFT")


def current(db,scope,review):
    row=db.execute("""SELECT revision,document,digest,run_id FROM assessment_versions WHERE
        session_id=? AND note=? ORDER BY revision DESC LIMIT 1""",scope).fetchone()
    if not row:
        return None,None
    rev,raw,fp,run=row
    a=Assessment.model_validate_json(raw)
    check(fp==digest(a) and a.revision==rev and a.run_id==run,"ASSESSMENT_INVALID")
    validate(a,review)
    registered=db.execute("""SELECT operation,result_hash FROM disclosure_audit
        WHERE session_id=? AND note=? AND revision=? AND outcome='OK' ORDER BY id""",(*scope,rev)).fetchall()
    check(registered and registered[0]==("assess",digest(view(a,None))),"REVISION_UNREGISTERED")
    row=db.execute("SELECT lock_id,receipt,digest FROM assessment_locks WHERE session_id=? AND note=? AND revision=?",
                   (*scope,rev)).fetchone()
    if not row:
        check(not any(op=='lock' for op,_ in registered),'LOCK_INVALID')
        return a,None
    lock_id,data,seal=row
    r=AssessmentLockReceipt.model_validate_json(data)
    check(digest(r)==seal and r.lock_id==lock_id and r==receipt(a,scope[0],lock_id,r.locked_utc),"LOCK_INVALID")
    check(('lock',digest(view(a,r))) in registered,'LOCK_UNREGISTERED')
    return a,r


def receipt(a,sid,uid,when):
    s=a.packet.review
    return AssessmentLockReceipt(lock_id=uid,session_id=sid,note_id=s.note_id,cutoff_utc=s.cutoff_utc,
        input_fingerprint=s.input_fingerprint,draft_fingerprint=digest(a.draft),revision=a.revision,
        rule_version=a.rule_version,prompt_version=a.prompt_version,run_id=a.run_id,
        source_tag=s.source_tag,object_refs=s.object_refs,record_hash=digest(a),locked_utc=when)


def view(a,r):
    return AssessmentView(current=a,receipt=r,digest=digest([a.model_dump(mode="json"),r.model_dump() if r else None]))


def disclose(db,store,a,r):
    # No later snapshot, archive, cached disclosure or timeline has been opened above this line.
    b=history.extend(store,a.packet.review)
    cached=db.execute("SELECT document,digest FROM disclosures WHERE lock_id=?",(r.lock_id,)).fetchone()
    logged=db.execute("""SELECT result_hash FROM disclosure_audit WHERE session_id=? AND note=? AND
         revision=? AND operation='reveal' AND outcome='OK' ORDER BY id LIMIT 1""",
         (r.session_id,str(r.note_id),r.revision)).fetchone()
    check((cached is None and logged is None) or (cached and logged==(cached[1],)),"HISTORY_UNREGISTERED")
    if cached:
        result=RevealResult.model_validate_json(cached[0])
        check(digest(result)==cached[1] and result.original==a and result.receipt==r,"HISTORY_INVALID")
        later=result.later
    else:
        later=assess(store,b,later=True)
    validate(later,b,later=True)
    diff=history.compare(a,later)
    body=dict(original=a,receipt=r,later=later,diff=diff)
    verified=RevealResult(**body,digest=digest({k:v.model_dump(mode="json") for k,v in body.items()}))
    if cached:
        check(verified==result,"HISTORY_INVALID")
    else:
        db.execute("INSERT INTO disclosures VALUES(?,?,?)",(r.lock_id,encode(verified),digest(verified)))
    return verified


def execute(db,scope,op,body,eid,request_hash):
    sid,note=scope
    check(sid and note in {str(n) for n in FIRST},"SESSION_OR_CASE_REQUIRED")
    store=Snapshots()
    review=store.initial(next(n for n in FIRST if str(n)==note))
    a,r=current(db,scope,review)
    prior=db.execute("""SELECT session_id,note,operation,request_hash,revision,result_hash FROM disclosure_audit
                        WHERE event_id=? AND outcome='OK'""",(eid,)).fetchone()
    if prior:
        check(prior[:4]==(*scope,op,request_hash),"EVENT_ID_CONFLICT")
        check(a and a.revision==prior[4],"STALE_REVISION")
    if op=="assess" and body=={}:
        if a:
            return view(a,r),False
        a=assess(store,review)
    else:
        check(a,"ASSESSMENT_REQUIRED")
        if op=="reveal":
            check(r,"LOCK_REQUIRED")
            req=RevealRequest.model_validate(body)
            claimed=req.receipt
            check(claimed.session_id==sid,"SESSION_MISMATCH")
            check(claimed.note_id==r.note_id and claimed.object_refs==r.object_refs,"OBJECT_MISMATCH")
            check(claimed.rule_version==r.rule_version and claimed.prompt_version==r.prompt_version,"VERSION_DRIFT")
            check(claimed.lock_id==r.lock_id and claimed==r,"RECEIPT_MISMATCH")
        else:
            req=(EditAssessment if op=="assess" else AssessmentLockRequest).model_validate(body)
        check(req.input_fingerprint==review.input_fingerprint,"INPUT_MISMATCH")
        if op=="assess" and prior:
            original=view(a,None)
            return (original if digest(original)==prior[5] else view(a,r)),False
        check(req.expected_revision==a.revision,"STALE_REVISION")
        if op=="assess":
            if req.reviewer_note==a.draft.reviewer_note:
                return view(a,r),True
            draft=AssessmentDraft(handoff=a.packet.handoff,reviewer_note=req.reviewer_note)
            a=a.model_copy(update=dict(revision=a.revision+1,draft=draft,draft_fingerprint=digest(draft)))
        else:
            check(req.draft==a.draft and digest(req.draft)==a.draft_fingerprint,"DRAFT_MISMATCH")
            if op=="reveal":
                return disclose(db,store,a,r),not prior
            if not r:
                when=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                r=receipt(a,sid,"assessment-"+uuid4().hex,when)
                db.execute("INSERT INTO assessment_locks VALUES(?,?,?,?,?,?)",
                           (r.lock_id,*scope,a.revision,encode(r),digest(r)))
            return view(a,r),not prior
    validate(a,review)
    db.execute("INSERT INTO assessment_versions VALUES (?,?,?,?,?,?)",
               (*scope,a.revision,a.run_id,encode(a),digest(a)))
    return view(a,None),True


def submit(path,sid,note,op,body):
    scope=(sid,note)
    eid=body.get("event_id") if isinstance(body,dict) else None
    if not isinstance(eid,str) or not 0<len(eid)<=80:
        eid=uuid4().hex
    request_hash=digest(body)
    with closing(sqlite3.connect(path,timeout=6)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        def log(outcome,revision=None,result=None):
            db.execute("""INSERT INTO disclosure_audit(event_id,session_id,note,operation,request_hash,
                       outcome,revision,result_hash) VALUES(?,?,?,?,?,?,?,?)""",
                       (eid,*scope,op,request_hash,outcome,revision,result))
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                result,write=execute(db,scope,op,body,eid,request_hash)
                if write:
                    log("OK",result.original.revision if op=="reveal" else result.current.revision,digest(result))
                return result
        except (ValueError,KeyError,TypeError,IndexError,OSError,sqlite3.Error) as error:
            code=str(error) if isinstance(error,Blocked) else (
                "STORAGE_ERROR" if isinstance(error,sqlite3.Error) else "INVALID_BINDING")
            with db:
                log(code)
            raise Blocked(code) from None
