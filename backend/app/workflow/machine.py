"""Deterministic transition algebra. No I/O, clock, inference, or identifier allocation."""
from typing import Literal
from pydantic import Field

from ..action_costs import FULL_ACTIONS, UNITS, cost
from ..schemas import sha256_json, canonical_json
from ..t03 import parse, messages
from ..schemas.common import Contract, Fingerprint, Id, Ids, NoteId, Text, Utc
from ..schemas.decision import Actions, MatrixRow
from ..t03.binding import DRILL, check, shift
from ..t03.contracts import LockedQuestion, ReplyView, ReplyInput, ReplySegment
from ..t03.guard import observe

ActionType=Literal["LOCK","SIMULATE_SEND","ANSWER","TIMEOUT","SUPPLEMENT"]
Phase=Literal["SELECTED","LOCKED","AWAITING_REPLY","PRIORITIZED","WAIT"]
NEXT={"SELECTED":("LOCK",),"LOCKED":("SIMULATE_SEND",),"AWAITING_REPLY":("ANSWER","TIMEOUT"),
      "PRIORITIZED":("SUPPLEMENT",),"WAIT":()}
OFFSETS={"LOCK":0,"SIMULATE_SEND":1,"ANSWER":60,"SUPPLEMENT":120}
STRONG=("LOCATED","BOUNDED_NEGATIVE")


class Command(Contract):
    workflow_id: Id
    event_id: Id
    expected_version: int = Field(ge=0)
    action: ActionType
    lock: LockedQuestion
    object_refs: list[str]
    occurred_at_utc: Utc
    visible_at_utc: Utc
    text: str | None = Field(max_length=1200)


class WorkflowEvent(Contract):
    command: Command
    version: int
    reply: ReplyView | None


class WorkflowState(Contract):
    workflow_id: Id
    note_id: NoteId
    object_refs: list[str]
    input_fingerprint: Fingerprint
    lock_hash: Fingerprint
    source_tag: Id
    cutoff_utc: Utc
    visible_at_utc: Utc
    version: int
    phase: Phase
    question_id: Id | None
    asked_count: int = Field(ge=0,le=1)
    full_actions: Actions
    pending_actions: Actions
    discharged_actions: Actions
    total_cost: int
    priority_id: Id | None
    withdrawn_action_ids: Ids
    reply_ids: Ids
    history: Ids
    evidence_refs: Ids
    matrix: list[MatrixRow]
    reason: Id
    rule_version: Literal["workflow-1.0"]="workflow-1.0"


class Withdrawal(Contract):
    priority_id: Id
    reason: Id
    old_reply_id: Id
    new_reply_id: Id


class TransitionResult(Contract):
    event: WorkflowEvent
    state: WorkflowState
    before_hash: Fingerprint
    state_hash: Fingerprint
    before_cost: int
    gain: int
    discharged_action_ids: Actions
    restored_action_ids: Actions
    withdrawal: Withdrawal | None
    draft: list[Text]
    draft_hash: Fingerprint


class WorkflowView(Contract):
    initial: WorkflowState
    steps: list[TransitionResult]
    digest: Fingerprint


def initial(lock,refs,matrix):
    check(lock.source==DRILL and lock.source_tag in ("DOMAIN_EXTENSION_DEMO","SYNTHETIC_DRILL")
          and lock.question_hash==sha256_json(lock.question) and not lock.sent and not lock.asked_count,
          "NOT_ELIGIBLE")
    check([b.branch_id for b in matrix]==["LOCATED","BOUNDED_NEGATIVE","PARTIAL","WEAK_NEGATIVE",
          "WRONG_OBJECT","CONFLICT","NO_REPLY"] and all(
          b.question_id==lock.question.question_id and b.catalog_id=="cat_nearby_location_1.0"
          and set(b.evidence_refs)<={o.id for o in lock.prior} for b in matrix),"INVALID_BRANCH_MAPPING")
    return WorkflowState(workflow_id=lock.lock_id,note_id=lock.note_id,object_refs=refs,
        input_fingerprint=lock.input_fingerprint,lock_hash=sha256_json(lock),source_tag=lock.source_tag,
        cutoff_utc=lock.cutoff_utc,visible_at_utc=lock.cutoff_utc,version=0,phase="SELECTED",
        question_id=lock.question.question_id,asked_count=0,full_actions=list(FULL_ACTIONS),
        pending_actions=list(FULL_ACTIONS),discharged_actions=[],total_cost=cost(FULL_ACTIONS),
        priority_id=None,withdrawn_action_ids=[],reply_ids=[],history=[],evidence_refs=matrix[0].evidence_refs,
        matrix=matrix,reason="M3_SELECTED")


