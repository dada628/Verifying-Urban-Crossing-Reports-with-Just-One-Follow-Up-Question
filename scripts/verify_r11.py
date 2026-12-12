"""R11 offline acceptance. Q2 and COVERAGE-WORKS-01 stay out of the production question pool."""
import argparse
from copy import deepcopy
from pathlib import Path
import sys
from time import monotonic
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.app import ranker, t02
from backend.app.routing import route
from backend.app.schemas import (Handoff, LockReceipt, QuestionCandidate, ReviewInput,
                                 canonical_json, input_fingerprint)
from backend.app.snapshots import ROOT, Snapshots
from backend.app.t01.validation import SUMMARIES, merge
from backend.app.t02.gate import Attestation, observer_drill, verify_site
from backend.app.validator import text_input
from scripts.reprice_r11 import compute, report, require
from scripts.verify_r03 import offline
from scripts.verify_r08 import capture, save
from scripts.verify_r10 import CASES


def reconcile(inputs, scores, order):
    result = compute(**inputs)
    require(result["scores"]==[s.model_dump(mode="json") for s in scores] and result["order"]==order,
            "MATRIX_MISMATCH")
    return result


def date_experiment(record):
    audit = record["audit"]
    q1, = audit["t02"]["candidates"]
    q2 = ranker.date_control(q1["evidence_refs"])
    inputs = dict(matrix_version="matrix-1.0", candidates=[q1,q2.model_dump()],full=audit["proof"]["pending_actions"],
                  evidence=audit["proof"]["support_refs"])
    rows, order = ranker.compare([QuestionCandidate.model_validate(q1),q2],inputs["full"],inputs["evidence"])
    result = reconcile(inputs,rows,order)
    assert result["winner"]=="q_location" and order==["q_location"]
    assert {s.question_id:s.min_informative_gain for s in rows}=={"q_location":1,"q_date":0}
    controls = audit["plan"]["ranking"]["diagnostic"]
    assert controls==[r for r in result["scores"] if r["question_id"]=="q_date"]
    assert len(audit["t02"]["candidates"])==1 and audit["plan"]["ranking"]["order"]==order
    return dict(mode="DIAGNOSTIC_ONLY",gate=audit["t02"]["gate"],inputs=inputs,computed=result)


def works_experiment():
    stamp = "2026-12-10T08:00:00Z"
    quote = "施工围挡遮住原点，行人沿临时行人绕行通道绕行"
    raw = dict(note_id="CN-1101",cutoff_utc=stamp,source_tag="SYNTHETIC_DRILL",
               coordinates=dict(lat=31.2,lon=121.4),object_refs=[],attachment_refs=[],asked_count=0,
               allowed_segments=[dict(segment_id="site",event="opened",visible_at_utc=stamp,text=quote)],
               responder_context=dict(observation_capability="verified_on_site"))
    r = ReviewInput.model_validate(dict(raw,input_fingerprint=input_fingerprint(raw)))
    site = Attestation(note_id=r.note_id,cutoff_utc=stamp,input_fingerprint=r.input_fingerprint,
                       evidence_id="works-site",provenance="E2 合成到场条件",observer_id="simulated",
                       source_tag=r.source_tag.value,object_refs=[],coordinates=r.coordinates,on_site=True,
                       can_identify=True,sector="around",radius_m=30,observed_at=stamp,visible_at=stamp)
    assert verify_site(r,r.input_fingerprint,site,"around",stamp)=="ELIGIBLE"
    obs = dict(id="o1",kind="WORKS_CLUE",summary=SUMMARIES["WORKS_CLUE"],source_level="REPORTER_CLAIM",
               refs=[dict(segment_id="site",quote=quote)])
    facts = merge(text_input(r,canonical_json(dict(note_id=r.note_id,cutoff_utc=stamp,scope="CROSSING",
                  observations=[obs],obstruction_hint=True,unknowns=["position","site_visibility"]))))
    with patch.object(t02,"invoke",side_effect=AssertionError("T02 invoked")) as spy:
        receipt = t02.generate(r,facts,"works",monotonic()+2)
        _, candidate, plan = route(r,facts,t02=receipt,run_id="works")
        spy.assert_not_called()
    assert not candidate and not receipt.candidates and not plan.ranking.scores
    assert plan.reason=="HIGH_OBSTRUCTION_RISK" and plan.state=="WAIT" and plan.total_cost==4
    assert {risk.reason for risk in plan.risks}=={"BARRIER","TEMPORARY_PATH"}
    q = QuestionCandidate(question_id="q_works",catalog_id="cat_works_location_1.0",missing_fact="works_location",
        zh="施工期间，这个路口同一处过街设施的实际位置在哪里？",
        en="Where is the same crossing at this junction during construction?",
        responder_requirement="首报时亲历同一路口及邻近路段",evidence_refs=["o1"],
        input_hints_zh=t02.ZH,input_hints_en=t02.EN,
        informative_branches=["SAME_CROSSING_RELOCATED","ORIGINAL_CROSSING_CONFIRMED"],
        fallback_branches=["PARTIAL_SITE_OBSERVATION","NO_REPLY","WRONG_OR_UNRELATED","UNVERIFIABLE","CONFLICT"])
    bad = deepcopy(q)
    bad.fallback_branches.remove("PARTIAL_SITE_OBSERVATION")
    inputs = dict(matrix_version="matrix-1.0", candidates=[q.model_dump()],full=plan.ranking.full_actions,evidence=plan.support_refs,
                  blocked=plan.reason)
    try:
        ranker.compare([bad],inputs["full"],inputs["evidence"],inputs["blocked"])
    except ValueError as exc:
        assert "MISSING_REQUIRED_BRANCH" in str(exc) and "PARTIAL_SITE_OBSERVATION" in str(exc)
        rejected = dict(input=bad.model_dump(),reason=str(exc),score=None,winner=None)
    else:
        raise AssertionError("incomplete branch was scored")
    try:
        compute(**dict(inputs,candidates=[bad.model_dump()]))
    except ValueError as exc:
        assert str(exc)=="MISSING_REQUIRED_BRANCH"
    else:
        raise AssertionError("reprice accepted incomplete set")
    scores, order = ranker.compare([q],inputs["full"],inputs["evidence"],inputs["blocked"])
    result = reconcile(inputs,scores,order)
    assert scores[0].min_informative_gain==1 and not order and result["winner"] is None
    return dict(mode="SYNTHETIC_DIAGNOSTIC",review=r.model_dump(mode="json"),site=site.model_dump(),
                extraction=facts.model_dump(),production_gate=receipt.model_dump(),plan=plan.model_dump(mode="json"),
                rejected=rejected,inputs=inputs,computed=result)


