"""Only server-pinned, time-visible attestations can qualify an observer."""
from contextvars import ContextVar
from hashlib import sha256
import re
from pathlib import Path
from typing import Literal

from ..action_costs import NEARBY_M
from ..schemas import ReviewInput, input_fingerprint
from ..schemas.common import Contract, Fingerprint, Id, SnapshotKey, Utc, Text
from ..schemas.evidence import Coordinates, Responder

ROOT = Path(__file__).resolve().parents[3]
# Bind the entire authorized first slice, never just the case number or account.
PINS = {
    "sha256:41ff04d2b5f1f6582e63cfc5e337fe6a13572b77301f69cb42db299ec9e7e4e0":
        ("site-competition", "5a0bb4c806f4c9eea9d45bbdbfdec5f075bff812cb62eb5667394cfe896fe0c6"),
    "sha256:2dc18f32630e9c23f7afde3f43269792d14781946196988902c14ca9884b2acf":
        ("site-around", "10f10c505ce5e49ae5d478127e3f79f1ce1abc98e2151061a23fd3be2bb6eff8"),
    "sha256:1a77104232ece9b70ffd20479a42396ec4d2f2a9ba90b5714fc9e51f1c56c35e":
        ("site-east", "654ae21a696eac8703a5ae0f966d9cabf69646fc531333f05b3b12996bc9aed1"),
}


def competition_drill():
    """A separate synthetic first report. Never included in the seven-case catalog."""
    raw = (ROOT / "fixtures/t02/competition.json").read_bytes()
    if sha256(raw).hexdigest() != "f57709d691cc829805f64506bc66870d00a6032bd03e6c394a2947c4dc7a64ed":
        raise ValueError("DRILL_SNAPSHOT_MISMATCH")
    return ReviewInput.model_validate_json(raw)


def observer_drill(store):
    data = store.initial(5598799).model_dump(mode="json")
    data.update(source_tag="SYNTHETIC_DRILL", responder_context=dict(observation_capability="verified_on_site"))
    return ReviewInput.model_validate(dict(data, input_fingerprint=input_fingerprint(data)))


class Attestation(SnapshotKey):
    input_fingerprint: Fingerprint
    evidence_id: Id
    provenance: Text
    source_tag: Id
    observer_id: Id
    on_site: bool
    can_identify: bool
    object_refs: list[str]
    coordinates: Coordinates
    sector: Literal["around", "east"]
    radius_m: int
    observed_at: Utc
    visible_at: Utc


class Qualification(SnapshotKey):
    input_fingerprint: Fingerprint
    source_tag: Id
    declared: Responder
    sector: Literal["around", "east"]
    radius_m: int
    window_start: Utc
    proof: Attestation | None
    verified: bool
    reason: Id
    asked_count: Literal[0, 1]
    remaining: Literal[0, 1]


# A second offline pass can carry one operator-checked receipt. It cannot replace
# any frozen attestation. The scope is reset in a finally block, even on errors.
_field_receipt: ContextVar[Attestation | None] = ContextVar("crossing_field_receipt", default=None)


def load_proof(identity):
    pin = PINS.get(identity)
    if pin:
        name, digest = pin
        try:
            data = (ROOT / "fixtures/t02" / (name + ".json")).read_bytes()
            if sha256(data).hexdigest() == digest:
                return Attestation.model_validate_json(data)
        except (ValueError, OSError):
            pass
    elif (local := _field_receipt.get()) is not None and local.input_fingerprint == identity:
        return Attestation.model_validate(local)
    return None


def verify_site(r, identity, proof, sector, start):
    if (not proof or not proof.on_site or not proof.can_identify or
            (proof.note_id, proof.source_tag, proof.input_fingerprint) != (r.note_id, r.source_tag, identity)):
        return "RESPONDER_CAPABILITY_UNKNOWN"
    if proof.object_refs != r.object_refs or proof.coordinates != r.coordinates:
        return "RESPONDER_OBJECT_MISMATCH"
    if proof.radius_m < NEARBY_M or proof.sector not in ("around", sector):
        return "RESPONDER_RANGE_INSUFFICIENT"
    if not (start <= proof.observed_at <= proof.visible_at <= r.cutoff_utc == proof.cutoff_utc):
        return "RESPONDER_TIME_MISMATCH"
    return "ELIGIBLE"


def safe_projection(r, facts):
    from ..t01.validation import UNKNOWN, SUMMARIES
    from ..validator import text_input
    from ..schemas import canonical_json
    if not set(facts.unknowns) <= UNKNOWN or any(
            not re.fullmatch(r"o[1-9][0-9]*", o.id) or o.summary != SUMMARIES.get(o.kind)
            for o in facts.observations):
        return False
    # The general projection can include merged timeline observations. A site-authorized
    # location request must also pass the original wire checks before any adapter runs.
    if r.input_fingerprint in PINS or _field_receipt.get() is not None:
        raw = facts.model_dump(exclude={"visual_cues", "obstruction_signal"})
        try:
            text_input(r, canonical_json(dict(raw, obstruction_hint=facts.obstruction_signal)))
        except ValueError:
            return False
    return True


class AnswerabilityGate:
    @staticmethod
    def check(review, facts, stage):
        r = ReviewInput.model_validate(review)
        sector = "east" if any("往东" in ref.quote for o in facts.observations
                               if o.kind == "POSITION_CLUE" for ref in o.refs) else "around"
        start = min((s.visible_at_utc for s in r.allowed_segments if s.event == "opened"), default=r.cutoff_utc)
        prior = {"DIRECT": "DIRECT_ACTION_IDENTIFIED", "OBSTRUCTION": "HIGH_OBSTRUCTION_RISK",
                 "EVIDENCE": "EVIDENCE_BLOCKED"}
        proof = None
        if stage == "EVIDENCE" or not safe_projection(r, facts):
            reason = "EVIDENCE_BLOCKED"
        elif stage in prior:
            reason = prior[stage]
        elif stage != "CONTINUE" or facts.scope != "CROSSING" or not any(
                not o.timeline_only for o in facts.observations):
            reason = "EVIDENCE_BLOCKED"
        elif r.responder_context.observation_capability not in ("verified", "verified_on_site"):
            reason = "RESPONDER_CAPABILITY_UNKNOWN"
        else:
            # Only the budget may change in the same workflow. Keep the actual run hash below.
            identity = input_fingerprint(dict(r.model_dump(mode="json"), asked_count=0))
            proof = load_proof(identity)
            reason = verify_site(r, identity, proof, sector, start)
        verified = reason == "ELIGIBLE"
        if verified and r.asked_count:
            reason = "NO_ANSWER_BUDGET"
        return Qualification(note_id=r.note_id, cutoff_utc=r.cutoff_utc, source_tag=r.source_tag.value,
                             input_fingerprint=r.input_fingerprint, declared=r.responder_context,
                             sector=sector, radius_m=NEARBY_M, window_start=start,
                             proof=proof if verified else None, verified=verified, reason=reason,
                             asked_count=r.asked_count, remaining=1-r.asked_count)
