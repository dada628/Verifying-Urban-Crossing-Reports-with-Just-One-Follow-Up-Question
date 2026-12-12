"""ASGI acceptance with a fresh database, no external transport."""
import asyncio
from contextlib import closing
from copy import deepcopy
from pathlib import Path
import json
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import main
from backend.app import disclosure
from backend.app.schemas import sha256_json
from scripts.verify_r08 import save
from scripts.verify_r03 import offline

CASE="4927158"
OTHER="5522687"


class Client:
    def __init__(self,loop=None):
        self.cookie=""
        self.loop=loop

    def post(self,op,body,case=CASE):
        async def call():
            messages=[]
            path=f"/api/cases/{case}/{op}"
            headers=[(b"content-type",b"application/json"),(b"cookie",self.cookie.encode())]
            async def receive():
                return {"type":"http.request","body":json.dumps(body).encode()}
            async def send(message):
                messages.append(message)
            await main.app(dict(type="http",path=path,method="POST",headers=headers,
                                scheme="http",http_version="1.1",query_string=b""),receive,send)
            first=messages[0]
            for name,value in first["headers"]:
                if name==b"set-cookie":
                    assert b"httponly" in value.lower() and b"samesite=strict" in value.lower()
                    self.cookie=value.decode().split(";")[0]
            assert b"no-store" in dict(first["headers"])[b"cache-control"]
            return first["status"],json.loads(messages[-1]["body"])
        return self.loop.run_until_complete(call()) if self.loop else asyncio.run(call())


def request(view,op="lock",note=""):
    a=view["current"]
    body=dict(event_id=uuid4().hex,expected_revision=a["revision"],
              input_fingerprint=a["packet"]["review"]["input_fingerprint"])
    if op=="assess":
        body.update(reviewer_note=note)
    else:
        body.update(draft=deepcopy(a["draft"]))
    if op=="reveal":
        body.update(receipt=deepcopy(view["receipt"]))
    return body


def start(client,case=CASE):
    code,a=client.post("assess",{},case)
    assert code==200,a
    code,r=client.post("lock",request(a),case)
    assert code==200,r
    return r


TABLES=("assessment_versions","assessment_locks","disclosures","disclosure_audit")


def database():
    with closing(sqlite3.connect(main.DATABASE)) as db:
        return {name:dict(count=len(rows),digest=sha256_json(rows)) for name in TABLES
                for rows in [db.execute(f"SELECT * FROM {name} ORDER BY rowid").fetchall()]}


def trigger(table,enable):
    assert table in TABLES
    with closing(sqlite3.connect(main.DATABASE)) as db:
        db.execute(f"""CREATE TRIGGER stop_test BEFORE INSERT ON {table}
            BEGIN SELECT RAISE(ABORT,'test rollback'); END""" if enable else "DROP TRIGGER stop_test")


