"""T03. Only the active sandbox can submit an observation, never a public reply."""
import json
import sqlite3
from pathlib import Path
from fastapi import Response
import pytest

from backend import main
from backend.tests.test_workbench import local_db
from backend.app.snapshots import ROOT

SAMPLES=json.loads((ROOT/"fixtures/t03/samples.json").read_bytes())
KEY="5598799-drill"


def open_lock(case=KEY):
    v=main.handoff(case, Response())
    return main.reply_lock(case,main.LockRequest(input_fingerprint=v.input_fingerprint,
                           draft_fingerprint=v.draft_fingerprint),Response())


def test_seven(local_db):
    lock=open_lock()
    kinds=["LOCATED","BOUNDED_NEGATIVE","PARTIAL","WEAK_NEGATIVE","WRONG_OBJECT","DATE_ONLY","NO_REPLY"]
    for text,kind in zip(SAMPLES,kinds,strict=True):
        req=main.Submission(lock=lock,text=text,event="reply" if text else "timeout")
        r=main.reply(KEY,req,Response()).result
        assert r.kind==kind
        assert r.fixture_calls==int(bool(text)) and r.network_calls==0
        assert not r.in_denominator
        assert r.semantic_matches_question==(kind in kinds[:4])
    with sqlite3.connect(local_db) as db:
        assert db.execute("select count(distinct reply_id) from t03_runs").fetchone()==(7,)
        assert db.execute("select asked_count from t02_runs").fetchall()==[(0,)]
