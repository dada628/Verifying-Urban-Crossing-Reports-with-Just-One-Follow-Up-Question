"""The 13-field wire is separate from projection, audit and publication."""
from typing import Literal
from ..schemas import Handoff
from ..schemas.common import Contract,Id,Ids,Utc,Fingerprint,NoteId
from ..schemas.evidence import Coordinates


class TransferCommand(Contract):
    scope: Literal["base","locked","later","flow"]
    lock_id: Id | None=None
    workflow_id: Id | None=None
    state_hash: Fingerprint | None=None
    operation: Literal["read","edit","confirm","export"]
    expected: Fingerprint | None=None
    wording: Literal["standard","brief"] | None=None


class TaskHandoff(Handoff):
    state: Literal["ASK","DIRECT","WAIT","PRIORITIZED"]


class Citation(Contract):
    observation_id: Id
    quote: str


class Passage(Contract):
    segment_id: Id
    visible_at_utc: Utc
    citations: list[Citation]


class VisualEntry(Contract):
    cue_id: Id
    visible_at_utc: Utc
    source_id: Id
    level: Literal["VISUAL_CANDIDATE"]
    summary: str


class ReplyFact(Contract):
    visible_at_utc: Utc
    kind: Id
    quote: str
    explanation: str
    withdrawn: bool


class FieldSheet(Contract):
    language: Literal["zh","en"]
    source: Id
    input_fingerprint: Fingerprint
    coordinates: Coordinates
    objects: list[str]
    handoff: TaskHandoff
    evidence_index: list[Passage]
    visual_index: list[VisualEntry]
    drill_history: list[ReplyFact]
    pending_actions: Ids
    total_cost: int
    asked_count: int
    revision: int
    confirmed: bool
    status_text: str


class TransferView(Contract):
    zh: FieldSheet
    en: FieldSheet
    markdown_zh: str
    markdown_en: str
    wording: Literal["standard","brief"]
    origin_hash: Fingerprint
    audit_hash: Fingerprint
    digest: Fingerprint
