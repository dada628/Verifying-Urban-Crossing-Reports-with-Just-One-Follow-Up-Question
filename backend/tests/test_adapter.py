import asyncio
import json
import sqlite3
import time
from contextlib import closing
from uuid import uuid4
import pytest
from fastapi import HTTPException, Response
from backend import main
from backend.app import streaming
from backend.app.model_adapter import ModelAdapter
from backend.tests.test_stream import request, counts, consume, local_db
from backend.tests.compatible_server import mock


@pytest.fixture
def server(monkeypatch):
    with mock() as srv:
        for k,v in srv.config.items():
            monkeypatch.setenv(k,v)
        yield srv


def exercise(db, srv, case, faults, expected_calls, state, error=None):
    before = counts(db)
    start = time.monotonic()
    srv.faults.extend(faults)
    rows = asyncio.run(consume(case))
    elapsed = round((time.monotonic()-start)*1000)
    run = rows[0].run_id
    attempts = [a.model_dump() for row in rows for a in row.attempts]
    print(json.dumps(dict(case=case, faults=faults, run=run, wall_ms=elapsed, received=srv.hits,
                          attempts=attempts, db=[before, counts(db)], terminal=rows[-1].reason,
                          fallback=[r.fallback for r in rows if r.fallback])),flush=True)
    assert rows[-1].reason == state, [(e.stage,e.reason) for e in rows]
    assert counts(db)==[x+1 for x in before]
    hdr = {"x-review-run":run}
    view = main.handoff(case, Response(), request(**hdr))
    assert view.handoff.state == state
    if error:
        assert error in [r.fallback for r in rows]
    if view.proof.manual:
        assert not view.handoff.question and view.handoff.evidence and view.plan.total_cost>0
        assert [s.language for s in view.sheets] == ["zh","en"]
        for sheet in view.sheets:
            assert sheet.total_cost==view.plan.total_cost and sheet.handoff.state=="WAIT"
            assert sheet.evidence_index and sheet.pending_actions==[a.action for a in view.plan.lines]
    tail = asyncio.run(consume(case, **{"last-event-id":run+":4"}))
    assert tail == rows[4:] and counts(db)==[x+1 for x in before]
    assert len(srv.hits)==len(attempts)==expected_calls
    assert [a["task"] for a in attempts]==[a["task"] for a in srv.hits]
    with closing(sqlite3.connect(db)) as conn:
        dump = " ".join(conn.iterdump())
        assert srv.config["OPENAI_API_KEY"] not in dump and "Authorization" not in dump
        assert not any(token in dump for token in ("Bearer ", "Set-Cookie", "chat/completions"))
    return rows,view,elapsed


@pytest.mark.parametrize("case,state,n", [
    ("4927158","WAIT",1), ("5598799","WAIT",1), ("5598799-drill","ASK",2),
    ("CN-01","ASK",2), ("CN-02","DIRECT",2), ("5522687","DIRECT",1),
    ("5625401","DIRECT",1), ("5587611","WAIT",1)])
def test_compatible(local_db,server,case,state,n):
    rows,v,_=exercise(local_db,server,case,[],n,state)
    assert not v.proof.manual and v.mode=="live_model"
    if state=="ASK":
        assert v.handoff.question and rows[9].network_calls==1
    if case=="CN-01":
        assert v.t02.gate.sector=="east"
    if case=="CN-02":
        assert all(c.source_level=="VISUAL_CANDIDATE" for c in v.vision.output.visual_cues)


@pytest.mark.parametrize("fault", ["bad","close","foreign","future","gain","level","state"])
def test_manual(local_db,server,fault):
    bad=fault=="bad"
    rows,v,_=exercise(local_db,server,"5587611",[fault]*2,2 if bad else 1,"WAIT",
                      "MODEL_INVALID_OUTPUT_EXHAUSTED" if bad else None)
    assert v.proof.manual and rows[9].network_calls==0
    if bad:
        assert server.hits[0]["payload_hash"]==server.hits[1]["payload_hash"]
        assert v.proof.attempts==2 and rows[3].attempts[1].repair
        run=rows[0].run_id
        with pytest.raises(HTTPException):
            streaming.stored(local_db,run,"4927158",certified=True)
        def transfer(op,expected=None):
            return main.transfer("5587611",request(**{"x-review-run":run,"cookie":"crossing_review=local-test"}),
                                 Response(),dict(scope="base",operation=op,expected=expected))
        preview=transfer("read")
        confirmation=transfer("confirm",preview.digest)
        export=transfer("export",confirmation.digest)
        assert export.zh.handoff.state=="WAIT" and export.zh.total_cost==4 and len(server.hits)==2
        assert [p.segment_id for p in export.zh.evidence_index]==["n1","n2a","n2b"]
        for p in export.zh.evidence_index:
            for c in p.citations:
                assert c.quote in export.markdown_zh and c.quote in export.markdown_en


@pytest.mark.parametrize("faults", [["bad","ok"],["ok","bad","ok"]])
def test_repair(local_db,server,faults):
    rows,v,_=exercise(local_db,server,"CN-01",faults,3,"ASK")
    assert sum(a.repair for r in rows for a in r.attempts)==1
    i=faults.index("bad")
    assert server.hits[i]["payload_hash"]==server.hits[i+1]["payload_hash"]


