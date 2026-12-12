"""Business-time projection. History and diagnostics never belong to a ReviewInput."""
from typing import Literal

from pydantic import Field

from .schemas import ReviewInput, SourceTag, canonical_json, input_fingerprint, sha256_json
from .schemas.common import Contract, Event, Id, NoteId, Utc, utc
from .schemas.evidence import Attachment, Coordinates, Responder

Mode = Literal["offline_replay", "live_model"]


class Stamp(Contract):
    note_id: NoteId
    source_tag: SourceTag = Field(strict=False)
    occurred_at_utc: Utc | None
    visible_at_utc: Utc | None
    captured_at_utc: Utc | None
    # Lower bound copied from the digest-checked publication, before any time normalization.
    publication_floor_utc: Utc | None = None


class Quote(Contract):
    segment_id: Id
    start: int = Field(ge=0)
    length: int = Field(ge=0)


class Comment(Stamp):
    source_id: Id
    event: Event
    text: str
    quotes: list[Quote]


class Photo(Stamp):
    source_id: Id
    attachment: Attachment


class ObjectVersion(Stamp):
    source_id: Id
    object_ref: str
    version: int | None = Field(gt=0)
    verified: bool
    present: bool
    changeset: int | None = None


class History(Contract):
    """Private source material. No serialization of this object into model or API payloads."""
    note_id: NoteId
    source_tag: SourceTag = Field(strict=False)
    coordinates: Coordinates
    responder_context: Responder
    asked_count: int = Field(ge=0, le=1)
    comments: list[Comment]
    photos: list[Photo]
    versions: list[ObjectVersion]


def cache_key(review: ReviewInput, model_mode: Mode = "offline_replay") -> str:
    if model_mode not in ("offline_replay", "live_model"):
        raise ValueError("UNKNOWN_MODEL_MODE")
    # Revalidate mutable lists before issuing an identity for downstream consumers.
    review = ReviewInput.model_validate(review)
    return sha256_json([review.note_id, review.cutoff_utc, model_mode, review.input_fingerprint])


def model_payload(review: ReviewInput) -> bytes:
    """T01 receives the six approved fields. No link, identity or decision context."""
    data = ReviewInput.model_validate(review).model_dump(mode="json", include={
        "note_id", "cutoff_utc", "coordinates", "object_refs", "allowed_segments", "attachment_refs",
    })
    data["attachment_refs"] = [{"status": ref["status"]} for ref in data["attachment_refs"]]
    return canonical_json(data).encode("utf-8")


class SnapshotBuilder:
    def __init__(self, history: History):
        self.history = History.model_validate(history)
        self.pending: dict[str, str] = {}

    def _eligible(self, row: Stamp, cutoff: str, key: str) -> bool:
        if row.note_id != self.history.note_id or row.source_tag != self.history.source_tag:
            return False
        if row.visible_at_utc is not None and row.visible_at_utc > cutoff:
            return False
        if row.visible_at_utc is None or row.occurred_at_utc is None or row.captured_at_utc is None:
            self.pending[key] = "TIME_UNKNOWN"
            return False
        if row.publication_floor_utc is not None and row.visible_at_utc < row.publication_floor_utc:
            raise ValueError("SOURCE_TIME_MISMATCH")
        if not row.occurred_at_utc <= row.visible_at_utc <= row.captured_at_utc:
            raise ValueError("EVENT_TIME_ORDER")
        return True

    def build(self, cutoff_utc: str) -> ReviewInput:
        cutoff = utc(cutoff_utc)
        self.pending = {}
        source = self.history
        visible = {}
        segments = []
        for c in source.comments:
            if not self._eligible(c, cutoff, c.source_id) or c.event in ("recorded_edit", "hidden"):
                continue
            if c.source_id in visible:
                raise ValueError("DUPLICATE_SOURCE")
            visible[c.source_id] = c
            for q in c.quotes:
                text = c.text[q.start:q.start + q.length]
                if len(text) != q.length or (not text and (c.text or c.event not in ("closed", "reopened"))):
                    raise ValueError("INVALID_QUOTE_RANGE")
                order = (c.visible_at_utc, c.occurred_at_utc, c.source_id, q.start, q.segment_id)
                segments.append((order, dict(segment_id=q.segment_id, event=c.event,
                                             visible_at_utc=c.visible_at_utc, text=text)))
        if not any(c.event == "opened" and c.quotes for c in visible.values()):
            raise ValueError("NO_VISIBLE_REPORT")

        photos = []
        for p in source.photos:
            if not self._eligible(p, cutoff, p.attachment.url):
                continue
            parent = visible.get(p.source_id)
            if parent is None or p.visible_at_utc < parent.visible_at_utc:
                self.pending[p.attachment.url] = "ATTACHMENT_SOURCE_UNVERIFIED"
                continue
            photos.append(((p.visible_at_utc, p.source_id, p.attachment.url), p.attachment))

        # An object ID can be a locator. Edits, deletion conclusions and changesets stay private.
        versions = {}
        uncertain = set()
        for v in source.versions:
            if v.note_id != source.note_id or v.source_tag != source.source_tag:
                continue
            if not self._eligible(v, cutoff, v.object_ref):
                if v.visible_at_utc is None or v.visible_at_utc <= cutoff:
                    uncertain.add(v.object_ref)
                continue
            if v.source_id not in visible or not v.verified or v.version is None:
                uncertain.add(v.object_ref)
                self.pending[v.object_ref] = "VERSION_UNVERIFIED"
                continue
            known = versions.setdefault(v.object_ref, {})
            if v.version in known and v != known[v.version]:
                raise ValueError("VERSION_CONFLICT")
            known[v.version] = v
        objects = []
        for ref, values in sorted(versions.items()):
            last = values[max(values)]
            if ref not in uncertain and last.present:
                objects.append(ref)
            elif not last.present:
                self.pending[ref] = "OBJECT_REQUIRES_REVIEW"

        # Explicit allowlist, never flatten source metadata, status, version history or pending reasons.
        payload = dict(note_id=source.note_id, cutoff_utc=cutoff, source_tag=source.source_tag.value,
                       coordinates=source.coordinates.model_dump(), responder_context=source.responder_context.model_dump(),
                       asked_count=source.asked_count, object_refs=objects,
                       allowed_segments=[s for _, s in sorted(segments, key=lambda item: item[0])],
                       attachment_refs=[p.model_dump() for _, p in sorted(photos, key=lambda item: item[0])])
        return ReviewInput.model_validate(dict(payload, input_fingerprint=input_fingerprint(payload)))
