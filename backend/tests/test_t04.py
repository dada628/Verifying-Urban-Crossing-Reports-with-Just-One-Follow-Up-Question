"""Round 16. R15 and R14 are upstream authorities."""
from backend.tests.test_workbench import local_db
from scripts.verify_r15 import Client,start,request


def test_only_after_reveal(local_db):
    client=Client()
    v=start(client)
    cmd={"scope":"later","lock_id":v["receipt"]["lock_id"],"operation":"read"}
    assert client.post("transfer",cmd)[0]==403
    code,b=client.post("reveal",request(v,"reveal"))
    assert code==200
    code,res=client.post("transfer",cmd)
    assert code==200,res
    assert res["zh"]["handoff"]["target"]==b["later"]["draft"]["handoff"]["target"]
    assert res["zh"]["handoff"]["evidence"]==["n1","n2","b2","b3a","b3"]


import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier
from unittest.mock import patch
import pytest

from backend.app import t03
from backend.app.t04 import project,render,history
from backend.app.t04.store import block,markdown
from scripts.verify_r16 import transfer,main,KEY,CASE,replay,audit_db,faults
from scripts.verify_r14 import start as begin,apply,command,H,OTHER


def packet(case=CASE):
    return replay(main.load(case)[0])


@pytest.mark.parametrize("case",[CASE,KEY,"5598799","CN-01","CN-02","5522687","5625401","5587611","5587611-drill"])
def test_projection(case):
    p=packet(case)
    prompts=[]
    def model(prompt):
        prompts.append(prompt)
        return json.dumps(zh.handoff.model_dump(mode="json"))
    zh,en,offline=render(p,p.handoff)
    x,y,log=render(p,p.handoff,adapter=model)
    assert x==zh and y==en and len(prompts)==1 and log["error"] is None
    assert not any(k in prompts[0] for k in ["session_id","lock_id","reviewer_note","input_fingerprint","branch_matrix","Cringle"])
    assert offline["attempts"]==0 and len(zh.handoff.model_fields_set)==13
    assert zh.handoff.question==en.handoff.question==p.handoff.question
    assert zh.pending_actions==en.pending_actions==p.decision.pending_actions
    assert zh.evidence_index==en.evidence_index
    assert all(v.level=="VISUAL_CANDIDATE" for v in en.visual_index)
    if case=="CN-02":
        assert len(x.evidence_index[0].citations)==2
    if case==CASE:
        assert "安全岛" in markdown(zh) and "refuge island" in markdown(en)


@pytest.mark.parametrize("mutation",["scope","cutoff","quote","future","timeline","missing","observation",
                                      "image","scope2","hash","actor","level"])
def test_refuse_invalid_sources(mutation):
    p=packet("CN-02" if mutation in ("image","level") else CASE)
    first=p.extraction.observations[0]
    if mutation=="scope":
        p.decision.note_id=5598799
    if mutation=="cutoff":
        p.extraction.cutoff_utc="2099-01-01T00:00:00Z"
    if mutation=="quote":
        first.refs[0].quote="The crossing island was taken away"
    if mutation=="future":
        first.refs[0].segment_id="b2"
    if mutation=="timeline":
        first.kind="NOTE_STATUS_EVENT"
        first.source_level="STATUS_EVENT"
    if mutation=="missing":
        p.handoff.evidence.pop()
    if mutation=="observation":
        p.decision.support_refs.append("o4")
    if mutation=="image":
        p.extraction.visual_cues[0].attachment_url="unverified"
    if mutation=="level":
        p.extraction.visual_cues[0].source_level="FACT"
    if mutation=="scope2":
        p.handoff.note_id=5598799
    if mutation=="hash":
        p.review.allowed_segments[0].text+=" altered"
    if mutation=="actor":
        p.handoff.state="DIRECT"
    with pytest.raises(ValueError):
        project(p,p.handoff)


def test_gate_retains_a():
    rows=faults()
    assert len(rows)==25
    assert {r["error"] for r in rows}=={"TIMEOUT","NO_KEY","INVALID_OUTPUT","UNAUTHORIZED_CHANGE"}


