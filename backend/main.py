"""Local workbench health and SQLite audit baseline."""

import sqlite3
from uuid import uuid4
from contextlib import asynccontextmanager, closing
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel, ConfigDict
from backend.app.snapshots import Snapshots
from backend.app.offline import EXAMPLES, replay
from backend.app.snapshot_builder import cache_key
from backend.app.schemas import ReviewInput, SourceTag, Handoff, RunAudit

DATABASE = Path(__file__).resolve().parent / "audit.sqlite3"
SQL = Path(__file__).parent / "migrations/001_workbench.sql"


@asynccontextmanager
async def lifespan(app: FastAPI):
    with closing(sqlite3.connect(DATABASE)) as connection, connection:
        connection.executescript(SQL.read_text(encoding="utf-8"))
        connection.execute("INSERT INTO audit_events (event) VALUES (?)", ("service_started",))
    yield


app = FastAPI(title="只补问一句", lifespan=lifespan)


class Health(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    status: Literal["ok"]
    database: Literal["sqlite"]


@app.get("/api/health")
def health() -> Health:
    try:
        with closing(sqlite3.connect(DATABASE.as_uri() + "?mode=ro", uri=True, timeout=1)) as connection:
            connection.execute("SELECT id FROM audit_events ORDER BY id DESC LIMIT 1").fetchone()
    except sqlite3.Error as error:
        raise HTTPException(status_code=503, detail="审计库不可用") from error
    return Health(status="ok", database="sqlite")


class Badge(BaseModel):
    mode: Literal["offline_replay"] = "offline_replay"
    source_tag: SourceTag


class CatalogEntry(Badge):
    case_id: str
    title: str
    checkpoint: str


class SnapshotView(Badge):
    snapshot: ReviewInput
    cache_key: str


class HandoffView(Badge):
    cache_key: str
    input_fingerprint: str
    draft_fingerprint: str
    handoff: Handoff


IDS = {str(n): n for n in EXAMPLES}


@app.get("/api/cases")
def catalog() -> list[CatalogEntry]:
    return [CatalogEntry(case_id=str(n), title=example.title,
                         checkpoint="A" if n == 4927158 else "T0",
                         source_tag=SourceTag.OSM_BENCHMARK if isinstance(n, int) else SourceTag.DOMAIN_EXTENSION_DEMO)
            for n, example in EXAMPLES.items()]


def load(case_id):
    if case_id not in IDS:
        raise HTTPException(404, "CASE_NOT_FOUND")
    try:
        store = Snapshots()
        return store.initial(IDS[case_id]), store.manifest["version"]
    except FileNotFoundError as error:
        raise HTTPException(503, "SNAPSHOT_MISSING") from error
    except (ValueError, KeyError, TypeError, OSError) as error:
        raise HTTPException(503, "SNAPSHOT_INVALID") from error


@app.get("/api/cases/{case_id}/snapshot")
def snapshot(case_id: str, response: Response) -> SnapshotView:
    response.headers["Cache-Control"] = "no-store"
    review, _ = load(case_id)
    return SnapshotView(source_tag=review.source_tag, snapshot=review, cache_key=cache_key(review))


@app.get("/api/cases/{case_id}/handoff")
def handoff(case_id: str, response: Response) -> HandoffView:
    response.headers["Cache-Control"] = "no-store"
    review, version = load(case_id)
    draft = replay(review).handoff
    audit = RunAudit(run_id=uuid4().hex, model_mode="offline_replay", text_model_id=None, vision_model_id=None,
                     prompt_version="prompt-spec-1.0", rule_version="crossing-rule-1.0", data_snapshot=version)
    try:
        with closing(sqlite3.connect(DATABASE, timeout=2)) as db, db:
            db.execute("""INSERT INTO review_runs
                (run_id, note_id, cutoff_utc, source_tag, model_mode, text_model_id, vision_model_id,
                 prompt_version, rule_version, data_snapshot, input_fingerprint, draft_fingerprint, state)
                VALUES (:run_id,:note_id,:cutoff_utc,:source_tag,:model_mode,:text_model_id,:vision_model_id,
                        :prompt_version,:rule_version,:data_snapshot,:input_fingerprint,:draft_fingerprint,:state)""",
                       dict(**audit.model_dump(), note_id=case_id, cutoff_utc=review.cutoff_utc,
                            source_tag=review.source_tag.value, input_fingerprint=review.input_fingerprint,
                            draft_fingerprint=draft.draft_fingerprint, state=draft.state))
    except sqlite3.Error as error:
        raise HTTPException(503, "AUDIT_UNAVAILABLE") from error
    return HandoffView(source_tag=review.source_tag, cache_key=cache_key(review), input_fingerprint=review.input_fingerprint,
                       draft_fingerprint=draft.draft_fingerprint, handoff=draft)
