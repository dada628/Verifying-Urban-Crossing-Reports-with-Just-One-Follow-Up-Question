"""Cross-object checks for decision, handoff, replay and lock payloads."""

from typing import Literal, Self

from pydantic import Field, model_validator

from .common import Contract, Event, Fingerprint, Id, Ids, NoteId, SnapshotKey, State, Text, Utc, require, sha256_json
from .decision import BranchEvaluation, MatrixRow, FULL_ACTIONS, Decision, Question, QuestionCandidate, RuleSignals, evaluate, resolve_state
from .evidence import VERDICT, Extraction, ReviewInput


class Handoff(SnapshotKey):
    state: State
    assignee_role: Text
    target: Text
    next_actions: list[Text] = Field(min_length=1)
    evidence: Ids
    visual_evidence: Ids
    completion_checks: list[Text] = Field(min_length=1)
    unknowns: list[Text] = Field(min_length=1)
    reopen_when: Text
    reason_codes: Ids = Field(min_length=1)
    question: Question | None

    @model_validator(mode="after")
    def check_scope(self) -> Self:
        require((self.state == "ASK") == (self.question is not None),
                "QUESTION_STATE_MISMATCH", "只有 ASK 草稿能保留问句")
        require(not any(VERDICT.search(text) for text in [self.target, *self.next_actions, *self.completion_checks]),
                "UNSUPPORTED_VERDICT", "只允许交接人工核验任务")
        return self

    @property
    def draft_fingerprint(self) -> str:
        return sha256_json(self)


class ReviewPacket(Contract):
    """Validate the complete binding, not just each independently parsed JSON object."""
    review: ReviewInput
    extraction: Extraction
    candidate: QuestionCandidate | None
    signals: RuleSignals
    decision: Decision
    handoff: Handoff

    @model_validator(mode="after")
    def check_binding(self) -> Self:
        decision, draft = self.decision, self.handoff
        for item in (decision, draft):
            require(item.note_id == self.review.note_id, "NOTE_MISMATCH", "跨案引用")
            require(item.cutoff_utc == self.review.cutoff_utc, "CUTOFF_MISMATCH", "截点不匹配")
        require(decision.input_fingerprint == self.review.input_fingerprint,
                "FINGERPRINT_MISMATCH", "决策绑定了其他快照")
        state, reason = resolve_state(self.review, self.extraction, self.signals, self.candidate)
        require(decision.state == state and reason in decision.reason_codes, "DECISION_MISMATCH", reason)
        if state == "DIRECT":
            require(decision.pending_actions == [self.signals.direct_action],
                    "DIRECT_ACTION_MISMATCH", "必须指向单一人工动作")
        else:
            require(set(decision.pending_actions) == set(FULL_ACTIONS), "UNSAFE_FALLBACK", "缺少待核动作")
        expected_matrix = evaluate(self.candidate) if self.candidate else []
        for row in decision.branch_matrix:
            if isinstance(row, MatrixRow):
                q = self.candidate
                require(q and row.question_id == q.question_id and row.catalog_id == q.catalog_id
                        and row.evidence_refs == q.evidence_refs, "MATRIX_MISMATCH", row.branch_id)
        compact = [BranchEvaluation.model_validate(row.model_dump(include=set(BranchEvaluation.model_fields)))
                   for row in decision.branch_matrix]
        require(compact == expected_matrix, "MATRIX_MISMATCH", "分支收益或覆盖不符")
        expected_question = None
        if self.candidate:
            require(set(self.candidate.evidence_refs) <= set(decision.support_refs),
                    "UNKNOWN_OBSERVATION", "候选缺少决策支持")
            if state == "ASK":
                require(decision.question_id == self.candidate.question_id, "QUESTION_MISMATCH", "问句 ID 不符")
                expected_question = Question.model_validate(self.candidate.model_dump(include=set(Question.model_fields)))
        require(draft.question == expected_question, "QUESTION_MISMATCH", "双语问句或提示不符")
        for field in ("state", "reason_codes", "next_actions"):
            require(getattr(draft, field) == getattr(decision, field), "HANDOFF_MISMATCH", field)

        observations = {o.id: o for o in self.extraction.observations if not o.timeline_only}
        require(set(decision.support_refs) <= observations.keys(), "UNKNOWN_OBSERVATION", "引用越界或仅为事件")
        require(list(observations) == decision.support_refs, "INCOMPLETE_PROJECTION", "首轮待核观察不得静默删除")
        segment_ids = {ref.segment_id for key in decision.support_refs for ref in observations[key].refs}
        projected = [s.segment_id for s in self.review.allowed_segments if s.segment_id in segment_ids]
        require(draft.evidence == projected, "EVIDENCE_PROJECTION_MISMATCH", "原文投影不符")
        cues = [v.cue_id for v in self.extraction.visual_cues if v.cue_id in decision.visual_support_refs]
        require(len(cues) == len(decision.visual_support_refs) and draft.visual_evidence == cues,
                "VISUAL_PROJECTION_MISMATCH", "图像线索投影不符")
        return self


class LockReceipt(SnapshotKey):
    lock_id: Id
    session_id: Id | None = None
    input_fingerprint: Fingerprint
    draft_fingerprint: Fingerprint
    prompt_version: Id
    rule_version: Id

    def check_against(self, review: ReviewInput, draft: Handoff) -> None:
        require(self.note_id == review.note_id == draft.note_id, "NOTE_MISMATCH", "回执与案例不符")
        require(self.cutoff_utc == review.cutoff_utc == draft.cutoff_utc, "CUTOFF_MISMATCH", "回执截点不符")
        require(self.input_fingerprint == review.input_fingerprint, "FINGERPRINT_MISMATCH", "输入不符")
        require(self.draft_fingerprint == draft.draft_fingerprint, "DRAFT_FINGERPRINT_MISMATCH", "草稿已改变")


class ReplayEvent(Contract):
    note_id: NoteId
    event_id: Id
    occurred_at_utc: Utc
    visible_at_utc: Utc
    event: Event
    segment_ids: Ids = Field(min_length=1)

    @model_validator(mode="after")
    def check_order(self) -> Self:
        require(self.occurred_at_utc <= self.visible_at_utc, "EVENT_TIME_ORDER", "可见时间早于事件")
        return self

    def check_against(self, review: ReviewInput) -> None:
        require(self.note_id == review.note_id, "NOTE_MISMATCH", "跨案回放")
        require(self.visible_at_utc <= review.cutoff_utc, "AFTER_CUTOFF", "回放事件晚于截点")
        allowed = {s.segment_id for s in review.allowed_segments
                   if s.event == self.event and s.visible_at_utc == self.visible_at_utc}
        require(set(self.segment_ids) <= allowed, "EVENT_SEGMENT_MISMATCH", "回放片段与事件不符")


class RunAudit(Contract):
    run_id: Id
    model_mode: Literal["offline_replay", "live_model"]
    text_model_id: Text | None
    vision_model_id: Text | None
    prompt_version: Id
    rule_version: Id
    data_snapshot: Text