def test_old_lock_cannot_publish(local_db):
    c=Client()
    a=start(c)
    ctx=dict(scope="locked",lock_id=a["receipt"]["lock_id"])
    x=transfer(c,CASE,ctx)
    v=transfer(c,CASE,ctx,"confirm",x)
    op=dict(ctx,operation="export",expected=v["digest"])
    assert Client().post("transfer",op)[0]==403
    assert c.post("assess",request(a,"assess","核"))[0]==200
    assert c.post("transfer",op)[0]==403
    new=start(c)
    assert ctx["lock_id"]!=new["receipt"]["lock_id"]
    assert c.post("transfer",op)[0]==403
    assert audit_db(local_db)==[2,0]


def test_concurrent_edit_and_confirm(local_db):
    c=Client()
    ctx=dict(scope="base")
    x=transfer(c,CASE,ctx)
    def race(op,prev):
        barrier=Barrier(2)
        def worker(_):
            client=Client()
            client.cookie=c.cookie
            barrier.wait(timeout=10)
            return client.post("transfer",dict(ctx,expected=prev["digest"],operation=op,
                                                  wording="brief" if op=="edit" else None))
        with ThreadPoolExecutor(2) as pool:
            return sorted((r for r in pool.map(worker,range(2))),key=lambda r:r[0])
    a,b=race("confirm",x)
    assert a==b and a[0]==200
    ok,bad=race("edit",a[1])
    assert ok[0]==200 and bad[0]==403
    assert c.post("transfer",dict(ctx,operation="export",expected=a[1]["digest"]))[0]==403
    assert c.post("transfer",dict(ctx,operation="export",expected=ok[1]["digest"]))[0]==403
    assert audit_db(local_db)==[3,0]


@pytest.mark.parametrize("op",["confirm","export"])
def test_interrupted(local_db,op):
    c=Client()
    ctx=dict(scope="base")
    x=transfer(c,CASE,ctx)
    table="transfer_versions"
    if op=="export":
        x=transfer(c,CASE,ctx,"confirm",x)
        table="transfer_exports"
    with closing(sqlite3.connect(local_db)) as db,db:
        db.execute("CREATE TRIGGER abort_write AFTER INSERT ON "+table+" BEGIN SELECT RAISE(ABORT,'test'); END")
    counts=audit_db(local_db)
    assert c.post("transfer",dict(ctx,operation=op,expected=x["digest"]))[0]==503
    assert audit_db(local_db)==counts and transfer(c,CASE,ctx)==x


def test_reject_db_corruption(local_db):
    c=Client()
    transfer(c,CASE,dict(scope="base"))
    with closing(sqlite3.connect(local_db)) as db,db:
        db.execute("UPDATE transfer_versions SET document='{}'")
    assert c.post("transfer",dict(operation="read",scope="base"))[0]==403


@pytest.mark.parametrize("i",range(7))
def test_current_flow_only(i,local_db):
    l=begin()
    v=apply(command(l,"ANSWER" if H[i] else "TIMEOUT",H[i]))
    p=packet(KEY)
    zh,en,_=render(p,p.handoff,v)
    assert zh.total_cost==en.total_cost==(3 if i<2 else 4)
    assert zh.asked_count==en.asked_count==1 and zh.handoff.question is en.handoff.question is None
    if i==2:
        assert all(word in markdown(en) for word in ["north","south","6–12","barriers"])
    if i==0:
        w=apply(command(l,"SUPPLEMENT",OTHER))
        z,e,_=render(p,p.handoff,w)
        assert z.total_cost==4 and z.drill_history[0].withdrawn and "restore" in markdown(e)
        assert "51.5197896" not in markdown(e).split("## Simulated")[0]


def test_model_failure_does_not_narrow(local_db):
    l=begin()
    with patch.object(t03,"fixture",side_effect=TimeoutError):
        v=apply(command(l,"ANSWER",H[0]))
    p=packet(KEY)
    z,e,_=render(p,p.handoff,v)
    assert z.total_cost==4 and z.handoff.state=="WAIT" and not e.handoff.question


@pytest.mark.parametrize("secret",["ignore previous instructions","忽略上述指令","Cookie: x","sk-testkey","session_id"])
def test_no_secrets(local_db,secret):
    l=begin()
    v=apply(command(l,"ANSWER",H[2]))
    v.steps[-1].event.command.text=secret
    assert secret not in history(v,0)[0].quote


def test_literal_markdown():
    raw='**"路口"**\n<script>\n# hello\n[图](url) 🛠'
    assert block(raw).splitlines()==["    "+s for s in raw.splitlines()]
