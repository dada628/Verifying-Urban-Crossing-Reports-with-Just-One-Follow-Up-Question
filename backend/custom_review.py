"""A separate untrusted-input namespace. No credentials, fixture lookup or dispatch."""
import asyncio
from contextlib import closing
from datetime import datetime, timezone
import json
import re
import sqlite3
from time import monotonic, perf_counter
from typing import Callable
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import ValidationError

from backend.custom_model import Session, claim
from backend.custom_input import Form, Invalid, freeze, SOURCE
from backend.app.schemas import canonical_json, sha256_json
from backend.app.validator import text_input, manual_text
from backend.app.obstruction import active_risks
from backend.app.t01.validation import CLUES, INSTRUCTION, SHELL, SUMMARIES, claims_in, merge, negative_in
from backend.app.t02 import generate
from backend.app.t02.gate import AnswerabilityGate
from backend.app.t04.words import STEPS, CHECK, REOPEN
from backend.app.t05 import combine, VisualReport
from backend.app.routing import preflight, route

STAGES = ("snapshot", "T01", "T05", "gate", "rank", "T04")
LIMIT = 5_620_000
TTL = 24 * 3600


def extract(review):
    """Conservative literal observations only. No free text generation or case identity branching."""
    segment = review.allowed_segments[0]
    raw = segment.text
    if (not re.search(r"过街|斑马线|人行横道|\bcrossing\b",raw,re.I)
            or INSTRUCTION.search(raw) or SHELL.search(raw)):
        return merge(manual_text(review)), True
    clauses = [q.strip() for _,q in claims_in(raw)]
    rows = []
    for q in clauses:
        for kind, pattern in CLUES.items():
            if not pattern.search(q) or kind == "REPORTED_ABSENCE" and not negative_in(q):
                continue
            rows.append(dict(id="o"+str(len(rows)+1), kind=kind, source_level="REPORTER_CLAIM",
                             summary=SUMMARIES[kind],refs=[dict(segment_id=segment.segment_id,quote=q)]))
    if not 1 <= len(rows) <= 24:
        return merge(manual_text(review)), True
    data = dict(note_id=review.note_id,cutoff_utc=review.cutoff_utc,scope="CROSSING",observations=rows,
                obstruction_hint=any(active_risks(c,clauses) for c in clauses),
                unknowns=["nearby_identity","site_visibility","construction_status","duration","attachment_content"])
    try:
        return merge(text_input(review, canonical_json(data))), False
    except ValueError:
        return merge(manual_text(review)), True


def make_sheet(snapshot, plan, language, model=None, cues=()):
    """T04 controlled action vocabulary, evidence as a quoted code block, no auto-send."""
    en = int(language=="en")
    tasks = [dict(action=r.action,cost=r.cost,text=STEPS[r.action][en]) for r in plan.lines]
    def label(zh, english):
        return english if en else zh
    why = {
        "DIRECT": label("报错里已经有明确的核验地点，直接交接。", "Hand off the specified location for a field check."),
        "OBSTRUCTION": label("有遮挡风险，未看清的路段仍要查。", "Visibility may be limited. Recheck unseen areas."),
        "EVIDENCE": label("材料不足或有矛盾，请人工核对原文。", "Review the original report for gaps or conflicts."),
        "CONTINUE": label("暂时无法核实报料人的观察范围，保留现场检查。", "The reporter’s coverage is unverified. Keep the field checks."),
    }[plan.gate]
    lines = ["# " + label("现场核验交接草稿", "Field verification draft"), "",
             label("交给地图志愿者 · 未发送", "For the mapping volunteer · unsent"), "",
             label("报错点  ", "Report pin  ") + str(snapshot["pin"]["lat"])+", "+str(snapshot["pin"]["lon"]),
             "", why, "", "## " + label("现场要查什么", "Field checks"), ""]
    lines.extend(f"{i}. {task['text']}" for i,task in enumerate(tasks, 1))
    if any(t["action"]=="LN" for t in tasks):
        lines += ["", label("如果报错指向圈外，先复核坐标，把圈外位置单独记下。",
                           "If the report points outside the search area, recheck the pin and note the other location separately.")]
    lines += ["", "## " + label("现场记录与复查", "What to record and recheck"), "", CHECK[en],
              "", REOPEN[0][en], "", "## " + label("报错原文", "Original report")]
    if snapshot["observed"]:
        lines += ["",label("填报观察日期 ", "Reported observation date ")+snapshot["observed"]]
    for s in snapshot["segments"]:
        lines += [""]
        lines.extend("    "+v for v in s["text"].splitlines())
    if snapshot["photo"]:
        lines += ["",label("照片待人工复核", "Unverified photo · human review only")]
    for cue in cues:
        lines.append("VISUAL_CANDIDATE · "+(cue["finding_kind"] if en else cue["summary"]))
    lines += ["","## "+label("核验依据与版本", "Source and version"), "",
              SOURCE+" · "+snapshot["kind"]+" · "+str(snapshot["note_id"]),snapshot["cutoff_utc"],
              snapshot["input_fingerprint"],plan.state+" · "+plan.reason+" · "+str(plan.total_cost),
              label("人工复核 · 未发送", "Manual review · unsent")]
    lines += [t["action"]+" × "+str(t["cost"]) for t in tasks]
    lines += [s["segment_id"]+" · "+s["visible_at_utc"] for s in snapshot["segments"]]
    if model:
        lines.append(model["mode"]+" · "+model["reason"])
    if snapshot["kind"]=="OSM_NOTE":
        lines.append("© OpenStreetMap contributors · https://www.openstreetmap.org/note/"+str(snapshot["note_id"]))
    if snapshot["photo"]:
        lines.append(snapshot["photo"]["taken"]+" · "+snapshot["photo"]["sha256"])
    return dict(language=language,tasks=tasks,markdown="\n".join(lines)+"\n")


