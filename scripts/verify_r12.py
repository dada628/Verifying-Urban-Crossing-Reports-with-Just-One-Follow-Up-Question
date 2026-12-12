"""M3 six-group regression. Assertions stay outside production inputs and the question pool."""
from argparse import ArgumentParser
from hashlib import sha256
from itertools import permutations
import json
from pathlib import Path
from random import Random
import sys
from time import monotonic
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app import ranker, t02
from backend.app.routing import route
from backend.app.schemas import (QuestionCandidate, ReviewInput, ReviewPacket, canonical_json,
                                 input_fingerprint, resolve_state)
from backend.app.t02 import gate
from scripts.check_m3 import FULL, hand, inspect
from scripts.m3_sampling import SEED
from scripts.reprice_r11 import compute
from scripts.verify_r08 import save
from scripts.verify_r10 import CASES
from scripts.verify_r11 import main as baseline, reconcile


def get(out, name):
    return json.loads((out/(name+".json")).read_bytes())


def context(key, r, t):
    return dict(frozen_input=key+".json", source=r["source_tag"], cutoff=r["cutoff_utc"],
                fingerprint=r["input_fingerprint"], qualification=t["gate"], asked_count=r["asked_count"],
                fixture_calls=0, network_calls=0, sent=0, mode="ISOLATED_DIAGNOSTIC")


def record(rows, group, key, ctx, candidates, scores, expected, actual, **details):
    diffs = {k:dict(expected=v, actual=actual.get(k)) for k,v in expected.items()
             if k not in actual or actual[k]!=v}
    passed = not diffs
    rows.append(dict(group=group, id=key, **ctx, candidates=candidates,
                     catalogs=[q["catalog_id"] for q in candidates], scores=scores,
                     expected=expected, actual=actual, assertions={k:k not in diffs for k in expected},
                     differences=diffs, passed=passed, details=details))
    print("PASS" if passed else "FAIL",group,key,actual.get("state"),actual.get("reason"),
          "calls",ctx["fixture_calls"],"asked",ctx["asked_count"], "diff",diffs)


def production(out, rows):
    direct = {"5522687":["LN"], "5625401":["L0"], "CN-02":["L0"]}
    original = get(out,"5598799")["packet"]["review"]
    for key,state,reason in CASES:
        x = get(out,key)
        p, a = x["packet"], x["audit"]
        r,d,h,t = p["review"],p["decision"],p["handoff"],a["t02"]
        rank = a["plan"]["ranking"]
        ctx = context(key,r,t)
        ctx.update(mode="PRODUCTION_OFFLINE",fixture_calls=t["fixture_calls"],network_calls=t["network_calls"],
                   sent=t["sent"],preflight=a["plan"]["gate"])
        ask = state=="ASK"
        expected = dict(state=state,reason="SELECTED" if ask else reason,gate=reason,
                        winner="q_location" if ask else None,actions=direct.get(key,FULL),
                        cost=1 if state=="DIRECT" else 4,calls=int(ask),network=0,asked=0,sent=0,
                        withdrawn=[],candidates=int(ask),decision_rows=7 if ask else 0,
                        actual_draft_matches=True,production_scores=int(ask))
        actual = dict(state=d["state"],reason=rank["reason"],gate=t["gate"]["reason"],winner=d["question_id"],
                      actions=d["pending_actions"],cost=rank["total_cost"],calls=t["fixture_calls"],
                      network=t["network_calls"],asked=r["asked_count"],sent=t["sent"],withdrawn=d["withdrawn_action_ids"],
                      candidates=len(t["candidates"]),decision_rows=len(d["branch_matrix"]),
                      actual_draft_matches=h["question"] is None,production_scores=len(rank["scores"]))
        if ask:
            q, = t["candidates"]
            s, = rank["scores"]
            actual.update(actual_draft_matches=all(q[k]==h["question"][k] for k in h["question"]),
                          matrix_identical=d["branch_matrix"]==s["branch_matrix"],
                          verified=t["gate"]["verified"],minimum=hand(s)["min_informative_gain"],
                          control_absent="q_date" not in canonical_json([p,t]))
            expected.update(matrix_identical=True,verified=True,minimum=1,control_absent=True)
        if key=="5598799":
            expected["capability"]="unknown"
            actual["capability"]=r["responder_context"]["observation_capability"]
        if key=="5598799-drill":
            expected.update(same_site=True,separate=True,capability="verified_on_site")
            actual.update(same_site=all(r[k]==original[k] for k in ("allowed_segments","coordinates","object_refs",
                          "attachment_refs","cutoff_utc","asked_count")),separate=r["input_fingerprint"]!=original["input_fingerprint"],
                          capability=r["responder_context"]["observation_capability"])
        if key=="CN-01":
            proof=t["gate"]["proof"]
            expected.update(refs=["o2","o3"],east=True,stamp="2026-12-10T01:05:00Z",events=["opened"],
                            proof_matches=True,single=True,hints=True)
            actual.update(refs=q["evidence_refs"],east="以东 30 米" in q["zh"] and "30 m east" in q["en"]
                          and proof["sector"]=="east" and proof["radius_m"]==30,stamp=r["cutoff_utc"],
                          events=[s["event"] for s in r["allowed_segments"]],
                          proof_matches=proof["input_fingerprint"]==r["input_fingerprint"] and proof["on_site"],
                          single=q["zh"].count("？")==q["en"].count("?")==1,
                          hints=q["input_hints_zh"]==t02.ZH and q["input_hints_en"]==t02.EN)
        if key=="CN-02":
            expected.update(visual=["VISUAL_CANDIDATE"],visual_vote=False)
            actual.update(visual=[v["source_level"] for v in p["extraction"]["visual_cues"]],
                          visual_vote="v1" in d["support_refs"])
        group = 6 if key.startswith("CN") else 4 if reason=="HIGH_OBSTRUCTION_RISK" else 1
        record(rows,group,key,ctx,t["candidates"],rank["scores"],expected,actual,
               decision_reason=d["reason_codes"],handoff=h["question"])


