"""Offline-only development acceptance. No external input paths or holdout selectors."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import random
import sqlite3
import subprocess
import sys
from uuid import uuid4

from backend.evaluation.contracts import EvaluationReport
from backend.evaluation.strategies import run, ROUTES
from backend.evaluation.scoring import cases, score, compare, metrics, PINS
from backend.evaluation.experiments import diagnostics, workflow, challenge
from backend.app.schemas import canonical_json, sha256_json
from scripts.verify_r03 import offline


def save(out, filename, obj):
    with (out/filename).open("x",encoding="utf8",newline="\n") as f:
        json.dump(obj,f,ensure_ascii=False,indent=2,allow_nan=False)
        f.write("\n")


def archive(path, report):
    if path.exists():
        raise FileExistsError(path)
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
          CREATE TABLE runs(id TEXT PRIMARY KEY, case_id TEXT, route TEXT, payload TEXT, UNIQUE(case_id,route));
          CREATE TABLE scores(id TEXT PRIMARY KEY REFERENCES runs(id), payload TEXT);
          CREATE TABLE reports(experiment TEXT PRIMARY KEY,payload TEXT);
          PRAGMA foreign_keys=ON;
        """)
        def insert(row,card):
            db.execute("INSERT INTO runs VALUES(?,?,?,?)",(row.run_id,row.case_id,row.strategy,canonical_json(row)))
            db.execute("INSERT INTO scores VALUES(?,?)",(row.run_id,canonical_json(card)))
        try:
            with db:
                insert(report.runs[0],report.cards[0])
                insert(report.runs[0],report.cards[0])
        except sqlite3.IntegrityError:
            assert all(db.execute("select count(*) from "+t).fetchone()==(0,) for t in ("runs","scores"))
            print("PASS duplicate transaction rolled back")
        else:
            raise AssertionError("uniqueness missing")
        with db:
            for row,card in zip(report.runs,report.cards,strict=True):
                assert (row.case_id,row.strategy)==(card.case_id,card.strategy)
                insert(row,card)
            db.execute("INSERT INTO reports VALUES(?,?)",(report.experiment,canonical_json(report)))
        assert db.execute("PRAGMA integrity_check").fetchone()==("ok",)
        assert db.execute("PRAGMA foreign_key_check").fetchall()==[]
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
        assert db.execute("select count(*) from runs join scores using(id)").fetchone()==(len(report.runs),)
        assert EvaluationReport.model_validate_json(db.execute("select payload from reports").fetchone()[0])==report
        print("PASS SQLite isolated",len(report.runs),"runs and scores")


def stable(row):
    return sha256_json(row.model_dump(mode="json",exclude={"run_id","stages","elapsed_ms"}))


def execute(out, seed):
    experiment = uuid4().hex
    out.mkdir(parents=True,exist_ok=False)
    all_runs, cards, diffs, repeats = [], [], [], []
    data, lanes = {}, {}
    rng=random.Random(seed)
    for item,ref in cases():
        key=item.case_id
        data[key]=(item,ref)
        before=sha256_json(item)
        batch={name:run(item,name,experiment) for name in ROUTES}
        lanes[key]=batch
        for name, row in batch.items():
            all_runs.append(row)
            card=score(item,ref,row)
            cards.append(card)
            print(card.status,key,name,card.actual,"cost",row.total_cost,"violations",card.failures,
                  "excluded",row.excluded,flush=True)
            if name!="Main":
                diffs.append(compare(batch["Main"],row))
        order=list(ROUTES)
        rng.shuffle(order)
        if tuple(order)==ROUTES:
            order.reverse()
        for name in order:
            repeated=run(item,name,experiment)
            a,b=stable(batch[name]),stable(repeated)
            repeats.append(dict(case=key,strategy=name,expected=a,actual=b,run_id=repeated.run_id,
                elapsed_ms=repeated.elapsed_ms,fixture_calls=sum(s.fixtures for s in repeated.stages),
                network_calls=repeated.network_calls,status="PASS" if a==b else "FAIL"))
        assert sha256_json(item)==before
    save(out,"effective_references.json",[ref.model_dump(mode="json") for _,ref in data.values()])
    report=EvaluationReport(experiment=experiment,inputs_hash="sha256:"+PINS["inputs"],
        references_hash="sha256:"+PINS["references"],runs=all_runs,cards=cards,ablations=diffs,metrics=metrics(cards))
    save(out,"report.json",report.model_dump(mode="json"))
    save(out,"order.json",dict(seed=seed,rows=repeats))
    save(out,"ablation.json",[d.model_dump() for d in diffs])
    save(out,"metrics.json",[m.model_dump() for m in report.metrics])
    save(out,"cards.json",[c.model_dump() for c in report.cards])
    archive(out/"development.sqlite",report)
    save(out,"diagnostics.json",diagnostics())
    save(out,"withdrawals.json",workflow())
    negatives=challenge(data,lanes)
    save(out,"negative.json",negatives)
    for row in negatives:
        print(row["status"],row["test_id"],row["expected"],row["actual"])
    print("BLOCKED actual provider validation outside offline run. SKIPPED official evaluation.")
    assert all(x["status"]=="PASS" for x in repeats+negatives)
    assert all(not d.mismatches for d in diffs),diffs
    assert all(c.status==("SKIPPED" if c.strategy=="B2" else "PASS") for c in cards)
    assert all(r.raw and not r.network_calls and not r.repairs for r in all_runs)
    return report


def main():
    if not __debug__:
        raise SystemExit("Assertions required")
    ap=argparse.ArgumentParser()
    ap.add_argument("--out",type=Path)
    ap.add_argument("--seed",type=int,default=20261213)
    args=ap.parse_args()
    out=(args.out or Path("artifacts")/("r21-"+uuid4().hex[:10])).resolve()
    print("OUTPUT",out,flush=True)
    sys.addaudithook(offline)
    report=execute(out,args.seed)
    subprocess.run([sys.executable,"-X","utf8",Path(__file__).with_name("check_r21.py"),out],check=True)
    print("PASS DEVELOPMENT ONLY",report.experiment,sha256_json(report))


if __name__=="__main__":
    main()
