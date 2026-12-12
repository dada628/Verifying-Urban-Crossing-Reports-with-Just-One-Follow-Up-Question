"""Only the server constructs reply envelopes. No source or business clock on the HTTP form."""
from typing import Literal
from pydantic import Field
from ..schemas.common import Contract, Fingerprint, Id, NoteId, Text, Utc
from ..schemas.decision import Question
from ..schemas.evidence import Coordinates, Observation, ReplyExtraction

Origin = Literal["REAL_THREAD_REPLY","INTERACTIVE_DRILL_REPLY"]
Kind = Literal["LOCATED","BOUNDED_NEGATIVE","PARTIAL","WEAK_NEGATIVE","WRONG_OBJECT",
               "CONFLICT","DATE_ONLY","UNKNOWN","NO_REPLY"]


class LockRequest(Contract):
    input_fingerprint: Fingerprint
    draft_fingerprint: Fingerprint


class LockedQuestion(LockRequest):
    lock_id: Id
    run_id: Id
    note_id: NoteId
    source_tag: Id
    source: Origin
    question: Question
    question_hash: Fingerprint
    question_version: Id
    cutoff_utc: Utc
    locked_at: Utc
    timeout_at: Utc
    expires_at: Utc
    coordinates: Coordinates
    sector: Literal["around","east"]
    radius_m: int
    prior: list[Observation]
    asked_count: Literal[0]
    sent: Literal[False]


class Submission(Contract):
    lock: LockedQuestion
    event: Literal["reply","timeout"]
    text: str | None = Field(max_length=1200)


class ReplySegment(Contract):
    segment_id: Id
    text: Text = Field(max_length=1200)
    occurred_at_utc: Utc
    visible_at_utc: Utc


class ReplyInput(Contract):
    lock: LockedQuestion
    note_id: NoteId
    question_id: Id
    source: Origin
    source_ref: Id
    as_of: Utc
    event: Literal["reply","timeout"]
    segments: list[ReplySegment] = Field(max_length=1)


class Span(Contract):
    segment_id: Id
    visible_at_utc: Utc
    attribute: Id
    quote: Text
    start: int
    end: int


class ReplyResult(Contract):
    reply_id: Id
    input_hash: Fingerprint
    prompt_version: Literal["t03-1.0"]="t03-1.0"
    prompt_hash: Fingerprint | None
    mode: Literal["offline_replay","live_model","program"]
    candidate: ReplyExtraction | None
    kind: Kind
    semantic_matches_question: bool
    semantic_reason: Id
    in_denominator: bool
    exclusion: Id
    reason: Id
    spans: list[Span]
    prior_conflict_refs: list[Observation]
    unknowns: list[Id]
    fixture_calls: int
    network_calls: int


class ReplyView(Contract):
    envelope: ReplyInput
    result: ReplyResult
    digest: Fingerprint
