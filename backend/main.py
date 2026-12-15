"""Local workbench health and SQLite audit baseline."""

import sqlite3
from uuid import uuid4
from contextlib import asynccontextmanager, closing
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Response, Request, Body
from backend.custom_review import router as custom_router
from backend.app import disclosure, streaming
from backend.app.t04 import store as transfers, render, FieldSheet
from backend.app.disclosure.contracts import AssessmentView,RevealResult
from pydantic import BaseModel, ConfigDict
from backend.app.snapshots import Snapshots
from backend.app import workflow as workflows
from backend.app.workflow.examples import SampleSet, samples
from backend.app.workflow.machine import Command, WorkflowView
from backend.app import t03
from backend.app.t03.binding import Blocked, authorize, drill_event, issue
from backend.app.t03.contracts import LockedQuestion, LockRequest, Submission, ReplyView
from backend.app.offline import EXAMPLES, replay
from backend.app.snapshot_builder import cache_key
from backend.app.schemas import ReviewInput, SourceTag, Handoff, TextExtraction, canonical_json
from backend.app.t05 import VisualReport
from backend.app.t02 import T02Receipt, T02View
from backend.app.t02.gate import competition_drill, observer_drill
from backend.app.validator import Proof, Rejected, check_run, manual_text
from backend.app.routing import ActionPlan, check_plan
from backend.app.t05.assets import drill, local_image
from hashlib import sha256

DATABASE = Path(__file__).resolve().parent / "audit.sqlite3"
SQL = Path(__file__).parent / "migrations/001_workbench.sql"


@asynccontextmanager
async def lifespan(app: FastAPI):
    with closing(sqlite3.connect(DATABASE)) as connection, connection:
        connection.executescript(SQL.read_text(encoding="utf-8"))
        connection.executescript((SQL.parent / "002_t01.sql").read_text(encoding="utf-8"))
        connection.executescript((SQL.parent / "003_t05.sql").read_text(encoding="utf-8"))
        connection.executescript((SQL.parent / "004_evidence.sql").read_text(encoding="utf-8"))
        connection.executescript((SQL.parent / "005_actions.sql").read_text(encoding="utf-8"))
        connection.executescript((SQL.parent / "006_t02.sql").read_text(encoding="utf-8"))
        connection.executescript((SQL.parent / "007_ranking.sql").read_text(encoding="utf-8"))
        connection.executescript((SQL.parent / "008_t03.sql").read_text(encoding="utf-8"))
        connection.executescript((SQL.parent / "009_workflow.sql").read_text(encoding="utf-8"))
        connection.executescript((SQL.parent / "disclosure/010_assessment.sql").read_text(encoding="utf-8"))
        connection.executescript((SQL.parent / "disclosure/011_transfer.sql").read_text(encoding="utf-8"))
        connection.executescript((SQL.parent / "streaming/012_stream.sql").read_text(encoding="utf-8"))
        connection.execute("INSERT INTO audit_events (event) VALUES (?)", ("service_started",))
    yield


app = FastAPI(title="只补问一句", lifespan=lifespan)
app.include_router(custom_router(lambda: DATABASE))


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
    mode: Literal["offline_replay", "live_model"] = "offline_replay"
    sheets: list[FieldSheet] | None = None
    t02: T02View
    plan: ActionPlan
    proof: Proof
    vision: VisualReport
    extraction: TextExtraction
    cache_key: str
    input_fingerprint: str
    draft_fingerprint: str
    handoff: Handoff


IDS = {str(n): n for n in EXAMPLES}
DRILLS = {"5587611-drill", "5598799-drill", "CN-25-drill"}


@app.get("/api/cases")
def catalog() -> list[CatalogEntry]:
    return [CatalogEntry(case_id=str(n), title=example.title,
                         checkpoint="A" if n == 4927158 else "T0",
                         source_tag=SourceTag.OSM_BENCHMARK if isinstance(n, int) else SourceTag.DOMAIN_EXTENSION_DEMO)
            for n, example in EXAMPLES.items()]


def load(case_id):
    if case_id not in IDS and case_id not in DRILLS:
        raise HTTPException(404, "CASE_NOT_FOUND")
    try:
        store = Snapshots()
        if case_id == "CN-25-drill":
            return competition_drill(), "r25.synthetic"
        if case_id == "5598799-drill":
            return observer_drill(store), store.manifest["version"]
        if case_id == "5587611-drill":
            return drill(store), store.manifest["version"]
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


@app.get("/api/cases/{case_id}/visual-preview/{digest}")
def preview(case_id: str, digest: str) -> Response:
    review, _ = load(case_id)
    if case_id not in ("CN-02", "5587611-drill") or review.attachment_refs[0].status != "verified":
        raise HTTPException(404, "NO_LOCAL_IMAGE")
    try:
        data = local_image(review.attachment_refs[0].url)
    except (OSError, ValueError, KeyError):
        raise HTTPException(404, "NO_LOCAL_IMAGE") from None
    if sha256(data).hexdigest() != digest:
        raise HTTPException(404, "NO_LOCAL_IMAGE")
    return Response(data, media_type="image/png", headers={"Cache-Control": "no-store"})


