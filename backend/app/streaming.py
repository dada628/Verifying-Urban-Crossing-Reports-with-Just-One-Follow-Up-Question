"""R18. Each pull advances one real step. No task precomputes later stages."""
import json
import sqlite3
from contextlib import closing
from time import perf_counter
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from pydantic import Field, model_validator
from starlette.concurrency import run_in_threadpool

from . import t04
from .offline import replay_steps
from .ranker import Ranking
from .schemas import sha256_json, canonical_json
from .schemas.common import Contract, Id, Ids, Utc, Fingerprint

STAGES = ("snapshot", "T01", "T05", "gate", "rank", "T04")


class StageEvent(Contract):
    run_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    seq: int = Field(ge=1, le=12)
    case_id: Id
    stage: Literal["snapshot", "T01", "T05", "gate", "rank", "T04"]
    status: Literal["started", "completed", "skipped", "blocked", "error"]
    terminal: bool
    cutoff_utc: Utc | None
    input_fingerprint: Fingerprint | None
    source: Literal["OSM_BENCHMARK", "SYNTHETIC_DRILL", "DOMAIN_EXTENSION_DEMO"] | None
    elapsed_ms: float = Field(ge=0)
    reason: Id
    evidence_refs: Ids
    actions: Ids
    fixture_calls: int = Field(ge=0, le=2)
    network_calls: Literal[0]
    ranking: Ranking | None
    draft_fingerprint: Fingerprint | None

    @model_validator(mode="after")
    def shape(self):
        if (self.stage != STAGES[(self.seq-1)//2] or
                (self.status == "started") != bool(self.seq % 2) or
                self.terminal != (self.status == "error" or self.seq == 12)):
            raise ValueError("BAD_SEQUENCE")
        unknown = self.seq == 1 or (self.seq == 2 and self.status == "error")
        if any((v is None) != unknown for v in (self.cutoff_utc, self.source, self.input_fingerprint)):
            raise ValueError("BAD_SCOPE")
        if ((self.ranking is not None) != (self.seq == 10 and self.status == "completed") or
                (self.draft_fingerprint is not None) != (self.seq == 12 and self.status == "completed")):
            raise ValueError("BAD_PAYLOAD")
        return self


def save(db, case_id, events, view):
    rows = [e.model_dump(mode="json") for e in events]
    body = view.model_dump(mode="json")
    db.execute("INSERT INTO assessment_streams VALUES (?,?,?,?,?)",
               (events[0].run_id, case_id, canonical_json(rows), canonical_json(body),
                sha256_json([case_id, rows, body])))


def stored(path, run, case_id):
    with closing(sqlite3.connect(path)) as db:
        row = db.execute("SELECT case_id, events_json, view_json, digest FROM assessment_streams WHERE run_id=?",
                         (run,)).fetchone()
    if not row:
        return None
    events, view = json.loads(row[1]), json.loads(row[2])
    if row[0] != case_id or sha256_json([case_id, events, view]) != row[3] or events[0]["run_id"] != run:
        raise HTTPException(409, "STREAM_SCOPE_MISMATCH")
    return events, view


def trace_digest(rows):
    # Hash exact data lines, including measured decimal times (JS re-encodes 0.0 as 0).
    return sha256_json([StageEvent.model_validate(r).model_dump_json() for r in rows])


def wire(event):
    return f"id: {event.run_id}:{event.seq}\nevent: stage\ndata: {event.model_dump_json()}\n\n".encode()


# Active subscriptions are local to the single workbench server. Completed runs live in SQLite.
active = set()


async def respond(request, case_id, path, load, finish):
    cursor = request.headers.get("last-event-id", "")
    run = request.headers.get("x-review-run") or (cursor.split(":")[0] if cursor else uuid4().hex)
    if len(run) != 32 or any(c not in "0123456789abcdef" for c in run):
        raise HTTPException(400, "INVALID_RUN")
    headers = {"Cache-Control": "private, no-store, no-transform", "X-Accel-Buffering": "no",
               "X-Review-Run": run}
    if run in active:
        raise HTTPException(409, "RUN_ACTIVE")
    try:
        previous = stored(path, run, case_id)
    except sqlite3.Error:
        raise HTTPException(503, "AUDIT_UNAVAILABLE") from None
    if previous:
        offsets = {f"{run}:{n}": n for n in range(1, 13)}
        if cursor and cursor not in offsets:
            raise HTTPException(409, "INVALID_CURSOR")
        headers["X-Review-Replay"] = "1"
        rows = previous[0][offsets.get(cursor, 0):]
        return StreamingResponse((wire(StageEvent.model_validate(r)) for r in rows),
                                 media_type="text/event-stream", headers=headers)
    if cursor:
        raise HTTPException(409, "RUN_INCOMPLETE")

    async def produce():
        audit, events = {}, []
        scope = dict(cutoff_utc=None, source=None, input_fingerprint=None)

        def frame(status, reason, *, refs=(), actions=(), calls=0, rank=None, draft=None):
            e = StageEvent(run_id=run, seq=len(events)+1, case_id=case_id, stage=stage,
                           status=status, reason=reason, terminal=status == "error" or len(events) == 11,
                           elapsed_ms=0.0 if status == "started" else round((perf_counter()-start)*1000, 3),
                           evidence_refs=list(dict.fromkeys(refs)), actions=list(actions),
                           fixture_calls=calls, network_calls=0, ranking=rank, draft_fingerprint=draft, **scope)
            events.append(e)
            return wire(e)

        try:
            for stage in STAGES:
                start = perf_counter()
                yield frame("started", "START")
                if await request.is_disconnected():
                    return
                if stage == "snapshot":
                    review, version = await run_in_threadpool(load, case_id)
                    scope.update(cutoff_utc=review.cutoff_utc, source=review.source_tag.value,
                                 input_fingerprint=review.input_fingerprint)
                    steps = replay_steps(review, audit=audit, run_id=run, data_snapshot=version)
                    yield frame("completed", "FROZEN")
                    continue
                result = await run_in_threadpool(next, steps)
                if await request.is_disconnected():
                    return
                if stage == "T01":
                    failed = audit["result"] == "REJECTED"
                    refs = [r.segment_id for o in result.observations for r in o.refs]
                    yield frame("blocked" if failed else "completed", "MANUAL_TEXT" if failed else "VERBATIM",
                                refs=refs, calls=len(audit["attempts"]))
                elif stage == "T05":
                    cues = [c.cue_id for c in result.output.visual_cues] if result.output else []
                    yield frame({"verified":"completed", "absent":"skipped", "unavailable":"blocked"}[result.status],
                                result.reason, refs=cues, calls=int(bool(audit["vision"].get("prompt_hash"))))
                elif stage == "gate":
                    allowed = result.reason == "ELIGIBLE"
                    yield frame("completed" if allowed else "blocked", result.reason, refs=refs)
                elif stage == "rank":
                    actions = [line.action for line in result.lines]
                    yield frame("completed" if allowed else "skipped", result.ranking.reason,
                                actions=actions, calls=audit["t02"]["fixture_calls"],
                                rank=result.ranking if allowed else None)
                else:
                    passages, visuals = await run_in_threadpool(t04.project, result, result.handoff)
                    refs = [p.segment_id for p in passages] + [v.cue_id for v in visuals]
                    final = frame("completed", result.decision.state, actions=actions, refs=refs,
                                  draft=result.handoff.draft_fingerprint)
                    if await request.is_disconnected():
                        return
                    # Only this step writes. The terminal receipt and all seven audit tables commit together.
                    await run_in_threadpool(finish, review, audit, run, result,
                                            lambda db, view: save(db, case_id, events, view))
                    yield final
        except Exception as exc:
            if len(events) == 12:
                events.pop()
            code = "AUDIT_UNAVAILABLE" if isinstance(exc, sqlite3.Error) else "ASSESSMENT_FAILED"
            if isinstance(exc, HTTPException) and exc.detail in ("SNAPSHOT_MISSING", "SNAPSHOT_INVALID",
                                                               "EVIDENCE_INVALID", "AUDIT_UNAVAILABLE"):
                code = exc.detail
            yield frame("error", code)
        finally:
            active.discard(run)

    active.add(run)
    return RunResponse(run, produce(), media_type="text/event-stream", headers=headers)


class RunResponse(StreamingResponse):
    """Disconnect during send may leave an async iterator suspended at yield."""
    def __init__(self, run, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.run = run

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            active.discard(self.run)
