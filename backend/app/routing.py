"""Round 09. Consume validated observations. No case catalogue, credentials or model calls."""
import re
from typing import Literal

from .action_costs import Action, DIGEST, FULL_ACTIONS, UNITS, VERSION, cost
from .obstruction import active_risks
from .ranker import SingleQuestionRanker, Ranking
from .schemas import Extraction, ReviewInput, RuleSignals, resolve_state
from .schemas.common import Contract, Fingerprint, Id, Ids, SnapshotKey, State, require
from .t01.validation import claims_in


class Risk(Contract):
    reason: Id
    observation_id: Id | None
    segment_id: Id | None
    cue_id: Id | None


class ActionLine(Contract):
    action: Action
    cost: int


class ActionPlan(SnapshotKey):
    input_fingerprint: Fingerprint
    rule_version: Id
    config_sha256: Fingerprint
    state: State
    reason: Id
    gate: Literal["EVIDENCE", "DIRECT", "OBSTRUCTION", "CONTINUE"]
    high_obstruction_risk: bool
    risks: list[Risk]
    direct_refs: Ids
    support_refs: Ids
    lines: list[ActionLine]
    total_cost: int
    ranking: Ranking | None


class ObstructionGuard:
    @staticmethod
    def inspect(observations, cues, clauses, degraded):
        risks = []
        for o in observations:
            for ref in o.refs:
                parts = clauses[ref.segment_id]
                # Fallback observations preserve the complete source, including punctuation.
                quotes = parts if degraded else [ref.quote]
                for q in quotes:
                    for kind in active_risks(q, parts):
                        item = Risk(reason=kind, observation_id=o.id, segment_id=ref.segment_id, cue_id=None)
                        if item not in risks:
                            risks.append(item)
        for cue in cues:
            if cue.obstruction_detected:
                require(cue.source_level == "VISUAL_CANDIDATE", "VISUAL_OVERCLAIM", "视觉权限越界")
                risks.append(Risk(reason=cue.finding_kind, observation_id=None,
                                  segment_id=None, cue_id=cue.cue_id))
        return risks


OFFSET = re.compile(r"\bcrossing (?:is )?set back from (?:the )?(?:junction|intersection)\b|"
                    r"(?:过街点|斑马线).{0,6}(?:退后设置|偏离路口)", re.I)
JUNCTION = re.compile(r"\b(?:at|on)\b.+\b(?:junction|intersection) (?:with|of) \w+|"
                      r"\b(?:junction|intersection) of .+ (?:and|&) .+", re.I)
PRESENCE = re.compile(r"\b(?:is there|check|verify|confirm)\b[^.?!]*\b(?:pedestrian )?crossing\b", re.I)
STRIPES = re.compile(r"磨损.{0,8}白色条纹|残留.{0,6}条纹|worn (?:white )?(?:stripes|markings)", re.I)
ORIGIN = re.compile(r"原标注点|原点|at the (?:pin|marked point)", re.I)
UNCERTAIN = re.compile(r"\b(?:no|not|possibly|perhaps|maybe|might|unsure|unclear|uncertain|"
                       r"probably|could be|may be)\b|没有|未见|可能|不确定|疑似|并非|并未", re.I)


def direct_action(observations, clauses):
    """Only explicit text tasks can narrow the set. Do not infer a distance from a pin."""
    found = {}
    if any(o.kind == "REPORTED_ABSENCE" for o in observations):
        return None, []
    for o in observations:
        for ref in o.refs:
            for context in clauses[ref.segment_id]:
                q = ref.quote
                if q not in context or UNCERTAIN.search(context):
                    continue
                action = None
                if o.kind == "POSITION_CLUE" and OFFSET.search(q) and not context.endswith(("?", "？")):
                    action = "LN"
                elif o.kind == "POSITION_CLUE" and JUNCTION.search(q) and PRESENCE.search(context):
                    action = "L0"
                elif o.kind == "OTHER" and STRIPES.search(q) and ORIGIN.search(context):
                    action = "L0"
                if action:
                    found.setdefault(action, []).append(o.id)
    if len(found) != 1:
        return None, []
    action, refs = next(iter(found.items()))
    return action, list(dict.fromkeys(refs))


