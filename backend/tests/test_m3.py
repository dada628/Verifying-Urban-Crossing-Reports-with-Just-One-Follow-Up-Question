"""R12: the matrix displayed, approved and saved must be the same object by value."""
import json
import sqlite3
from itertools import permutations

import pytest
from fastapi import Response

from backend import main
from backend.app import matrix, ranker
from backend.app.routing import check_plan
from backend.app.schemas import evaluate
from backend.app.validator import Proof
from backend.tests.test_workbench import local_db
from backend.app.offline import replay
from backend.app.snapshots import Snapshots
from backend.app.t02.gate import observer_drill


@pytest.mark.parametrize("scene",["around","east"])
def test_complete_winner_contract(scene):
    s=Snapshots()
    r=observer_drill(s) if scene=="around" else s.initial("CN-01")
    audit={}
    p=replay(r,audit=audit)
    rank=audit["plan"]["ranking"]
    rows=rank["scores"][0]["branch_matrix"]
    assert p.decision.model_dump(mode="json")["branch_matrix"]==rows
    for b in rows:
        assert b["name"] and b["condition"] and b["strategy"]
        assert b["full_actions"]==p.decision.pending_actions and b["total_cost"]==4
        assert b["rule_version"]==rank["rule_version"] and b["question_id"]==p.decision.question_id
        assert b["evidence_refs"]==p.candidate.evidence_refs
        assert b["remaining_cost"]+b["gain"]==b["total_cost"]


@pytest.fixture
def captured():
    a = {}
    p = replay(observer_drill(Snapshots()),audit=a)
    return p,a,Proof.model_validate(a["proof"])


@pytest.mark.parametrize("key,value", [
    ("name","虚构"),("strategy","删除全部"),("condition","可不提供日期"),("tier","INFORMATIVE"),
    ("catalog_id","cat_date_1.0"),("matrix_version","forged"),("question_id","q_date"),
    ("rule_version","stale"),("total_cost",3),("full_actions",["LN"]),("remaining_actions",["LN"]),
    ("evidence_refs",["o2","o3"]),("gain",1),("remaining_cost",3),("handler","project")
])
@pytest.mark.parametrize("target",["decision","production","diagnostic"])
def test_write_matrix_tamper(captured,key,value,target):
    p,a,proof = captured
    if target=="decision":
        setattr(p.decision.branch_matrix[2],key,value)
    else:
        rank=a["plan"]["ranking"]
        row=rank["scores" if target=="production" else target][0]["branch_matrix"][2]
        if target=="diagnostic":
            value={"catalog_id":"cat_nearby_location_1.0","question_id":"q_location"}.get(key,value)
        assert row[key]!=value
        row[key]=value
    with pytest.raises(ValueError):
        check_plan(p,a,proof)


def test_no_legacy_downgrade(captured):
    p,a,proof = captured
    p.decision.branch_matrix=evaluate(p.candidate)
    with pytest.raises(ValueError,match="ACTION_PLAN_MISMATCH"):
        check_plan(p,a,proof)


@pytest.mark.parametrize("key,value", [("cutoff_utc","2030-01-01T00:00:00Z"),
                                      ("note_id","CN-01"),("input_fingerprint","sha256:"+"0"*64)])
def test_receipt_scope(captured,key,value):
    p,a,proof = captured
    a["t02"]["gate"][key]=value
    with pytest.raises(ValueError):
        check_plan(p,a,proof)


def test_manifest_mutation(captured,monkeypatch,tmp_path):
    fake=tmp_path/"matrix.json"
    fake.write_bytes(matrix.FILE.read_bytes()+b" ")
    monkeypatch.setattr(matrix,"FILE",fake)
    with pytest.raises(ValueError,match="MATRIX_POLICY_MISMATCH"):
        check_plan(*captured)


def test_primary_sort_key_is_stronger_than_difficulty(captured):
    # Only a comparator probe. A gain of two cannot enter production under the v1 catalogs.
    row=ranker.Score.model_validate(captured[1]["plan"]["ranking"]["scores"][0])
    high=row.model_copy(update=dict(question_id="z",min_informative_gain=2,difficulty=9))
    easy=row.model_copy(update=dict(question_id="a",difficulty=1))
    for seq in permutations([row,high,easy]):
        assert ranker.order_scores(seq)==["z","a",row.question_id]


@pytest.mark.parametrize("table",["ranking_runs","t02_runs","t05_runs"])
def test_transaction(local_db,table):
    view=main.handoff("5598799-drill",Response())
    tables=("review_runs","evidence_runs","action_runs","t01_runs","t02_runs","t05_runs","ranking_runs")
    with sqlite3.connect(local_db) as db:
        key,raw,decision=db.execute("""select run_id,ranking_json,decision_json
            from ranking_runs join evidence_runs using(run_id)""").fetchone()
        rank=json.loads(raw)
        assert rank==view.plan.ranking.model_dump(mode="json")
        assert json.loads(decision)["branch_matrix"]==rank["scores"][0]["branch_matrix"]
        db.execute(f"CREATE TRIGGER stop BEFORE INSERT ON {table} BEGIN SELECT RAISE(ABORT,'late'); END;")
    with pytest.raises(main.HTTPException,match="AUDIT_UNAVAILABLE"):
        main.handoff("CN-01",Response())
    with sqlite3.connect(local_db) as db:
        for name in tables:
            assert db.execute("select run_id from "+name).fetchall()==[(key,)]
    print("PASS rollback",table,"all seven tables unchanged")
