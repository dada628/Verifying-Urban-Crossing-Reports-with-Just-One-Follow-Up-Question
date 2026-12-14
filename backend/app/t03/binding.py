"""Bind the explicitly opened sandbox to an immutable, certified M3 run."""
from datetime import datetime, timedelta, timezone
import json
from uuid import uuid4

from ..routing import route
from ..schemas import Handoff, canonical_json, sha256_json
from ..t01.validation import merge
from ..t02 import T02Receipt
from ..validator import text_input
from .contracts import LockedQuestion, ReplyInput, ReplySegment

DRILL = "INTERACTIVE_DRILL_REPLY"
REAL = "REAL_THREAD_REPLY"


class Blocked(ValueError):
    pass


def check(ok, code):
    if not ok:
        raise Blocked(code)


def stamp(time):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ")


def now():
    return datetime.now(timezone.utc)


def shift(utc, seconds):
    return stamp(datetime.fromisoformat(utc)+timedelta(seconds=seconds))


def parent(db, review, request, run_id=None):
    check(request.input_fingerprint==review.input_fingerprint, "INPUT_MISMATCH")
    row=db.execute("""SELECT r.run_id,t.receipt_json,e.draft_json,e.decision_json,
        a.plan_json,k.ranking_json,x.audit_json
        FROM review_runs r JOIN t02_runs t USING(run_id) JOIN evidence_runs e USING(run_id)
        JOIN action_runs a USING(run_id) JOIN ranking_runs k USING(run_id)
        JOIN t01_runs x USING(run_id) JOIN t05_runs USING(run_id)
        WHERE r.input_fingerprint=? AND r.draft_fingerprint=? AND r.state='ASK'
        AND (? IS NULL OR r.run_id=?) ORDER BY r.rowid DESC LIMIT 1""",
        (request.input_fingerprint,request.draft_fingerprint,run_id,run_id)).fetchone()
    check(row,"NO_CERTIFIED_QUESTION")
    uid,receipt,draft,decision,plan,rank,raw=row
    receipt=T02Receipt.model_validate_json(receipt)
    draft=Handoff.model_validate_json(draft)
    decision=json.loads(decision)
    facts=merge(text_input(review,canonical_json(json.loads(raw)["output"])))
    _,candidate,verified=route(review,facts,t02=receipt,run_id=uid)
    check(verified.state=="ASK" and candidate and receipt.gate.verified and not review.asked_count
          and not receipt.sent and not receipt.replies and draft.question
          and draft.draft_fingerprint==request.draft_fingerprint
          and verified.model_dump(mode="json")==json.loads(plan)
          and verified.ranking.model_dump(mode="json")==json.loads(rank)
          and verified.ranking.winner==decision["question_id"]==draft.question.question_id
          and decision["state"]=="ASK" and decision["input_fingerprint"]==review.input_fingerprint
          and decision["branch_matrix"]==next(s for s in json.loads(rank)["scores"]
                                              if s["question_id"]==verified.ranking.winner)["branch_matrix"]
          and all(getattr(candidate,k)==v for k,v in draft.question.model_dump().items()),"PARENT_MISMATCH")
    # The R13 reply grammar only understands a nearby location. Do not route an
    # answer to a coverage or works question through the location parser.
    check(candidate.missing_fact=="nearby_identity_location", "UNSUPPORTED_REPLY_FAMILY")
    return dict(run_id=uid,input_fingerprint=review.input_fingerprint,draft_fingerprint=draft.draft_fingerprint,
                note_id=review.note_id,source_tag=review.source_tag.value,question=draft.question,
                question_version=receipt.prompt_version,question_hash=sha256_json(draft.question),
                cutoff_utc=review.cutoff_utc,coordinates=review.coordinates,sector=receipt.gate.sector,
                radius_m=receipt.gate.radius_m,prior=[o for o in facts.observations if not o.timeline_only],
                asked_count=review.asked_count,sent=False)


def issue(db,review,request):
    ctx=parent(db,review,request)
    check(ctx["source_tag"] in ("SYNTHETIC_DRILL","DOMAIN_EXTENSION_DEMO"),"NOT_A_DRILL")
    lock=LockedQuestion(**ctx,lock_id=uuid4().hex,source=DRILL,locked_at=shift(review.cutoff_utc,1),
                        timeout_at=shift(review.cutoff_utc,86401),expires_at=stamp(now()+timedelta(minutes=30)))
    db.execute("INSERT INTO reply_locks VALUES (?,?,?,?)",
               (lock.lock_id,lock.run_id,sha256_json(lock),canonical_json(lock)))
    return lock


