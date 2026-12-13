"""M5 export integrity. All tests use isolated histories and local requests."""
import asyncio
import json
import sqlite3
from contextlib import closing

import pytest
from backend.tests.test_workbench import local_db
from backend.tests.test_stream import consume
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
