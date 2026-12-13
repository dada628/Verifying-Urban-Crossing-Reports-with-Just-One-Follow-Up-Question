"""Replay validated evidence and deliver only server-certified actions."""
from threading import Thread
from contextvars import copy_context
from .model_adapter import current
from time import monotonic
from uuid import uuid4

from .t01 import extract
from .t01.validation import locate, merge
from .validator import (Rejected, approved_scope, certify, check_run, manual_text, normalize)
from .t05 import assess, combine, VisualReport
from .schemas import Decision, Handoff, ReviewInput, ReviewPacket
from .policy import EXAMPLES, location_question, handoff_policy
from .routing import route
from .t02 import generate
from .action_costs import VERSION
from .schemas.decision import Question


TEXT_BUDGET = 8.0


def guarded_text(review, audit, data_snapshot, live, deadline, run_id):
    attempts = []
    for attempt in range(2):
        remaining = deadline - monotonic()
        if remaining <= 0:
            audit.update(attempts=attempts, run_id=run_id, note_id=review.note_id, cutoff_utc=review.cutoff_utc,
                         source_tag=review.source_tag.value, input_fingerprint=review.input_fingerprint,
                         model_mode="live_model" if live else "offline_replay", data_snapshot=data_snapshot)
            break
        log, values = {}, []

        def call():
            try:
                raw = extract(review, audit=log, data_snapshot=data_snapshot, live=live,
                              timeout=remaining, repair=bool(attempt))
                values.append(normalize(review, raw))
            except Rejected as exc:
                log.update(issue=exc.issue(), error=exc.code)
            except ValueError as exc:
                log.setdefault("error", str(exc))

        task = Thread(target=copy_context().run, args=(call,), daemon=True)
        task.start()
        task.join(max(0, deadline - monotonic()))
        late = task.is_alive() or monotonic() >= deadline
        summary = {key: log[key] for key in ("prompt_hash", "output_hash", "transport_attempted", "error", "issue")
                   if key in log}
        if late:
            summary["error"] = "MODEL_TIMEOUT"
        if live and log.get("requests") == 2:
            attempts.append(dict(transport_attempted=True, error="FORMAT_ERROR"))
        attempts.append(summary)
        if not late:
            audit.update(log)
        audit.update(attempts=attempts, run_id=run_id, note_id=review.note_id, cutoff_utc=review.cutoff_utc,
                     source_tag=review.source_tag.value, input_fingerprint=review.input_fingerprint,
                     model_mode="live_model" if live else "offline_replay", data_snapshot=data_snapshot)
        if values and not late:
            text = values[0]
            audit.pop("error", None)
            audit.pop("issue", None)
            audit.update(wire_output=log["output"], wire_locations=log["locations"],
                         output=text.model_dump(), locations=locate(review, text))
            return text
        if (live and current.get()) or summary.get("error") != "SCHEMA_INVALID":
            break
    last = attempts[-1] if attempts else {}
    code = last.get("error", "MODEL_TIMEOUT")
    if code == "SCHEMA_INVALID":
        code = "MODEL_INVALID_OUTPUT_EXHAUSTED"
    if code == "MISSING_MODEL_CONFIG":
        code = "MODEL_KEY_MISSING"
    for key in ("output", "locations"):
        audit.pop(key, None)
    audit.update(result="REJECTED", error=code, issue=dict(code=code,
                 path=last.get("issue", {}).get("path", "$"), stage=last.get("issue", {}).get("stage", 1)))
    audit.setdefault("text_model_id", None)
    audit.setdefault("vision_model_id", None)
    audit.setdefault("prompt_version", "t01-1.0")
    audit.setdefault("rule_version", VERSION)
    return manual_text(review)


def replay(review: ReviewInput, **kwargs) -> ReviewPacket:
    """Offline and streaming callers drive exactly the same sequence."""
    for result in replay_steps(review, **kwargs):
        pass
    return result


