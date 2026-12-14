"""Round 02 invariants for the manual's unit-cost examples, before production ranking."""

import re
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import AfterValidator, Field, model_validator

from .common import Contract, Fingerprint, Id, Ids, NoteId, SnapshotKey, State, Text, require, unique
from .evidence import Extraction, ReviewInput
from ..matrix import MATRIX
from ..action_costs import Action, FULL_ACTIONS, cost


class BranchTier(StrEnum):
    INFORMATIVE = "INFORMATIVE"
    DEGRADED_FALLBACK = "DEGRADED_FALLBACK"


Actions = Annotated[list[Action], AfterValidator(unique)]
FALLBACKS = ("PARTIAL", "WEAK_NEGATIVE", "WRONG_OBJECT", "CONFLICT", "NO_REPLY")
# Each informative branch maps to the single action it can discharge, or None.
CATALOGS = {
    "cat_nearby_location_1.0": (
        "nearby_identity_location", {"LOCATED": "LN", "BOUNDED_NEGATIVE": "LN"}, FALLBACKS,
    ),
    "cat_date_1.0": ("observation_date", {"DATE_ONLY": None}, FALLBACKS),
    "cat_works_scope_1.0": (
        "works_scope", {"WORKS_BOUNDARY_CLEAR": "T", "NO_ACTIVE_WORKS": "T"}, FALLBACKS,
    ),
    "cat_crossing_coverage_1.0": (
        "crossing_coverage", {"ORIGIN_VERIFIED_PRESENT": "L0", "ORIGIN_CLEAR_ABSENT": "L0"}, FALLBACKS,
    ),
    "cat_works_location_1.0": (
        "works_location", {"SAME_CROSSING_RELOCATED": "LN", "ORIGINAL_CROSSING_CONFIRMED": "L0"},
        ("PARTIAL_SITE_OBSERVATION", "NO_REPLY", "WRONG_OR_UNRELATED", "UNVERIFIABLE", "CONFLICT"),
    ),
}
INFORMATIVE_IDS = {branch for _, branches, _ in CATALOGS.values() for branch in branches}
FALLBACK_IDS = {branch for _, _, branches in CATALOGS.values() for branch in branches}


class Question(Contract):
    question_id: Id
    zh: Text
    en: Text
    input_hints_zh: list[Text] = Field(min_length=1)
    input_hints_en: list[Text] = Field(min_length=1)

    @model_validator(mode="after")
    def single_question(self) -> Self:
        for text in (self.zh, self.en):
            require(re.fullmatch(r"[^?？]+[?？]", text.strip()), "QUESTION_NOT_SINGLE", "每种语言只允许一句问句")
        return self


class QuestionCandidate(Question):
    missing_fact: Id
    catalog_id: Id
    responder_requirement: Text
    evidence_refs: Ids = Field(min_length=1)
    informative_branches: list[Id]
    fallback_branches: list[Id]

    @model_validator(mode="after")
    def coverage(self) -> Self:
        require(self.catalog_id in CATALOGS, "UNKNOWN_CATALOG", self.catalog_id)
        fact, informative, fallback = CATALOGS[self.catalog_id]
        require(self.missing_fact == fact, "CATALOG_MISMATCH", self.missing_fact)
        for values, required in ((self.informative_branches, informative), (self.fallback_branches, fallback)):
            require(sorted(values) == sorted(required), "MISSING_REQUIRED_BRANCH",
                    f"必查分支不符，缺少 {sorted(set(required) - set(values))}，实际 {values}")
        return self


class QuestionCandidates(Contract):
    note_id: NoteId
    candidates: list[QuestionCandidate] = Field(max_length=3)

    @model_validator(mode="after")
    def check_ids(self) -> Self:
        unique([candidate.question_id for candidate in self.candidates])
        return self


class BranchEvaluation(Contract):
    branch_id: Id
    tier: BranchTier = Field(strict=False)
    remaining_actions: Actions
    gain: int = Field(ge=0, le=4)

    @model_validator(mode="after")
    def check_gain(self) -> Self:
        valid_ids = INFORMATIVE_IDS if self.tier == BranchTier.INFORMATIVE else FALLBACK_IDS
        require(self.branch_id in valid_ids, "MISSING_REQUIRED_BRANCH", f"分支层级不符 {self.branch_id}")
        if self.tier == BranchTier.DEGRADED_FALLBACK:
            require(self.gain == 0 and set(self.remaining_actions) == set(FULL_ACTIONS),
                    "UNSAFE_FALLBACK", "回退分支须保留全部动作且收益为 0")
        require(self.gain == cost(FULL_ACTIONS) - cost(self.remaining_actions),
                "GAIN_MISMATCH", "单位成本与剩余动作不匹配")
        return self