@app.get("/api/cases/{case_id}/handoff")
def handoff(case_id: str, response: Response, request: Request = None) -> HandoffView:
    response.headers["Cache-Control"] = "no-store"
    review, version = load(case_id)
    run = request and request.headers.get("x-review-run")
    if run:
        prior = streaming.stored(DATABASE, run, case_id)
        if not prior or prior[1]["input_fingerprint"] != review.input_fingerprint:
            raise HTTPException(409, "STALE_STREAM")
        response.headers["X-Trace-Digest"] = streaming.trace_digest(prior[0])
        return HandoffView.model_validate_json(canonical_json(prior[1]))
    audit, run_id = {}, uuid4().hex
    try:
        packet = replay(review, audit=audit, data_snapshot=version, run_id=run_id)
    except (Rejected, ValueError, KeyError):
        raise HTTPException(503, "EVIDENCE_INVALID") from None
    return finish(review, audit, run_id, packet)


@app.get("/api/cases/{case_id}/stream-assess")
async def stream_assess(case_id: str, request: Request):
    if case_id not in IDS and case_id not in DRILLS:
        raise HTTPException(404, "CASE_NOT_FOUND")
    if request.query_params:
        raise HTTPException(400, "FIXED_INITIAL_SCOPE")
    return await streaming.respond(request, case_id, DATABASE, load, finish)


@app.post("/api/cases/{case_id}/stream-cancel")
async def cancel_assessment(case_id: str, request: Request):
    return streaming.cancel(case_id, request.headers.get("x-review-run", ""))


def finish(review, audit, run_id, packet, record=None, adapter=None):
    try:
        check_run(run_id, review, audit)
        draft = packet.handoff
        proof = Proof.model_validate(audit.pop("proof"))
        plan = check_plan(packet, audit, proof)
        audit.pop("plan")
        receipt = T02Receipt.model_validate(audit.pop("t02"))
        extraction = manual_text(review) if proof.manual else TextExtraction.model_validate(audit["output"])
    except (Rejected, ValueError, KeyError):
        raise HTTPException(503, "EVIDENCE_INVALID") from None
    vision = audit.pop("vision")
    sheets = list(render(packet, draft)[:2]) if audit["model_mode"] == "live_model" else None
    view = HandoffView(mode=audit["model_mode"], sheets=sheets, t02=receipt.model_dump(exclude={"run_id"}), plan=plan, proof=proof, extraction=extraction, vision=vision["report"],
                       source_tag=review.source_tag, cache_key=cache_key(review), input_fingerprint=review.input_fingerprint,
                       draft_fingerprint=draft.draft_fingerprint, handoff=draft)
    try:
        with closing(sqlite3.connect(DATABASE, timeout=2)) as db, db:
            def insert(sql, args):
                if adapter:
                    adapter.guard(run_id, review)
                db.execute(sql, args)
            insert("INSERT INTO t01_runs(run_id, result, audit_json) VALUES (?,?,?)",
                       (audit["run_id"], audit["result"], canonical_json(audit)))
            if draft:
                insert("INSERT INTO evidence_runs(run_id,proof_json,decision_json,draft_json) VALUES (?,?,?,?)",
                           (run_id, canonical_json(proof), canonical_json(packet.decision), canonical_json(draft)))
                insert("""INSERT INTO action_runs(run_id,rule_version,config_sha256,total_cost,plan_json)
                              VALUES (?,?,?,?,?)""", (run_id, plan.rule_version, plan.config_sha256,
                                                      plan.total_cost, canonical_json(plan)))
                ranking = plan.ranking
                insert("""INSERT INTO ranking_runs(run_id,rule_version,config_sha256,candidate_hash,
                              winner,reason,ranking_json) VALUES (?,?,?,?,?,?,?)""",
                           (run_id, ranking.rule_version, ranking.config_sha256, ranking.candidate_hash,
                            ranking.winner, ranking.reason, canonical_json(ranking)))
                insert("""INSERT INTO t02_runs(run_id,reason,asked_count,fixture_calls,network_calls,receipt_json)
                              VALUES (?,?,?,?,?,?)""", (run_id, receipt.gate.reason, receipt.gate.asked_count,
                                                        receipt.fixture_calls, receipt.network_calls, canonical_json(receipt)))
                insert("INSERT INTO t05_runs(run_id,status,reason,audit_json) VALUES (?,?,?,?)",
                           (audit["run_id"], vision["report"]["status"], vision["report"]["reason"],
                            canonical_json(vision)))
                insert("""INSERT INTO review_runs
                    (run_id, note_id, cutoff_utc, source_tag, model_mode, text_model_id, vision_model_id,
                     prompt_version, rule_version, data_snapshot, input_fingerprint, draft_fingerprint, state)
                    VALUES (:run_id,:note_id,:cutoff_utc,:source_tag,:model_mode,:text_model_id,:vision_model_id,
                            :prompt_version,:rule_version,:data_snapshot,:input_fingerprint,:draft_fingerprint,:state)""",
                           dict(audit, draft_fingerprint=draft.draft_fingerprint, state=draft.state))
            if record:
                record(db, view)
    except sqlite3.Error as error:
        raise HTTPException(503, "AUDIT_UNAVAILABLE") from error
    return view


