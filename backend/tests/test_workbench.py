"""M1 database upgrade and deterministic initial-case endpoints."""
import asyncio
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from fastapi import HTTPException, Response

from backend import main
from backend.app.schemas import input_fingerprint


@pytest.fixture
def local_db(tmp_path, monkeypatch):
    db = tmp_path / "audit.sqlite3"
    monkeypatch.setattr(main, "DATABASE", db)
    with closing(sqlite3.connect(db)) as con, con:
        con.execute("CREATE TABLE audit_events(id INTEGER PRIMARY KEY, occurred_at_utc TEXT, event TEXT)")
        con.execute("INSERT INTO audit_events(event) VALUES ('r01')")

    async def cycle():
        async with main.lifespan(main.app):
            assert main.health().status == "ok"
    asyncio.run(cycle())
    asyncio.run(cycle())
    return db


def test_g3_rejected_candidate_never_replaces_certified_a(local_db, monkeypatch):
    initial = main.handoff("4927158", Response())
    bad = initial.extraction.model_dump(mode="json")
    b = json.loads((Path(__file__).parents[2]/"fixtures/t01/4927158-B.json").read_bytes())
    row = next(o for o in b["output"]["observations"] if o["refs"][0]["segment_id"] == "b2")
    bad["observations"].append(dict(row, id="o4"))
    monkeypatch.setattr("backend.app.t01.fixture", lambda _: json.dumps(bad))
    fallback = main.handoff("4927158", Response())
    assert fallback.proof.error == "SEGMENT_NOT_VISIBLE_AT_CUTOFF"
    assert fallback.proof.links == initial.proof.links and fallback.proof.attempts == 1
    with closing(sqlite3.connect(local_db)) as db:
        rows = db.execute("""select result, draft_json, proof_json, decision_json, audit_json
            from evidence_runs join t01_runs using(run_id) order by evidence_runs.rowid""").fetchall()
    assert [r[0] for r in rows] == ["ACCEPTED", "REJECTED"]
    assert json.loads(rows[0][1]) == initial.handoff.model_dump(mode="json")
    assert json.loads(rows[0][2]) == initial.proof.model_dump(mode="json")
    assert json.loads(rows[1][1]) == fallback.handoff.model_dump(mode="json")
    for record in rows:
        assert '"b2"' not in str(record) and "Cringle Street" not in str(record)


def test_upgrade_is_additive(local_db):
    with closing(sqlite3.connect(local_db)) as db:
        assert db.execute("select event from audit_events order by id").fetchall() == [
            ("r01",), ("service_started",), ("service_started",)]
        for table in ("review_runs", "lock_receipts"):
            assert db.execute(f"select count(*) from {table}").fetchone() == (0,)


@pytest.mark.parametrize("case,state", [
    ("4927158", "WAIT"), ("5598799", "WAIT"), ("5522687", "DIRECT"), ("5587611", "WAIT"),
    ("5625401", "DIRECT"), ("CN-01", "ASK"), ("CN-02", "DIRECT")])
def test_snapshots_and_audit(local_db, case, state):
    entries = main.catalog()
    assert len(entries) == 7 and entries[0].case_id == "4927158"
    entry = next(e for e in entries if e.case_id == case)
    view = main.snapshot(case, Response())
    result = main.handoff(case, Response())
    assert result == main.handoff(case, Response())
    assert view.mode == entry.mode == result.mode == "offline_replay"
    assert view.source_tag == entry.source_tag == result.source_tag
    s, h = view.snapshot, result.handoff
    assert h.state == state and s.cutoff_utc == h.cutoff_utc and str(h.note_id) == case
    assert input_fingerprint(s.model_dump(mode="json")) == result.input_fingerprint == s.input_fingerprint
    assert result.draft_fingerprint == h.draft_fingerprint
    assert h.evidence == [a.segment_id for a in s.allowed_segments]
    assert bool(h.question) == (state == "ASK")
    if case == "4927158":
        assert h.model_dump() == json.loads((Path(__file__).parent / "data/t04.json").read_bytes())
    payload = view.model_dump_json() + result.model_dump_json() + str(entries)
    for later in ("Cringle Street", "Moat Street", "temporary pedestrian paths", "东边被挡住看不清"):
        assert later not in payload
    with closing(sqlite3.connect(local_db)) as db:
        assert db.execute("select note_id,state,draft_fingerprint from review_runs").fetchall() == [
            (case, state, h.draft_fingerprint)] * 2
        assert db.execute("select count(*) from lock_receipts").fetchone() == (0,)
        rows = db.execute("SELECT audit_json FROM t01_runs JOIN review_runs USING(run_id)").fetchall()
        assert len(rows) == 2
        for row in rows:
            audit = json.loads(row[0])
            assert audit["result"] == "ACCEPTED" and audit["output"] == result.extraction.model_dump()
            assert audit["input_fingerprint"] == result.input_fingerprint and audit["text_model_id"] is None