def negatives(rows,ctx,p,t,q1,q2,works):
    payload,_ = t02.messages(t02.T02Receipt.model_validate(t).gate,p.extraction)
    info, fallback = q1["informative_branches"], q1["fallback_branches"]
    bad = {"ordinary-partial":dict(q1,fallback_branches=fallback[1:]),
           "works-partial-site":dict(works,fallback_branches=works["fallback_branches"][1:]),
           "no-info-field":{k:v for k,v in q1.items() if k!="informative_branches"},
           "no-fallback-field":{k:v for k,v in q1.items() if k!="fallback_branches"},
           "empty":dict(q1,informative_branches=[]),
           "duplicate":dict(q1,fallback_branches=fallback+["PARTIAL"]),
           "unregistered":dict(q1,informative_branches=info+["EXTRA"]),
           "cross":dict(q1,informative_branches=info+["CONFLICT"]),
           "promote":dict(q1,informative_branches=info+["PARTIAL"],fallback_branches=fallback[1:]),
           "reverse":dict(q1,informative_branches=fallback,fallback_branches=info)}
    for key,q in {**bad,"date":q2,"reserved":dict(q1,question_id="q_date"),
                  "forced":dict(q1,gain=20,winner=True),"foreign":dict(q1,evidence_refs=["o999"])}.items():
        code = {"date":"NO_ACTION_CHANGE","reserved":"RESERVED_DIAGNOSTIC_ID","forced":"INVALID_CANDIDATE",
                "foreign":"INVALID_EVIDENCE_REFS"}.get(key,"MISSING_REQUIRED_BRANCH")
        accepted, checks = t02.validate(canonical_json(dict(note_id=p.review.note_id,candidates=[q])),payload)
        scores, order = ranker.compare(accepted,FULL,["o1"]) if accepted else ([],[])
        state,_ = resolve_state(p.review,p.extraction,p.signals,next(iter(accepted),None))
        record(rows,2 if key in bad else 3,"wire-"+key,ctx,[q],[],
               dict(state="WAIT",reason=code,count=0,order=[],winner=None,cost=4,actions=FULL),
               dict(state=state,reason=checks[0].code,count=len(scores),order=order,winner=next(iter(order),None),
                    cost=sum(x["cost"] for x in ctx["lines"]),actions=p.decision.pending_actions),
               stage="T02.validate",rejected_index=checks[0].index)