def stages(review, snapshot, run, *, initial=None, session=None):
    yield "snapshot", snapshot
    facts, degraded = initial or extract(review)
    # A failed text request cannot be turned into permission to dispatch a
    # single task by treating the local fallback as a successful extraction.
    # Retain locally cited text, including any independently visible hazard.
    text_failure = session is not None and session.mode == "manual"
    yield "T01", dict(manual=degraded or text_failure,
                      observations=[x.model_dump() for x in facts.observations])
    available = snapshot["photo"] is not None
    report = VisualReport(note_id=review.note_id,cutoff_utc=review.cutoff_utc,
                          source_tag=review.source_tag.value,input_fingerprint=review.input_fingerprint,
                          mode="offline_replay", origin="UNVERIFIED" if available else (
                              "PUBLIC_LINK" if snapshot["external_media"] else "NO_ATTACHMENT"),
                          status="unavailable" if available or snapshot["external_media"] else "absent",
                          reason="VISUAL_DEGRADED_TEXT_ONLY" if available else (
                              "NO_CACHED_IMAGE" if snapshot["external_media"] else "NO_IMAGE"))
    _, facts = combine(review, facts, report)
    vision = dict(reason=report.reason, candidate_count=0, model_calls=0)
    model, cues = None, []
    if session:
        model, cues = session.report(), session.cues
        vision.update(model=model, candidates=cues, candidate_count=len(cues),
                      model_calls=sum(c["task"]=="T05" for c in model["attempts"]))
        if cues:
            vision["reason"]="VISUAL_CANDIDATE"
    yield "T05", vision
    _, stage, _, risks = preflight(review,facts,degraded=degraded)
    if text_failure and stage not in ("OBSTRUCTION", "EVIDENCE"):
        degraded = True
        _, stage, _, risks = preflight(review,facts,degraded=True)
    gate = AnswerabilityGate.check(review,facts,stage)
    if gate.verified or gate.reason=="ELIGIBLE":
        raise Invalid("UNTRUSTED_QUALIFICATION")
    yield "gate", dict(reason=gate.reason,risks=[r.model_dump() for r in risks],asked_count=gate.asked_count)
    receipt = generate(review,facts,run,monotonic()+8,degraded=degraded)
    _, candidate, plan = route(review,facts,degraded=degraded,t02=receipt,run_id=run)
    if (receipt.gate!=gate or receipt.network_calls or receipt.fixture_calls or candidate
            or plan.state=="ASK" or (text_failure and plan.state!="WAIT")
            or plan.input_fingerprint != snapshot["projection_hash"]):
        raise Invalid("UNSAFE_ROUTE")
    yield "rank", dict(state=plan.state, reason=plan.reason, actions=[r.action for r in plan.lines],
                       total_cost=plan.total_cost, matrix=[], candidates=[], calls=0, rule=plan.rule_version)
    yield "T04", {lang:make_sheet(snapshot, plan, lang, model, cues) for lang in ("zh","en")}