def run(out,loop):
    out.mkdir(parents=True,exist_ok=True)
    rows=[]
    c=Client(loop)
    other=Client(loop)
    def attempt(key,op,body,status=200,reason="OK",client=c,case=CASE):
        before=database()
        code,data=client.post(op,body,case)
        after=database()
        raw=json.dumps(data,ensure_ascii=False)
        checks={"status":code==status,"reason":data.get("detail","OK")==reason,
                "no_early_history":op=="reveal" and code==200 or all(
                    t not in raw for t in ("Cringle Street","temporary pedestrian paths","东北侧","eventually become"))}
        with closing(sqlite3.connect(main.DATABASE)) as db:
            audit=db.execute("SELECT session_id,event_id,outcome,request_hash FROM disclosure_audit ORDER BY id DESC LIMIT 1").fetchone()
        appended=before["disclosure_audit"]!=after["disclosure_audit"]
        if appended:
            checks["journal"]=audit[2]==reason and audit[3]==sha256_json(body)
        if status!=200:
            checks.update(only_code=set(data)=={"detail"},denial_logged=appended,
                          unchanged=all(before[t]==after[t] for t in TABLES[:-1]))
        if "retry" in key:
            checks["no_write"]=before==after
        diff=[k for k,v in checks.items() if not v]
        rows.append(dict(id=key,case=case,operation=op,source="OSM_BENCHMARK / controlled ASGI",request=body,
          session="first" if client is c else "second",expected=[status,reason],actual=[code,data.get("detail","OK")],
          response_hash=sha256_json(data),refusal=data if code!=200 else None,checks=checks,differences=diff,
          audit=audit if appended else None,before=before,after=after))
        save(out,"cases",rows)
        print("FAIL" if diff else "PASS",key,code,data.get("detail","OK"),diff,flush=True)
        assert not diff,(diff,data.get("detail"))
        return data

    with patch.object(disclosure.history,"extend",side_effect=AssertionError("premature access")):
        attempt("01-clean","reveal",{},403,"SESSION_OR_CASE_REQUIRED")
        a=attempt("02-first","assess",{})
        save(out,"first",a)
        attempt("03-before-lock","reveal",{},403,"LOCK_REQUIRED")
        lock=request(a)
        trigger("assessment_locks",True)
        try:
            attempt("04-lock-abort","lock",lock,503,"STORAGE_ERROR")
        finally:
            trigger("assessment_locks",False)
        locked=attempt("05-lock","lock",lock)
        save(out,"first-receipt",locked["receipt"])
        assert attempt("06-lock-retry","lock",lock)==locked
        edit=request(locked,"assess","核")
        attempt("07-id-conflict","assess",dict(edit,event_id=lock["event_id"]),403,"EVENT_ID_CONFLICT")
        changed=attempt("08-one-char","assess",edit)
        assert changed["receipt"] is None and changed["current"]["revision"]==2
        assert attempt("09-edit-retry","assess",edit)==changed
        attempt("10-changed","reveal",request(locked,"reveal"),403,"LOCK_REQUIRED")
        r=attempt("11-relock","lock",request(changed))
        other_case=attempt("12-another","assess",{},case=OTHER)
        foreign=attempt("13-foreign-lock","lock",request(other_case),case=OTHER)
        for field,value,reason in [
            ("lock_id",foreign["receipt"]["lock_id"],"RECEIPT_MISMATCH"),
            ("note_id",int(OTHER),"OBJECT_MISMATCH"),("object_refs",["node/1"],"OBJECT_MISMATCH"),
            ("rule_version","stale","VERSION_DRIFT"),("prompt_version","stale","VERSION_DRIFT"),
            ("cutoff_utc","2026-09-23T09:34:45Z","RECEIPT_MISMATCH"),
            ("draft_fingerprint","sha256:"+"0"*64,"RECEIPT_MISMATCH"),
            ("input_fingerprint","sha256:"+"1"*64,"RECEIPT_MISMATCH")]:
            q=request(r,"reveal")
            q["receipt"][field]=value
            attempt("14-"+field,"reveal",q,403,reason)
        with patch.object(disclosure.action_costs,"VERSION","changed"):
            attempt("15-runtime-rule","reveal",request(r,"reveal"),403,"VERSION_DRIFT")
        with patch.object(disclosure.t01,"VERSION","changed"):
            attempt("16-runtime-prompt","reveal",request(r,"reveal"),403,"VERSION_DRIFT")
        separate=attempt("17-session","assess",{},client=other)
        attempt("18-second-lock","lock",request(separate),client=other)
        attempt("19-cross-session","reveal",request(r,"reveal"),403,"SESSION_MISMATCH",client=other)
        for key in ("evidence","next_actions","unknowns"):
            q=request(r,"reveal")
            if key=="evidence":
                q["draft"]["handoff"][key].append("b2")
            else:
                q["draft"]["handoff"][key].pop()
            attempt("20-"+key,"reveal",q,403,"DRAFT_MISMATCH")
        attempt("21-stale","reveal",request(locked,"reveal"),403,"RECEIPT_MISMATCH")
    q=request(r,"reveal")
    trigger("disclosures",True)
    try:
        attempt("22-abort","reveal",q,503,"STORAGE_ERROR")
    finally:
        trigger("disclosures",False)
    result=attempt("23-recovered","reveal",q)
    save(out,"reveal",result)
    assert result["original"]==r["current"]
    assert attempt("24-reveal-retry","reveal",q)==result
    assert attempt("25-reread","assess",{})==r
    for tag,key in (("A","original"),("B","later")):
        save(out,tag,result[key]["packet"]["review"])
        save(out,"draft-"+tag,result[key]["draft"])
    save(out,"diff",result["diff"])
    save(out,"assessment-lock-receipt",result["receipt"])
    save(out,"database",database())
    with closing(sqlite3.connect(main.DATABASE)) as db:
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        assert db.execute("SELECT count(*) FROM disclosures").fetchone()==(1,)
        original=db.execute("SELECT document FROM assessment_versions WHERE session_id=? AND note=? AND revision=1",
                          (r["receipt"]["session_id"],CASE)).fetchone()
        assert json.loads(original[0])==a["current"]
    restarted=subprocess.check_output([sys.executable,"-X","utf8",__file__,"--read",str(main.DATABASE)])
    assert json.loads(restarted)==[result["digest"]]
    print("PASS restart, immutable v1, no pre-authorization archive read",len(rows),"cases",
          sum(len(row["checks"]) for row in rows),"checks")


def rebuild():
    with closing(sqlite3.connect(main.DATABASE.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        store=disclosure.Snapshots()
        rows=db.execute("SELECT document,digest FROM disclosures").fetchall()
        keys=[]
        for doc,fp in rows:
            v=disclosure.RevealResult.model_validate_json(doc)
            r=v.receipt
            assert fp==sha256_json(v)
            s=store.initial(r.note_id)
            disclosure.validate(v.original,s)
            assert disclosure.receipt(v.original,r.session_id,r.lock_id,r.locked_utc)==r
            assert db.execute("SELECT digest FROM assessment_versions WHERE session_id=? AND note=? AND revision=?",
                   (r.session_id,str(r.note_id),r.revision)).fetchone()==(r.record_hash,)
            assert db.execute("SELECT digest FROM assessment_locks WHERE lock_id=?",(r.lock_id,)).fetchone()==(sha256_json(r),)
            assert disclosure.disclose(db,store,v.original,r)==v
            keys.append(v.digest)
        print(json.dumps(keys))


if __name__=="__main__":
    from argparse import ArgumentParser
    if not __debug__:
        raise ValueError("Assertions required")
    parser=ArgumentParser()
    parser.add_argument("--out",type=Path,default=Path("artifacts/r15"))
    parser.add_argument("--read",type=Path)
    args=parser.parse_args()
    if args.read:
        sys.addaudithook(offline)
        main.DATABASE=args.read
        rebuild()
    else:
        with TemporaryDirectory() as temp,asyncio.Runner() as runner:
            main.DATABASE=Path(temp)/"isolated.db"
            loop=runner.get_loop()
            sys.addaudithook(offline)
            async def initialize():
                async with main.lifespan(main.app):
                    pass
            runner.run(initialize())
            with patch.object(disclosure,"replay",wraps=disclosure.replay) as counter:
                run(args.out,loop)
                print("PASS offline pipeline invocations",counter.call_count,"network=sent=0")
        subprocess.run([sys.executable,"-X","utf8",str(Path(__file__).with_name("check_r15.py")),str(args.out)],check=True)