def scheduled(lock,action):
    return lock.timeout_at if action=="TIMEOUT" else shift(lock.locked_at,OFFSETS[action])


def precheck(s,c):
    check(c.workflow_id==s.workflow_id==c.lock.lock_id and c.lock.note_id==s.note_id,"WORKFLOW_MISMATCH")
    check(c.object_refs==s.object_refs,"OBJECT_MISMATCH")
    check(s.lock_hash==sha256_json(c.lock) and c.lock.input_fingerprint==s.input_fingerprint
          and c.lock.cutoff_utc==s.cutoff_utc and c.lock.source_tag==s.source_tag,"LOCK_MISMATCH")
    check(c.expected_version==s.version==len(s.history),"VERSION_CONFLICT")
    check(c.event_id not in s.history,"DUPLICATE_EVENT")
    check(c.action in NEXT[s.phase],"TRANSITION_FORBIDDEN")
    check(s.asked_count==int(s.phase not in ("SELECTED","LOCKED")),"BUDGET_MISMATCH")
    base=initial(c.lock,c.object_refs,s.matrix)
    expected={"SELECTED":0,"LOCKED":1,"AWAITING_REPLY":2,"PRIORITIZED":3}
    last={0:s.cutoff_utc,1:c.lock.locked_at,2:scheduled(c.lock,"SIMULATE_SEND"),3:scheduled(c.lock,"ANSWER")}
    check(s.version==expected[s.phase] and s.visible_at_utc==last[s.version]
          and s.question_id==(base.question_id if s.version<2 else None)
          and s.evidence_refs==base.evidence_refs and not s.withdrawn_action_ids
          and len(s.reply_ids)==int(s.version==3)
          and (s.version!=3 or (s.priority_id=="priority-"+s.reply_ids[0] and s.reason in STRONG)),
          "STATE_MISMATCH")
    check(s.visible_at_utc<c.occurred_at_utc<=c.visible_at_utc,"EVENT_ORDER")
    check(c.occurred_at_utc==c.visible_at_utc==scheduled(c.lock,c.action),"EVENT_NOT_VISIBLE")
    if c.action in ("ANSWER","SUPPLEMENT"):
        check(c.text and c.text.strip(),"EMPTY_EVIDENCE")
    else:
        check(c.text is None,"UNEXPECTED_EVIDENCE")
    check(s.full_actions==list(FULL_ACTIONS) and cost(s.pending_actions)==s.total_cost
          and s.pending_actions==[a for a in FULL_ACTIONS if a not in s.discharged_actions]
          and bool(s.priority_id)==(s.phase=="PRIORITIZED")
          and s.discharged_actions==(["LN"] if s.priority_id else []),"STATE_MISMATCH")


def envelope(c):
    segments=[] if c.action=="TIMEOUT" else [ReplySegment(segment_id=c.event_id,text=c.text,
              occurred_at_utc=c.occurred_at_utc,visible_at_utc=c.visible_at_utc)]
    return ReplyInput(lock=c.lock,note_id=c.lock.note_id,question_id=c.lock.question.question_id,
                      source=DRILL,source_ref=c.lock.lock_id,as_of=c.visible_at_utc,segments=segments,
                      event="timeout" if c.action=="TIMEOUT" else "reply")


def validated_kind(c,v):
    check(v is not None and v.envelope==envelope(c),"REPLY_BINDING")
    r=v.result
    check(v.digest==sha256_json(r) and r.input_hash==sha256_json(v.envelope)
          and not r.in_denominator and not r.network_calls,"REPLY_FINGERPRINT")
    timeout=c.action=="TIMEOUT"
    check(r.semantic_reason==("ANSWERS_TARGET" if r.semantic_matches_question else "NO_TARGET_ANSWER")
          and r.exclusion==("NO_REPLY" if timeout else "DRILL_EXCLUDED")
          and r.prompt_hash==(None if timeout else sha256_json(messages(v.envelope))),"REPLY_RECEIPT")
    if timeout:
        check(r.kind=="NO_REPLY" and r.mode=="program" and not r.candidate and not r.fixture_calls
              and not r.spans and not r.semantic_matches_question and not r.prior_conflict_refs
              and not r.unknowns and r.reason=="REPLAY_DEADLINE","INVALID_TIMEOUT")
        return r.kind
    check(r.mode=="offline_replay" and r.fixture_calls==1 and r.kind!="NO_REPLY","REPLY_MODE")
    if not r.candidate:
        check(r.kind=="UNKNOWN" and not r.semantic_matches_question and not r.spans
              and not r.prior_conflict_refs and r.unknowns==["manual_review"],"INVALID_DEGRADATION")
        return r.kind
    parse(canonical_json(r.candidate),v.envelope)
    kind,matched,_,spans,missing,prior=observe(v.envelope)
    check(r.spans==spans and r.prior_conflict_refs==prior and r.unknowns==missing
          and r.semantic_matches_question==matched,"REPLY_EVIDENCE")
    check(r.kind==kind or (r.kind=="UNKNOWN" and r.reason=="UNSUPPORTED_STRONG_CLAIM"
                           and kind in STRONG),"GRADE_MISMATCH")
    if r.kind in STRONG:
        supported={(claim.attribute,claim.value) for claim in r.candidate.claims}
        essential={"date","identity","coordinates","offset"} if kind=="LOCATED" else {
            "date","identity","junction","negative","extent","coverage","visibility","east"}
        check(matched and r.candidate.kind==kind and r.candidate.semantic_matches_question
              and all((p.attribute,p.quote) in supported for p in spans if p.attribute in essential),
              "STRONG_NOT_SUPPORTED")
    return r.kind


