"""R11 production cutoffs, diagnostics, and persistence checks."""
import json
import sqlite3
from itertools import permutations
from time import monotonic
from unittest.mock import Mock

import pytest
from fastapi import Response

from backend import main
from backend.app import ranker, t02, action_costs
from backend.app.routing import check_plan, preflight, route
from backend.app.schemas import QuestionCandidate, ReviewInput, canonical_json, input_fingerprint
from backend.app.validator import Proof
from backend.tests.test_workbench import local_db
from scripts.reprice_r11 import compute
from scripts.verify_r11 import works_experiment

from backend.app.offline import replay
from backend.app.snapshots import Snapshots
from backend.app.t02.gate import observer_drill


@pytest.mark.parametrize("scene,winner", [("public", None), ("verified", "q_location"), ("east", "q_location")])
def test_auditable_winner(scene, winner):
    store = Snapshots()
    r = observer_drill(store) if scene == "verified" else store.initial(5598799 if scene == "public" else "CN-01")
    audit = {}
    p = replay(r, audit=audit)
    rank = audit["plan"]["ranking"]
    assert rank["winner"] == winner == p.decision.question_id
    assert rank["full_actions"] == p.decision.pending_actions == ["L0","LN","T","R"]
    assert rank["total_cost"] == 4 and r.asked_count == 0
    assert audit["t02"]["fixture_calls"] == int(bool(winner))
    assert not p.decision.withdrawn_action_ids
    if winner:
        q, = rank["scores"]
        assert q["min_informative_gain"] == 1
        assert [x["gain"] for x in q["branch_matrix"]] == [1,1,0,0,0,0,0]
    else:
        assert rank["scores"] == [] and rank["reason"] == "RESPONDER_CAPABILITY_UNKNOWN"

@pytest.fixture
def scene():
    audit = {}
    p = replay(observer_drill(Snapshots()), audit=audit)
    return p, audit


def run_diag(*qs,blocker=None):
    return ranker.compare(qs, list(action_costs.FULL_ACTIONS), ["o1"], blocker)


def test_b1_production_and_date_control(scene):
    p, audit = scene
    rank = audit["plan"]["ranking"]
    q1, q2 = p.candidate, ranker.date_control(["o1"])
    scores, order = run_diag(q2, q1)
    assert [s.min_informative_gain for s in scores]==[0,1]
    assert order==["q_location"] and rank["diagnostic"]==[scores[0].model_dump(mode="json")]
    assert not run_diag(q2)[1] and scores[0].reason=="NO_INFORMATIVE_GAIN"
    for s in scores:
        for row in s.branch_matrix:
            if row.tier=="DEGRADED_FALLBACK" or row.branch_id=="DATE_ONLY":
                assert row.remaining_actions==["L0","LN","T","R"] and row.gain==0 and row.remaining_cost==4
            else:
                assert row.remaining_actions==["L0","T","R"] and row.gain==1 and row.remaining_cost==3
    assert rank["order"]==order and len(audit["t02"]["candidates"])==1
    assert "q_date" not in canonical_json(p) and "q_date" not in canonical_json(audit["t02"])
    assert p.handoff.question.question_id==p.decision.question_id==order[0]
    print("PASS Q1 min=1 Q2 min=0; five fallback rows each retain 4")


def test_e2():
    result = works_experiment()
    assert result["rejected"]["score"] is None and "MISSING_REQUIRED_BRANCH" in result["rejected"]["reason"]
    assert result["computed"]["scores"][0]["min_informative_gain"]==1
    assert result["computed"]["scores"][0]["reason"]=="HIGH_OBSTRUCTION_RISK"
    assert result["plan"]["ranking"]["winner"] is None
    assert result["computed"]["full_actions"]==["L0","LN","T","R"]
    assert result["production_gate"]["fixture_calls"]==result["production_gate"]["network_calls"]==0


def test_permutations_and_difficulty(scene):
    p,_=scene
    w=QuestionCandidate.model_validate(works_experiment()["inputs"]["candidates"][0])
    w.question_id="a_works"
    n=p.candidate.model_copy(update={"question_id":"z"})
    k=p.candidate.model_copy(update={"question_id":"b"})
    for seq in permutations([w,n,k]):
        rows,order=run_diag(*seq)
        external=compute([q.model_dump() for q in seq],list(action_costs.FULL_ACTIONS),["o1"])
        assert external["order"]==order==["b","z","a_works"]
        assert [r.difficulty for r in rows]==[4,3,3]
    print("PASS 6 permutations -> b,z,a_works")


