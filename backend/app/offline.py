"""M1 deterministic examples. Text and rules are explicitly curated for the frozen first views."""
from dataclasses import dataclass

from .t01 import extract
from .t01.validation import merge
from .t05 import CAUTION, assess, combine, VisualReport
from .schemas import (Decision, Handoff, QuestionCandidate, ReviewInput, ReviewPacket,
                      RuleSignals, evaluate, resolve_state)
from .schemas.decision import Action, FULL_ACTIONS, Question


@dataclass(frozen=True)
class Example:
    title: str
    target: str
    actions: tuple[str, ...]
    unknowns: tuple[str, ...]
    direct: Action | None = None
    obstruction: bool = False


EXAMPLES = {
    4927158: Example("过街岛变动", "原报错点及其邻近过街位置",
                     ("核对原点与邻近过街设施", "记录施工状态、视线与查找范围"),
                     ("附近同一设施是否存在", "施工变化是否临时或持续")),
    5598799: Example("原位未见过街点", "原标注点与沿街邻近位置",
                     ("复查原点，沿相邻路段查找同一设施", "记录观察日期、施工遮挡与未查区域"),
                     ("报料者的观察范围", "设施是否移位")),
    5522687: Example("过街点与路口偏移", "路口与退后设置的过街点",
                     ("沿路口两侧查找同一过街设施，标注相对位置",), ("实际偏移距离",), "LN"),
    5587611: Example("施工区域过街点", "原标注位置与南侧人行道",
                     ("核对原点与邻近标线位置", "记录脚手架遮挡范围，待视线恢复后复查"),
                     ("施工期限", "过街设施是否仍在使用"), obstruction=True),
    5625401: Example("路口过街设施核对", "Avenue Road 与 Outer Circle 交叉口",
                     ("到路口原点核对是否有人行过街设施并记录位置",), ("过街设施是否存在",), "L0"),
    "CN-01": Example("地铁口过街改道", "地铁 3 号口南侧及标注点以东 30 米内",
                     ("请报料人补充同一设施的位置和观察日期", "回复前保留原点、东侧和施工情况的核验范围"),
                     ("斑马线是否移位", "原点与东侧的可见范围")),
    "CN-02": Example("高校路口标线磨损", "高校北门西侧原标注点",
                     ("到原点核对残留条纹与过街设施的对应关系",), ("现场设施是否仍在使用",), "L0"),
}


def location_question(chinese):
    return QuestionCandidate(
        question_id="q_location", catalog_id="cat_nearby_location_1.0", missing_fact="nearby_identity_location",
        responder_requirement="近期经过且能辨认同一设施", evidence_refs=["o1"],
        zh=("请注明观察日期，标注点以东 30 米内同一处过街设施的核查结果是什么？" if chinese
            else "你对标注点附近同一处过街点的定位核查结果是什么？"),
        en=("Including the date, what did you find for the same crossing within 30 m east of the pin?" if chinese
            else "What did your location check find for the same crossing near this map pin?"),
        input_hints_zh=["找到时标注位置和观察日期。", "未见时注明日期、已查范围和遮挡区域。"],
        input_hints_en=["If found, give position and date.", "If unseen, give date, coverage and obstructions."],
        informative_branches=["LOCATED", "BOUNDED_NEGATIVE"],
        fallback_branches=["PARTIAL", "WEAK_NEGATIVE", "WRONG_OBJECT", "CONFLICT", "NO_REPLY"])


def replay(review: ReviewInput, *, audit=None, data_snapshot="r03.1", live_vision=False, fetch=False) -> ReviewPacket:
    n = review.note_id
    example = EXAMPLES[n]
    key = dict(note_id=n, cutoff_utc=review.cutoff_utc)
    audit = {} if audit is None else audit
    text = extract(review, audit=audit, data_snapshot=data_snapshot)
    vision = dict(run_id=audit["run_id"])
    facts = merge(text)
    try:
        visual = assess(review, text, audit=vision, live=live_vision, fetch=fetch)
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
    cue_ids = [cue.cue_id for cue in facts.visual_cues]
    support = [o for o in facts.observations if not o.timeline_only]
    segments = {ref.segment_id for o in support for ref in o.refs}
    rules = RuleSignals(evidence_status="usable", direct_action=example.direct,
                        high_obstruction_risk=example.obstruction or visual.visual_obstruction_signal,
                        fallback_received=None)
    q = location_question(n == "CN-01") if n in (5598799, "CN-01") else None
    state, reason = resolve_state(review, facts, rules, q)
    shared = dict(**key, state=state, next_actions=list(example.actions), reason_codes=[reason])
    question = Question.model_validate(q.model_dump(include=set(Question.model_fields))) if q and state == "ASK" else None
    decision = Decision(**shared, input_fingerprint=review.input_fingerprint,
                        pending_actions=[example.direct] if example.direct else list(FULL_ACTIONS),
                        withdrawn_action_ids=[], question_id=question.question_id if question else None,
                        branch_matrix=evaluate(q) if q else [], support_refs=[o.id for o in support],
                        visual_support_refs=cue_ids)
    checks = ["逐处留可回查位置、观察日期、设施状态和施工可见性"]
    if visual.visual_obstruction_signal:
        checks.append(CAUTION)
    draft = Handoff(**shared, assignee_role="现场巡检员" if isinstance(n, str) else "可到场的 OSM 编辑者",
                    target=example.target, evidence=[s.segment_id for s in review.allowed_segments if s.segment_id in segments],
                    visual_evidence=cue_ids, completion_checks=checks,
                    unknowns=list(example.unknowns), reopen_when="收到可核验的地点、对象及观察时间后复核", question=question)
    return ReviewPacket(review=review, extraction=facts, candidate=q, signals=rules, decision=decision, handoff=draft)