def test_no_key(local_db,server,monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY")
    rows,v,_=exercise(local_db,server,"CN-01",[],0,"ASK","MODEL_KEY_MISSING")
    assert v.mode=="offline_replay" and rows[3].fixture_calls==1


@pytest.mark.parametrize("case,faults,n,state,code,limit",[
    ("5587611",[(8.5,"ok")],1,"WAIT","MODEL_TIMEOUT",8),
    ("5587611",[(6,"bad"),(3,"ok")],2,"WAIT","MODEL_TIMEOUT",8),
    ("CN-01",[(5,"ok"),(4,"ok")],2,"WAIT","MODEL_TIMEOUT",8),
    ("CN-02",["ok",(3.6,"ok")],2,"DIRECT","VISUAL_DEGRADED_TEXT_ONLY",3)])
def test_wall(local_db,server,case,faults,n,state,code,limit):
    rows,v,ms=exercise(local_db,server,case,faults,n,state,code)
    assert 1000*limit-100<=ms<1000*limit+850
    assert not any(a.repair for r in rows for a in r.attempts) or faults[0][1]=="bad"


def test_cancel(local_db,server):
    async def scenario():
        run=uuid4().hex
        hdr={"x-review-run":run}
        server.faults=[(.5,"ok")]
        active=asyncio.create_task(consume("5587611",**hdr))
        for _ in range(100):
            if server.hits:
                break
            await asyncio.sleep(.01)
        assert server.hits
        with pytest.raises(HTTPException):
            await consume("5587611",**hdr)
        assert streaming.cancel("5587611",run)["reason"]=="CASE_SWITCH_CANCELLED"
        newer=await consume("5522687")
        assert (await active)[-1].reason=="CASE_SWITCH_CANCELLED"
        await asyncio.sleep(.6)
        with pytest.raises(HTTPException):
            await consume("5587611",**hdr)
        assert newer[-1].reason=="DIRECT" and len(server.hits)==2
        assert counts(local_db)==[1]*8 and not streaming.stored(local_db,run,"5587611")
        print("CANCEL",server.hits,counts(local_db))
    asyncio.run(scenario())


def test_clock_and_scope():
    now=[50.]
    m=ModelAdapter(clock=lambda:now[0])
    m.begin("T01")
    now[0]+=6.5
    m.begin("T05")
    assert m.check(m.until)==1.5
    now[0]+=1.5
    m.begin("rank")
    with pytest.raises(TimeoutError):
        m.check(m.until)
    review,_=main.load("4927158")
    m.scope=("run",review.note_id,review.cutoff_utc,"changed")
    with pytest.raises(ValueError):
        m.guard("run",review)


def test_real_attachment_404(server,monkeypatch):
    from backend.app.t05 import assets
    from backend.app.offline import replay
    from http.client import HTTPConnection
    def loopback(host,timeout):
        assert host=="streetcomplete.app"
        return HTTPConnection("127.0.0.1",server.server_port,timeout=timeout)
    monkeypatch.setattr(assets,"HTTPSConnection",loopback)
    audit={}
    p=replay(main.load("5587611")[0],audit=audit,live_vision=True,fetch=True)
    assert server.photos==["/p/378778.jpg"] and not server.hits
    assert p.handoff.state=="WAIT" and not p.handoff.visual_evidence
    assert audit["vision"]["report"]["reason"]=="PHOTO_404"
    assert audit["vision"]["fallback_code"]=="VISUAL_DEGRADED_TEXT_ONLY"
    print("PHOTO_404",server.photos,"VLM 0")


def test_cancel_during_commit(local_db,server,monkeypatch):
    save=streaming.save
    def racing(db,case,events,view,packet):
        save(db,case,events,view,packet)
        streaming.cancel(case,events[0].run_id)
    monkeypatch.setattr(streaming,"save",racing)
    rows=asyncio.run(consume("5522687"))
    assert rows[-1].reason=="CASE_SWITCH_CANCELLED"
    assert counts(local_db)==[0]*8 and len(server.hits)==1
    print("COMMIT_RACE",server.hits,counts(local_db))


def test_only_one_ticket(local_db,server):
    rows,v,_=exercise(local_db,server,"CN-01",["bad","ok","bad"],3,"WAIT",
                      "MODEL_INVALID_OUTPUT_EXHAUSTED")
    assert not v.handoff.question and v.plan.total_cost==4
    assert sum(a.repair for row in rows for a in row.attempts)==1


def test_vision_repair_exhausted(local_db,server):
    rows,v,_=exercise(local_db,server,"CN-02",["ok","bad","bad"],3,"DIRECT","VISUAL_DEGRADED_TEXT_ONLY")
    assert not v.handoff.visual_evidence and not v.proof.manual
    assert rows[5].attempts[-1].outcome=="MODEL_INVALID_OUTPUT_EXHAUSTED"


def test_unknown_configuration(local_db,server,monkeypatch):
    monkeypatch.delenv("OPENAI_MODEL")
    rows,v,_=exercise(local_db,server,"5587611",[],0,"WAIT")
    assert v.proof.manual and rows[3].network_calls==0 and rows[3].fallback=="MODEL_NOT_CONFIGURED"