def main(out):
    sys.addaudithook(offline)
    out.mkdir(parents=True,exist_ok=True)
    store, data = Snapshots(), ROOT/"backend/tests/data"
    summary = []
    for key, state, gate in CASES:
        if key.endswith("-B"):
            lock = LockReceipt.model_validate_json((data/"lock.json").read_bytes())
            assert first==lock.draft_fingerprint
            review = store.after_lock(lock,Handoff.model_validate_json((data/"t04.json").read_bytes()))
        elif key.endswith("-drill"):
            review = observer_drill(store)
        else:
            review = store.initial(key if key.startswith("CN") else int(key.split("-")[0]))
        with patch.object(t02,"fixture",wraps=t02.fixture) as spy, patch.object(t02,"request_completion") as net:
            record = capture(review)
            net.assert_not_called()
        if key.endswith("-A"):
            first = record["draft_fingerprint"]
        a,p = record["audit"],record["packet"]
        rank = a["plan"]["ranking"]
        receipt = a["t02"]
        inputs = dict(matrix_version="matrix-1.0", candidates=receipt["candidates"],full=a["proof"]["pending_actions"],
                      evidence=a["proof"]["support_refs"])
        result = compute(**inputs)
        assert all(rank[k]==v for k,v in result.items())
        assert rank["state"]==p["decision"]["state"]==p["handoff"]["state"]==state
        assert rank["winner"]==p["decision"]["question_id"] and rank["gate"]==gate
        assert rank["input_fingerprint"]==review.input_fingerprint
        assert rank["total_cost"]==a["plan"]["total_cost"] and not p["decision"]["withdrawn_action_ids"]
        assert spy.call_count==receipt["fixture_calls"]==int(gate=="ELIGIBLE")
        assert not any(receipt[k] for k in ("sent","replies","network_calls")) and rank["asked_count"]==0
        if key.endswith("-drill"):
            control=date_experiment(record)
            save(out,"B1",control)
            report("B1 diagnostic",control["computed"])
        report(key,result)
        summary.append(dict(case=key,state=state,gate=gate,calls=spy.call_count,cost=rank["total_cost"],
                            winner=rank["winner"],source=rank["source_tag"]))
        save(out,key,dict(inputs=inputs,computed=result,**record))
    works = works_experiment()
    save(out,"COVERAGE-WORKS-01",works)
    print("E2 rejected",works["rejected"]["reason"])
    report("E2 isolated",works["computed"])
    save(out,"summary",summary)
    print("PASS 9 views + B1/E2 diagnostic, 2 fixture calls, no network/sends/replies, E2 T02 calls 0")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,default=Path("artifacts/r11-verify"))
    main(parser.parse_args().out)
