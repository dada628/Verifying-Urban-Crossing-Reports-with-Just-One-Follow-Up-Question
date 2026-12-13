"""Verify R24 local records without starting a server, touching model inputs or billing."""
from pathlib import Path
from hashlib import sha256
import json
import re

D=Path(__file__).resolve().parents[1]/"docs/开发记录/24轮/第24轮"
R=D/"运行"

def read(path):
    return json.loads(path.read_bytes())

def verify():
    if not __debug__:
        raise RuntimeError("assertions required")
    for path,entry in read(R/"logs.json").items():
        assert sha256((R/path).read_bytes()).hexdigest()==entry["copy"],path
    for key in ["cold","cache","installed","verify","unpack","rehearsal","history","probe"]:
        row=read(R/(key+".json"))
        assert row["code"]==0,key
        print(key, row["wall"],"seconds incl launcher")
    for k in ["cold","cache","installed"]:
        r=read(R/(k+"-trial.json"))
        assert r["wall"]<600 and all(v["code"]==0 for v in r["events"])
    for key,state,cost,t02 in [
            ("1440/4927158","WAIT",4,0),("1440/5598799","WAIT",4,0),
            ("1440/5598799-drill","ASK",4,1),("1440/CN-01","ASK",4,1),
            ("全量/5587611","WAIT",4,0),("全量/CN-02","DIRECT",1,0)]:
        folder=R/key
        a=read(folder/"receipt.json")
        events=[json.loads(l[5:]) for l in (folder/"stream.sse").read_text("utf8").splitlines() if l.startswith("data:")]
        assert list(dict.fromkeys(e["stage"] for e in events))==["snapshot","T01","T05","gate","rank","T04"]
        assert [e["seq"] for e in events]==list(range(1,len(events)+1))
        assert all(e["run_id"]==a["run_id"] for e in events)
        assert events[-1]["terminal"] and events[-1]["input_fingerprint"]==a["input_fingerprint"]
        assert sum(e["fixture_calls"] for e in events if e["stage"]=="rank")==t02
        assert a["status"]=="PASS" and a["actual_state"]==state and a["total_cost"]==cost
        assert a["asked_count"]==a["network_calls"]==0
        print(key,state,cost,a["gate"],"T02 fixture",t02)
        if state=="ASK":
            m=a["branch_matrix"]
            assert a["question_id"]==m["winner"]=="q_location"
            s,=m["scores"]
            fallback={b["branch_id"] for b in s["branch_matrix"] if b["tier"]=="DEGRADED_FALLBACK"}
            assert fallback==set("PARTIAL WEAK_NEGATIVE WRONG_OBJECT CONFLICT NO_REPLY".split())
            assert s["min_informative_gain"]==1
            for b in s["branch_matrix"]:
                safe=b["branch_id"] in fallback
                assert b["gain"]==int(not safe)==4-b["remaining_cost"]
                if safe:
                    assert b["remaining_actions"]==b["full_actions"] and b["handler"]=="retain_all"
            if key.endswith("drill"):
                q,=m["diagnostic"]
                assert q["question_id"]=="q_date" and q["min_informative_gain"]==0
            rows=read(folder/"sandbox.json")
            assert len(rows)==5
            for r,kind,n in zip(rows,["LOCATED","WRONG_OBJECT","BOUNDED_NEGATIVE","CONFLICT","PARTIAL"],[3,4,3,4,4]):
                x=r["state"]
                assert kind==r["kind"] and x["asked_count"]==1 and x["total_cost"]==n
                assert ("LN" in x["pending_actions"])==(n==4)
            for j in (0,2):
                old,new=[v["state"] for v in rows[j:j+2]]
                assert old["workflow_id"]==new["workflow_id"] and old["priority_id"] in new["withdrawn_action_ids"]
    a=R/"1440/4927158"
    assert "东北" not in (a/"locked-zh.md").read_text("utf8")
    assert "东北" in (a/"later-zh.md").read_text("utf8")
    assert "以东 30 米内" in (R/"1440/CN-01/base-zh.md").read_text("utf8")
    for mode in ("missing","local"):
        faults=R/"全量/faults"
        rec=read(faults/(mode+"-5587611.json"))
        last=rec["events"][-1]
        assert last["terminal"] and last["reason"]=="WAIT" and last["total_cost"]==4
        assert last["actions"]==["L0","LN","T","R"]
        assert (faults/(mode+"-1440-draft.png")).stat().st_size>10000
        if mode=="missing":
            assert all(e["network_calls"]==0 for e in rec["events"])
            assert read(faults/"missing-receiver.json")==[]
            assert "MODEL_KEY_MISSING" in str(rec)
            continue
        assert "MODEL_INVALID_OUTPUT_EXHAUSTED" in str(rec)
        body=(faults/"local-1440-confirmed.md").read_text("utf8")
        assert "state = WAIT" in body and "pending_actions = L0,LN,T,R" in body
    shots=read(D/"03-镜头表.json")
    assert len(shots)==28 and shots[0]["start"]==0 and shots[-1]["end"]==390
    assert all(a["end"]==b["start"] for a,b in zip(shots,shots[1:]))
    assert sum(s["duration"] for s in shots if 210<=s["start"]<345)==135
    stamp=r"([0-9]{2}:[0-9]{2}:[0-9]{2},[0-9]{3})"
    times=re.findall(stamp+" --> "+stamp,(D/"03-字幕.srt").read_text("utf8"))
    assert len(times)==92 and all(a<b<="00:06:30,000" for a,b in times)
    assert all(a[1]<=b[0] for a,b in zip(times,times[1:]))
    for file in D.glob("*.md"):
        for link in re.findall(r"\]\(([^)]+)\)",file.read_text("utf8")):
            if not link.startswith(("https://","http://")):
                assert (D/link.split("#")[0]).exists(),(file,link)
    print("PASS evidence, streams, fallback, same-workflow reversals, video timing & local links")

if __name__=="__main__":
    verify()
