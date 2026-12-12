"""Standard-library witness for A2 and all history comparisons. No application imports."""
import hashlib,json,sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


def sha(value):
    raw=json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False)
    return "sha256:"+hashlib.sha256(raw.encode("utf8")).hexdigest()


def verify(folder):
    def read(name):
        return json.loads((folder/(name+".json")).read_bytes())
    result=read("reveal")
    assert result["digest"]==sha({k:v for k,v in result.items() if k!="digest"})
    receipt=read("assessment-lock-receipt")
    assert receipt==result["receipt"] and receipt["record_hash"]==sha(result["original"])
    old=json.loads((ROOT/"backend/tests/data/lock.json").read_bytes())
    assert old["lock_id"]!=receipt["lock_id"] and receipt["session_id"].startswith("sha256:")
    assert sha(json.loads((ROOT/"backend/tests/data/t04.json").read_bytes()))==old["draft_fingerprint"]
    actions={a["id"]:a["cost"] for a in json.loads((ROOT/"rules/action_costs.json").read_bytes())["actions"]}
    fields={}
    def pair(k,value):
        fields.setdefault(k,[]).append(value)
    for tag,key in (("A","original"),("B","later")):
        row=result[key]
        p=row["packet"]
        s=read(tag)
        draft=read("draft-"+tag)
        h=draft["handoff"]
        assert s==p["review"] and draft==row["draft"]
        fp=sha({k:v for k,v in s.items() if k not in ("source_tag","input_fingerprint")})
        assert s["source_tag"]=="OSM_BENCHMARK" and fp==s["input_fingerprint"]==p["decision"]["input_fingerprint"]
        assert sha(draft)==row["draft_fingerprint"]
        if tag=="A":
            assert old["input_fingerprint"]==fp==receipt["input_fingerprint"]
            assert old["draft_fingerprint"]==sha(h) and sha(draft)==receipt["draft_fingerprint"]
            assert read("first")["current"]["packet"]==p
            assert draft["reviewer_note"]=="核"
            print("PASS historical A2",old["draft_fingerprint"])
        segments={x["segment_id"]:x for x in s["allowed_segments"]}
        observations=[o for o in p["extraction"]["observations"] if o["kind"]!="NOTE_STATUS_EVENT"]
        refs=[o["id"] for o in observations]
        assert refs==p["decision"]["support_refs"]==(["o1","o2"] if tag=="A" else ["o1","o2","o4","o5"])
        evidence=[]
        for o in observations:
            for r in o["refs"]:
                i=r["segment_id"]
                seg=segments[i]
                assert r["quote"] and r["quote"] in seg["text"] and seg["visible_at_utc"]<=s["cutoff_utc"]
                evidence.append(i)
        assert list(dict.fromkeys(evidence))==h["evidence"] and "b1" not in evidence
        assert h["state"]=="WAIT" and p["decision"]["pending_actions"]==list(actions)
        pair("timeline",list(segments))
        pair("observations",refs)
        pair("evidence",h["evidence"])
        pair("risks",[r["reason"] for r in row["plan"]["risks"]])
        pair("tasks",h["next_actions"])
        pair("unknowns",h["unknowns"])
        pair("decision",[h["state"],*h["reason_codes"]])
        pair("target",[h["target"]])
        print("PASS",tag,fp,sha(draft),refs,h["evidence"])
    diff=read("diff")
    assert diff==result["diff"] and diff["inputs"]==[read(i)["input_fingerprint"] for i in "AB"]
    assert diff["drafts"]==[sha(read("draft-"+i)) for i in "AB"]
    assert fields=={x["field"]:[x["before"],x["after"]] for x in diff["changes"]}
    assert all(x["reason"] and x["refs"] and set(x["refs"])<=set(fields["timeline"][1][2:]) for x in diff["changes"])
    assert fields["timeline"]==[["n1","n2"],["n1","n2","b1","b2","b3a","b3"]]
    assert "东北侧" in h["target"] and "Cringle Street" in h["target"] and "Moat Street" in h["target"]
    assert all(word in str(h["next_actions"]) for word in ("施工","临时行人通道"))
    assert "永久过街样态" in str(h["unknowns"]) and "HIGH_OBSTRUCTION_RISK" in h["reason_codes"]
    assert diff["retained_actions"]==list(actions) and not any(diff[k+"_actions"] for k in ("added","withdrawn","restored"))
    assert sum(actions.values())==diff["before_cost"]==diff["after_cost"]==4 and diff["cost_delta"]==0
    rows=read("cases")
    assert all(x["expected"]==x["actual"] and not x["differences"] and all(x["checks"].values()) for x in rows)
    print("PASS",len(rows),"cases, diff",len(fields),"fields, 4/4 changes, WAIT 4 → WAIT 4")


if __name__=="__main__":
    if not __debug__:
        raise ValueError("Assertions required")
    verify(Path(sys.argv[1]) if len(sys.argv)>1 else Path("artifacts/r15"))
