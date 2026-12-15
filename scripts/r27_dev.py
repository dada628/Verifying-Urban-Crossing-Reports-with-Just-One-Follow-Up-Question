"""Offline projection only. Build from a freshly verified R22 development run."""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path

from scripts.r27_gate import ARMS, ROOT, pin_check
from scripts.check_r22 import validate
from scripts.r27_figures import render


def load(path):
    return json.loads(path.read_bytes())


def fingerprint(path):
    return sha256(path.read_bytes()).hexdigest()


def project(report):
    source = ROOT / "backend/evaluation"
    inputs = {x["case_id"]: x for x in map(json.loads, (source/"inputs-r25.jsonl").read_bytes().splitlines())}
    refs = {x["case_id"]: x for x in map(json.loads, (source/"references.jsonl").read_bytes().splitlines())}
    rows, seen, ids = [], set(), set()
    for r, c in zip(report["runs"], report["cards"], strict=True):
        case, arm = r["case_id"], r["strategy"]
        item, ref = inputs[case], refs[case]
        obs = item["review"]
        if ((case, arm) in seen or r["run_id"] in ids or (case, arm) != (c["case_id"], c["strategy"])
                or r["parameters"] != item["parameters"] or r["network_calls"] or arm not in ARMS
                or obs["input_fingerprint"] != r["input_fingerprint"] or obs["cutoff_utc"] != r["cutoff_utc"]
                or item["pool"] != c["denominator"] or (arm == "B2") != (c["status"] == "SKIPPED")):
            raise ValueError("RUN_OR_POOL")
        seen.add((case, arm))
        ids.add(r["run_id"])
        stages = {s["stage"]: s["fixtures"] for s in r["stages"]}
        if (r["gate"]["reason"] != "ELIGIBLE" and (stages.get("T02", 0) or stages.get("rank", 0))) or (
                arm == "Text-Only" and stages.get("T05", 0)):
            raise ValueError("STAGE")
        # Deliberate projection: never serialize payload, instructions, comments, proof or provider text.
        row = {k: r[k] for k in ("case_id", "strategy", "run_id", "input_fingerprint", "cutoff_utc",
               "raw_hash", "request_hash", "template_hash", "total_cost", "elapsed_ms", "network_calls",
               "repairs", "degraded", "violations")}
        row.update({k: c[k] for k in ("status", "actual", "failures", "missing", "unsupported", "leak",
                   "weak", "narrowed", "ask", "invalid_ask", "denominator", "reply_exclusion", "reply_event",
                   "reply_correct")})
        row.update(required=[t["action"] for t in ref["required"]], actions=r["guarded"]["pending_actions"],
                   state=r["guarded"]["state"], refs=r["guarded"]["support_refs"], fixtures=stages,
                   capability=r["gate"]["verified"], gate=r["gate"]["reason"], billing=None,
                   media=[x["status"] for x in obs["attachment_refs"]], direct=ref["allowed_states"] == ["DIRECT"],
                   pre_rank={x["field"]: x["digest"] for x in r["pre_rank"]})
        rows.append(row)
    if seen != {(k, arm) for k in inputs for arm in ARMS}:
        raise ValueError("INCOMPLETE")
    return rows


def summarize(rows):
    table = []
    for pool in sorted({x["denominator"] for x in rows}):
        for arm in ARMS:
            group = [x for x in rows if x["denominator"] == pool and x["strategy"] == arm]
            scored = [x for x in group if x["status"] != "SKIPPED"]
            def put(name, value, keep=lambda x: True, weight=lambda x: 1, rate=True):
                use = [x for x in scored if keep(x)]
                n = sum(value(x) for x in use)
                d = sum(weight(x) for x in use)
                table.append(dict(scope="DEV_ONLY", pool=pool, strategy=arm, metric=name,
                                  n=n, d=d, pct=f"{100*n/d:.2f}" if d and rate else "N/A",
                                  included="|".join(x["case_id"] for x in use),
                                  excluded="|".join(x["case_id"]+"="+("CONTRACT_ONLY" if arm == "B2"
                                     else x["reply_exclusion"] if name=="reply" else "OUTSIDE_"+name)
                                     for x in group if x not in use)))
            put("accuracy", lambda x: x["status"]=="PASS")
            put("recall", lambda x: len(x["required"])-len(x["missing"]), weight=lambda x: len(x["required"]))
            put("claims", lambda x: x["unsupported"], rate=False)
            put("leaks", lambda x: x["leak"])
            put("narrow", lambda x: x["narrowed"], lambda x: x["weak"])
            put("invalid", lambda x: x["invalid_ask"], lambda x: x["ask"])
            put("valid", lambda x: not x["invalid_ask"], lambda x: x["ask"])
            put("wait_ok", lambda x: x["actual"]=="WAIT" and x["status"]=="PASS")
            put("ask_ok", lambda x: x["ask"] and not x["invalid_ask"])
            for state in ("ASK", "DIRECT", "WAIT"):
                put(state, lambda x: x["state"] == state)
            put("reply", lambda x: x["reply_correct"], lambda x: x["reply_exclusion"]=="INCLUDED")
            put("direct", lambda x: x["direct"])
            put("verified", lambda x: x["capability"])
            put("image", lambda x: "verified" in x["media"])
            put("no_image", lambda x: not x["media"])
            put("unverified_image", lambda x: "not_verified" in x["media"])
            put("visual_pair", lambda x: x["status"]=="PASS", lambda x: "verified" in x["media"])
            put("cost", lambda x: x["total_cost"], rate=False)
            put("fallback", lambda x: bool(x["degraded"]))
            put("requests", lambda x: x["network_calls"], rate=False)
            put("repair", lambda x: x["repairs"]>0)
            put("timeout", lambda x: "MODEL_TIMEOUT" in x["degraded"])
            put("online_ms", lambda x: x["elapsed_ms"], lambda x: x["network_calls"]>0, rate=False)
    return table


def export(source, target):
    pin_check()
    validate(source)
    raw = source / "dev/report.json"
    report = load(raw)
    rows = project(report)
    table = summarize(rows)
    target.mkdir(parents=True, exist_ok=False)
    def write(file, data):
        (target/file).write_text(json.dumps(data, ensure_ascii=False, indent=2)+"\n", "utf8", newline="\n")
    write("rows.json", dict(scope="DEVELOPMENT_ONLY", source_sha256=fingerprint(raw),
                            parameters=report["runs"][0]["parameters"], records=rows))
    write("summary.json", table)
    with (target/"summary.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(table[0]))
        writer.writeheader()
        writer.writerows(table)
    render(table, target)
    print("DEVELOPMENT_ONLY", len(rows), "records", len(table), "metric rows")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("source", type=Path)
    cli.add_argument("target", type=Path)
    args = cli.parse_args()
    export(args.source, args.target)