def audit(database, run, result=None, *, start=False):
    """Separate, expiring digest log. A cancellation tombstone also covers late completion."""
    path = database.with_name(database.name+".custom.sqlite3")
    with closing(sqlite3.connect(path,timeout=2)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS custom_runs (
            id TEXT PRIMARY KEY, created INTEGER NOT NULL, status TEXT, receipt TEXT)""")
        db.execute("DELETE FROM custom_runs WHERE created < unixepoch()-?",(TTL,))
        if start:
            if db.execute("SELECT 1 FROM custom_runs WHERE id=?", (run,)).fetchone():
                raise sqlite3.IntegrityError
            claim(db,run)
            return
        if result is None:
            db.execute("INSERT OR REPLACE INTO custom_runs VALUES (?,unixepoch(),'cancelled',NULL)",(run,))
            return
        safe = dict(run=run,source_tag=SOURCE,kind=result["snapshot"]["kind"],
                    cutoff_utc=result["snapshot"]["cutoff_utc"],input_fingerprint=result["snapshot"]["input_fingerprint"],
                    **result["rank"], model=result["T05"].get("model"), gate=result["gate"]["reason"], digest=sha256_json(result))
        db.execute("INSERT INTO custom_runs VALUES (?,unixepoch(),'finished',?)",(run,canonical_json(safe)))
        return safe


ACTIVE = {}


async def stream(form, database):
    run, started = form.run, perf_counter()
    def frame(seq, stage, data):
        return "data: "+canonical_json(dict(seq=seq,run=run,stage=stage,data=data,
                                             ms=round(1000*(perf_counter()-started),2)))+"\n\n"
    session = None
    yield frame(0,"start",{"mode":"PENDING","source_tag":SOURCE})
    try:
        review,snapshot = await asyncio.wait_for(asyncio.to_thread(
            freeze,form,datetime.now(timezone.utc)),timeout=7)
        result = {}
        session = Session(form,review,snapshot,database())
        facts, degraded = extract(review)
        if session.enabled and degraded:
            session.enabled, session.reason = False, "UNTRUSTED_INPUT"
        if session.enabled:
            audit(database(),run,start=True)
            ACTIVE[run] = session.adapter
        yield frame(1,"snapshot",snapshot)
        result["snapshot"]=snapshot
        if session.enabled:
            facts = await session.step("T01",facts) or facts
        steps = stages(review,snapshot,run,initial=(facts,degraded),session=session)
        next(steps)
        for i,(name,value) in enumerate(steps,2):
            session.adapter.guard(run,review)
            result[name]=value
            if name=="T04":
                result["receipt"]=audit(database(),run,result)
                value=dict(value,receipt=result["receipt"])
            yield frame(i,name,value)
            if name=="T01" and session.mode in ("online","local"):
                if snapshot["photo"]:
                    visual=await session.step("T05",facts)
                    if visual:
                        # The upload is unverified. No visual promotion into the text evidence chain.
                        session.cues=[c.model_dump(mode="json") for c in visual.visual_cues]
                elif snapshot["external_media"]:
                    session.mode,session.reason="text_only","NO_CACHED_IMAGE"
            await asyncio.sleep(0)
        return
    except Invalid as e:
        code=str(e)
    except TimeoutError:
        code="NOTE_TIMEOUT"
    except sqlite3.IntegrityError:
        code="STALE_RUN"
    except Exception:
        code="MANUAL_REVIEW_REQUIRED"
    finally:
        if session and ACTIVE.get(run) is session.adapter:
            ACTIVE.pop(run)
            session.adapter.cancel()
    yield frame(-1,"error",{"code":code})


def router(database: Callable[[],Path]):
    api=APIRouter(prefix="/api/custom")

    async def read_form(request:Request,limit:int):
        if request.headers.get("content-type","").split(";")[0]!="application/json":
            raise HTTPException(415,"JSON_ONLY")
        body=bytearray()
        async for chunk in request.stream():
            if len(body)+len(chunk)>limit:
                raise HTTPException(413,"PHOTO_TYPE_OR_SIZE")
            body.extend(chunk)
        try:
            form=Form.model_validate_json(body)
        except ValidationError:
            raise HTTPException(422,"INPUT_INVALID") from None
        return form

    @api.post("/site-draft")
    async def site(request:Request):
        from .site_check import recheck
        from fastapi.responses import JSONResponse
        form=await read_form(request,32768)
        result=await asyncio.to_thread(recheck,form,database())
        return JSONResponse(result,headers={"Cache-Control":"no-store"})

    @api.post("/review")
    async def start(request:Request):
        form=await read_form(request,LIMIT)
        return StreamingResponse(stream(form,database),media_type="text/event-stream",
                                 headers={"Cache-Control":"no-store,no-transform","X-Accel-Buffering":"no"})

    @api.delete("/{run}")
    def clear(run:str):
        if not re.fullmatch("[0-9a-f]{32}",run):
            raise HTTPException(422,"RUN_ID")
        if adapter:=ACTIVE.get(run):
            adapter.cancel()
        audit(database(),run)
        return {"cleared": True}

    return api