def replay_steps(review: ReviewInput, *, audit=None, data_snapshot="r03.1", live_vision=False, fetch=False,
           live_text=False, live_t02=False, run_id=None):
    approved_scope(review)
    frozen = review
    run_id = run_id or uuid4().hex
    n = review.note_id
    key = dict(note_id=n, cutoff_utc=review.cutoff_utc)
    audit = {} if audit is None else audit
    audit.clear()
    deadline = current.get().until if current.get() and live_text else monotonic() + TEXT_BUDGET
    text = guarded_text(review, audit, data_snapshot, live_text, deadline, run_id)
    manual = audit["result"] == "REJECTED"
    yield text
    vision = dict(run_id=audit["run_id"])
    facts = merge(text)
    try:
        if manual:
            visual = VisualReport(**key, input_fingerprint=review.input_fingerprint,
                                  source_tag=review.source_tag.value, mode="offline_replay",
                                  origin="UNVERIFIED", status="unavailable" if review.attachment_refs else "absent",
                                  reason="TEXT_REJECTED")
            vision.update(report=visual.model_dump(mode="json"), transport_attempted=False)
        else:
            visual = assess(review, text, audit=vision, live=live_vision, fetch=fetch, deadline=deadline)
        if visual.model_dump(mode="json") != vision.get("report"):
            raise ValueError("VISUAL_AUDIT_MISMATCH")
        review, facts = combine(review, facts, visual)
    except (ValueError, RuntimeError, OSError):
        # The image is optional. A rejected merge must not drop the validated T01 packet.
        visual = VisualReport(**key, input_fingerprint=review.input_fingerprint,
                              source_tag=review.source_tag.value, mode="live_model" if live_vision else "offline_replay",
                              origin="UNVERIFIED", status="unavailable", reason="VISUAL_MERGE_REJECTED")
        vision.update(fallback_code="VISUAL_DEGRADED_TEXT_ONLY", report=visual.model_dump(mode="json"))
    audit["vision"] = vision
    yield visual
    cue_ids = [cue.cue_id for cue in facts.visual_cues]
    support = [o for o in facts.observations if not o.timeline_only]
    segments = {ref.segment_id for o in support for ref in o.refs}
    from .routing import preflight
    from .t02.gate import AnswerabilityGate
    _, stage, _, _ = preflight(review, facts, degraded=manual)
    gate = AnswerabilityGate.check(review, facts, stage)
    yield gate
    receipt = generate(review, facts, run_id, deadline, degraded=manual, live=live_t02)
    if receipt.gate != gate:
        raise ValueError("GATE_CHANGED")
    audit["t02"] = receipt.model_dump(mode="json")
    rules, q, plan = route(review, facts, degraded=manual, t02=receipt, run_id=run_id)
    status, state, reason = rules.evidence_status, plan.state, plan.reason
    audit.update(plan=plan.model_dump(mode="json"), rule_version=plan.rule_version)
    yield plan
    policy = handoff_policy(n, status, visual, plan)
    actions = policy.pop("next_actions")
    shared = dict(**key, state=state, next_actions=actions,
                  reason_codes=[reason, audit["error"]] if manual else [reason])
    question = Question.model_validate(q.model_dump(include=set(Question.model_fields))) if q and state == "ASK" else None
    selected = next((s for s in plan.ranking.scores if s.question_id == plan.ranking.winner), None)
    matrix = selected.branch_matrix if selected else []
    decision = Decision(**shared, input_fingerprint=review.input_fingerprint,
                        pending_actions=[item.action for item in plan.lines],
                        withdrawn_action_ids=[], question_id=question.question_id if question else None,
                        branch_matrix=matrix, support_refs=[o.id for o in support],
                        visual_support_refs=cue_ids)
    draft = Handoff(**shared, **policy, question=question, visual_evidence=cue_ids,
                    evidence=[s.segment_id for s in review.allowed_segments if s.segment_id in segments])
    packet = ReviewPacket(review=review, extraction=facts, candidate=q, signals=rules, decision=decision, handoff=draft)
    issue = audit.get("issue") or vision.get("issue")
    if status == "conflict":
        issue = dict(code="EVIDENCE_CONFLICT", path="extraction.visual_cues")
    proof = certify(frozen, packet, text=text, visual=visual, actions=actions, direct=rules.direct_action,
                    manual=manual, issue=issue, t02=receipt, run_id=run_id, attempts=len(audit["attempts"]))
    audit["proof"] = proof.model_dump()
    check_run(run_id, frozen, audit)
    yield packet
