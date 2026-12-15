"""R27 development and synthetic controls only. Never inspect local config or real capture."""
from copy import deepcopy
from dataclasses import replace
import json
import subprocess
import sys

import pytest

from backend.evaluation.pairing import Pair
from scripts.r27_pairs import cohorts
from scripts.r27_gate import ARMS, PIN, ROOT, config, formal_ready, remote
from scripts.r27_budget import Budget
from scripts.r27_dev import export, project
from scripts.check_r27 import check, compare, read, verify_rows


def granted():
    return dict(R27_M5_AUTHORIZED="YES", CROSSING_MODEL_MODE="online", R27_PROVIDER="provider",
                OPENAI_BASE_URL="https://provider.invalid-domain.org/api", OPENAI_API_KEY="synthetic-only",
                OPENAI_MODEL="text_model", OPENAI_VISION_MODEL="image_model", R27_CAPABILITIES="text,vision,json",
                CROSSING_JSON_MODE="json_object", R27_M5_MAX_REQUESTS="10", R27_M5_MAX_COST="5.00",
                R27_M5_MAX_PER_REQUEST="0.1", R27_M5_CURRENCY="CNY")


def test_scoped():
    env = granted()
    assert all(config("m5", env, True).values())
    assert not config("formal", env, True)["AUTHORIZED"]
    assert not config("m5", env, False)["LOCAL_ENV"]
    assert "synthetic-only" not in json.dumps(config("m5", env, True))
    for k in env:
        assert not all(config("m5", dict(env, **{k:""}), True).values())


@pytest.mark.parametrize("value", ["NaN","0","-10","0.000000001","1e3","0.01","Infinity"])
def test_cap(value):
    assert not config("m5", dict(granted(), R27_M5_MAX_COST=value), True)["FEE_LIMIT"]


@pytest.mark.parametrize("url", ["http://a.org","https://127.0.0.1","https://example.invalid",
                                 "https://user@a.org","https://a.org?q=1","https://[","https://localhost"])
def test_host(url):
    assert not remote(url)


def test_formal_controls():
    row = dict(protocol=PIN,status="PASS",complete=True,selected=25,manifest="a"*64,overlap=0,
               blockers=[], slices=dict(site=8,photo=6,weak=6,direct=5,reply=5))
    assert formal_ready(0,row)
    assert not formal_ready(2,row)
    for k,v in dict(protocol="",selected=24,overlap=1,complete=False,manifest="",blockers=["STRATA"],
                    slices={},status="BLOCKED").items():
        assert not formal_ready(0,dict(row,**{k:v}))


A,B,C,D,E = (x*64 for x in "abcde")


def test_shared_clock_and_single_repair(tmp_path):
    t=[0]
    ledger=Budget(tmp_path/"holds",50,500,10,lambda:t[0])
    assert ledger.reserve(A,"Main",E,"T01")==8_000_000_000
    t[0]=6_000_000_000
    ledger.finish(A,"OK",1)
    assert ledger.reserve(B,"Main",E,"T05")==8_000_000_000
    ledger.finish(B,"FORMAT",2)
    with pytest.raises(ValueError,match="SCOPE"):
        ledger.reserve(C,"Main",E,"T02")
    assert ledger.reserve(C,"Main",E,"T05")==8_000_000_000
    ledger.finish(C,"FORMAT",2)
    with pytest.raises(ValueError,match="REPLAY"):
        ledger.reserve(D,"Main",E,"T05")
    assert ledger.reserve(D,"B1",E,"T05")==9_000_000_000
    t[0]=9_000_000_000
    assert ledger.finish(D,"OK",4)=="TIMEOUT"
    with pytest.raises(ValueError,match="TERMINAL"):
        ledger.reserve(E,"B1",E,"T02")


@pytest.mark.parametrize("paid",[None,11,-1,1.2])
def test_billing_stop(tmp_path,paid):
    path=tmp_path/"b"
    b=Budget(path,10,100,10)
    b.reserve(A,"B2",B,"B2")
    with pytest.raises(ValueError,match="PENDING"):
        Budget(path,10,100,10).reserve(B,"Main",C,"T01")
    assert b.finish(A,"OK",paid)=="BILLING_STOP"
    with pytest.raises(ValueError,match="HALTED"):
        Budget(path,10,100,10).reserve(C,"Main",A,"T01")


