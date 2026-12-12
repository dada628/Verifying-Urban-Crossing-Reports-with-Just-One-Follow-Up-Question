"""Socket-disabled Appendix H suite, with a disposable database and real service boundaries."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi import Response
from backend import main
from backend.app import t03
from backend.app.schemas import sha256_json
from backend.app.snapshots import BENCHMARKS, ROOT, Snapshots
from scripts.verify_r08 import save

KEY="5598799-drill"
KINDS=("LOCATED","BOUNDED_NEGATIVE","PARTIAL","WEAK_NEGATIVE","WRONG_OBJECT","DATE_ONLY","NO_REPLY")


def public_inventory():
    store=Snapshots()
    rows=[]
    for n in BENCHMARKS:
        raw=store.checked(f"cases/dev_benchmarks/{n}.json")
        source=json.loads(raw)
        for c in source["comments"]:
            reason="OPENING" if c["event"]=="opened" else "NO_CERTIFIED_QUESTION_LINK"
            rows.append(dict(note_id=n,source_id=c["source_id"],event=c["event"],visible_at=c["visible_at_utc"],
                             archive_sha256=sha256(raw).hexdigest(),quote_hash=sha256_json(c["text"]),
                             exclusion=reason,in_denominator=False))
    return rows


def audit(db):
    rows=db.execute("""SELECT l.lock_json,l.lock_hash,u.input_json,u.input_hash,u.source,
        t.result_json,t.digest,t.kind,t.included,t.fixture_calls,t.network_calls,
        r.input_fingerprint,r.draft_fingerprint,k.winner,c.asked_count,e.draft_json,l.run_id,
        u.reply_id,l.lock_id
        FROM t03_runs t JOIN reply_inputs u USING(reply_id) JOIN reply_locks l USING(lock_id)
        JOIN review_runs r USING(run_id) JOIN ranking_runs k USING(run_id) JOIN t02_runs c USING(run_id)
        JOIN evidence_runs e USING(run_id) JOIN action_runs USING(run_id) JOIN t01_runs USING(run_id)
        JOIN t05_runs USING(run_id)""").fetchall()
    assert len(rows)==db.execute("SELECT count(*) FROM t03_runs").fetchone()[0]==db.execute(
        "SELECT count(*) FROM reply_inputs").fetchone()[0]>0
    for raw,lh,inp,ih,source,res,digest,kind,inc,fc,nc,fp,df,q,asked,h,run,rid,lid in rows:
        lock,event,result=map(json.loads,(raw,inp,res))
        assert event["lock"]==lock and sha256_json(lock)==lh and lock["run_id"]==run
        assert lock["lock_id"]==lid and result["reply_id"]==rid
        assert event["source"]==source==lock["source"]=="INTERACTIVE_DRILL_REPLY"
        assert df==lock["draft_fingerprint"] and lock["input_fingerprint"]==fp
        assert event["question_id"]==q==lock["question"]["question_id"]
        assert lock["question"]==json.loads(h)["question"] and not asked
        assert sha256_json(result)==digest and sha256_json(event)==ih==result["input_hash"]
        assert result["kind"]==kind and not inc and not result["in_denominator"]
        assert fc==result["fixture_calls"]==int(kind!="NO_REPLY") and nc==result["network_calls"]==0
        for s in result["spans"]:
            seg,=event["segments"]
            assert seg["segment_id"]==s["segment_id"] and seg["visible_at_utc"]==s["visible_at_utc"]
            assert seg["text"][s["start"]:s["end"]]==s["quote"]
    print("PASS ten-table join",len(rows),"fixture",sum(r[9] for r in rows),"live=sent=included=0")
    return len(rows)


def verify(out):
    if not __debug__:
        raise ValueError("Run without -O")
    out=out or ROOT/"artifacts/r13-replies"
    out.mkdir(exist_ok=True,parents=True)
    samples=json.loads((ROOT/"fixtures/t03/samples.json").read_bytes())
    inventory=public_inventory()
    save(out,"public-inventory",inventory)
    print("OSM archived events",len(inventory),"after opening",sum(x["event"]!="opened" for x in inventory),
          "certified pairs=0, denominator=0, no performance estimate")
    rows=[]
    with TemporaryDirectory() as tmp, patch.object(main,"DATABASE",Path(tmp)/"audit.sqlite3"):
        with closing(sqlite3.connect(main.DATABASE)) as db:
            for script in sorted(main.SQL.parent.glob("*.sql")):
                db.executescript(script.read_text("utf8"))
        view=main.handoff(KEY,Response())
        lock=main.reply_lock(KEY,main.LockRequest(input_fingerprint=view.input_fingerprint,
                             draft_fingerprint=view.draft_fingerprint),Response())
        save(out,"parent",view.model_dump(mode="json"))
        with patch.object(t03,"fixture",wraps=t03.fixture) as spy,patch.object(t03,"request_completion") as net:
            for i,(text,kind) in enumerate(zip(samples,KINDS,strict=True)):
                before=spy.call_count
                form=main.Submission(lock=lock,event="reply" if text else "timeout",text=text)
                reply=main.reply(KEY,form,Response())
                result=reply.result
                actual=dict(kind=result.kind,semantic=result.semantic_matches_question,included=result.in_denominator,
                            fixture=spy.call_count-before,network=result.network_calls,
                            asked=reply.envelope.lock.asked_count,sent=reply.envelope.lock.sent)
                expected=dict(kind=kind,semantic=i<4,included=False,fixture=int(bool(text)),network=0,asked=0,sent=False)
                diffs={k:[expected[k],v] for k,v in actual.items() if expected[k]!=v}
                row=dict(id=f"H{i+1}",source=reply.envelope.source,expected=expected,actual=actual,differences=diffs,
                         raw_sha256=sha256_json(text),reason=result.reason,exclusion=result.exclusion,
                         candidate=result.candidate.kind if result.candidate else None,spans=len(result.spans))
                rows.append(row)
                prompt=t03.messages(reply.envelope) if text else None
                assert not prompt or sha256_json(prompt)==result.prompt_hash
                save(out,row["id"],dict(**row,reply=reply.model_dump(mode="json"),runtime_messages=prompt))
                print("FAIL" if diffs else "PASS",row["id"],row["candidate"],actual,result.exclusion,"diff",diffs)
            net.assert_not_called()
            assert spy.call_count==6
        save(out,"summary",rows)
        assert not any(r["differences"] for r in rows)
        with closing(sqlite3.connect(main.DATABASE)) as db:
            assert audit(db)==7
    print("PASS H1-H7, socket disabled, no dispatch, no M3 mutation")