def preflight(review: ReviewInput, facts: Extraction, *, degraded=False):
    """Called after T01/T05 validation and again by the independent packet guard."""
    facts.check_against(review)
    observations = [o for o in facts.observations if not o.timeline_only]
    clauses = {s.segment_id: [part for _, part in claims_in(s.text)] for s in review.allowed_segments}
    risks = ObstructionGuard.inspect(observations, facts.visual_cues, clauses, degraded)
    require(bool(risks) == facts.obstruction_signal, "OBSTRUCTION_MISMATCH", "风险与已核依据不符")
    kinds = {c.finding_kind for c in facts.visual_cues}
    absence = any(o.kind == "REPORTED_ABSENCE" for o in observations)
    conflict = ("CLEAR_VIEW" in kinds and facts.obstruction_signal) or ("MARKING_TRACE" in kinds and absence)
    status = "degraded" if degraded else "conflict" if conflict else "usable"
    direct, direct_refs = None, []
    if status == "usable" and facts.scope == "CROSSING":
        direct, direct_refs = direct_action(observations, clauses)
    signals = RuleSignals(evidence_status=status, direct_action=direct,
                          high_obstruction_risk=bool(risks), fallback_received=None)
    gate = ("EVIDENCE" if status != "usable" else "DIRECT" if direct else
            "OBSTRUCTION" if risks else "CONTINUE")
    return signals, gate, direct_refs, risks


def route(review: ReviewInput, facts: Extraction, *, degraded=False, t02=None, run_id=None):
    signals, gate, direct_refs, risks = preflight(review, facts, degraded=degraded)
    direct = signals.direct_action
    observations = [o for o in facts.observations if not o.timeline_only]
    q, ranking = (SingleQuestionRanker.select(review, facts, gate, signals, t02, run_id)
                  if t02 is not None else (None, None))
    state, reason = resolve_state(review, facts, signals, q)
    actions = [direct] if state == "DIRECT" else list(FULL_ACTIONS)
    plan = ActionPlan(note_id=review.note_id, cutoff_utc=review.cutoff_utc,
                      input_fingerprint=review.input_fingerprint, rule_version=VERSION,
                      config_sha256="sha256:"+DIGEST, state=state, reason=reason, gate=gate,
                      high_obstruction_risk=bool(risks), risks=risks, direct_refs=direct_refs,
                      support_refs=[o.id for o in observations],
                      lines=[ActionLine(action=k, cost=UNITS[k]["cost"]) for k in actions],
                      total_cost=cost(actions), ranking=ranking)
    if ranking and (ranking.full_actions != actions or ranking.state != plan.state):
        raise ValueError("RANK_PLAN_MISMATCH")
    return signals, q, plan


def check_plan(packet, audit, proof):
    """Last check at the write boundary, independent of the projection supplied for display."""
    from .action_costs import load_rules
    from .schemas import ReviewPacket
    load_rules()
    ReviewPacket.model_validate(packet)
    signals, candidate, expected = route(packet.review, packet.extraction, degraded=proof.manual,
                                         t02=audit["t02"], run_id=audit["run_id"])
    plan = ActionPlan.model_validate(audit["plan"])
    matrix = next((s.branch_matrix for s in expected.ranking.scores
                   if s.question_id == expected.ranking.winner), [])
    if (packet.decision.branch_matrix != matrix or plan != expected or audit["rule_version"] != VERSION or signals != packet.signals
            or candidate != packet.candidate or plan.support_refs != proof.support_refs
            or proof.manual != (audit["result"] == "REJECTED")
            or plan.state != packet.decision.state or plan.reason != packet.decision.reason_codes[0]
            or proof.pending_actions != packet.decision.pending_actions
            or [line.action for line in plan.lines] != packet.decision.pending_actions):
        raise ValueError("ACTION_PLAN_MISMATCH")
    return plan
