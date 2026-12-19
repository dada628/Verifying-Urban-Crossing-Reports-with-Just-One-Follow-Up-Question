"""Round 09. Consume validated observations. No case catalogue, credentials or model calls."""
import re
from typing import Literal

from .action_costs import Action, DIGEST, FULL_ACTIONS, UNITS, VERSION, cost, spatial_action
from .obstruction import active_risks
from .ranker import SingleQuestionRanker, Ranking
from .schemas import Extraction, ReviewInput, RuleSignals, resolve_state
from .schemas.common import Contract, Fingerprint, Id, Ids, SnapshotKey, State, require
from .t01.validation import PIN_REVISION, REIDENTIFIED, TENTATIVE_LOCATION, UNCONFIRMED, UNVERIFIED, claims_in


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
        # A whole manual sentence can legitimately be both a position and a
        # works observation. Keep both citations but count that hazard only once.
        works = {(ref.segment_id, ref.quote) for o in observations if o.kind == "WORKS_CLUE"
                 for ref in o.refs}
        for o in observations:
            for ref in o.refs:
                if not degraded and o.kind != "WORKS_CLUE" and (ref.segment_id, ref.quote) in works:
                    continue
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
                    r"(?:过街点|斑马线)\s*(?:已(?:经)?|确实|明显|仍然|仍)?\s*(?:退后设置|偏离路口)", re.I)
JUNCTION = re.compile(r"\b(?:at|on)\b.+\b(?:junction|intersection) (?:with|of) \w+|"
                      r"\b(?:junction|intersection) of .+ (?:and|&) .+", re.I)
PRESENCE = re.compile(r"\b(?:is there|check|verify|confirm)\b[^.?!]*\b(?:pedestrian )?crossing\b", re.I)
STRIPES = re.compile(r"磨损.{0,8}白色条纹|残留.{0,6}条纹|worn (?:white )?(?:stripes|markings)", re.I)
ORIGIN = re.compile(r"原标注点|原点|at the (?:pin|marked point)", re.I)
UNCERTAIN = re.compile(r"\b(?:no|not|possibly|perhaps|maybe|might|unsure|unclear|uncertain|"
                       r"probably|could be|may be|unconfirmed|speculation|rumou?r|hypothetical)\b|"
                       r"没有|未见|可能|疑似|并非|并未|是否|不清楚|猜测|推测|待(?:确认|核实)|"
                       r"尚未|如果|原先|曾经|"
                       r"(?:不|不能|无法|未能|难以)(?:断定|确认|确定|肯定|认为|觉得|相信|排除|证明)|"
                       r"(?:无|未|没|不)(?:任何)?(?:残留|磨损|偏离|退后)|(?:偏离路口|退后设置).{0,6}吗", re.I)
RETRACTION = re.compile(r"(?:认|拍|看|找|写|说|标|报|打|弄)(?:错|反)|"
                        r"不在这里|(?:没(?:有)?|未)(?:亲自)?(?:到|去)(?:过|现场)")
MEASURE = re.compile(
    r"(?<![\d.零〇一二两三四五六七八九十百千万几半])"
    r"(?P<number>[-+]?\d+(?:\.\d+)?|[零〇一二两三四五六七八九十百千万几半]+"
    r"(?:点[零〇一二两三四五六七八九\d]+)?)\s*"
    r"(?:(?P<open>多|余|几|来|[＋+])\s*)?"
    r"(?P<unit>千米|公里|厘米|公尺|米|k(?:m|ilomet(?:er|re)s?)\b|m(?:et(?:er|re)s?)?\b|feet\b|ft\b)", re.I)
OPEN_BOUND = re.compile(r"(?:超过|大于|多于|少于|不到|不足|至少|至多|小于|[><≥≤]|"
                        r"\b(?:more than|less than|over|under|at least|at most|beyond|within))\s*$", re.I)
END_BOUND = re.compile(r"\s*(?:以[上外下内]|之[内外]|开外|往外|外(?!侧)|多|余|不到|起步|[+＋]|"
                       r"or (?:more|less|further|farther)\b|and (?:above|beyond)\b)", re.I)
# An initial endpoint may omit its unit as in "4 到 12 米". Do not read the
# last number as a stand-alone point, or silently drop the first endpoint.
_RANGE_START = re.compile(r"[\d零〇一二两三四五六七八九十百千万几半]\s*(?:至|到|[-–~—～]|to)\s*$", re.I)


def _ambiguous_distance(part, match):
    before = part[:match.start()]
    if match["open"] or OPEN_BOUND.search(before) or END_BOUND.match(part[match.end():]):
        return True
    if match["number"].startswith(("-", "+")):
        return True
    return bool(_RANGE_START.search(before))


def _metres(match):
    """Understand precise metres and kilometres. Leave other distances to the reviewer."""
    raw, unit = match["number"], match["unit"].lower()
    digits = "零一二三四五六七八九"
    if re.fullmatch(r"\d+(?:\.\d+)?", raw):
        value = float(raw)
    elif re.fullmatch(r"[一二两三四五六七八九]?十[一二三四五六七八九]?", raw):
        tens, _, ones = raw.replace("两", "二").partition("十")
        value = digits.index(tens or "一") * 10 + digits.index(ones or "零")
    elif len(raw) == 1 and raw.replace("两", "二") in digits:
        value = digits.index(raw.replace("两", "二"))
    else:
        return None
    if unit in ("公里", "千米", "km") or unit.startswith("kilomet"):
        return value * 1000
    if unit in ("米", "公尺") or unit.startswith("m"):
        return value
    return None


def _consistent_action(action, parts):
    # Include later clauses of the same visible segment even when the quoted
    # fragment stops immediately before a correction or a disqualifying distance.
    for part in parts:
        if (UNCONFIRMED.search(part) or re.search(UNVERIFIED, part) or RETRACTION.search(part)
                or REIDENTIFIED.search(part) or TENTATIVE_LOCATION.search(part)
                or (action == "LN" and PIN_REVISION.search(part))):
            return False
        for measurement in MEASURE.finditer(part):
            if _ambiguous_distance(part, measurement):
                return False
            metres = _metres(measurement)
            if metres is None or not 0 <= metres <= UNITS["LN"]["max_m"] or spatial_action(metres) != action:
                return False
    return True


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
                if action and _consistent_action(action, clauses[ref.segment_id]):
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