def gates(rows,ctx,p):
    r = p.review
    proof = gate.load_proof(r.input_fingerprint)
    for code,change in [
        ("RESPONDER_OBJECT_MISMATCH",dict(object_refs=["other"])),
        ("RESPONDER_TIME_MISMATCH",dict(observed_at="2001-01-01T00:00:00Z")),
        ("RESPONDER_RANGE_INSUFFICIENT",dict(radius_m=29)),
        ("RESPONDER_CAPABILITY_UNKNOWN",dict(on_site=False)),
        ("NO_ANSWER_BUDGET",{})]:
        bad = proof.model_copy(update=change)
        doc = dict(r.model_dump(mode="json"),asked_count=int(not change))
        review = ReviewInput.model_validate(dict(doc,input_fingerprint=input_fingerprint(doc)))
        with patch.object(gate,"load_proof",return_value=bad),patch.object(t02,"invoke") as spy:
            t = t02.generate(review,p.extraction,"m3",monotonic()+3)
            _,q,plan = route(review,p.extraction,t02=t,run_id="m3")
        c = context("5598799-drill",review.model_dump(mode="json"),t.model_dump(mode="json"))
        c.update(preflight=plan.gate,mode="SYNTHETIC_GATE",fixture_calls=t.fixture_calls,network_calls=t.network_calls,sent=t.sent)
        record(rows,1,code,c,[],[],dict(state="WAIT",reason=code,cost=4,actions=FULL,calls=0,asked=doc["asked_count"],
               scores=0,winner=None),dict(state=plan.state,reason=plan.ranking.reason,cost=plan.total_cost,
               actions=plan.ranking.full_actions,calls=spy.call_count,asked=plan.ranking.asked_count,
               scores=len(plan.ranking.scores),winner=plan.ranking.winner),proof=bad.model_dump(),review=doc)