@pytest.mark.parametrize("fault",["empty_info","unknown","missing","duplicate","swap","mixed","empty_fallback"])
def test_invalid_catalog_cannot_score(scene,fault):
    q=scene[0].candidate.model_copy(deep=True)
    info, fallback=q.informative_branches,q.fallback_branches
    if fault=="empty_info":
        info.clear()
    elif fault=="unknown":
        info[0]="INVENTED"
    elif fault=="missing":
        fallback.remove("PARTIAL")
    elif fault=="duplicate":
        fallback.append("PARTIAL")
    elif fault=="swap":
        info[0],fallback[0]=fallback[0],info[0]
    elif fault=="mixed":
        info.append("PARTIAL")
    else:
        fallback.clear()
    with pytest.raises(ValueError,match="MISSING_REQUIRED_BRANCH"):
        run_diag(q)
    with pytest.raises(ValueError,match="MISSING_REQUIRED_BRANCH"):
        compute([q.model_dump()],list(action_costs.FULL_ACTIONS),["o1"])


@pytest.mark.parametrize("field",["informative_branches","fallback_branches"])
def test_absent_branch_array_has_specific_error(scene,field,monkeypatch):
    p,a=scene
    q=p.candidate.model_dump()
    del q[field]
    monkeypatch.setattr(t02,"fixture",lambda _:canonical_json(dict(note_id=p.review.note_id,candidates=[q])))
    result=replay(p.review,audit=a)
    assert result.decision.state=="WAIT" and not a["plan"]["ranking"]["scores"]
    assert a["t02"]["checks"][0]["code"]=="MISSING_REQUIRED_BRANCH"


@pytest.mark.parametrize("field",["gain","difficulty","order","state","branch_matrix","remaining_actions"])
def test_model_cannot_rank(scene,field,monkeypatch):
    p,a=scene
    q=dict(p.candidate.model_dump(),**{field:1})
    monkeypatch.setattr(t02,"fixture",lambda _:canonical_json(dict(note_id=p.review.note_id,candidates=[q])))
    result=replay(p.review,audit=a)
    assert result.decision.state=="WAIT" and result.decision.question_id is None
    assert a["plan"]["total_cost"]==4 and not result.decision.withdrawn_action_ids
    assert result.handoff.evidence==p.handoff.evidence and not a["plan"]["ranking"]["scores"]


@pytest.mark.parametrize("bad",["deleted","misspelled","unbound","unsafe"])
def test_fail_closed_fallback(scene,monkeypatch,bad):
    registry,policy=ranker.load_policy()
    if bad=="deleted":
        policy["handlers"].pop("PARTIAL")
    elif bad=="misspelled":
        policy["handlers"]["PARTIAL"]="drop"
    elif bad=="unbound":
        monkeypatch.delitem(ranker.HANDLERS,"retain_all")
    else:
        monkeypatch.setitem(ranker.HANDLERS,"retain_all",lambda items:[x for x in items if x!="LN"])
    with pytest.raises(ValueError,match="UNSAFE_FALLBACK"):
        ranker.score(scene[0].candidate,registry,policy,list(action_costs.FULL_ACTIONS))


@pytest.mark.parametrize("file",["cost","policy","catalog"])
def test_hash_pins(scene,monkeypatch,tmp_path,file):
    if file=="catalog":
        from backend.app.t02 import validation
        (tmp_path/"rules").mkdir()
        (tmp_path/"rules/branch_catalogs.json").write_text("{}")
        monkeypatch.setattr(validation,"ROOT",tmp_path)
    else:
        module,attr=(action_costs,"FILE") if file=="cost" else (ranker,"RULE_FILE")
        raw=getattr(module,attr).read_text(encoding="utf8")
        f=tmp_path/"tampered.json"
        f.write_text(raw.replace('"cost": 1','"cost": 9').replace('"date": 1','"date": 0'),encoding="utf8")
        monkeypatch.setattr(module,attr,f)
    with pytest.raises(ValueError,match="MISMATCH"):
        run_diag(scene[0].candidate)


def test_deduplication_and_bad_references(scene):
    q=scene[0].candidate
    assert action_costs.cost(["L0","LN","LN","T","R"])==4
    assert compute([q.model_dump()],["L0","LN","T","R","T"],["o1"])["total_cost"]==4
    with pytest.raises(ValueError,match="DUPLICATE_ID"):
        run_diag(q,q)
    with pytest.raises(ValueError,match="INVALID_EVIDENCE_REFS"):
        run_diag(q.model_copy(update={"evidence_refs":["b3"]}))