def test_no_borrow(tmp_path):
    path=tmp_path/"b"
    b=Budget(path,20,100,10)
    b.reserve(A,"B2",B,"B2")
    b.finish(A,"FORMAT",0)
    with pytest.raises(ValueError,match="REPLAY"):
        b.reserve(B,"B2",B,"B2")
    b.reserve(B,"B2",C,"B2")
    b.finish(B,"OK",1)
    with pytest.raises(ValueError,match="CAP"):
        b.reserve(C,"B2",D,"B2")
    with pytest.raises(ValueError,match="SCOPE"):
        b.reserve(C,"Text-Only",B,"T05")
    with pytest.raises(ValueError,match="CAP_CHANGED"):
        Budget(path,100,500,10)
    b.reserve(C,"Main",B,"T01")


def test_only_one_repair_across_stages_and_reopen(tmp_path):
    path = tmp_path / "cross-stage"
    ledger = Budget(path, 50, 500, 10)
    for rid, stage, outcome in [(A, "T01", "FORMAT"), (B, "T01", "OK"), (C, "T02", "FORMAT")]:
        ledger.reserve(rid, "Main", E, stage)
        ledger.finish(rid, outcome, 1)
    with pytest.raises(ValueError, match="REPAIR_EXHAUSTED"):
        Budget(path, 50, 500, 10).reserve(D, "Main", E, "T02")
    # Another arm has a separate repair allowance.
    ledger.reserve(D, "B1", E, "T01")


@pytest.mark.parametrize("semantic,reason",[("MATCHED","MATCHED"),("PARTIAL","WEAK_EVIDENCE"),
                         ("UNRELATED","SEMANTIC_MISMATCH"),("CONFLICT","CONFLICT"),("","UNDETERMINED")])
def test_all_five(semantic,reason):
    pair=Pair("ev",A,B,C,D,*(f"2026-10-0{i}T00:00:00Z" for i in range(1,7)),semantic)
    locks={s:{"ev":(B,pair)} for s in ARMS}
    obs={"ev":(A,D,C)}
    result,joint=cohorts(locks,obs,{pair})
    assert result["Main"]=={reason:["ev"]} and len(joint)==int(semantic=="MATCHED")
    locks["Text-Only"]["ev"]=(A,pair)
    assert not cohorts(locks,obs,{pair})[1]
    for field,value,expected in [("object_digest",A,"WRONG_OBJECT"),("visible",pair.locked_at,"INVALID_TIME")]:
        other=replace(pair,**{field:value})
        locks["Text-Only"]["ev"]=(B,other)
        assert expected in cohorts(locks,obs,{pair,other})[0]["Text-Only"]


@pytest.fixture(scope="module")
def dev(tmp_path_factory):
    work=tmp_path_factory.mktemp("r27")
    raw=work/"dev22"
    subprocess.run([sys.executable,"-m","scripts.verify_r22","--out",str(raw)],cwd=ROOT,check=True)
    export(raw,work/"out")
    check(work/"out",raw)
    return work


@pytest.mark.parametrize("key,bad",[("run_id","duplicate"),("input_fingerprint","x"),("total_cost",7),
    ("refs",["future"]),("actions",["L0"]),("narrowed",True),("denominator","history"),
    ("billing",0),("reply_event","unmatched"),("reply_exclusion","INCLUDED"),("status","SKIPPED")])
def test_reject_edits(dev,key,bad):
    rows=read(dev/"out/rows.json")["records"]
    rows[0][key]=bad if key!="run_id" else rows[1]["run_id"]
    with pytest.raises(ValueError):
        verify_rows(rows)


def test_independent(dev):
    rows=read(dev/"out/rows.json")["records"]
    table=read(dev/"out/summary.json")
    for k in ("n","d","pct","included","excluded"):
        altered=deepcopy(table)
        altered[0][k]="edit"
        with pytest.raises(ValueError,match="METRIC"):
            compare(rows,altered)
    with pytest.raises(ValueError):
        verify_rows(rows[:-1])
    rows[3]["pre_rank"]["validator_result"]="bad"
    with pytest.raises(ValueError,match="RANK"):
        verify_rows(rows)


def test_private(dev):
    q=read(dev/"dev22/dev/report.json")
    q["runs"][0]["raw"]["private_marker"]="do-not-export"
    assert "do-not-export" not in json.dumps(project(q))
    q["runs"][0]["parameters"]["temperature"]=1
    with pytest.raises(ValueError):
        project(q)