def compare_cases(out, rows):
    base = get(out,"5598799-drill")
    p = ReviewPacket.model_validate(base["packet"])
    t = base["audit"]["t02"]
    ctx = context("5598799-drill",base["packet"]["review"],t)
    ctx.update(lines=base["audit"]["plan"]["lines"],preflight=base["audit"]["plan"]["gate"])
    b1 = get(out,"B1")
    q1,q2 = b1["inputs"]["candidates"]
    e2 = get(out,"COVERAGE-WORKS-01")
    w, = e2["inputs"]["candidates"]
    negatives(rows,ctx,p,t,q1,q2,w)
    gates(rows,ctx,p)
    date = QuestionCandidate.model_validate(q2)
    inputs = dict(b1["inputs"],candidates=[q2])
    scores,order = ranker.compare([date],FULL,inputs["evidence"])
    result = reconcile(inputs,scores,order)
    state,reason = resolve_state(p.review,p.extraction,p.signals,date)
    save(out,"WAIT-diagnostic",dict(mode="DIAGNOSTIC_ONLY",gate=t["gate"],inputs=inputs,computed=result,
                                   state=state,reason=reason,question_id=result["winner"]))
    record(rows,3,"Q2-alone",ctx,[q2],result["scores"],
           dict(state="WAIT",reason="NO_INFORMATIVE_GAIN",winner=None,minimum=0,actions=FULL,cost=4),
           dict(state=state,reason=reason,winner=result["winner"],minimum=hand(result["scores"][0])["min_informative_gain"],
                actions=result["full_actions"],cost=result["total_cost"]))
    combo = b1["computed"]
    record(rows,3,"B1",ctx,[q1,q2],combo["scores"],
           dict(state="ASK",reason=["NO_INFORMATIVE_GAIN","QUALIFIED"],order=["q_location"],minimums=[0,1],cost=4,actions=FULL),
           dict(state=resolve_state(p.review,p.extraction,p.signals,p.candidate)[0],order=combo["order"],reason=[s["reason"] for s in combo["scores"]],
                minimums=[s["min_informative_gain"] for s in combo["scores"]],cost=combo["total_cost"],
                actions=combo["full_actions"]))
    site = context("COVERAGE-WORKS-01",e2["review"],e2["production_gate"])
    site.update(preflight=e2["plan"]["gate"],fixture_calls=e2["production_gate"]["fixture_calls"],
                network_calls=e2["production_gate"]["network_calls"])
    prod = e2["plan"]["ranking"]
    bad = e2["rejected"]
    record(rows,4,"E2-1",site,[bad["input"]],[],
           dict(state="WAIT",reason="MISSING_REQUIRED_BRANCH",winner=None,score=None,actions=FULL,cost=4),
           dict(state=prod["state"],reason=bad["reason"].split()[0],winner=bad["winner"],score=bad["score"],
                actions=prod["full_actions"],cost=prod["total_cost"]),details=bad["reason"])
    complete = e2["computed"]["scores"]
    record(rows,4,"E2-2",site,[w],complete,
           dict(state="WAIT",reason="HIGH_OBSTRUCTION_RISK",winner=None,calls=0,production=[],minimum=1,
                cost=4,actions=FULL),dict(state=prod["state"],reason=prod["reason"],winner=prod["winner"],
                calls=site["fixture_calls"],production=prod["scores"],minimum=hand(complete[0])["min_informative_gain"],
                cost=prod["total_cost"],actions=prod["full_actions"]),risks=e2["plan"]["risks"])
    # Controlled aliases exercise the comparator only. The production validator rejects repeated facts.
    trio = [dict(w,question_id="a_works"),dict(q1,question_id="z"),dict(q1,question_id="b")]
    sequences = list(permutations(trio))
    rng = Random(SEED)
    for _ in range(32):
        sample = list(trio)
        rng.shuffle(sample)
        sequences.append(sample)
    checks = []
    for seq in sequences:
        qs = [QuestionCandidate.model_validate(x) for x in seq]
        scored,order = ranker.compare(qs,FULL+["LN"],["o1"])
        comp = reconcile(dict(inputs,candidates=list(seq),full=FULL+["LN"]),scored,order)
        checks.append(dict(sequence=[q.question_id for q in qs],order=order,unique_cost=comp["total_cost"],
                           all_matrices_equal=comp["scores"]==checks[0]["reference"] if checks else True))
        if len(checks)==1:
            checks[0]["reference"] = comp["scores"]
    ref = checks[0].pop("reference")
    try:
        ranker.compare([qs[0],qs[0]],FULL,["o1"])
    except ValueError as exc:
        rejected = str(exc)
    else:
        rejected = None
    record(rows,5,"stability",ctx,trio,ref,dict(state="ASK",reason=["QUALIFIED"]*3,order=["b","z","a_works"],actions=FULL,cost=4,
           permutations=6,shuffles=32,identical=True,duplicate_id="DUPLICATE_ID"),
           dict(state="ASK" if order else "WAIT",reason=[s["reason"] for s in ref],order=order,actions=comp["full_actions"],cost=comp["total_cost"],
                permutations=len({tuple(c["sequence"]) for c in checks[:6]}),shuffles=len(checks)-6,
                identical=all(c["order"]==order and c["all_matrices_equal"] and c["unique_cost"]==4 for c in checks),
                duplicate_id=rejected),seed=str(SEED),checks=checks)


def main(out):
    if not __debug__:
        raise RuntimeError("run without -O")
    print("OFFLINE socket guard enabled by R11 baseline. No answer is sent.")
    baseline(out)
    rows = []
    try:
        production(out,rows)
        compare_cases(out,rows)
        trial, = (row for row in rows if row["id"]=="stability")
        save(out,"stability",trial)
        sample = inspect(out)
        save(out,"sampling",sample)
        for state,selection in sample["samples"].items():
            save(out,state,get(out,selection["selected"]))
    finally:
        save(out,"cases",rows)
    failed = [r["id"] for r in rows if not r["passed"]]
    rules = Path(__file__).resolve().parents[1]/"rules"
    summary = dict(groups={k:sum(r["group"]==k for r in rows) for k in range(1,7)},
                   assertions=sum(len(r["assertions"]) for r in rows),failures=failed,
                   calls={k:sum(r[k] for r in rows) for k in ("fixture_calls","network_calls","sent")},
                   rules={p.name:sha256(p.read_bytes()).hexdigest() for p in sorted(rules.glob("*.json"))})
    save(out,"regression",summary)
    print("FAIL" if failed else "PASS",summary)
    assert not failed and all(summary["groups"].values())


if __name__=="__main__":
    parser=ArgumentParser()
    parser.add_argument("--out",type=Path,default=Path("artifacts/r12-verify"))
    try:
        main(parser.parse_args().out)
    except Exception as exc:
        print("FAIL",type(exc).__name__,exc)
        raise
