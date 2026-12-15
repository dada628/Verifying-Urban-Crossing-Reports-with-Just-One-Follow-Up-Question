"""Read only, stdlib only. Rebuild the development counts without importing the scorer."""
import argparse
import csv
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LANES = ("Main", "B1", "B2", "No-Gain-Ranker", "Text-Only")


def require(cond, name):
    if not cond:
        raise ValueError(name)


def read(path):
    return json.loads(path.read_bytes())


def lines(name):
    return {x["case_id"]: x for x in map(json.loads, (ROOT/"backend/evaluation"/name).read_bytes().splitlines())}


def verify_rows(records):
    inputs = lines("inputs-r25.jsonl")
    refs = lines("references.jsonl")
    weights = {x["id"]: x["cost"] for x in read(ROOT/"rules/action_costs.json")["actions"]}
    index = {(x["case_id"], x["strategy"]):x for x in records}
    require(set(index)=={(k,s) for k in inputs for s in LANES}
            and len(index)==len(records)==len({x["run_id"] for x in records}), "COVERAGE")
    for (case, arm), r in index.items():
        obs, ref = inputs[case]["review"], refs[case]
        require(r["input_fingerprint"] == obs["input_fingerprint"] == ref["input_fingerprint"]
                and r["denominator"] == ref["first_pool"] and r["cutoff_utc"] == obs["cutoff_utc"]
                and r["media"] == [v["status"] for v in obs["attachment_refs"]], "IDENTITY")
        require(set(r["refs"]) <= {s["segment_id"] for s in obs["allowed_segments"]
                                  if s["visible_at_utc"] <= r["cutoff_utc"]}, "CUTOFF")
        require(r["billing"] is None and r["network_calls"]==0 and r["repairs"]==0, "OFFLINE")
        require(r["reply_event"] is None and r["reply_correct"] is None and r["reply_exclusion"] ==
                ("NO_LOCKED_MATCH" if ref["first_pool"]=="international" else "NOT_PUBLIC_FIRST"), "PAIR")
        require(r["status"]==("SKIPPED" if arm=="B2" else "FAIL" if r["failures"] else "PASS"), "STATUS")
        actions = set(r["actions"])
        require(len(r["actions"]) == len(actions) and actions <= weights.keys()
                and sum(weights[k] for k in actions) == r["total_cost"], "COST")
        required = {t["action"] for t in ref["required"]}
        require(r["required"]==[t["action"] for t in ref["required"]]
                and set(r["missing"])<=required and r["direct"]==(ref["allowed_states"]==["DIRECT"]), "TASKS")
        if r["status"]=="PASS":
            require(actions == required and not r["missing"] and r["actual"]==r["state"]
                    and r["actual"] in ref["allowed_states"] and not any((r["narrowed"],r["leak"],
                    r["unsupported"],r["invalid_ask"])), "HARD_GATE")
        require(r["ask"]==(r["actual"]=="ASK") and r["weak"]==(r["gate"] in
                ("EVIDENCE_BLOCKED","HIGH_OBSTRUCTION_RISK")), "FLAGS")
        main = index[case, "Main"]
        if arm=="No-Gain-Ranker":
            require(len(r["pre_rank"])==9 and r["pre_rank"]=={
                k:v for k,v in main["pre_rank"].items() if k!="ranking"}, "RANK_PAYLOAD")
        if arm=="Text-Only":
            require(r["pre_rank"]["validated_extraction"]==main["pre_rank"]["validated_extraction"]
                    and not r["fixtures"].get("T05"), "TEXT")
    return index