def state_machine(state,event):
    s=WorkflowState.model_validate(state)
    e=WorkflowEvent.model_validate(event)
    c=e.command
    precheck(s,c)
    check(e.version==s.version+1,"VERSION_CONFLICT")
    check(bool(e.reply)==(c.action in ("ANSWER","TIMEOUT","SUPPLEMENT")),"REPLY_REQUIRED")
    phase="LOCKED" if c.action=="LOCK" else "AWAITING_REPLY"
    reason=c.action
    priority=None
    withdrawn=list(s.withdrawn_action_ids)
    replies=list(s.reply_ids)
    left=list(FULL_ACTIONS)
    withdrawal=None
    if e.reply:
        kind=validated_kind(c,e.reply)
        rid=e.reply.result.reply_id
        check(rid not in replies,"REPLY_REUSE")
        replies.append(rid)
        reason=kind
        if kind in STRONG:
            check(c.action=="ANSWER","SECOND_ADVANCE_FORBIDDEN")
            row=next((b for b in s.matrix if b.branch_id==kind),None)
            check(row and row.handler=="project" and row.gain==1 and row.question_id==c.lock.question.question_id
                  and row.remaining_actions==["L0","T","R"],"INVALID_BRANCH_MAPPING")
            left=list(row.remaining_actions)
            phase="PRIORITIZED"
            priority="priority-"+rid
        else:
            phase="WAIT"
            if s.priority_id:
                withdrawal=Withdrawal(priority_id=s.priority_id,reason=kind,
                    old_reply_id=s.reply_ids[-1],new_reply_id=rid)
                withdrawn.append(s.priority_id)
    restored=[a for a in left if a not in s.pending_actions]
    dropped=[a for a in s.pending_actions if a not in left]
    updated=WorkflowState.model_validate(dict(s.model_dump(),phase=phase,version=e.version,
        visible_at_utc=c.visible_at_utc,history=s.history+[c.event_id],reply_ids=replies,
        pending_actions=left,discharged_actions=[a for a in FULL_ACTIONS if a not in left],
        priority_id=priority,withdrawn_action_ids=withdrawn,total_cost=cost(left),reason=reason,
        asked_count=s.asked_count+int(c.action=="SIMULATE_SEND"),
        question_id=s.question_id if phase=="LOCKED" else None))
    if phase=="PRIORITIZED":
        goal=("按回复点位复查同一设施" if reason=="LOCATED" else
              "仅在已覆盖范围内记录未见，复核原点")
        goal+=("（限标注点以东 30 米内）" if c.lock.sector=="east" else
               "（限标注点外 5 至 30 米）" if reason=="BOUNDED_NEGATIVE" else "（限回复点位）")
    elif phase=="WAIT":
        goal="撤回旧优先项，恢复邻近查找" if withdrawal else "证据不足，保留全部核验范围"
    else:
        goal="仅锁定演练问句" if phase=="LOCKED" else "已模拟发问，等待证据"
    draft=[f"人工核验 · #{s.note_id} · {goal}",*[UNITS[a]["task"] for a in left]]
    if e.reply and e.reply.envelope.segments:
        draft.append("本次原文 · "+e.reply.envelope.segments[0].text)
    return TransitionResult(event=e,state=updated,before_hash=sha256_json(s),state_hash=sha256_json(updated),
        before_cost=s.total_cost,gain=s.total_cost-updated.total_cost,discharged_action_ids=dropped,
        restored_action_ids=restored,withdrawal=withdrawal,draft=draft,draft_hash=sha256_json(draft))
