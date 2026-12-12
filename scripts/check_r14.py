"""Independent accounting from exported validated T03 grades. Standard library only."""
from hashlib import sha256
import json
from pathlib import Path
import sys

RULES=Path(__file__).resolve().parents[1]/"rules"
rank=json.loads((RULES/"ranking.json").read_bytes())
for key,file in (("action","action_costs"),("catalog","branch_catalogs")):
    assert sha256((RULES/(file+".json")).read_bytes()).hexdigest()==rank[key+"_sha256"]
catalog=json.loads((RULES/"branch_catalogs.json").read_bytes())["cat_nearby_location_1.0"]
units={u["id"]:u for u in json.loads((RULES/"action_costs.json").read_bytes())["actions"]}


def digest(obj):
    return "sha256:"+sha256(json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def verify(view):
    steps=view["steps"]
    prev=view["initial"]
    assert digest(steps)==view["digest"] and 1<=len(steps)<=4
    assert prev["phase"]=="SELECTED" and prev["version"]==prev["asked_count"]==0
    assert prev["pending_actions"]==list(units) and prev["total_cost"]==sum(u["cost"] for u in units.values())
    assert [b["branch_id"] for b in prev["matrix"]]==catalog["INFORMATIVE"]+catalog["DEGRADED_FALLBACK"]
    for n,t in enumerate(steps,1):
        e,s=t["event"],t["state"]
        c=e["command"]
        l=c["lock"]
        assert digest(l)==prev["lock_hash"]==s["lock_hash"] and not l["sent"] and not l["asked_count"]
        assert digest(l["question"])==l["question_hash"] and l["lock_id"]==s["workflow_id"]==c["workflow_id"]
        for k in ("input_fingerprint","source_tag","note_id","cutoff_utc"):
            assert prev[k]==l[k]==s[k],k
        assert e["version"]==s["version"]==n and c["expected_version"]==prev["version"]==n-1
        assert c["action"] in (("LOCK",),("SIMULATE_SEND",),("ANSWER","TIMEOUT"),("SUPPLEMENT",))[n-1]
        assert prev["visible_at_utc"]<c["occurred_at_utc"]==c["visible_at_utc"]==s["visible_at_utc"]
        assert c["event_id"] not in prev["history"] and prev["history"]+[c["event_id"]]==s["history"]
        assert s["asked_count"]==int(n>1) and s["question_id"]==(None if n>1 else l["question"]["question_id"])
        assert digest(prev)==t["before_hash"] and digest(s)==t["state_hash"] and digest(t["draft"])==t["draft_hash"]
        assert prev["matrix"]==s["matrix"] and s["evidence_refs"]==prev["evidence_refs"]
        assert s["object_refs"]==c["object_refs"]==prev["object_refs"]
        assert bool(e["reply"])==(n>=3)
        kind=c["action"]
        ids=prev["reply_ids"].copy()
        if e["reply"]:
            a,r=e["reply"]["envelope"],e["reply"]["result"]
            assert digest(a)==r["input_hash"] and digest(r)==e["reply"]["digest"]
            assert a["lock"]==l and a["source"]==l["source"]=="INTERACTIVE_DRILL_REPLY"
            assert not r["in_denominator"] and not r["network_calls"] and a["as_of"]==s["visible_at_utc"]
            kind=r["kind"]
            assert (kind=="NO_REPLY")==bool(c["action"]=="TIMEOUT")==bool(not a["segments"])
            if a["segments"]:
                seg,=a["segments"]
                assert seg["segment_id"]==c["event_id"] and c["text"]==seg["text"]
                assert t["draft"][-1]=="本次原文 · "+seg["text"]
                for span in r["spans"]:
                    assert span["segment_id"]==c["event_id"] and span["quote"]==c["text"][span["start"]:span["end"]]
            ids.append(r["reply_id"])
        assert s["reply_ids"]==ids and s["reason"]==kind
        strong=kind in catalog["INFORMATIVE"]
        if strong:
            assert n==3 and r["semantic_matches_question"] and r["candidate"]["kind"]==kind
        if kind in catalog["DEGRADED_FALLBACK"]:
            assert rank["handlers"][kind]=="retain_all"
        paid=[rank["discharge"][kind]] if strong else []
        left=[a for a in units if a not in paid]
        cost=sum(units[a]["cost"] for a in set(left))
        assert s["full_actions"]==list(units) and s["pending_actions"]==left and s["total_cost"]==cost
        assert s["discharged_actions"]==t["discharged_action_ids"]==paid
        assert t["before_cost"]==prev["total_cost"] and t["gain"]==prev["total_cost"]-cost
        assert [units[a]["task"] for a in left]==t["draft"][1:1+len(left)]
        assert s["phase"]==("LOCKED" if n==1 else "AWAITING_REPLY" if n==2 else "PRIORITIZED" if strong else "WAIT")
        assert s["priority_id"]==("priority-"+ids[-1] if strong else None)
        assert s["withdrawn_action_ids"]==([prev["priority_id"]] if n==4 else [])
        assert t["restored_action_ids"]==[a for a in left if a not in prev["pending_actions"]]
        assert t["withdrawal"]==(dict(priority_id=prev["priority_id"],reason=kind,old_reply_id=ids[0],
                                      new_reply_id=ids[1]) if n==4 else None)
        print("PASS",n,s["phase"],kind,left,cost,"gain",t["gain"],"budget",s["asked_count"],
              s["evidence_refs"],ids,"withdraw",s["withdrawn_action_ids"],"restore",t["restored_action_ids"])
        prev=s


if __name__=="__main__":
    if not __debug__:
        raise ValueError("Assertions required")
    out=Path(sys.argv[1]) if len(sys.argv)>1 else Path("artifacts/r14")
    rows=json.loads((out/"summary.json").read_bytes())
    assert all(not row["differences"] and row["actual"]==row["expected"] for row in rows)
    traces={}
    for row in rows:
        if "workflow" in row:
            print(row["id"])
            view=json.loads((out/row["trace"]).read_bytes())
            try:
                verify(view)
            except AssertionError:
                print("FAIL",row["id"])
                raise
            assert row["workflow"]==view["initial"]["workflow_id"]
            traces[row["id"]]=view
    assert traces["2-withdrawn"]["steps"][:3]==traces["1-progress"]["steps"]
    assert {v["initial"]["workflow_id"]:v["digest"] for v in traces.values()}==rows[-1]["reconstructed"]
    print("PASS",len(traces),"traces. T03 grades supplied, accounting recomputed without application imports.")