def totals(rows):
    # Values are (numerator, denominator) contributions. Absent means not eligible.
    out = {}
    for x in rows:
        key = x["case_id"]
        part = dict(accuracy=x["status"]=="PASS", recall=(len(set(x["required"])-set(x["missing"])),len(x["required"])),
                    claims=x["unsupported"], leaks=x["leak"], wait_ok=x["status"]=="PASS" and x["actual"]=="WAIT",
                    ask_ok=x["actual"]=="ASK" and not x["invalid_ask"], direct=x["direct"], verified=x["capability"],
                    image="verified" in x["media"], no_image=x["media"]==[], unverified_image="not_verified" in x["media"],
                    cost=x["total_cost"], fallback=len(x["degraded"])!=0, requests=x["network_calls"],
                    repair=x["repairs"]!=0, timeout="MODEL_TIMEOUT" in x["degraded"])
        part.update({s:x["state"]==s for s in ("ASK","DIRECT","WAIT")})
        if x["weak"]:
            part["narrow"]=x["narrowed"]
        if x["actual"]=="ASK":
            part.update(valid=not x["invalid_ask"], invalid=x["invalid_ask"])
        if part["image"]:
            part["visual_pair"]=part["accuracy"]
        for k in set(part)|{"narrow","valid","invalid","visual_pair","reply","online_ms"}:
            name=(x["denominator"],x["strategy"],k)
            item=out.setdefault(name,[0,0,[],[]])
            if x["strategy"]=="B2" or k not in part:
                reason="CONTRACT_ONLY" if x["strategy"]=="B2" else (
                    x["reply_exclusion"] if k=="reply" else "OUTSIDE_"+k)
                item[3].append(key+"="+reason)
                continue
            n,d=part[k] if k=="recall" else (int(part[k]),1)
            item[0]+=n
            item[1]+=d
            item[2].append(key)
    return out


def compare(rows, table):
    calc=totals(rows)
    for m in table:
        name=m["metric"]
        n,d,yes,no=calc.pop((m["pool"],m["strategy"],name))
        pct="N/A" if not d or name in ("cost","claims","requests","online_ms") else format(100*n/d,".2f")
        require((m["scope"],m["n"],m["d"],m["pct"],m["included"],m["excluded"])==
                ("DEV_ONLY",n,d,pct,"|".join(yes),"|".join(no)), "METRIC_"+name)
    require(not calc,"MISSING_METRIC")


def check(folder, source=None):
    data = read(folder/"rows.json")
    rows = data["records"]
    require(data["scope"]=="DEVELOPMENT_ONLY" and data["parameters"]==
            next(iter(lines("inputs-r25.jsonl").values()))["parameters"],"SCOPE")
    if source:
        from scripts.check_r22 import validate
        validate(source)
        raw=source/"dev/report.json"
        require(hashlib.sha256(raw.read_bytes()).hexdigest()==data["source_sha256"], "SOURCE_HASH")
        q=read(raw)
        for r,c,x in zip(q["runs"],q["cards"],rows,strict=True):
            expected = {**r,**c,"actions":r["guarded"]["pending_actions"],"state":r["guarded"]["state"],
                        "refs":r["guarded"]["support_refs"], "capability":r["gate"]["verified"],
                        "gate":r["gate"]["reason"],"pre_rank":{p["field"]:p["digest"] for p in r["pre_rank"]},
                        "fixtures":{p["stage"]:p["fixtures"] for p in r["stages"]}}
            require(all(v==expected[k] for k,v in x.items() if k not in
                        ("billing","required","direct","media")), "RAW_PROJECTION")
    idx=verify_rows(rows)
    table=read(folder/"summary.json")
    compare(rows,table)
    with (folder/"summary.csv").open(encoding="utf-8-sig",newline="") as f:
        require(list(csv.DictReader(f))==[{k:str(v) for k,v in x.items()} for x in table], "CSV")
    public=[x for x in rows if x["strategy"]=="Main" and x["denominator"]=="international"]
    for strategy in LANES[1:]:
        pairs=[(x,idx[x["case_id"],strategy]) for x in public if idx[x["case_id"],strategy]["status"]!="SKIPPED"]
        wins=sum(int(x["status"]=="PASS")-int(y["status"]=="PASS") for x,y in pairs)
        delta=f"{wins*100/len(pairs):+.2f} pp" if pairs else "N/A"
        print("DEV Main minus",strategy,delta,"n",len(pairs))
    print("PASS",len(rows),"rows",len(table),"metrics, 81 digest pairs; real reply denominator 0; formal N/A")


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("folder",type=Path)
    cli.add_argument("--source",type=Path)
    args=cli.parse_args()
    check(args.folder,args.source)
