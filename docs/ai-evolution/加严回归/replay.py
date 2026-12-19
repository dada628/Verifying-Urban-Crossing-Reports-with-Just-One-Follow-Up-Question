"""Offline synthetic review through production functions. No existing DB or imported tests."""
import argparse
import csv
import hashlib
import json
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
import os
SOURCE = HERE.parents[2]
sandbox=TemporaryDirectory(prefix="scope-check-")
WORK=Path(sandbox.name).resolve()
for k in list(os.environ):
    if k.startswith(("CROSSING_", "OPENAI_", "AI_DASHSCOPE_", "DASHSCOPE_", "GEMINI_", "DEEPSEEK_", "ZHIPU_")):
        os.environ.pop(k)
BATCHES = {
    "独立补测预期": "d7f9f677307a2e8ee9014e93a14419f9a20fa05c881c3e305691c4ee409798ff",
    "首批预期": "4a730c21679b1144c2b8c4cda86dd2f5af21360e69e85e2872fb20ece80c0428",
    "配对预期": "122b13dd5e94c1a9aa173983baa8ec15f614df39f4129f27d58c109e55b8fb60",
    "末批预期": "1ea47d22e742f24d8e931ee8080f46a4f9736102b6ddeb55081a29880be977f7",
}
sys.path.insert(0, str(SOURCE))


def offline(name, args):
    if name.startswith("socket.") and name not in ("socket.__new__", "socket.gethostname"):
        raise RuntimeError("offline only")
    if name == "sqlite3.connect" and not Path(args[0]).resolve().is_relative_to(WORK):
        raise RuntimeError("only the isolated DB is allowed")


sys.addaudithook(offline)
from backend import main
from backend.app.workflow import command
from backend.custom_input import Form, freeze
from backend.custom_review import stages


def intake(text):
    form = Form(run="a"*32, kind="MANUAL", lat=31.23456, lon=121.45678,
                observed="2026-12-10", text=text)
    review, snapshot = freeze(form, datetime(2026, 12, 10, 12, tzinfo=timezone.utc))
    result = dict(stages(review, snapshot, form.run))
    rank = result["rank"]
    assert rank["calls"] == result["T05"]["model_calls"] == result["gate"]["asked_count"] == 0
    assert all([t["action"] for t in sheet["tasks"]] == rank["actions"]
               for sheet in result["T04"].values())
    return dict(actions=rank["actions"], cost=rank["total_cost"], state=rank["state"],
                reason=rank["reason"], observations=result["T01"]["observations"],
                field=result["T04"]["zh"]["tasks"])


def answer(text):
    case = "CN-01"
    handoff = main.handoff(case, main.Response())
    request = main.LockRequest(input_fingerprint=handoff.input_fingerprint,
                               draft_fingerprint=handoff.draft_fingerprint)
    lock = main.reply_lock(case, request, main.Response())
    for action, body in (("LOCK", None), ("SIMULATE_SEND", None), ("ANSWER", text)):
        view = main.workflow(case, command(lock, action, body), main.Response())
    step = view.steps[-1]
    result = step.event.reply.result
    state = step.state
    assert [s.state.asked_count for s in view.steps] == [0, 1, 1]
    assert not result.network_calls and not result.in_denominator
    assert main.workflow_history(case, state.workflow_id, main.Response()) == view
    return dict(actions=state.pending_actions, cost=state.total_cost, state=state.phase,
                reason=state.reason, detail=result.reason, quote=[s.quote for s in result.spans],
                removed=step.discharged_action_ids, priority=bool(state.priority_id),
                replay=True, asked=state.asked_count)


def run(path):
    with path.open(encoding="utf8", newline="") as fh:
        for key, target, text, why in list(csv.reader(fh, delimiter="\t"))[1:]:
            expected = ["L0", "LN", "T", "R"] if target == "ALL" else target.split(",")
            result = answer(text) if key.startswith("R") else intake(text)
            passed = result["actions"] == expected and result["cost"] == len(expected)
            if key.startswith("R"):
                short = target != "ALL"
                passed &= result["state"] == ("PRIORITIZED" if short else "WAIT")
                passed &= short == result["priority"] and result["removed"] == (["LN"] if short else [])
            else:
                passed &= result["state"] == ("DIRECT" if target == "LN" else "WAIT")
            if key == "H01":
                passed &= any(o["kind"] == "REPORTED_ABSENCE" and o["source_level"] == "REPORTER_CLAIM"
                              and o["refs"][0]["quote"].rstrip("。") == "原标注点没有斑马线"
                              for o in result["observations"])
            print("PASS" if passed else "FAIL", key, result["state"], result["reason"], result["actions"])
            yield dict(id=key, text=text, why=why, expected=expected, actual=result, passed=passed)



if __name__=="__main__":
    if not __debug__:raise SystemExit("Use Python without -O")
    assert Path(main.__file__).resolve()==SOURCE/"backend/main.py"
    reference=json.loads((HERE/"动作复算.json").read_text("utf8"))
    compare={r["id"]:r for r in reference["events"]}
    seen=set()
    for name,expected in BATCHES.items():
        inputs=HERE/(name+".tsv")
        assert hashlib.sha256(inputs.read_text("utf8").encode()).hexdigest()==expected
        main.DATABASE=WORK/(name+".sqlite")
        with closing(sqlite3.connect(main.DATABASE)) as db:
            for migration in sorted(main.SQL.parent.glob("*.sql")):
                db.executescript(migration.read_text("utf8"))
        for row in run(inputs):
            key=row["id"]
            assert key not in seen and row==compare[key] and row["passed"],key
            seen.add(key)
    assert seen==set(compare) and len(seen)==65
    print("PASS 65 labelled regression checks; no online inference or evaluation data.")
    sandbox.cleanup()
