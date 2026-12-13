from dataclasses import replace
import csv
import json
import shutil
import pytest

from backend.evaluation.holdout import audit, preflight, select, draw, sample_strata
from backend.evaluation.pairing import Pair, classify, common, CORE, review_tasks
from backend.evaluation.strategies import transport_probe, b2_input, b2_prompt
from backend.evaluation.development import development
from backend.tests.compatible_server import mock
from scripts.check_r22 import validate
from scripts.verify_r22 import publish
from scripts.verify_r21 import execute


def test_exposed():
    info=audit()
    assert info["reasons"]["EXPOSED_SCREENING_INDEX"]==160 and info["eligible"]==0
    assert not info["selected"] and info["overlap_proof"] is None
    assert preflight()["formal_scores"] is None


def test_group_exclusions_and_minimum():
    rows=[dict(group_id=str(n),scope="in_scope",excluded=[]) for n in range(30)]
    assert len(select(rows)[1])==25 and select(rows)==select(rows[::-1])
    assert not select(rows[:19])[1]
    assert len(select(rows[:20])[1])==20
    assert "0" not in select(rows+[dict(rows[0],excluded=["DEV_GROUP"])])[0]
    with pytest.raises(ValueError):
        draw(["a","a"],1)


def test_mock_strata_do_not_enter_real_counts():
    rows=[("a","NO_FOLLOWUP"),("b","CLOSE_ONLY"),("c","MATCHED"),("d","MATCHED")]
    assert sample_strata(rows)==sample_strata(rows[::-1])
    assert all(len(x["picked"])==1 for x in sample_strata(rows).values())
    assert all(not x["picked"] for x in sample_strata([]).values())
    with pytest.raises(ValueError):
        sample_strata(rows*2)


def test_no_ambient_calls(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY",raising=False)
    with pytest.raises(ValueError,match="MODEL_CONFIG_MISSING"):
        transport_probe(next(development()),"Main","test",authorized_endpoint="invalid")


def test_wrong_endpoint_and_corrupt_b2(monkeypatch):
    with mock() as server:
        for key,value in server.config.items():
            monkeypatch.setenv(key,value)
        monkeypatch.setenv("CROSSING_JSON_MODE","json_object")
        item=next(development())
        with pytest.raises(ValueError,match="ENDPOINT_NOT_AUTHORIZED"):
            transport_probe(item,"B2","unit",authorized_endpoint="invalid")
        assert server.hits==[]
        server.faults=["bad","bad"]
        row,calls=transport_probe(item,"B2","unit",authorized_endpoint=server.config["OPENAI_BASE_URL"])
        assert len(server.hits)==len(calls)==2 and calls[-1]["outcome"]=="MODEL_INVALID_OUTPUT_EXHAUSTED"
        assert row.raw is None and row.guarded.state=="WAIT" and row.total_cost==4
        assert row.excluded=="TRANSPORT_PROBE"


def test_reference_injection():
    r=next(development()).review
    with pytest.raises(ValueError,match="INPUT_CONTAMINATION"):
        b2_prompt(r,dict(b2_input(r),expected="WAIT"))


def test_task_equivalence():
    required={"LN":["检查相邻同一过街点","Locate the same crossing nearby"]}
    def test(lines):
        return review_tasks(required,lines,["已永久拆除"])
    assert not test([("LN","locate the same crossing nearby.")])
    assert "MISSING_TASK" in test([])
    assert "DUPLICATE_ACTION" in test([("LN","检查相邻同一过街点")]*2)
    assert "UNSUPPORTED_ASSERTION" in test([("LN","已永久拆除")])
    assert "UNREVIEWED_EXPRESSION" in test([("LN","不必到场")])

@pytest.mark.parametrize("mutations,expected", [
    ({}, "MATCHED"), ({"event":"foreign"},"LOCK_MISMATCH"),
    ({"question_digest":"foreign"},"LOCK_MISMATCH"), ({"comment_digest":"foreign"},"LOCK_MISMATCH"),
    ({"fingerprint":"later"},"LOCK_MISMATCH"), ({"object_digest":"wrong"},"WRONG_OBJECT"),
    ({"visible":"2026-12-10T12:00:00Z"},"INVALID_TIME"),
    ({"occurred":"2026-12-01T00:00:00Z"},"INVALID_TIME"),
    ({"semantic":"PARTIAL"},"WEAK_EVIDENCE"), ({"semantic":"UNRELATED"},"SEMANTIC_MISMATCH"),
    ({"semantic":"CONFLICT"},"CONFLICT"), ({"semantic":"?"},"UNDETERMINED")])
def test_synthetic_pair(mutations,expected):
    stamps=[f"2026-12-0{i}T00:00:00Z" for i in range(1,7)]
    pair=replace(Pair("a","f","q","c","o",*stamps,"MATCHED"),**mutations)
    args=dict(event="a",fingerprint="f",question="q",target="o",comment="c",certified={pair})
    assert classify(pair,**args)==expected
    assert classify(pair,**dict(args,certified=set()))=="NO_VALID_LOCK"
    assert classify(pair,**dict(args,question=None))=="NOT_ASKED"


def test_common_reply():
    rows={s:[("e","c")] for s in CORE}
    assert common(rows)=={("e","c")}
    rows["B1"]=[("e","other")]
    assert common(rows)==set()
    with pytest.raises(ValueError):
        common(dict(rows,B1=[("a","1"),("a","2")]))


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    out=tmp_path_factory.mktemp("r22")
    publish(out,execute(out/"dev",20261213))
    validate(out)
    return out


@pytest.mark.parametrize("name,key",[
    ("metrics","d"),("metrics","percent"),("metrics","cases"),("metrics","details"),
    ("cases","cost"),("cases","input_fingerprint"),("cases","actions"),("delta","main_minus_pp")])
def test_reject_modified_export(results,tmp_path,name,key):
    dest=tmp_path/"changed"
    shutil.copytree(results,dest,ignore=shutil.ignore_patterns("*.sqlite"))
    f=dest/(name+".csv")
    with f.open(encoding="utf-8-sig") as stream:
        rows=list(csv.DictReader(stream))
    rows[0][key]="99"
    with f.open("w",encoding="utf-8-sig",newline="") as stream:
        writer=csv.DictWriter(stream,fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    with pytest.raises(AssertionError):
        validate(dest)
