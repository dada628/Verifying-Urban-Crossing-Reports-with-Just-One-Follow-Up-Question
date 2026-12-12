"""Run the actual response iterator against a fresh DB without an HTTP test client."""
import asyncio
from contextlib import closing
import sqlite3
import pytest
from fastapi import Request, Response, HTTPException
from backend import main
from backend.app import streaming
from backend.app.streaming import StageEvent
from backend.tests.test_workbench import local_db

TABLES = ("review_runs", "action_runs", "evidence_runs", "ranking_runs", "t01_runs", "t02_runs", "t05_runs", "assessment_streams")


def request(**headers):
    return Request({"type":"http","query_string":b"", "headers":[(k.encode(), v.encode()) for k,v in headers.items()]},
                   receive=lambda: asyncio.sleep(5))


async def consume(case, **headers):
    response = await main.stream_assess(case, request(**headers))
    items = []
    async for chunk in response.body_iterator:
        data = chunk.decode().split("data: ")[1]
        items.append(StageEvent.model_validate_json(data))
    return items


def counts(path):
    with closing(sqlite3.connect(path)) as db:
        return [db.execute("select count(*) from "+table).fetchone()[0] for table in TABLES]


@pytest.mark.parametrize("case", [*main.IDS,"5598799-drill","5587611-drill"])
def test_stream(local_db, case):
    items = asyncio.run(consume(case))
    assert len(items)==12 and items[-1].status=="completed", [(e.stage,e.reason) for e in items]
    assert [e.seq for e in items] == list(range(1,13))
    assert sum(e.terminal for e in items)==1 and not items[0].source
    run = items[0].run_id
    assert {e.input_fingerprint for e in items[1:]} == {main.load(case)[0].input_fingerprint}
    assert all(e.network_calls==0 for e in items)
    same = {"x-review-run":run}
    view = main.handoff(case,Response(),request(**same))
    assert view.handoff.state==items[-1].reason and view.draft_fingerprint==items[-1].draft_fingerprint
    assert items[9].fixture_calls==view.t02.fixture_calls==int(items[7].reason=="ELIGIBLE")
    assert items[9].ranking==(view.plan.ranking if items[9].fixture_calls else None)
    assert asyncio.run(consume(case,**same)) == items
    assert asyncio.run(consume(case,**{"last-event-id":run+":8"})) == items[8:]
    assert counts(local_db)==[1]*8
    if case=="4927158":
        assert not any(x in str(items) for x in ("Cringle Street","东北","'b2'","Moat Street"))
    assert not any(k in items[-1].model_dump_json() for k in ("token","system_prompt","cookie","api_key"))


def test_cancel_no_writes_or_later_stages(local_db,monkeypatch):
    def forbidden(*a,**kw):
        pytest.fail("early extraction")
    monkeypatch.setattr("backend.app.offline.extract",forbidden)
    async def run():
        r = await main.stream_assess("CN-01",request())
        it = r.body_iterator
        first = await anext(it)
        assert b"started" in first and b"FROZEN" in await anext(it)
        with pytest.raises(HTTPException) as err:
            await consume("CN-01",**{"x-review-run":r.headers["x-review-run"]})
        assert err.value.status_code==409
        await it.aclose()
        assert r.headers["x-review-run"] not in streaming.active
    asyncio.run(run())
    assert counts(local_db)==[0]*8


@pytest.mark.parametrize("case",["CN-01","5598799-drill"])
def test_samples_have_no_decision_and_require_active_drill(local_db,case):
    from scripts.verify_r14 import start, apply, command
    lock=start(case)
    before=counts(local_db)
    reply=main.drill_samples(case,lock.lock_id,Response())
    assert reply.input_fingerprint==lock.input_fingerprint
    assert all(isinstance(value,str) for value in reply.texts)
    assert ("51.519" in reply.texts[0]) == (case=="5598799-drill")
    assert counts(local_db)==before
    outcome=apply(command(lock,"ANSWER",reply.texts[2]),case)
    assert outcome.steps[-1].state.reason=="PARTIAL"
    with pytest.raises(HTTPException):
        main.drill_samples(case,lock.lock_id,Response())


def test_drop_before_audit(local_db):
    async def cancel():
        response=await main.stream_assess("CN-01",request())
        it=response.body_iterator
        for _ in range(11):
            await anext(it)
        await it.aclose()
    asyncio.run(cancel())
    assert counts(local_db)==[0]*8


def test_audit_rollback(local_db,monkeypatch):
    def broken(*a):
        raise sqlite3.IntegrityError("secret payload")
    monkeypatch.setattr(streaming,"save",broken)
    rows=asyncio.run(consume("CN-01"))
    assert rows[-1].status=="error" and rows[-1].reason=="AUDIT_UNAVAILABLE" and "secret" not in str(rows)
    assert counts(local_db)==[0]*8


def test_no_case_mix(local_db):
    run=asyncio.run(consume("CN-01"))[0].run_id
    for h in [{"x-review-run":run},{"last-event-id":"a"*32+":1"}]:
        with pytest.raises(HTTPException) as err:
            asyncio.run(consume("4927158",**h))
        assert err.value.status_code==409
    assert counts(local_db)==[1]*8


def test_text_failure_manual(local_db,monkeypatch):
    monkeypatch.setattr("backend.app.t01.fixture",lambda _: "{")
    rows=asyncio.run(consume("5598799-drill"))
    assert rows[3].status=="blocked" and rows[3].fixture_calls==2
    assert rows[9].ranking is None and rows[9].fixture_calls==0
    assert rows[-1].reason=="WAIT" and len(rows[-1].actions)==4 and rows[-1].evidence_refs


def test_missing_snapshot(local_db,monkeypatch):
    def fail(_):
        raise HTTPException(503,"SNAPSHOT_MISSING")
    monkeypatch.setattr(main,"load",fail)
    rows=asyncio.run(consume("CN-01"))
    assert len(rows)==2 and rows[-1].terminal and not rows[-1].input_fingerprint
    assert counts(local_db)==[0]*8
