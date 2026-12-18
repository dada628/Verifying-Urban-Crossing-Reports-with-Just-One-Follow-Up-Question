"""Offline-only operator-record checks. No real attestations, credentials or model requests."""
from datetime import datetime, timezone, timedelta
from hashlib import sha256
import asyncio
import json
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
import sqlite3

from fastapi import FastAPI
import pytest

from backend import site_check as sc, custom_review
from backend.app.schemas import canonical_json
from backend.app.t02.gate import _field_receipt
from backend.tests.test_r28 import form
from backend.tests.test_r35_custom import collect

MESSAGE = "地铁 3 号口南侧路口原来有斑马线，今天过来没看到，不知道是取消了还是往东挪了。"


def training_record(item):
    day = item.observed
    return dict(version="site-1", source="SYNTHETIC_TEST", record_id="test-1",
        report_hash=sc.report_hash(item), target="pedestrian_crossing", on_site=True,
        record_hash="sha256:"+sha256(b"test data only").hexdigest(), can_identify=True,
        reviewer_tag="test_witness_checker", observer_tag="observer", sector="east",
        radius_m=30, asked_count=0, opened_at=day+"T08:00:00Z", observed_at=day+"T09:00:00Z",
        checked_at=day+"T09:20:00Z", utc_offset_minutes=0,
        expires_at=(datetime.fromisoformat(day)+timedelta(days=4)).date().isoformat()+"T13:00:00Z")


@pytest.fixture
def site(tmp_path, monkeypatch):
    yesterday = (datetime.now(timezone.utc)-timedelta(days=1)).date().isoformat()
    item=form(text=MESSAGE,observed=yesterday)
    receipt=collect(tmp_path,item)[-1]["data"]["receipt"]
    assert receipt["state"]=="WAIT" and receipt["calls"]==0
    db=tmp_path/"demo.db"
    record=training_record(item)
    def install(**kw):
        raw=canonical_json(dict(record,**kw)).encode()
        (tmp_path/"record.json").write_bytes(raw)
        monkeypatch.setenv("CROSSING_SITE_FILE",str(tmp_path/"record.json"))
        monkeypatch.setenv("CROSSING_SITE_SHA256",sha256(raw).hexdigest())
    install()
    return item,record,receipt,db,install


def test_independent_pass_not_mutating_or_sending(site):
    f,record,receipt,db,install=site
    now=datetime.now(timezone.utc)
    response=sc._for_run(f,db,now)
    assert response and response["state"]=="ASK" and response["min_gain"]==1 and response["scope"]=="east"
    assert response["asked_count"]==response["network_calls"]==0 and not response["sent"]
    assert response["offline_calls"]==1 and response["actions"]==["L0","LN","T","R"]
    assert "以东" in response["zh"] and response["original"]==receipt["input_fingerprint"]
    assert response["source"]=="SYNTHETIC_TEST"
    assert sc.recheck(f,db)==response and _field_receipt.get() is None
    assert record["observer_tag"] not in str(response) and record["record_hash"] not in str(response)
    with closing(sqlite3.connect(str(db)+".custom.sqlite3")) as c:
        assert c.execute("SELECT receipt FROM custom_runs").fetchall()==[(canonical_json(receipt),)]
    custom_review.audit(db,f.run)
    assert sc.recheck(f,db)["state"]=="UNCHANGED"


@pytest.mark.parametrize("patch",[
    dict(on_site=False),dict(can_identify=False),dict(radius_m=29),dict(asked_count=1),
    dict(observed_at="1999-01-01T00:00:00Z"),dict(checked_at="2099-01-01T00:00:00Z"),
    dict(opened_at="2099-01-01T00:00:00Z"),dict(expires_at="1999-02-02T00:00:00Z"),
    dict(target="other"),dict(reviewer_tag="observer"),dict(source="SELF_REPORTED"),
    dict(report_hash="sha256:"+"0"*64),dict(unknown=True),dict(utc_offset_minutes=-720),
])
def test_invalid_record_never_suggests(site,patch):
    f,record,receipt,db,install=site
    install(**patch)
    assert sc.recheck(f,db)=={"state":"UNCHANGED","run":f.run}


@pytest.mark.parametrize("patch",[dict(run="f"*32),dict(lat=31.21),dict(lon=121.51),dict(observed="2026-01-01"),
    dict(text=MESSAGE+"。"),dict(allow_model=True),dict(permission=True),dict(photo="picture")])
def test_exact_input_only(site,patch):
    f,record,receipt,db,install=site
    assert sc.recheck(f.model_copy(update=patch),db)["state"]=="UNCHANGED"


@pytest.mark.parametrize("text",["地铁口斑马线被围挡挡住了。","Crossing set back from junction","天气很晴朗。"])
def test_prior_rules_and_non_crossing_block(site,text):
    f,record,receipt,db,install=site
    new=f.model_copy(update=dict(run="1"*32,text=text))
    install(report_hash=sc.report_hash(new))
    new_record=collect(db.parent,new)[-1]["data"]["receipt"]
    assert new_record["gate"]!="RESPONDER_CAPABILITY_UNKNOWN"
    assert sc.recheck(new,db)["state"]=="UNCHANGED"


def test_extension_request_strict_and_missing_pin(site,monkeypatch):
    f,record,receipt,db,install=site
    app=FastAPI()
    app.include_router(custom_review.router(lambda:db))
    def ask(**kw):
        frames=[]
        async def receive():
            return dict(type="http.request",body=canonical_json(dict(f.model_dump(),**kw)).encode())
        async def send(message):
            frames.append(message)
        scope=dict(type="http",method="POST",path="/api/custom/site-draft",query_string=b"",
                   headers=[(b"content-type",b"application/json")],http_version="1.1")
        asyncio.run(app(scope, receive, send))
        return frames[0], json.loads(frames[1]["body"])
    assert ask(observation_capability="verified_on_site")[0]["status"]==422
    header,result=ask()
    assert result["state"]=="ASK" and (b"cache-control",b"no-store") in header["headers"]
    monkeypatch.setenv("CROSSING_SITE_SHA256","e"*64)
    assert ask()[1]["state"]=="UNCHANGED"
    monkeypatch.delenv("CROSSING_SITE_FILE")
    assert ask()[1]["state"]=="UNCHANGED"


def test_scoped_proof_and_error_isolation(site,monkeypatch):
    f,record,receipt,db,install=site
    other=f.model_copy(update=dict(run="0"*32,text="附近的斑马线今天没看到。"))
    collect(db.parent,other)
    with ThreadPoolExecutor(4) as executor:
        result=list(executor.map(lambda x:sc.recheck(x,db)["state"],[f,other]*6))
    assert result==["ASK","UNCHANGED"]*6
    def fail(*a,**kw):
        assert _field_receipt.get() is not None
        raise ValueError("controlled")
    monkeypatch.setattr(sc,"generate",fail)
    assert sc.recheck(f,db)["state"]=="UNCHANGED" and _field_receipt.get() is None
