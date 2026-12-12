"""The runtime disclosure receipt is independent of historical offline fixtures."""
from backend.tests.test_workbench import local_db


def test_no_receipt_no_bytes(local_db):
    from scripts.verify_r15 import Client
    code,data=Client().post("reveal",{})
    assert code==403 and set(data)=={"detail"}


from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier
import json
import sqlite3
import pytest
from unittest.mock import patch
from scripts.verify_r15 import Client,CASE,start,request,database
from backend.app import disclosure
from backend.app.snapshots import ROOT,Snapshots
from backend.app.validator import text_input,Rejected


@pytest.fixture
def locked(local_db):
    c=Client()
    return c,start(c)


@pytest.mark.parametrize("field",["session_id","lock_id","note_id","object_refs","revision","rule_version",
    "prompt_version","cutoff_utc","input_fingerprint","draft_fingerprint","record_hash","source_tag","run_id","locked_utc"])
def test_receipt_is_bound_before_access(locked,field):
    c,v=locked
    q=request(v,"reveal")
    value=q["receipt"][field]
    q["receipt"][field]=("sha256:"+"0"*64 if str(value).startswith("sha256:") else
        "2026-01-01T00:00:00Z" if field.endswith("_utc") else
        ["node/2"] if isinstance(value,list) else value+1 if type(value)==int else "stale")
    with patch.object(disclosure.history,"extend",side_effect=AssertionError):
        status,data=c.post("reveal",q)
    assert status==403 and set(data)=={"detail"}
    assert database()["disclosures"]["count"]==0
    assert c.post("assess",{})[1]==v


@pytest.mark.parametrize("field",["target","unknowns","next_actions","evidence","reason_codes","state",
                                  "assignee_role","completion_checks","reopen_when","visual_evidence"])
def test_readonly_fields(locked,field):
    c,v=locked
    q=request(v,"reveal")
    h=q["draft"]["handoff"]
    h[field]=["b2"] if type(h[field])==list else "DIRECT"
    assert c.post("reveal",q)[0]==403
    assert c.post("assess",{})[1]==v


@pytest.mark.parametrize("note",["核"," ","。","x\n","核　"])
def test_whole_draft_including_whitespace(locked,note):
    c,v=locked
    q=request(v,"reveal")
    status,r=c.post("assess",request(v,"assess",note))
    assert status==200 and not r["receipt"] and v["current"]["draft_fingerprint"]!=r["current"]["draft_fingerprint"]
    assert c.post("reveal",q)[0]==403
    new=c.post("lock",request(r))[1]
    assert c.post("reveal",q)[0]==403 and c.post("reveal",request(new,"reveal"))[0]==200


@pytest.mark.parametrize("case",[CASE,"5522687","5587611","5625401","5598799","CN-01","CN-02"])
def test_independent_frozen_assessment(local_db,case):
    c=Client()
    v=start(c,case)
    assert str(v["receipt"]["note_id"])==case
    if case!=CASE:
        assert c.post("reveal",request(v,"reveal"),case)[0]==403


@pytest.mark.parametrize("op1,op2",[("lock","lock"),("assess","assess"),("reveal","reveal"),("assess","reveal")])
def test_concurrency(local_db,op1,op2):
    c=Client()
    v=c.post("assess",{})[1] if op1=="lock" else start(c)
    barrier=Barrier(2)
    def attempt(pair):
        op,note=pair
        other=Client()
        other.cookie=c.cookie
        barrier.wait(timeout=8)
        return other.post(op,request(v,op,note))
    with ThreadPoolExecutor(2) as pool:
        responses=list(pool.map(attempt,[(op1,"一"),(op2,"二")]))
    codes=sorted(x[0] for x in responses)
    totals={k:v["count"] for k,v in database().items()}
    print(op1,op2,codes,totals)
    if op1=="assess":
        assert totals["assessment_versions"]==2 and c.post("reveal",request(v,"reveal"))[0]==403
        if op2=="assess":
            assert codes==[200,403]
        else:
            assert codes in ([200,403],[200,200])
            assert totals["disclosures"]==int(codes==[200,200])
    else:
        assert responses[0]==responses[1] and codes==[200,200]
        assert totals["assessment_locks"]==1 and totals["disclosures"]==int(op1=="reveal")


