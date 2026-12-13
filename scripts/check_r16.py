"""Public export verifier. Only Python's standard library and archived artefacts."""
from pathlib import Path
import hashlib,json,sys

def digest(value):
    return "sha256:"+hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,
                                              separators=(",",":")).encode()).hexdigest()


def verify(root):
    def read(name):
        return json.loads((root/(name+".json")).read_text("utf8"))
    rules=json.loads((Path(__file__).resolve().parents[1]/"rules/action_costs.json").read_text("utf8"))
    price={a["id"]:a["cost"] for a in rules["actions"]}
    assert price==dict(L0=1,LN=1,T=1,R=1)
    rows=read("summary")
    assert len({row["name"] for row in rows})==len(rows)==20
    proof=read("lock-proof")
    for row in rows:
        name=row["name"]
        src=read(name+"-source")
        receipt=read(name+"-receipt")
        assert receipt["confirmed"]==row["output"]==src["version"]!=receipt["draft"]
        assert digest(src["approved"])==receipt["approved"]
        s,d,a=src["snapshot"],src["decision"],src["approved"]
        if name in ("A","B"):
            parent=proof["original" if name=="A" else "later"]
            assert a==parent["draft"]["handoff"] and s==parent["packet"]["review"]
        body=s.copy()
        fp=body.pop("input_fingerprint")
        if body["source_tag"]=="OSM_BENCHMARK":
            del body["source_tag"]
        assert digest(body)==fp==row["input"]==d["input_fingerprint"]
        obs={o["id"]:o for o in src["extraction"]["observations"]}
        refs={}
        for oid in d["support_refs"]:
            assert obs[oid]["kind"] not in ("NOTE_STATUS_EVENT","RECORDED_EDIT")
            for ref in obs[oid]["refs"]:
                pair=dict(observation_id=oid,quote=ref["quote"])
                items=refs.setdefault(ref["segment_id"],[])
                if pair not in items:
                    items.append(pair)
        index=[]
        for entry in s["allowed_segments"]:
            sid=entry["segment_id"]
            if sid in refs:
                assert entry["visible_at_utc"]<=s["cutoff_utc"]
                assert all(t["quote"].strip() and t["quote"] in entry["text"] for t in refs[sid])
                index.append(dict(segment_id=sid,visible_at_utc=entry["visible_at_utc"],citations=refs.pop(sid)))
        assert not refs and [i["segment_id"] for i in index]==a["evidence"]
        f=src["flow"]
        current=f["steps"][-1]["state"] if f else d
        actions=current["pending_actions"]
        state=current.get("phase",d["state"])
        assert len(actions)==len(set(actions)) and row["actions"]==actions
        for lang in ("zh","en"):
            x=read(name+"-"+lang)
            h=x["handoff"]
            md=(root/(name+"-"+lang+".md")).read_text("utf8")
            assert digest(x)==receipt["public"][lang] and digest(md)==receipt["public"]["markdown_"+lang]
            if lang=="zh":
                assert digest(h)==receipt["rewrite"]
            assert set(x)==set("language source input_fingerprint coordinates objects handoff evidence_index visual_index drill_history pending_actions total_cost asked_count revision confirmed status_text".split())
            assert x["language"]==lang and x["confirmed"] and x["source"]==s["source_tag"]
            assert x["input_fingerprint"]==fp and x["evidence_index"]==index
            assert x["coordinates"]==s["coordinates"] and x["objects"]==s["object_refs"]
            assert len(h)==13 and h.keys()==a.keys() and h["state"]==state==row["state"]
            assert all(h[k]==a[k] for k in ["note_id","cutoff_utc","evidence","visual_evidence"])
            assert x["asked_count"]==current.get("asked_count",s["asked_count"])
            assert x["total_cost"]==row["cost"]==sum(price[u] for u in set(actions))
            assert x["pending_actions"]==[t.split()[0] for t in h["next_actions"]]==actions
            assert h["question"]==(a["question"] if state=="ASK" else None)
            wanted=[h["target"],h["assignee_role"],h["reopen_when"],*h["next_actions"],*h["unknowns"],
                    *h["completion_checks"],str(h["note_id"]),h["cutoff_utc"],*map(str,x["coordinates"].values())]
            if h["question"]:
                q=h["question"]
                wanted.extend([q[lang],q["question_id"],*q["input_hints_"+lang]])
            for e in index:
                wanted.extend([e["visible_at_utc"],e["segment_id"]])
                for pair in e["citations"]:
                    wanted.extend(pair.values())
            assert [v["cue_id"] for v in x["visual_index"]]==d["visual_support_refs"]
            for v in x["visual_index"]:
                assert v["level"]=="VISUAL_CANDIDATE" and v["visible_at_utc"]<=s["cutoff_utc"]
                wanted.extend([v["summary"],v["visible_at_utc"],v["cue_id"]])
            assert not [t for t in wanted if not t or t not in md],name
            assert not any(k in md+json.dumps(x) for k in ["session_id","prompt_hash","workflow_id","audit_hash","lock_id","Cookie","api_key"])
            # The actual A hash starts with beb2. Verify each complete digest independently
            # before removing just those two metadata lines from the legacy leak scan.
            leak_scan=md
            if "    input_fingerprint = " in md:
                for field,value in (("input_fingerprint",fp),("draft_fingerprint",digest(a))):
                    line=f"    {field} = {value}\n"
                    assert md.count(line)==1 and md.count("    "+field+" = ")==1
                    leak_scan=leak_scan.replace(line,"")
            if name=="A":
                assert all(k not in leak_scan for k in ["Cringle","东北侧","b2"])
            if name=="B":
                assert "Cringle Street" in h["target"] and "b1" not in h["evidence"]
            if name=="withdrawn":
                assert x["drill_history"][0]["withdrawn"] and x["asked_count"]==1 and "LN" in actions
        print("PASS independent",name,state,fp,len(index),"passages x zh/en")
    print("PASS 20 snapshots, 40 sheets, 40 Markdown files")


if __name__=="__main__":
    if not __debug__:
        raise ValueError("Assertions required")
    verify(Path(sys.argv[1] if len(sys.argv)>1 else "artifacts/r16"))
