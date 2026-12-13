"""Regenerate development results only. Formal gate lives in scripts.formal_r22."""
import argparse
import csv
import json
from pathlib import Path
import subprocess
import sys
from uuid import uuid4
from backend.evaluation.holdout import audit, preflight, sample_strata, SEED
from scripts.verify_r21 import execute, offline


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2)+"\n", encoding="utf8", newline="\n")


def table(path, rows):
    with path.open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]),lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def publish(out, report):
    save(out/"pool.json",audit())
    gate = preflight()
    save(out/"preflight.json",gate)
    assert gate["sample_count"]==0 and gate["status"]=="BLOCKED"
    save(out/"draw.json",dict(seed=SEED,formal_population=0,strata=sample_strata([])))
    rows = []
    for m in report.metrics:
        scope = [c for c in report.cards if (c.denominator,c.strategy)==(m.pool,m.strategy)]
        skip = {a.split(":")[0] for a in m.excluded}
        include = [c.case_id for c in scope if c.case_id not in skip]
        if m.name.endswith("_eligible_count"):
            include = [c.case_id for c in scope if c.status in ("PASS","FAIL")]
        rows.append(dict(pool=m.pool,strategy=m.strategy,metric=m.name,n=m.numerator,d=m.denominator,
                         percent="N/A" if m.ratio is None else f"{m.ratio*100:.2f}",
                         cases="|".join(include),details="|".join(m.excluded)))
    table(out/"metrics.csv",rows)
    cases = []
    for run,card in zip(report.runs,report.cards,strict=True):
        cases.append(dict(view=run.case_id,pool=card.denominator,strategy=run.strategy,
                          status=card.status,state=card.actual,cost=run.total_cost,
                          actions="|".join(run.guarded.pending_actions),missing="|".join(card.missing),
                          exclusion=card.reply_exclusion,errors="|".join(card.failures),
                          degraded="|".join(run.degraded),requests=run.network_calls,
                          fixtures=sum(t.fixtures for t in run.stages),ms=run.elapsed_ms,
                          input_fingerprint=run.input_fingerprint))
    table(out/"cases.csv",cases)
    rates = {(m.pool,m.strategy):m.ratio for m in report.metrics if m.name=="action_accuracy"}
    deltas = []
    for (pool,name),rate in rates.items():
        if name=="Main":
            continue
        delta = (rates[pool,"Main"]-rate)*100 if rate is not None else None
        deltas.append(dict(pool=pool,comparison=name,main_minus_pp="N/A" if delta is None else f"{delta:.2f}",
                           scope="DEV_ONLY" if delta is not None else "CONTRACT_ONLY"))
    table(out/"delta.csv",deltas)
    print("BLOCKED", gate["blockers"])
    print("PASS development only",len(cases),len(rows),len(deltas))


def main():
    if not __debug__:
        raise SystemExit("Assertions required")
    ap=argparse.ArgumentParser()
    ap.add_argument("--out",type=Path,default=Path("artifacts")/("r22-"+uuid4().hex[:10]))
    args=ap.parse_args()
    out=args.out.resolve()
    out.mkdir(parents=True,exist_ok=False)
    print("OUTPUT",out)
    sys.addaudithook(offline)
    report=execute(out/"dev",SEED)
    publish(out,report)
    subprocess.run([sys.executable,"-X","utf8","scripts/check_r22.py",out],check=True)


if __name__=="__main__":
    main()