def test_rejected_output_audited_with_only_trusted_manual_draft(local_db, monkeypatch):
    monkeypatch.setattr("backend.app.t01.fixture", lambda _: "bad private response")
    view = main.handoff("5598799", Response())
    assert view.proof.manual and view.proof.attempts == 2
    assert view.handoff.state == "WAIT" and view.handoff.evidence == ["n1"]
    assert "private response" not in view.model_dump_json()
    with closing(sqlite3.connect(local_db)) as db:
        assert db.execute("SELECT state FROM review_runs").fetchall() == [("WAIT",)]
        saved = db.execute("SELECT draft_json FROM evidence_runs").fetchone()[0]
        assert json.loads(saved) == view.handoff.model_dump()
        result, raw = db.execute("SELECT result,audit_json FROM t01_runs").fetchone()
        assert result == "REJECTED" and "private response" not in raw


@pytest.mark.parametrize("key", ["4927158-B", "CN-01-reply", "4694596", "0", "../"])
def test_no_hidden_inputs(key):
    for method in (main.handoff, main.snapshot):
        with pytest.raises(HTTPException) as err:
            method(key, Response())
        assert err.value.status_code == 404


@pytest.mark.parametrize("error,code", [(FileNotFoundError, "SNAPSHOT_MISSING"), (ValueError, "SNAPSHOT_INVALID")])
def test_snapshot_failure_preserves_privacy(error, code, monkeypatch):
    def fail(*args):
        raise error("private path")
    monkeypatch.setattr(main.Snapshots, "initial", fail)
    for method in (main.handoff, main.snapshot):
        with pytest.raises(HTTPException) as err:
            method("CN-01", Response())
        assert err.value.status_code == 503 and err.value.detail == code

@pytest.mark.parametrize("field", ["lines", "cost", "duplicate", "risk", "version", "withdraw", "cross"])
def test_refuse_modified_plan_before_writing(field, local_db, monkeypatch):
    original = main.replay

    def changed(*args, **kwargs):
        packet = original(*args, **kwargs)
        plan = kwargs["audit"]["plan"]
        if field == "lines":
            plan["lines"].pop()
            plan["total_cost"] -= 1
        if field == "cost":
            plan["lines"][0]["cost"] += 1
            plan["total_cost"] += 1
        if field == "duplicate":
            plan["lines"].append(plan["lines"][0])
        if field == "risk":
            plan["risks"] = []
            plan["high_obstruction_risk"] = False
        if field == "version":
            plan["rule_version"] = kwargs["audit"]["rule_version"] = "changed"
        if field == "withdraw":
            packet.decision.pending_actions.remove("T")
        if field == "cross":
            plan["risks"][0]["segment_id"] = "b2"
        return packet

    monkeypatch.setattr(main, "replay", changed)
    with pytest.raises(HTTPException) as err:
        main.handoff("5587611", Response())
    assert err.value.detail == "EVIDENCE_INVALID"
    with closing(sqlite3.connect(local_db)) as db:
        for table in ("t01_runs","t05_runs","review_runs","evidence_runs","action_runs"):
            assert db.execute("SELECT count(*) FROM "+table).fetchone() == (0,)


def test_plan_matches_audit(local_db):
    view = main.handoff("5587611", Response())
    with closing(sqlite3.connect(local_db)) as db:
        version, cost, raw, dec = db.execute("""SELECT r.rule_version,a.total_cost,a.plan_json,e.decision_json
            FROM review_runs r JOIN action_runs a USING(run_id) JOIN evidence_runs e USING(run_id)""").fetchone()
        assert cost == view.plan.total_cost == 4 and version == view.plan.rule_version
        assert json.loads(raw) == view.plan.model_dump()
        assert [line.action for line in view.plan.lines] == json.loads(dec)["pending_actions"]


def test_failed_insert_rolls_back_all_audits(local_db):
    with closing(sqlite3.connect(local_db)) as db, db:
        db.execute("CREATE TRIGGER reject_action BEFORE INSERT ON action_runs BEGIN SELECT RAISE(ABORT,'reject'); END")
    with pytest.raises(HTTPException) as err:
        main.handoff("5587611", Response())
    assert err.value.detail == "AUDIT_UNAVAILABLE"
    with closing(sqlite3.connect(local_db)) as db:
        for table in ("t01_runs","t05_runs","review_runs","evidence_runs","action_runs"):
            assert db.execute("SELECT count(*) FROM "+table).fetchone() == (0,)
