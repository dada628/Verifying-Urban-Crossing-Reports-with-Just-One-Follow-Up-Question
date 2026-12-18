"""Optional offline recheck. Trust the operator's pinned source only, never a form claim."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
from time import monotonic
from typing import Literal

from pydantic import Field

from .custom_input import Form, SOURCE, freeze
from .app.schemas import ReviewInput, input_fingerprint, sha256_json
from .app.schemas.common import Contract, Fingerprint, Id, Utc
from .app.t02.gate import Attestation, _field_receipt
from .app.t02 import generate
from .app.routing import route

ROOT = Path(__file__).resolve().parents[1]


class FieldRecord(Contract):
    version: Literal["site-1"]
    source: Literal["INDEPENDENT_FIELD_LOG", "SYNTHETIC_TEST"]
    record_id: Id
    record_hash: Fingerprint
    observer_tag: Id
    reviewer_tag: Id
    report_hash: Fingerprint
    target: Literal["pedestrian_crossing"]
    sector: Literal["east", "around"]
    radius_m: int = Field(ge=0, le=1000)
    on_site: bool
    can_identify: bool
    opened_at: Utc
    observed_at: Utc
    checked_at: Utc
    expires_at: Utc
    utc_offset_minutes: int = Field(ge=-720, le=840)
    asked_count: int = Field(ge=0, le=1)


def report_hash(form: Form):
    """Stable binding for the operator. This identifier alone never qualifies anyone."""
    if form.kind != "MANUAL" or form.photo or form.allow_model or form.note or form.taken or form.permission:
        raise ValueError("UNSUPPORTED")
    return sha256_json(dict(source=SOURCE, target="pedestrian_crossing", kind=form.kind,
                            text=form.text, lat=form.lat, lon=form.lon, observed=form.observed))


def _read_record():
    raw = os.environ.get("CROSSING_SITE_FILE", "")
    pin = os.environ.get("CROSSING_SITE_SHA256", "")
    if not raw or not pin or raw.startswith(("//", "\\\\")):
        raise ValueError("NO_RECORD")
    path = Path(raw)
    if not path.is_absolute() or path.resolve().is_relative_to(ROOT) or not path.is_file():
        raise ValueError("PRIVATE_LOCATION_REQUIRED")
    with path.open("rb") as f:
        data = f.read(8193)
    if len(data)>8192 or sha256(data).hexdigest()!=pin:
        raise ValueError("PIN")
    return FieldRecord.model_validate_json(data)


def _check_window(record, form, captured, now):
    parse = datetime.fromisoformat
    local = parse(record.observed_at) + timedelta(minutes=record.utc_offset_minutes)
    return (record.report_hash == report_hash(form) and record.on_site and record.can_identify
            and record.observer_tag != record.reviewer_tag and record.asked_count == 0
            and record.record_hash != record.report_hash and local.date().isoformat()==form.observed
            and parse(record.opened_at) <= parse(record.observed_at) <= parse(record.checked_at)
            <= captured <= now < parse(record.expires_at) <= parse(record.observed_at)+timedelta(days=7))


def _for_run(form, db_path, now):
    from .custom_review import TTL, extract
    key = report_hash(form)
    record = _read_record()
    # Look up a completed, still-visible independent intake in its private, short-lived DB.
    path = db_path.with_name(db_path.name + ".custom.sqlite3")
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=1)) as db:
        row = db.execute("SELECT receipt FROM custom_runs WHERE id=? AND status='finished' "
                         "AND created >= unixepoch()-?", (form.run,TTL)).fetchone()
        if not row:
            return None
        receipt = json.loads(row[0])
        if not (receipt["run"]==form.run and receipt["kind"]=="MANUAL" and receipt["source_tag"]==SOURCE
                and receipt["gate"]=="RESPONDER_CAPABILITY_UNKNOWN" and receipt["state"]=="WAIT"
                and receipt["model"]["mode"]=="offline" and not receipt["model"]["attempts"]):
            return None
        captured = datetime.fromisoformat(receipt["cutoff_utc"])
        if not _check_window(record,form,captured,now):
            return None
        review,snapshot = freeze(form,captured)
        if (snapshot["input_fingerprint"]!=receipt["input_fingerprint"] or snapshot["unverified_objects"]
                or snapshot["external_media"] or snapshot["photo"]):
            return None
        # A separate projection uses the verified log's original publication time.
        # Never modify the initial custom snapshot, its cutoff or its WAIT receipt.
        data=review.model_dump(mode="json")
        data["allowed_segments"][0]["visible_at_utc"]=record.opened_at
        data["responder_context"]={"observation_capability":"verified_on_site"}
        data["input_fingerprint"]=input_fingerprint(data)
        second=ReviewInput.model_validate(data)
        proof=Attestation(note_id=second.note_id,cutoff_utc=second.cutoff_utc,
            input_fingerprint=second.input_fingerprint,source_tag=second.source_tag.value,
            observer_id=record.observer_tag,evidence_id=record.record_id,provenance=record.source,
            on_site=record.on_site,can_identify=record.can_identify,object_refs=second.object_refs,
            sector=record.sector,radius_m=record.radius_m,coordinates=second.coordinates,
            observed_at=record.observed_at,visible_at=record.checked_at)
        facts,manual=extract(second)
        token=_field_receipt.set(proof)
        try:
            proposal=generate(second,facts,form.run,monotonic()+8,live=False,degraded=manual)
            _,candidate,plan=route(second,facts,t02=proposal,degraded=manual,run_id=form.run)
        finally:
            _field_receipt.reset(token)
        if (manual or not candidate or plan.state!="ASK" or proposal.gate.reason!="ELIGIBLE"
                or not proposal.gate.verified or proposal.gate.asked_count or proposal.network_calls
                or proposal.fixture_calls!=1 or proposal.sent or [t.action for t in plan.lines]!=receipt["actions"]
                or plan.total_cost!=receipt["total_cost"] or plan.ranking.winner!=candidate.question_id):
            return None
        score=next(q for q in plan.ranking.scores if q.question_id==candidate.question_id)
        if score.min_informative_gain<1 or not score.fallback_safe:
            return None
        if row!=db.execute("SELECT receipt FROM custom_runs WHERE id=? AND status='finished'",(form.run,)).fetchone():
            return None
        return dict(source=record.source, state="ASK", run=form.run, original=snapshot["input_fingerprint"],
                    scope=proposal.gate.sector, min_gain=score.min_informative_gain, asked_count=0, sent=False,
                    actions=receipt["actions"],network_calls=0,offline_calls=proposal.fixture_calls,
                    question_id=candidate.question_id,zh=candidate.zh,en=candidate.en,
                    binding=sha256_json([key,sha256_json(record.model_dump()),second.input_fingerprint,
                                         sha256_json(plan.model_dump(mode="json"))]))


def recheck(form,db_path):
    try:
        result=_for_run(form,db_path.resolve(),datetime.now(timezone.utc))
    except (OSError, ValueError, TypeError, OverflowError, KeyError, sqlite3.Error, RuntimeError, StopIteration):
        result=None
    return result or dict(state="UNCHANGED",run=form.run)
