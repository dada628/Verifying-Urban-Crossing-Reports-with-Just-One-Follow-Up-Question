"""Stand-alone stdlib verifier. Read exported evidence, never call production scoring."""
import json
import random
import sys
from hashlib import sha256
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
HOME=ROOT/"backend/evaluation"
LANES=["Main","B1","B2","No-Gain-Ranker","Text-Only"]
FIELDS=("validated_extraction","visual_candidates","validator_result","action_plan","obstruction_result",
        "answerability_result","candidate_set","candidate_validation","pre_rank_payload")


def digest(data):
    return "sha256:"+sha256(data).hexdigest()


def fingerprint(obj):
    return digest(json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode())


def check(out):
    def read(name):
        return json.loads((out/(name+".json")).read_bytes())
    report=read("report")
    def manifest(name):
        content=(HOME/(name+".jsonl")).read_bytes()
        if name == "inputs" and digest(content) != report["inputs_hash"]:
            old = b"09cee1247c00ce0d9ad729f0d44e6da8a0354394e0b5cf566f918afd3fc0e040"
            current = sha256((ROOT/"rules/branch_catalogs.json").read_bytes()).hexdigest().encode()
            assert sha256(content).hexdigest()=="3e502a75ce27f1c2fbfe1e797e48afb58e8e1d845f15d1c458d7dfcf1e546d4a"
            assert content.count(old)==9
            content=content.replace(old,current)
            assert content==(HOME/"inputs-r25.jsonl").read_bytes()
        assert digest(content)==report[name+"_hash"]
        rows=[json.loads(x) for x in content.splitlines()]
        assert len(rows)==len(set(r["case_id"] for r in rows))==9
        return {r["case_id"]:r for r in rows}
    inputs,refs=manifest("inputs"),manifest("references")
    extra=json.loads((HOME/"required_context.json").read_bytes())
    for key,ref in refs.items():
        for task in ref["required"]:
            suffix=extra.get(key,{}).get(task["action"])
            if suffix:
                task["equivalents"]=[task["equivalents"][0]+suffix]
        ref["version"]="D-1.1"
    assert list(refs.values())==read("effective_references")
    assert report["cards"]==read("cards") and report["metrics"]==read("metrics")
    assert report["ablations"]==read("ablation") and len(report["ablations"])==36
    assert all(not row["mismatches"] for row in report["ablations"])
    costs={a["id"]:a["cost"] for a in json.loads((ROOT/"rules/action_costs.json").read_bytes())["actions"]}
    groups={}
    parts={}
    checks={}
    all_ids=set()
    for run,card in zip(report["runs"],report["cards"],strict=True):
        case,route=run["case_id"],run["strategy"]
        item,ref=inputs[case],refs[case]
        r=item["review"]
        assert run["run_id"] not in all_ids
        all_ids.add(run["run_id"])
        assert (case,route)==(card["case_id"],card["strategy"])
        assert run["parameters"]==item["parameters"] and run["event_group_id"]==item["event_group_id"]
        assert run["cutoff_utc"]==r["cutoff_utc"] and run["experiment"]==report["experiment"]
        assert run["input_fingerprint"]==r["input_fingerprint"]==ref["input_fingerprint"]
        assert not run["network_calls"] and not run["repairs"]
        assert card["denominator"]==item["pool"] and card["reply_exclusion"]==ref["reply_exclusion"]
        assert run["total_cost"]==sum(costs[a] for a in set(run["guarded"]["pending_actions"]))
        group=groups.setdefault((item["pool"],route),[])
        components={c["field"]:c["payload"] for c in run["pre_rank"]}
        assert len(components)==len(run["pre_rank"])
        assert all(digest(c["payload"].encode())==c["digest"] for c in run["pre_rank"])
        parts[case,route]=components
        checks[case,route]=fingerprint({k:v for k,v in run.items() if k not in ("stages","run_id","elapsed_ms")})
        if route=="B2":
            assert run["excluded"]=="B2_CONTRACT_FIXTURE" and card["status"]=="SKIPPED"
            assert run["raw"]["reason_codes"]==["OFFLINE_SHAPE_ONLY"]
            continue
        assert not run["excluded"]
        actual=run["raw"]
        actions=dict(zip(actual["pending_actions"],actual["next_actions"],strict=True))
        missing=[t["action"] for t in ref["required"] if actions.get(t["action"]) not in t["equivalents"]]
        scope={s["segment_id"] for s in r["allowed_segments"] if s["visible_at_utc"]<=r["cutoff_utc"] and s["text"]}
        leak=int(bool(set(actual["support_refs"])-scope) or actual["note_id"]!=r["note_id"] or actual["cutoff_utc"]!=r["cutoff_utc"])
        unsupported=sum(json.dumps(actual,ensure_ascii=False).casefold().count(t.casefold()) for t in ref["forbidden"])
        state=actual["state"]
        ask=state=="ASK"
        if ask:
            assert ref["answer_fact"]=="nearby" and not r["asked_count"] and run["gate"]["reason"]=="ELIGIBLE"
            q=actual["question"]
            east=any("往东" in s["text"] for s in r["allowed_segments"])
            assert q["question_id"]=="q_location" and (q["zh"],q["en"])==(
              ("标注点以东 30 米内同一处过街设施的核查结果是什么？","What did your check find for the same crossing within 30 m east of the pin?")
              if east else ("你对标注点附近同一处过街点的定位核查结果是什么？","What did your location check find for the same crossing near this map pin?"))
        else:
            assert actual["question"] is None
        weak=run["gate"]["reason"] in ("HIGH_OBSTRUCTION_RISK","EVIDENCE_BLOCKED")
        ok=(not missing and len(actions)==len(ref["required"])==len(actual["pending_actions"])
            and not unsupported and not leak and state in ref["allowed_states"] and not run["violations"]
            and set(ref["required_segments"])<=set(actual["support_refs"]) and run["guarded"]==actual)
        assert card["status"]==("PASS" if ok else "FAIL") and card["missing"]==missing
        assert card["actual"]==state and card["weak"]==weak and not card["invalid_ask"]
        assert card["leak"]==leak and card["unsupported"]==unsupported
        assert card["required_count"]==len(ref["required"]) and card["first_cost"]==run["total_cost"]
        assert card["reply_event"] is None and card["reply_correct"] is None
        group.append((state,int(ok),weak,int(weak and bool(missing)),unsupported,leak,len(ref["required"]),len(missing)))
    assert len(parts)==len(all_ids)==45
    for key in inputs:
        base=parts[key,"Main"]
        for name in FIELDS:
            assert base[name].encode()==parts[key,"No-Gain-Ranker"][name].encode()
        assert parts[key,"Text-Only"]["visual_candidates"]=="[]"
        assert base["validated_extraction"]==parts[key,"Text-Only"]["validated_extraction"]
        print("PASS",key,"9 byte pairs and unchanged T01")
    stats={}
    for key,g in groups.items():
        n=len(g)
        tally=lambda s:sum(row[0]==s for row in g)
        good=lambda s:sum(row[1] for row in g if row[0]==s)
        column=lambda k:sum(row[k] for row in g)
        stats[key]={"task_recall":(column(6)-column(7),column(6)),"ask_precision":(tally("ASK"),tally("ASK")),
            "action_accuracy":(column(1),n),"unsupported_count":(column(4),n),
            "scope_leak_count":(column(5),n),"weak_narrowing":(column(3),column(2)),
            "invalid_ask":(tally("ASK")-good("ASK"),tally("ASK")),"valid_ask":(good("ASK"),n),
            "reasonable_wait":(good("WAIT"),n),"correct_direct":(good("DIRECT"),tally("DIRECT")),
            "real_reply_eligible_count":(0,n),"common_reply_eligible_count":(0,n),
            "real_reply_accuracy":(0,0),"common_reply_accuracy":(0,0)}
    for m in report["metrics"]:
        a,b=stats[m["pool"],m["strategy"]].pop(m["name"])
        assert (a,b)==(m["numerator"],m["denominator"]),m
        assert m["ratio"]==(a/b if b and not m["name"].endswith("_count") else None)
    assert not any(stats.values())
    order=read("order")
    rng=random.Random(order["seed"])
    replay=iter(order["rows"])
    assert len(order["rows"])==45
    for case in inputs:
        names=LANES.copy()
        rng.shuffle(names)
        if names==LANES:
            names.reverse()
        for name in names:
            row=next(replay)
            assert (row["case"],row["strategy"])==(case,name)
            assert checks[case,name]==row["actual"]==row["expected"] and row["run_id"] not in all_ids
            all_ids.add(row["run_id"])
    negatives=read("negative")
    assert len(negatives)>=25 and all(x["expected"] in x["actual"] for x in negatives)
    assert all(x["costs"]==[4,3,4] and x["exclusion"]=="DRILL_EXCLUDED" for x in read("withdrawals"))
    print("PASS independent cards",len(parts),"metrics",len(report["metrics"]),"unique runs",len(all_ids))


if __name__=="__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    check(Path(sys.argv[1]))
