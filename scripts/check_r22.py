"""Read only. Python stdlib only. No inference, HTTP, or production scoring imports."""
import csv
from hashlib import sha256
import json
from pathlib import Path
import sys

if __package__:
    from .check_r21 import check, ROOT
else:
    from check_r21 import check, ROOT


def read(path):
    return json.loads(path.read_bytes())


def csv_rows(path):
    with path.open(encoding="utf-8-sig",newline="") as f:
        return list(csv.DictReader(f))


def validate(out):
    if not __debug__:
        raise RuntimeError("Assertions required")
    gate = read(out/"preflight.json")
    # Only the exact archived preflight/report pair may use the five historical files.
    # Current exports must match the working rules and the R25 catalog binding.
    frozen = {}
    if sha256((out/"preflight.json").read_bytes()).hexdigest() == "549171fc75f200e3047c18ac4f676aea1a83d7d9452cf157c5a88f7c1b3d246e":
        assert sha256((out/"dev/report.json").read_bytes()).hexdigest() == "eee8f96eb5b402956844561b35bf2957e833f7dca375bd0738053f890b7e14aa"
        frozen = read(ROOT/"backend/evaluation/history/r22.json")
        assert set(frozen) == {"rules/branch_catalogs.json","rules/branch_matrix.json","rules/ranking.json",
                               "backend/evaluation/scoring.py","backend/app/t02/template.txt"}
        print("R22 historical preflight: checking 5 superseded blobs against original pins")
    else:
        assert "backend/evaluation/inputs-r25.jsonl" in gate["pins"]
    archived27 = sha256((out/"preflight.json").read_bytes()).hexdigest() == (
        "82a56a15587600913dad526ed39f5301bc2cf4ad52be7ebc3f458d8a85772f83")
    if archived27:
        assert sha256((out/"dev/report.json").read_bytes()).hexdigest() == (
            "a5d629ecf944688b46fe216cb62c35eba0df5a5965576a4fad0543331d0c3e77")
    if archived27 or frozen:
        previous = read(ROOT/"backend/evaluation/history/pre35.json")
        assert set(previous) == {"backend/app/model_adapter.py","backend/evaluation/strategies.py"}
        frozen.update(previous)
    assert gate["version"]=="r22.dev.2"
    assert gate["t01_checkout_hashes"]==[
        "63d4f8ccfcf59596cd3b4ba9ccfc3e1ab9d518a5340c9609fb603086159713e1",
        "f0677e877e25b6866ae7d461b1b11d4aaeef0afedc1651707d423218e59aff9f"]
    assert gate["status"]=="BLOCKED" and gate["formal_scores"] is None
    assert gate["requests"]==gate["sample_count"]==0 and "NO_UNSEEN_EVENTS" in gate["blockers"]
    assert gate["seed"]==20261213 and gate["timeout_ms"]==8000 and gate["vision_ms"]==3000
    assert {"rules/action_costs.json","rules/branch_catalogs.json","backend/evaluation/b2.txt",
            "backend/app/t01/template.txt"}<=set(gate["pins"])
    for name,pin in gate["pins"].items():
        path=(ROOT/name).resolve()
        assert path.is_relative_to(ROOT)
        data=frozen[name].encode("utf8") if name in frozen else path.read_bytes()
        if name=="backend/app/t01/template.txt":
            assert sha256(data).hexdigest() in gate["t01_checkout_hashes"]
            data=data.replace(b"\r\n",b"\n")
        if name.endswith((".py",".lock","package-lock.json")):
            data=data.replace(b"\r\n",b"\n")
        assert sha256(data).hexdigest()==pin,name
    pool = read(out/"pool.json")
    old = read(ROOT/"fixtures/cases/holdout_pool/exclusions.json")
    assert pool["eligible"]==len(pool["selected"])==0 and pool["overlap_proof"] is None
    assert len(pool["exclusions"])==160 and pool["frozen"]["groups"]==142
    for r,record in zip(old["decisions"],pool["exclusions"],strict=True):
        assert record["reasons"]==r["excluded"] and "EXPOSED_SCREENING_INDEX" in record["reasons"]
        assert record["scope"]==r["scope"]
        for key,label in [("note_id","note_digest"),("group_id","event_digest")]:
            assert sha256(str(r[key]).encode()).hexdigest()==record[label]
    sample=read(out/"draw.json")
    assert sample["seed"]==gate["seed"] and sample["formal_population"]==0
    assert sample["strata"]=={k:dict(pool=[],picked=[],status="MISSING")
                              for k in ("NO_FOLLOWUP","CLOSE_ONLY","MATCHED")}
    check(out/"dev")
    report=read(out/"dev/report.json")
    cards=report["cards"]
    assert len({(r["case_id"],r["strategy"]) for r in cards})==45
    for row,r,c in zip(csv_rows(out/"cases.csv"),report["runs"],cards,strict=True):
        assert row["view"]==c["case_id"] and row["strategy"]==r["strategy"]
        assert row["status"]==c["status"] and row["state"]==c["actual"] and row["pool"]==c["denominator"]
        assert row["input_fingerprint"]==r["input_fingerprint"] and int(row["cost"])==r["total_cost"]
        assert row["actions"].split("|")==r["guarded"]["pending_actions"] and row["exclusion"]==c["reply_exclusion"]
        assert row["missing"]=="|".join(c["missing"]) and row["errors"]=="|".join(c["failures"])
        assert row["degraded"]=="|".join(r["degraded"]) and int(row["requests"])==r["network_calls"]
        assert float(row["ms"])==r["elapsed_ms"] and int(row["fixtures"])==sum(s["fixtures"] for s in r["stages"])
    stats={}
    for row,m in zip(csv_rows(out/"metrics.csv"),report["metrics"],strict=True):
        p,s,k=m["pool"],m["strategy"],m["name"]
        assert (p,s,k)==(row["pool"],row["strategy"],row["metric"])
        n,d=int(row["n"]),int(row["d"])
        assert (n,d)==(m["numerator"],m["denominator"])
        assert row["percent"]==("N/A" if not d or k.endswith("_count") else f"{100*n/d:.2f}")
        assert row["details"]=="|".join(m["excluded"])
        chosen=[]
        for c in cards:
            if (c["denominator"],c["strategy"])!=(p,s) or c["status"]=="SKIPPED":
                continue
            state=c["actual"]
            if k in ("invalid_ask","ask_precision") and state!="ASK": continue
            if k=="correct_direct" and state!="DIRECT": continue
            if k=="weak_narrowing" and not c["weak"]: continue
            if k.endswith("reply_accuracy") and not c["reply_event"]: continue
            chosen.append(c["case_id"])
        assert row["cases"]=="|".join(chosen)
        if k=="action_accuracy":
            stats[p,s]=None if not d else n/d
    deltas=csv_rows(out/"delta.csv")
    assert len(deltas)==len({(r["pool"],r["comparison"]) for r in deltas})==16
    for row in deltas:
        p,s=row["pool"],row["comparison"]
        assert s!="Main"
        base=stats[p,s]
        assert row["main_minus_pp"]==("N/A" if base is None else f"{100*(stats[p,'Main']-base):.2f}")
        assert row["scope"]==("CONTRACT_ONLY" if base is None else "DEV_ONLY")
    print("PASS R22 read-only: 160 exclusions, 3 empty strata, 45 rows, 280 metrics, 16 deltas")


if __name__=="__main__":
    validate(Path(sys.argv[1]))