class MatrixRow(BranchEvaluation):
    name: Text
    condition: Text
    strategy: Text
    question_id: Id
    evidence_refs: Ids = Field(min_length=1)
    catalog_id: Id
    rule_version: Id
    matrix_version: Id
    full_actions: Actions
    total_cost: int
    remaining_cost: int
    handler: Literal["project", "retain_all"]

    @model_validator(mode="after")
    def check_row(self) -> Self:
        require(self.catalog_id in CATALOGS, "UNKNOWN_CATALOG", self.catalog_id)
        _, info, fallback = CATALOGS[self.catalog_id]
        branch = self.branch_id
        require(branch in info or branch in fallback, "MISSING_REQUIRED_BRANCH", branch)
        require(self.matrix_version == MATRIX["version"] and self.rule_version == MATRIX["rule_version"]
                and all(getattr(self, k) == v for k, v in MATRIX["branches"][branch].items()),
                "MATRIX_POLICY_MISMATCH", branch)
        require(self.full_actions == list(FULL_ACTIONS) and self.total_cost == cost(self.full_actions)
                and self.remaining_cost == cost(self.remaining_actions)
                and self.remaining_actions == [a for a in self.full_actions if a != info.get(branch)]
                and self.handler == ("project" if branch in info else "retain_all"), "MATRIX_MISMATCH", branch)
        return self


def evaluate(candidate: QuestionCandidate) -> list[BranchEvaluation]:
    _, informative, fallback = CATALOGS[candidate.catalog_id]
    rows = []
    for branch in (*informative, *fallback):
        tier = BranchTier.INFORMATIVE if branch in informative else BranchTier.DEGRADED_FALLBACK
        remaining = [action for action in FULL_ACTIONS if action != informative.get(branch)]
        rows.append(BranchEvaluation(branch_id=branch, tier=tier, remaining_actions=remaining,
                                     gain=cost(FULL_ACTIONS) - cost(remaining)))
    return rows


def min_informative_gain(rows: list[BranchEvaluation]) -> int:
    return min((row.gain for row in rows if row.tier == BranchTier.INFORMATIVE), default=0)


class RuleSignals(Contract):
    """Trusted rule inputs, separate from model output."""
    evidence_status: Literal["usable", "conflict", "degraded"]
    direct_action: Action | None
    high_obstruction_risk: bool
    fallback_received: Literal["PARTIAL", "WEAK_NEGATIVE", "WRONG_OBJECT", "CONFLICT", "NO_REPLY",
                               "PARTIAL_SITE_OBSERVATION", "WRONG_OR_UNRELATED", "UNVERIFIABLE", "UNKNOWN"] | None


def resolve_state(review: ReviewInput, extraction: Extraction, signals: RuleSignals,
                  candidate: QuestionCandidate | None) -> tuple[State, str]:
    extraction.check_against(review)
    if signals.evidence_status != "usable":
        return "WAIT", "EVIDENCE_" + signals.evidence_status.upper()
    if signals.fallback_received is not None:
        return "WAIT", "DEGRADED_FALLBACK"
    observations = {o.id for o in extraction.observations if not o.timeline_only}
    if extraction.scope != "CROSSING" or not observations:
        return "WAIT", "KEY_BRANCH_UNVERIFIED"
    if signals.direct_action is not None:
        return "DIRECT", "DIRECT_ACTION_IDENTIFIED"
    if signals.high_obstruction_risk or extraction.obstruction_signal:
        return "WAIT", "HIGH_OBSTRUCTION_RISK"
    if review.asked_count:
        return "WAIT", "NO_ANSWER_BUDGET"
    if candidate is None:
        if (review.responder_context.observation_capability in ("verified", "verified_on_site")
                and any(o.kind == "REPORTED_ABSENCE" for o in extraction.observations)):
            return "WAIT", "T02_NO_VALID_CANDIDATE"
        if (review.responder_context.observation_capability == "unknown"
                and any(o.kind == "REPORTED_ABSENCE" for o in extraction.observations)):
            return "WAIT", "RESPONDER_UNVERIFIED"
        return "WAIT", "KEY_BRANCH_UNVERIFIED"
    require(set(candidate.evidence_refs) <= observations, "UNKNOWN_OBSERVATION", "候选引用越界")
    if review.responder_context.observation_capability not in ("verified", "verified_on_site"):
        return "WAIT", "RESPONDER_UNVERIFIED"
    if min_informative_gain(evaluate(candidate)) < 1:
        return "WAIT", "NO_INFORMATIVE_GAIN"
    return "ASK", "QUESTION_WORTH_ASKING"


class Decision(SnapshotKey):
    input_fingerprint: Fingerprint
    state: State
    reason_codes: Ids = Field(min_length=1)
    next_actions: list[Text] = Field(min_length=1)
    pending_actions: Actions = Field(min_length=1)
    withdrawn_action_ids: Ids
    question_id: Id | None
    branch_matrix: list[MatrixRow] | list[BranchEvaluation]
    support_refs: Ids
    visual_support_refs: Ids

    @model_validator(mode="after")
    def check_decision(self) -> Self:
        require((self.state == "ASK") == (self.question_id is not None), "QUESTION_STATE_MISMATCH", "问句与状态不符")
        unique([row.branch_id for row in self.branch_matrix])
        if self.state != "WAIT":
            require(self.support_refs, "TEXT_SUPPORT_REQUIRED", "图像不能单独支持核验决策")
        if self.state == "ASK":
            require(min_informative_gain(self.branch_matrix) >= 1, "NO_INFORMATIVE_GAIN", "最低可解收益不足")
        return self