@app.post("/api/cases/{case_id}/reply-lock")
def reply_lock(case_id: str, request: LockRequest, response: Response) -> LockedQuestion:
    response.headers["Cache-Control"]="no-store"
    review,_=load(case_id)
    try:
        with closing(sqlite3.connect(DATABASE,timeout=2)) as db, db:
            return issue(db,review,request)
    except Blocked as exc:
        raise HTTPException(409,str(exc)) from None
    except (ValueError,KeyError,TypeError,Rejected):
        raise HTTPException(409,"INVALID_PARENT") from None
    except sqlite3.Error:
        raise HTTPException(503,"AUDIT_UNAVAILABLE") from None


@app.post("/api/cases/{case_id}/reply")
def reply(case_id: str, request: Submission, response: Response) -> ReplyView:
    response.headers["Cache-Control"]="no-store"
    review,_=load(case_id)
    try:
        with closing(sqlite3.connect(DATABASE,timeout=2)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            lock=authorize(db,review,request.lock)
            event=drill_event(lock,request)
            view=t03.analyze(event.model_copy(deep=True),event)
            t03.persist(db,view)
            return view
    except Blocked as exc:
        raise HTTPException(409,str(exc)) from None
    except (ValueError,KeyError,TypeError,Rejected):
        raise HTTPException(409,"INVALID_REPLY_CONTEXT") from None
    except sqlite3.Error:
        raise HTTPException(503,"AUDIT_UNAVAILABLE") from None


def workflow_request(case_id, response, request=None, workflow_id=None):
    response.headers["Cache-Control"]="no-store"
    review,_=load(case_id)
    try:
        with closing(sqlite3.connect(DATABASE,timeout=5)) as db, db:
            if request is not None:
                return workflows.apply(db,review,request)
            db.execute("BEGIN")
            return workflows.rebuild(db,review,workflow_id)
    except Blocked as exc:
        raise HTTPException(409,str(exc)) from None
    except (ValueError,KeyError,TypeError):
        raise HTTPException(409,"WORKFLOW_INVALID") from None
    except sqlite3.Error:
        raise HTTPException(503,"AUDIT_UNAVAILABLE") from None


@app.post("/api/cases/{case_id}/workflow")
def workflow(case_id: str, request: Command, response: Response) -> WorkflowView:
    return workflow_request(case_id,response,request=request)


@app.get("/api/cases/{case_id}/workflow/{workflow_id}")
def workflow_history(case_id: str, workflow_id: str, response: Response) -> WorkflowView:
    return workflow_request(case_id,response,workflow_id=workflow_id)


@app.get("/api/cases/{case_id}/workflow/{workflow_id}/samples")
def drill_samples(case_id: str, workflow_id: str, response: Response) -> SampleSet:
    flow = workflow_request(case_id, response, workflow_id=workflow_id)
    try:
        return samples(flow)
    except Blocked:
        raise HTTPException(409, "NOT_IN_DRILL") from None


def journal(case_id,request,response,op,body):
    response.headers["Cache-Control"]="private, no-store"
    token=request.cookies.get("crossing_review")
    if op in ("assess","transfer") and not token:
        token=uuid4().hex+uuid4().hex
        response.set_cookie("crossing_review",token,httponly=True,samesite="strict",path="/api/cases")
    sid="sha256:"+sha256(token.encode()).hexdigest() if token else ""
    try:
        if op=="transfer":
            run=request.headers.get("x-review-run")
            if run:
                packet=streaming.stored(DATABASE,run,case_id,certified=True)
                if not packet:
                    raise HTTPException(409,"STREAM_PACKET_REQUIRED")
                return transfers.submit(DATABASE,sid,load(case_id)[0],body,(run,packet))
            return transfers.submit(DATABASE,sid,load(case_id)[0],body)
        return disclosure.submit(DATABASE,sid,case_id,op,{} if body is None else body)
    except (Blocked,sqlite3.Error,ValueError) as error:
        code=str(error) if isinstance(error,Blocked) else "AUDIT_UNAVAILABLE"
        raise HTTPException(503 if code in ("AUDIT_UNAVAILABLE","STORAGE_ERROR") else 403,code,
                            headers={"Cache-Control":"private, no-store"}) from None


@app.post("/api/cases/{case_id}/assess")
def assessment(case_id:str,request:Request,response:Response,body:object=Body(None))->AssessmentView:
    return journal(case_id,request,response,"assess",body)


@app.post("/api/cases/{case_id}/lock")
def lock_assessment(case_id:str,request:Request,response:Response,body:object=Body(None))->AssessmentView:
    return journal(case_id,request,response,"lock",body)


@app.post("/api/cases/{case_id}/reveal")
def reveal(case_id:str,request:Request,response:Response,body:object=Body(None))->RevealResult:
    return journal(case_id,request,response,"reveal",body)


@app.post("/api/cases/{case_id}/transfer")
def transfer(case_id:str,request:Request,response:Response,body:object=Body(None))->transfers.TransferView:
    return journal(case_id,request,response,"transfer",body)