def authorize(db,review,submitted):
    row=db.execute("SELECT lock_json,lock_hash,run_id FROM reply_locks WHERE lock_id=?",
                   (submitted.lock_id,)).fetchone()
    check(row,"LOCK_REQUIRED")
    lock=LockedQuestion.model_validate_json(row[0])
    check(row[1]==sha256_json(lock) and lock.run_id==row[2],"LOCK_CORRUPT")
    check(lock.note_id==review.note_id==submitted.note_id,"NOTE_MISMATCH")
    check(lock.source==submitted.source==DRILL,"SOURCE_MISMATCH")
    check(lock.question==submitted.question and lock.question_hash==submitted.question_hash,
          "QUESTION_MISMATCH")
    check(lock.cutoff_utc==review.cutoff_utc==submitted.cutoff_utc,"CUTOFF_MISMATCH")
    check(lock==submitted and lock.input_fingerprint==review.input_fingerprint,"LOCK_MISMATCH")
    check(stamp(now())<lock.expires_at,"LOCK_EXPIRED")
    ctx=parent(db,review,lock,lock.run_id)
    check(all(getattr(lock,k)==v for k,v in ctx.items()),"STALE_CONTEXT")
    return lock


def drill_event(lock, form):
    # Each request is a separate hypothetical timeline, with no actual dispatch.
    check(lock.source==DRILL and form.lock==lock,"SOURCE_MISMATCH")
    stamp_utc=shift(lock.locked_at,60)
    if form.event=="timeout":
        check(form.text is None,"TIMEOUT_WITH_TEXT")
        segments=[]
        stamp_utc=lock.timeout_at
    else:
        check(form.text and form.text.strip(),"EMPTY_REPLY")
        segments=[ReplySegment(segment_id="reply-"+uuid4().hex,text=form.text,
                               occurred_at_utc=stamp_utc,visible_at_utc=stamp_utc)]
    return ReplyInput(lock=lock,note_id=lock.note_id,question_id=lock.question.question_id,source=DRILL,
                      source_ref=lock.lock_id,event=form.event,as_of=stamp_utc,segments=segments)


def validate_event(event, trusted):
    # trusted is constructed by the server from the form or a verified offline archive.
    check(event.note_id==trusted.lock.note_id,"NOTE_MISMATCH")
    check(event.question_id==trusted.lock.question.question_id,"QUESTION_MISMATCH")
    check(event.source==trusted.lock.source and event.source_ref==trusted.source_ref,"SOURCE_MISMATCH")
    check(event.lock==trusted.lock and event.as_of==trusted.as_of,"CUTOFF_MISMATCH")
    check(event.lock.cutoff_utc<=event.lock.locked_at<event.as_of,"EVENT_ORDER")
    if event.event=="timeout":
        check(not event.segments and event.as_of>=event.lock.timeout_at,"EARLY_TIMEOUT")
    else:
        check(len(event.segments)==1,"SEGMENT_NOT_ALLOWED")
        seg=event.segments[0]
        check(event.lock.locked_at<seg.occurred_at_utc<=seg.visible_at_utc<=event.as_of<event.lock.timeout_at,
              "REPLY_NOT_VISIBLE")
    check(event==trusted,"SEGMENT_NOT_ALLOWED")


# No certified question/comment pairs exist among the five M3 public cases.
# Require archive membership as well as matching semantic content. Never accept client provenance.
CERTIFIED_PAIRS = frozenset()


def verified_thread(event):
    """Require both reviewed question correspondence and a byte-pinned public comment."""
    from ..snapshots import BENCHMARKS, Snapshots
    lock=event.lock
    if (event.source!=REAL or lock.source!=REAL or lock.source_tag!="OSM_BENCHMARK"
            or lock.note_id not in BENCHMARKS or event.note_id!=lock.note_id
            or event.question_id!=lock.question.question_id or lock.question_hash!=sha256_json(lock.question)
            or event.event!="reply" or len(event.segments)!=1):
        return False
    seg=event.segments[0]
    if not (lock.cutoff_utc<=lock.locked_at<seg.occurred_at_utc<=seg.visible_at_utc<=event.as_of<lock.timeout_at):
        return False
    archive=Snapshots()
    raw=json.loads(archive.checked(f"cases/dev_benchmarks/{event.note_id}.json"))
    pair=(event.note_id,lock.input_fingerprint,lock.question_hash,lock.locked_at,event.source_ref)
    return (pair in CERTIFIED_PAIRS and raw["note_id"]==event.note_id
            and any(c["event"]=="commented" and c["source_id"]==event.source_ref==seg.segment_id
                    and c["visible_at_utc"]==seg.occurred_at_utc==seg.visible_at_utc
                    and c["text"]==seg.text for c in raw["comments"]))


def denominator(event, matches):
    if event.event=="timeout":
        return False,"NO_REPLY"
    if event.source!=REAL or event.lock.source_tag!="OSM_BENCHMARK":
        return False,"DRILL_EXCLUDED"
    if not verified_thread(event):
        return False,"NO_VERIFIED_THREAD_PAIR"
    return (True,"INCLUDED") if matches else (False,"UNRELATED")
