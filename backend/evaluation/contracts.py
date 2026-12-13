from typing import Literal
from pydantic import Field, model_validator
from backend.app.schemas import ReviewInput, input_fingerprint
from backend.app.schemas.common import Contract, Fingerprint, Utc, State
from backend.app.action_costs import Action
from backend.app.t02.gate import Qualification

Strategy = Literal["Main", "B1", "B2", "No-Gain-Ranker", "Text-Only"]
Pool = Literal["international", "chinese", "synthetic", "history"]
Fact = Literal["date", "origin", "nearby", "works", "duration"]


class Parameters(Contract):
    model_provider: str = "offline-fixture"
    base_model_id: str = "T01-T02-contract-v1"
    vision_model_id: str = "T05-contract-v1"
    temperature: float = 0.0
    timeout_budget_ms: int = 8000
    vision_budget_ms: int = 3000
    output_schema_version: str = "appendix-C-1"


class EvaluationInput(Contract):
    case_id: str
    event_group_id: str
    pool: Pool
    review: ReviewInput
    rule_version: str
    action_cost_version: Fingerprint
    branch_catalog_version: Fingerprint
    parameters: Parameters

    @model_validator(mode="after")
    def bound(self):
        r = self.review
        if input_fingerprint(r.model_dump(mode="json")) != r.input_fingerprint:
            raise ValueError("INPUT_FINGERPRINT")
        if any(s.visible_at_utc > r.cutoff_utc for s in r.allowed_segments):
            raise ValueError("FUTURE_EVIDENCE")
        return self


class Task(Contract):
    action: Action
    equivalents: list[str]


class ReferenceSpec(Contract):
    case_id: str
    input_fingerprint: Fingerprint
    allowed_states: list[State]
    required: list[Task]
    required_segments: list[str]
    events: list[str]
    capability: str
    answer_fact: Fact | None
    forbidden: list[str]
    meaning: str
    first_pool: Pool
    reply_exclusion: str
    weak_policy: str
    version: str = "D-1.0"


class QuestionPair(Contract):
    question_id: str = Field(min_length=1)
    zh: str = Field(min_length=1)
    en: str = Field(min_length=1)


class StrategyResult(Contract):
    note_id: int | str
    cutoff_utc: Utc
    state: State
    question: QuestionPair | None
    next_actions: list[str]
    pending_actions: list[Action]
    support_refs: list[str]
    reason_codes: list[str]

    @model_validator(mode="after")
    def single(self):
        if (self.state == "ASK") != (self.question is not None):
            raise ValueError("QUESTION_STATE")
        return self


class Component(Contract):
    field: str
    payload: str
    digest: Fingerprint


class StageTime(Contract):
    stage: str
    ms: float
    fixtures: int
    requests: int


class StrategyRun(Contract):
    experiment: str
    strategy: Strategy
    version: str = "r21.1"
    run_id: str
    case_id: str
    event_group_id: str
    input_fingerprint: Fingerprint
    cutoff_utc: Utc
    parameters: Parameters
    gate: Qualification | None
    raw: StrategyResult | None
    guarded: StrategyResult | None
    violations: list[str]
    pre_rank: list[Component]
    stages: list[StageTime]
    total_cost: int
    elapsed_ms: float
    network_calls: int
    repairs: int
    degraded: list[str]
    excluded: str | None
    template_hash: Fingerprint | None
    request_hash: Fingerprint | None
    raw_hash: Fingerprint | None


class ScoreCard(Contract):
    case_id: str
    strategy: Strategy
    status: Literal["PASS","FAIL","SKIPPED","BLOCKED"]
    expected: list[State]
    actual: State | None
    failures: list[str]
    missing: list[Action]
    unsupported: int
    leak: int
    weak: bool
    narrowed: bool
    ask: bool
    invalid_ask: bool
    denominator: Pool
    required_count: int
    first_cost: int
    reply_exclusion: str
    reply_event: Fingerprint | None
    reply_correct: bool | None


class AblationDiff(Contract):
    case_id: str
    compared: Strategy
    checks: list[str]
    mismatches: list[str]


class Metric(Contract):
    pool: str
    strategy: Strategy
    name: str
    numerator: int
    denominator: int
    ratio: float | None
    excluded: list[str]


class EvaluationReport(Contract):
    experiment: str
    references_hash: Fingerprint
    inputs_hash: Fingerprint
    runs: list[StrategyRun]
    cards: list[ScoreCard]
    ablations: list[AblationDiff]
    metrics: list[Metric]
