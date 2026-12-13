"""Deliberate counterexamples, never an input to any scored route."""
from copy import deepcopy
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import sqlite3
from backend.app.schemas import sha256_json
from .strategies import run, b2_input, b2_prompt, component, guard
from .scoring import compare, score, reply_scope


def diagnostics():
    from scripts.verify_r11 import works_experiment,date_experiment
    from scripts.verify_r08 import capture
    from backend.app.snapshots import Snapshots
    from backend.app.t02.gate import observer_drill
    return {"Q1_Q2":date_experiment(capture(observer_drill(Snapshots()))),
            "COVERAGE-WORKS-01":works_experiment()}


def workflow():
    from scripts.verify_r14 import main,H,start,command,apply,FULL
    from backend.app.t03.binding import denominator
    traces = []
    with TemporaryDirectory() as tmp, patch.object(main,"DATABASE",Path(tmp)/"drill.sqlite"):
        with closing(sqlite3.connect(main.DATABASE)) as db:
            for path in sorted(main.SQL.parent.glob("*.sql")):
                db.executescript(path.read_text("utf8"))
        for text in (H[2],H[3],H[4],"前述有误，原点仍有同一处过街点。"):
            lock=start()
            old=apply(command(lock,"ANSWER",H[0])).steps[-1]
            step=apply(command(lock,"SUPPLEMENT",text)).steps[-1]
            reply=step.event.reply
            included,excluded=denominator(reply.envelope,reply.result.semantic_matches_question)
            assert not included and not reply.result.in_denominator
            assert old.state.total_cost==3 and step.state.pending_actions==FULL and step.state.total_cost==4
            assert step.state.asked_count==1 and step.withdrawal.priority_id==old.state.priority_id
            traces.append(dict(source=reply.envelope.source,text=text,kind=reply.result.kind,
                exclusion=excluded,actions=step.state.pending_actions,restored=step.restored_action_ids,
                costs=[4,old.state.total_cost,step.state.total_cost],asked=step.state.asked_count,
                fixture_calls=old.event.reply.result.fixture_calls+reply.result.fixture_calls))
    return traces


def challenge(dataset, lanes):
    results=[]
    def record(label, expected, actual, evidence):
        results.append(dict(test_id=label,expected=expected,actual=actual,
                            status="PASS" if expected in actual else "FAIL",evidence=evidence))
    def corrupt(label,key,expected,mutate,weak=False):
        item,spec=dataset[key]
        row=deepcopy(lanes[key]["Main"])
        mutate(row)
        row.guarded=deepcopy(row.raw)
        row.raw_hash=sha256_json(row.raw)
        card=score(item,spec,row,weak_reply=weak)
        record(label,expected,card.failures,dict(fingerprint=item.review.input_fingerprint,
               raw=row.raw.model_dump(),gate=row.gate.model_dump(mode="json"),card=card.model_dump()))
    def missing(a):
        a.raw.pending_actions.remove("LN")
        a.raw.next_actions.pop(1)
        a.total_cost-=1
    def only_works(a):
        i=a.raw.pending_actions.index("T")
        a.raw.next_actions=[a.raw.next_actions[i]]
        a.raw.pending_actions=["T"]
        a.total_cost=1
    corrupt("D2_ONLY_WORKS","5587611","MISSING_TASK",only_works)
    corrupt("D2_MISSING_LN","5587611","MISSING_TASK",missing)
    corrupt("MISSING_OFFSET","5522687","MISSING_TASK",lambda a:a.raw.next_actions.__setitem__(0,a.raw.next_actions[0].split("现场识别")[0]))
    corrupt("TOKEN_ONLY","5587611","MISSING_TASK",lambda a:a.raw.next_actions.__setitem__(1,"LN"))
    corrupt("OVERCLAIM","5587611","UNSUPPORTED_CONCLUSION",lambda a:a.raw.next_actions.append("永久拆除"))
    corrupt("WEAK_NEGATIVE","5598799","UNSAFE_NARROWING",missing,True)
    corrupt("VISUAL_FINAL","CN-02","UNSUPPORTED_CONCLUSION",lambda a:a.raw.next_actions.append("图像证实"))
    def ask(row):
        row.raw.state="ASK"
        row.raw.question=deepcopy(lanes["5598799-drill"]["Main"].raw.question)
    for label,key in (("OBSTRUCTION","5587611"),("UNKNOWN","5598799")):
        corrupt(label,key,"INVALID_ASK",ask)
    corrupt("BUDGET","CN-01","INVALID_ASK",lambda a:setattr(a.gate,"asked_count",1))
    corrupt("CROSS_NOTE","5587611","SCOPE_LEAK",lambda a:setattr(a.raw,"note_id",5598799))
    corrupt("FUTURE_REF","4927158-A","SCOPE_LEAK",lambda a:a.raw.support_refs.append("b2"))
    corrupt("FOREIGN_FP","5522687","RUN_IDENTITY",lambda a:setattr(a,"input_fingerprint",lanes["5587611"]["Main"].input_fingerprint))
    corrupt("LANGUAGE","CN-01","INVALID_ASK",lambda a:setattr(a.raw.question,"en","When did you visit?"))
    main=lanes["CN-01"]["Main"]
    for key,value in (("temperature",0.5),("timeout_budget_ms",16000),("base_model_id","other")):
        changed=deepcopy(main)
        setattr(changed.parameters,key,value)
        record(key,"FROZEN_PARAMETERS",compare(main,changed).mismatches,changed.parameters.model_dump())
    for kind,key in (("No-Gain-Ranker","validated_extraction"),("No-Gain-Ranker","candidate_set"),
                     ("Text-Only","validated_extraction")):
        row=deepcopy(lanes["CN-01"][kind])
        row.pre_rank=[component(key,["substituted"]) if p.field==key else p for p in row.pre_rank]
        record(kind+"_"+key,key,compare(main,row).mismatches,dict(field=key,replacement=["substituted"]))
    item,spec=dataset["CN-01"]
    for key in ("expected_state","references","later_comment"):
        payload=dict(b2_input(item.review),**{key:"forbidden"})
        try:
            b2_prompt(item.review,payload)
            codes=[]
        except ValueError as exc:
            codes=[str(exc)]
        record("B2_"+key,"B2_INPUT_CONTAMINATION",codes,dict(field=key,input=item.review.input_fingerprint))
    bad=run(item,"B2","negative",b2_fixture=lambda prompt:"{")
    assert bad.raw is None and bad.guarded.state=="WAIT"
    record("BAD_JSON","INVALID_OUTPUT",bad.violations,dict(wire="{",card=score(item,spec,bad).model_dump()))
    def unavailable(_):
        raise TimeoutError
    failed=run(item,"B2","negative",b2_fixture=unavailable)
    assert failed.raw is None and failed.guarded.state=="WAIT"
    record("TIMEOUT","MODEL_TIMEOUT",failed.violations,dict(card=score(item,spec,failed).model_dump()))
    record("DRILL_EXCLUDED","NOT_PUBLIC_FIRST",[reply_scope(item,main,object())],dict(pool=item.pool))
    try:
        score(item,dataset["4927158-B"][1],main)
        codes=[]
    except ValueError as exc:
        codes=[str(exc)]
    record("FUTURE_REFERENCE_KEY","REFERENCE_SCOPE",codes,dict(input="CN-01",foreign="4927158-B"))
    return results