@pytest.mark.parametrize("segment",["b2","b3a","b3"])
def test_g3_no_contamination(locked,segment):
    c,v=locked
    bad=json.loads((ROOT/"fixtures/t01/4927158-A.json").read_bytes())["output"]
    b=json.loads((ROOT/"fixtures/t01/4927158-B.json").read_bytes())["output"]
    obs=next(x for x in b["observations"] if any(r["segment_id"]==segment for r in x["refs"]))
    bad["observations"].append(dict(obs,id="o4",refs=[r for r in obs["refs"] if r["segment_id"]==segment]))
    with pytest.raises(Rejected) as err:
        text_input(Snapshots().initial(4927158),json.dumps(bad))
    assert err.value.code=="SEGMENT_NOT_VISIBLE_AT_CUTOFF"
    assert c.post("assess",{})[1]==v


@pytest.mark.parametrize("sql",[
    "UPDATE assessment_versions SET digest='forged'",
    "UPDATE assessment_versions SET document='{}'",
    "UPDATE assessment_locks SET digest='forged'",
    "UPDATE assessment_locks SET receipt='{}'",
    "UPDATE disclosures SET document='{}'",
    "UPDATE disclosures SET digest='forged'"])
def test_cannot_reuse_corrupt_history(locked,local_db,sql):
    c,v=locked
    q=request(v,"reveal")
    assert c.post("reveal",q)[0]==200
    with closing(sqlite3.connect(local_db)) as db,db:
        db.execute(sql)
    assert c.post("reveal",q)[0]==403


def test_history_is_never_prefetched(local_db):
    from pathlib import Path
    from backend import main
    from fastapi import Response
    old=Path.open
    def tracked(path,*args,**kwargs):
        assert not (path.name=="4927158-B.json" or path.as_posix().endswith("dev_benchmarks/4927158.json"))
        return old(path,*args,**kwargs)
    with patch.object(Path,"open",tracked):
        main.snapshot(CASE,Response())
        main.handoff(CASE,Response())
        c=Client()
        v=start(c)
        q=request(v,"reveal")
        q["receipt"]["lock_id"]="lock-4927158-A"
        assert c.post("reveal",q)[0]==403
        assert Client().post("reveal",request(v,"reveal"))[0]==403


def test_late_failure(locked,local_db):
    c,v=locked
    with closing(sqlite3.connect(local_db)) as db:
        db.execute("""CREATE TRIGGER fail_ok BEFORE INSERT ON disclosure_audit WHEN NEW.outcome='OK'
                    BEGIN SELECT RAISE(ABORT,'test'); END""")
    assert c.post("reveal",request(v,"reveal"))[0]==503
    assert not database()["disclosures"]["count"]
    with closing(sqlite3.connect(local_db)) as db:
        assert db.execute("SELECT outcome FROM disclosure_audit ORDER BY id DESC LIMIT 1").fetchone()==("STORAGE_ERROR",)


def test_rehashed_revision_requires_original_journal(local_db):
    c=Client()
    v=c.post("assess",{})[1]
    # Simulate a corrupt storage import which recomputed the document hash, not a legitimate edit.
    with closing(sqlite3.connect(local_db)) as db,db:
        a=v["current"]
        a["draft"]["reviewer_note"]="未登记的修改"
        a["draft_fingerprint"]=disclosure.digest(a["draft"])
        db.execute("UPDATE assessment_versions SET document=?,digest=?",
                   (json.dumps(a),disclosure.digest(a)))
    assert c.post("lock",request(v))[0]==403


def test_noop_id_cannot_be_repurposed(locked):
    c,v=locked
    q=request(v,"assess","")
    assert c.post("assess",q)[1]==v
    assert c.post("assess",dict(q,reviewer_note="变"))[0]==403
