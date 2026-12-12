"""Seven offline regressions, with an isolated SQLite file and real endpoint handlers."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi import HTTPException,Response
from backend import main
from backend.app import t03
from backend.app.schemas import Handoff,LockReceipt,sha256_json
from backend.app.snapshots import ROOT,Snapshots
from backend.app.workflow import command
from scripts.verify_r03 import offline
from scripts.verify_r08 import capture,save
from scripts.verify_r13 import KEY,KINDS,audit

H=json.loads((ROOT/"fixtures/t03/samples.json").read_bytes())
FULL=["L0","LN","T","R"]
LEFT=["L0","T","R"]
OTHER="现场确认是相邻另一处设施"
EAST="2026年12月10日，同一路口标注点以东30米内各侧人行道均已检查，无遮挡，没有找到同一处过街点。"
CN="CN-01"


def tables():
    with closing(sqlite3.connect(main.DATABASE)) as db:
        return {name:dict(count=len(rows),digest=sha256_json(rows))
                for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")
                for rows in [db.execute('SELECT * FROM "' + name + '" ORDER BY rowid').fetchall()]}


def read(case,uid):
    return main.workflow_history(case,uid,Response())


def apply(req,case=KEY):
    return main.workflow(case,req,Response())


def rejected(req,case=KEY):
    try:
        apply(req,case)
    except HTTPException as exc:
        return exc.detail
    return "ACCEPTED"


def start(case=KEY):
    parent=main.handoff(case,Response())
    lock=main.reply_lock(case,main.LockRequest(input_fingerprint=parent.input_fingerprint,
                         draft_fingerprint=parent.draft_fingerprint),Response())
    apply(command(lock,"LOCK"),case)
    apply(command(lock,"SIMULATE_SEND"),case)
    return lock


def parallel(a,b):
    barrier=Barrier(2)
    def attempt(req):
        barrier.wait(timeout=10)
        return rejected(req)
    with ThreadPoolExecutor(2) as pool:
        return list(pool.map(attempt,(a,b)))


def interrupt(enable):
    with closing(sqlite3.connect(main.DATABASE)) as db:
        db.execute("""CREATE TRIGGER interrupt BEFORE INSERT ON workflow_drafts
                    BEGIN SELECT RAISE(ABORT,'late draft failure'); END""" if enable else "DROP TRIGGER interrupt")


def replay_database():
    with closing(sqlite3.connect(main.DATABASE)) as db:
        rows=db.execute("SELECT workflow_id,state_json FROM workflow_states ORDER BY workflow_id").fetchall()
    return {wid:read(CN if json.loads(raw)["source_tag"]=="DOMAIN_EXTENSION_DEMO" else KEY,wid).digest
            for wid,raw in rows}


def run(out):
    out.mkdir(exist_ok=True,parents=True)
    with closing(sqlite3.connect(main.DATABASE)) as db:
        for migration in sorted(main.SQL.parent.glob("*.sql")):
            db.executescript(migration.read_text("utf8"))
    checks=[]
    traces={}
    def check(key,actual,expected,**data):
        diff={k:[v,actual.get(k)] for k,v in expected.items() if actual.get(k)!=v}
        checks.append(dict(id=key,actual=actual,expected=expected,differences=diff,**data))
        save(out,"summary",checks)
        print("FAIL" if diff else "PASS",key,actual,"diff",diff)
        assert not diff,(key,diff)
    def record(key,v,kind):
        traces[v.initial.workflow_id]=v.digest
        save(out,key,v.model_dump(mode="json"))
        t=v.steps[-1]
        s=t.state
        strong=kind in ("LOCATED","BOUNDED_NEGATIVE")
        withdraw=key=="2-withdrawn"
        n=4 if withdraw else 3
        old=v.steps[2].event.reply.result.reply_id
        actual=dict(versions=[x.state.version for x in v.steps],kind=s.reason,phase=s.phase,
            actions=s.pending_actions,cost=s.total_cost,gain=t.gain,question=s.question_id,
            budget=[x.state.asked_count for x in v.steps],restored=t.restored_action_ids,
            priority=s.priority_id,withdrawn=s.withdrawn_action_ids,removed=t.discharged_action_ids,
            replay=read(CN if s.note_id==CN else KEY,s.workflow_id)==v)
        expected=dict(versions=list(range(1,n+1)),kind=kind,phase="PRIORITIZED" if strong else "WAIT",
            actions=LEFT if strong else FULL,cost=3 if strong else 4,gain=1 if strong else -1 if withdraw else 0,
            question=None,budget=[0]+[1]*(n-1),restored=["LN"] if withdraw else [],
            priority="priority-"+old if strong else None,withdrawn=["priority-"+old] if withdraw else [],
            removed=["LN"] if strong else [],replay=True)
        check(key,actual,expected,trace=key+".json",source=s.source_tag,workflow=s.workflow_id,
              input_fingerprint=s.input_fingerprint,history=s.history,evidence=s.evidence_refs,replies=s.reply_ids)
    def answer(key,case,text,kind):
        c=command(start(case),"ANSWER" if text else "TIMEOUT",text)
        v=apply(c,case)
        record(key,v,kind)
        return v,c

    progress,c=answer("1-progress",KEY,H[0],KINDS[0])
    lock=c.lock
    answer("1-covered",KEY,H[1],KINDS[1])
    answer("1-east",CN,EAST,KINDS[1])
    supplement=command(lock,"SUPPLEMENT",OTHER)
    final=apply(supplement)
    record("2-withdrawn",final,"WRONG_OBJECT")
    before=tables()
    actual=dict(prefix=apply(c)==progress,current=apply(supplement)==final,
                conflict=rejected(c.model_copy(update=dict(text=H[1]))),
                snapshots=tables()==before)
    check("3-idempotence",actual,dict(prefix=True,current=True,conflict="EVENT_ID_CONFLICT",snapshots=True),
          before=before,after=tables(),trace="2-withdrawn.json")
    pair=start()
    a,b=[command(pair,"ANSWER",text) for text in (H[0],H[1])]
    replies=parallel(a,b)
    check("4-race",dict(responses=sorted(replies)),dict(responses=["ACCEPTED","VERSION_CONFLICT"]),
          requests=[r.model_dump(mode="json") for r in (a,b)],responses=replies)
    record("4-committed",read(KEY,pair.lock_id),KINDS[replies.index("ACCEPTED")])
    attempt=command(start(),"ANSWER",H[0])
    before=tables()
    assert set(before)==set(("audit_events review_runs lock_receipts t01_runs t05_runs evidence_runs "
        "action_runs t02_runs ranking_runs reply_locks reply_inputs t03_runs workflow_states "
        "workflow_events workflow_drafts").split())
    interrupt(True)
    try:
        error=rejected(attempt)
    finally:
        interrupt(False)
    check("4-rollback",dict(error=error,same=tables()==before,count=len(before)),
          dict(error="AUDIT_UNAVAILABLE",same=True,count=15),before=before,after=tables(),trace="4-retry.json")
    record("4-retry",apply(attempt),"LOCATED")
    bad=command(start(),"ANSWER",H[0])
    l=bad.lock
    for name,changes,error in [
        ("object",dict(object_refs=["different"]),"OBJECT_MISMATCH"),
        ("workflow",dict(workflow_id=lock.lock_id),"WORKFLOW_MISMATCH"),
        ("version",dict(expected_version=1),"VERSION_CONFLICT"),
        ("order",dict(occurred_at_utc=l.cutoff_utc),"EVENT_ORDER"),
        ("future",dict(visible_at_utc=l.timeout_at),"EVENT_NOT_VISIBLE"),
        ("cutoff",dict(lock=l.model_copy(update=dict(cutoff_utc=l.locked_at))),"CUTOFF_MISMATCH"),
        ("question",dict(lock=l.model_copy(update=dict(question=l.question.model_copy(update=dict(zh="换问句？"))))),"QUESTION_MISMATCH"),
        ("note",dict(lock=l.model_copy(update=dict(note_id=5587611))),"WORKFLOW_MISMATCH"),
        ("hash",dict(lock=l.model_copy(update=dict(input_fingerprint="sha256:"+"0"*64))),"WORKFLOW_MISMATCH"),
    ]:
        before=tables()
        request=bad.model_copy(update=changes)
        result=rejected(request)
        check("5-"+name,dict(error=result,unchanged=tables()==before),dict(error=error,unchanged=True),
              invalid=request.model_dump(mode="json"),baseline="5-original.json")
    record("5-original",apply(bad),"LOCATED")

    for case in (KEY,CN):
        for text,kind in list(zip(H[2:],KINDS[2:]))+[
                ("我再确认一下","UNKNOWN"),("首报有误，同一时间原点仍有同一处过街点。","CONFLICT")]:
            if case==CN and text:
                text=text.replace("2026 年 10 月 24 日","2026年12月10日").replace("南侧","东侧")
            answer(f"6-{case}-{kind}",case,text,kind)
    with patch.object(t03,"fixture",side_effect=TimeoutError) as failed:
        answer("6-fault",KEY,H[0],"UNKNOWN")
        failed.assert_called_once()
    before=tables()
    store=Snapshots()
    def inspect(review):
        run=capture(review)
        a=run["audit"]
        return dict(packet=run["packet"],proof=a["proof"],cost=a["plan"]["total_cost"],
                    calls=[a["t02"]["fixture_calls"],a["t02"]["network_calls"]])
    high=inspect(store.initial(5587611))
    d=high["packet"]["decision"]
    check("6-high",dict(actions=d["pending_actions"],cost=high["cost"],reason=d["reason_codes"],
          calls=high["calls"],state=d["state"]),dict(actions=FULL,cost=4,reason=["HIGH_OBSTRUCTION_RISK"],
          calls=[0,0],state="WAIT"),snapshot=high)
    data=ROOT/"backend/tests/data"
    def later():
        return inspect(store.after_lock(LockReceipt.model_validate_json((data/"lock.json").read_bytes()),
                       Handoff.model_validate_json((data/"t04.json").read_bytes())))
    first=inspect(store.initial(4927158))
    second=later()
    again=inspect(store.initial(4927158))
    check("7-readonly",dict(A=first==again,B=second==later(),distinct=first!=second,
        history=tables()==before,states=[x["packet"]["decision"]["state"] for x in (first,second,again)]),
        dict(A=True,B=True,distinct=True,history=True,states=["WAIT"]*3),first=first,second=second,again=again)
    restart=subprocess.check_output([sys.executable,"-X","utf8",__file__,"--replay",str(main.DATABASE)])
    rebuilt=json.loads(restart)
    check("restart",dict(equal=rebuilt==traces,unchanged=tables()==before),dict(equal=True,unchanged=True),
          original=traces,reconstructed=rebuilt)
    with closing(sqlite3.connect(main.DATABASE)) as db:
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        assert audit(db)==db.execute("SELECT count(reply_id) FROM workflow_events").fetchone()[0]
        assert db.execute("SELECT count(*) FROM workflow_drafts").fetchone()==db.execute(
            "SELECT count(*) FROM workflow_events").fetchone()
        t02=db.execute("SELECT sum(fixture_calls),sum(network_calls),sum(asked_count) FROM t02_runs").fetchone()
        assert t02==(len(traces),0,0)
        for table in ("t01_runs","t05_runs"):
            rows=[json.loads(raw) for raw, in db.execute(f"SELECT audit_json FROM {table}")]
            assert len(rows)==len(traces) and not any(row.get("transport_attempted") for row in rows)
            print("PASS",table,len(rows),"parent audits")
        print("PASS T02 persisted fixture/online/asked",t02)
        print("PASS 13 tables",len(checks),"checks",len(traces),"workflows")
    save(out,"database",tables())


if __name__=="__main__":
    if not __debug__:
        raise ValueError("Assertions required")
    parser=ArgumentParser()
    parser.add_argument("--out",type=Path,default=ROOT/"artifacts/r14")
    parser.add_argument("--replay",type=Path)
    args=parser.parse_args()
    sys.addaudithook(offline)
    if args.replay:
        main.DATABASE=args.replay
        print(json.dumps(replay_database()))
    else:
        with TemporaryDirectory() as tmp, patch.object(main,"DATABASE",Path(tmp)/"history.sqlite3"), \
             patch.object(t03,"fixture",wraps=t03.fixture) as stub,patch.object(t03,"request_completion") as net:
            run(args.out)
            net.assert_not_called()
            print("PASS fixture attempts",stub.call_count+1,"including one simulated timeout, online=sent=included=0",flush=True)
        subprocess.run([sys.executable,"-X","utf8",str(ROOT/"scripts/check_r14.py"),str(args.out)],check=True)