@pytest.mark.parametrize("key",["winner","gain","cost","handler","refs","version","diagnostic","order","scope","cutoff","other"])
def test_forgery_rejected_at_write(scene,key):
    p,a=scene
    r=a["plan"]["ranking"]
    s=r["scores"][0]
    if key=="winner":
        r["winner"]="q_date"
    elif key=="gain":
        s["min_informative_gain"]=4
    elif key=="cost":
        s["branch_matrix"][0]["remaining_cost"]=0
    elif key=="handler":
        s["branch_matrix"][2]["handler"]="project"
    elif key=="refs":
        s["evidence_refs"]=["b3"]
    elif key=="version":
        r["rule_version"]="old"
    elif key=="diagnostic":
        r["diagnostic"][0]["reason"]="QUALIFIED"
    elif key=="order":
        r["order"]=["q_date"]
    elif key=="scope":
        r["input_fingerprint"]=Snapshots().initial(5598799).input_fingerprint
    elif key=="cutoff":
        r["cutoff_utc"]="2027-01-01T00:00:00Z"
    else:
        r["note_id"]=4927158
    with pytest.raises(ValueError):
        check_plan(p,a,Proof.model_validate(a["proof"]))


def test_budget_guard_and_preflight_recheck(scene,monkeypatch):
    p,a=scene
    raw=dict(p.review.model_dump(mode="json"),asked_count=1)
    used=ReviewInput.model_validate(dict(raw,input_fingerprint=input_fingerprint(raw)))
    spy=Mock(side_effect=AssertionError("generation forbidden"))
    monkeypatch.setattr(t02,"invoke",spy)
    t=t02.generate(used,p.extraction,"used",monotonic()+2)
    _,q,plan=route(used,p.extraction,t02=t,run_id="used")
    assert plan.state=="WAIT" and not q and plan.ranking.reason=="NO_ANSWER_BUDGET"
    assert plan.total_cost==4 and not plan.ranking.scores
    r=Snapshots().initial(5587611)
    facts=replay(r).extraction
    signals,_,_,_=preflight(r,facts)
    with pytest.raises(ValueError,match="PRECHECK_MISMATCH"):
        ranker.SingleQuestionRanker.select(r,facts,"CONTINUE",signals,a["t02"],a["run_id"])
    spy.assert_not_called()


def test_sqlite_rank_and_atomic_failure(local_db):
    view=main.handoff("5598799-drill",Response())
    with sqlite3.connect(local_db) as db:
        raw,decision,plan,winner=db.execute("""select ranking_json,decision_json,plan_json,winner
            from ranking_runs join evidence_runs using(run_id) join action_runs using(run_id)""").fetchone()
        assert json.loads(raw)==view.plan.ranking.model_dump(mode="json")==json.loads(plan)["ranking"]
        assert winner==json.loads(decision)["question_id"]==view.handoff.question.question_id
        db.execute("CREATE TRIGGER stop BEFORE INSERT ON t05_runs BEGIN SELECT RAISE(ABORT,'late'); END;")
    with pytest.raises(main.HTTPException,match="AUDIT_UNAVAILABLE"):
        main.handoff("CN-01",Response())
    with sqlite3.connect(local_db) as db:
        for table in ("review_runs","evidence_runs","action_runs","t01_runs","t02_runs","t05_runs","ranking_runs"):
            assert db.execute("select count(*) from "+table).fetchone()==(1,)


def test_reserved_diagnostic_id_is_never_a_winner(scene,monkeypatch):
    p,a=scene
    bad=dict(p.candidate.model_dump(), question_id="q_date")
    monkeypatch.setattr(t02,"fixture",lambda _:canonical_json(dict(note_id=p.review.note_id,candidates=[bad])))
    result=replay(p.review,audit=a)
    assert result.decision.question_id is None and result.handoff.state=="WAIT"
    assert a["t02"]["checks"][0]["code"]=="RESERVED_DIAGNOSTIC_ID"
    assert not a["plan"]["ranking"]["diagnostic"]


def test_repeated_action_cannot_inflate_matrix(scene):
    scores,_=ranker.compare([scene[0].candidate],["L0","LN","T","R","LN"],["o1"])
    assert scores[0].min_informative_gain==1
    assert scores[0].branch_matrix[2].remaining_actions==["L0","LN","T","R"]
