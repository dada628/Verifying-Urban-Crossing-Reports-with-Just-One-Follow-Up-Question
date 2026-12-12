"""Public contracts: session_id is a digest, never the bearer cookie."""
from pydantic import Field
from ..schemas import ReviewPacket, Handoff
from ..schemas.common import Contract,Id,Ids,Fingerprint,NoteId,Utc
from ..validator import Proof
from ..routing import ActionPlan


class AssessmentDraft(Contract):
    handoff: Handoff
    reviewer_note: str = Field(max_length=400)


class Assessment(Contract):
    run_id: Id
    packet: ReviewPacket
    proof: Proof
    plan: ActionPlan
    draft: AssessmentDraft
    revision: int
    draft_fingerprint: Fingerprint
    rule_version: Id
    prompt_version: Id
    text_attempts: int
    vision_status: Id
    t02_fixture_calls: int


class EditAssessment(Contract):
    event_id: Id
    expected_revision: int
    input_fingerprint: Fingerprint
    reviewer_note: str = Field(max_length=400)


class AssessmentLockRequest(Contract):
    event_id: Id
    expected_revision: int
    input_fingerprint: Fingerprint
    draft: AssessmentDraft


class AssessmentLockReceipt(Contract):
    lock_id: Id
    session_id: Fingerprint
    note_id: NoteId
    cutoff_utc: Utc
    input_fingerprint: Fingerprint
    draft_fingerprint: Fingerprint
    rule_version: Id
    prompt_version: Id
    revision: int
    run_id: Id
    locked_utc: Utc
    record_hash: Fingerprint
    source_tag: Id
    object_refs: list[str]


class AssessmentView(Contract):
    current: Assessment
    receipt: AssessmentLockReceipt | None
    digest: Fingerprint


class RevealRequest(AssessmentLockRequest):
    receipt: AssessmentLockReceipt


class Difference(Contract):
    field: Id
    before: list[str]
    after: list[str]
    reason: str
    refs: Ids


class HistoryDiff(Contract):
    changes: list[Difference]
    added_actions: Ids
    retained_actions: Ids
    withdrawn_actions: Ids
    restored_actions: Ids
    before_cost: int
    after_cost: int
    cost_delta: int
    inputs: list[Fingerprint]
    drafts: list[Fingerprint]


class RevealResult(Contract):
    receipt: AssessmentLockReceipt
    original: Assessment
    later: Assessment
    diff: HistoryDiff
    digest: Fingerprint
