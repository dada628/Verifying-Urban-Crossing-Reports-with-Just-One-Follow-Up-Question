"""M5 export integrity. All tests use isolated histories and local requests."""
import asyncio
import json
import sqlite3
from contextlib import closing

import pytest
from backend.tests.test_workbench import local_db
from backend.tests.test_stream import consume, counts
from backend.tests.test_adapter import server
from backend.app import streaming, t05
from backend.app.schemas import ReviewInput, input_fingerprint
from backend.app.snapshots import Snapshots
from backend.app.validator import manual_text
from uuid import uuid4
from backend.app.t04 import store
from backend.app.schemas import sha256_json
from scripts.verify_r16 import Client, transfer, CASE


@pytest.mark.parametrize("case",["4927158","5522687","5587611","5598799","5625401","CN-01","CN-02","5598799-drill"])
def test_export_identity(local_db,case):
    stream=asyncio.run(consume(case))
    ctx=dict(scope="base")
    c=Client()
    preview=transfer(c,case,ctx)
    confirmed=transfer(c,case,ctx,"confirm",preview)
    out=transfer(c,case,ctx,"export",confirmed)
    for lang in ("zh","en"):
        sheet=out[lang]
        md=out["markdown_"+lang]
        assert "input_fingerprint = "+stream[-1].input_fingerprint in md
        assert "draft_fingerprint = "+stream[-1].draft_fingerprint in md
        assert sheet["confirmed"] and sheet["pending_actions"]==stream[-1].actions
        assert "pending_actions = "+",".join(stream[-1].actions) in md
        assert "total_cost = "+str(sheet["total_cost"]) in md
        assert sheet["input_fingerprint"]==stream[-1].input_fingerprint
        assert str(sheet["handoff"]["note_id"])==case.split("-drill")[0]
        assert "q_date" not in md


def test_previous_document_is_immutable(local_db,monkeypatch):
    ctx=dict(scope="base")
    c=Client()
    with monkeypatch.context() as patch:
        patch.setattr(store,"markdown",lambda sheet,*args:store.legacy_markdown(sheet))
        v=transfer(c,CASE,ctx)
        v=transfer(c,CASE,ctx,"confirm",v)
        transfer(c,CASE,ctx,"export",v)
    renewed=transfer(c,CASE,ctx)
    assert not renewed["zh"]["confirmed"] and renewed["zh"]["revision"]==2
    assert renewed["zh"]["input_fingerprint"] in renewed["markdown_zh"]
    with closing(sqlite3.connect(local_db)) as db:
        original=db.execute("select document from transfer_versions where confirmed=1").fetchone()[0]
        assert json.loads(original)==v
        assert db.execute("select zh_md from transfer_exports").fetchone()[0]==sha256_json(v["markdown_zh"])
    assert c.post("transfer",dict(ctx,operation="export",expected=v["digest"]))[0]==403


def test_switch_during_format_repair(local_db, server):
    async def scenario():
        run = uuid4().hex
        server.faults = ["bad", (.55, "ok")]
        active = asyncio.create_task(consume("5587611", **{"x-review-run":run}))
        for _ in range(150):
            if len(server.hits) == 2:
                break
            await asyncio.sleep(.01)
        assert len(server.hits) == 2
        before = counts(local_db)
        assert streaming.cancel("5587611", run)["reason"] == "CASE_SWITCH_CANCELLED"
        assert (await active)[-1].reason == "CASE_SWITCH_CANCELLED"
        await asyncio.sleep(.65)
        assert counts(local_db) == before == [0]*8
        assert len(server.hits) == 2 and server.hits[0]["payload_hash"] == server.hits[1]["payload_hash"]
        assert not streaming.stored(local_db, run, "5587611")
        print("REPAIR_CANCEL", run, server.hits, counts(local_db))
    asyncio.run(scenario())


def test_no_image_derivative():
    original = Snapshots().initial("CN-02")
    data = original.model_dump(mode="json")
    data["attachment_refs"] = []
    data["input_fingerprint"] = input_fingerprint(data)
    review = ReviewInput.model_validate(data)
    assert review.input_fingerprint != original.input_fingerprint
    result = t05.assess(review, manual_text(review), audit={})
    assert result.reason == "NO_ATTACHMENT" and result.output is None
    assert Snapshots().initial("CN-02") == original
    print("NO_IMAGE_DERIVATIVE", original.input_fingerprint, review.input_fingerprint, result.reason)
