"""Independent checks against files only. No model, database or server access."""
from pathlib import Path
import json
import sys


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def verify(path):
    trial = read(path/"trial.json")
    assert all(s["code"] == 0 for s in trial["events"])
    assert [e["stage"] for e in trial["events"]][-3:] == ["before", "judge", "after"]
    root, = (path/"repo/artifacts").glob("judge-*")
    t = read(root/"timing.json")
    stages = [v["stage"] for v in t["steps"]]
    assert stages == ["environment","backend","playwright","npm"] + (
        ["chromium"] if trial["mode"] == "cold" else []) + [
        "build","workbench","release","A-B","rules","development","read-only"]
    assert all(s["code"] == 0 for s in t["steps"])
    assert trial["wall"] >= t["seconds"]
    reg = read(root/"rules/regression.json")
    assert not reg["failures"] and reg["assertions"] >= 329 and len(reg["groups"]) == 6
    assert not reg["calls"]["network_calls"] and not reg["calls"]["sent"]
    negatives = read(root/"dev/negative.json")
    assert len(negatives) == 27 and all(r["status"] == "PASS" for r in negatives)
    seen = set()
    for width in (1440,390):
        base = root/f"offline-{width}"
        calls = read(base/"network.json")
        assert calls["remote_tiles_sent"] == calls["network_calls_cumulative"] == 0
        assert (base/"interaction.webm").stat().st_size > 1000
        for note in ("4927158","5598799","5598799-drill","CN-01"):
            folder = base/note
            row = read(folder/"receipt.json")
            assert row["case_id"] == note and row["width"] == width
            assert row["status"] == "PASS" and row["run_id"] not in seen
            seen.add(row["run_id"])
            assert row["mode_effective"] == "offline" and not row["network_calls"]
            assert row["sqlite_consistency"] and row["sse_consistency"] and row["export_consistency"]
            assert len(row["stages"]) == 6 and row["asked_count"] == 0 and row["total_cost"] == 4
            assert (folder/"desk.png").stat().st_size > 1000
            if note == "4927158":
                diff = read(folder/"diff.json")
                assert row["evidence_refs"] == ["n1","n2"] and row["actual_state"] == "WAIT"
                assert diff["before"] == row["input_fingerprint"] != diff["after"]["input_fingerprint"]
                assert diff["after"]["state"] == "WAIT" and diff["after"]["evidence_refs"] == "n1,n2,b2,b3a,b3"
            elif note == "5598799":
                assert row["actual_state"] == "WAIT" and not row["question_id"]
                assert row["gate"] == "RESPONDER_CAPABILITY_UNKNOWN"
            else:
                rank = row["branch_matrix"]
                assert row["actual_state"] == "ASK" and row["question_id"] == rank["winner"] == "q_location"
                score, = rank["scores"]
                assert score["min_informative_gain"] == 1 and score["fallback_safe"]
                assert len(score["branch_matrix"]) == 7
                if note == "CN-01":
                    assert "以东 30 米内" in (folder/"base-zh.md").read_text("utf8")
                else:
                    assert rank["diagnostic"][0]["min_informative_gain"] == 0
                answers = read(folder/"sandbox.json")
                assert [r["kind"] for r in answers] == [
                    "LOCATED","WRONG_OBJECT","BOUNDED_NEGATIVE","CONFLICT","PARTIAL"]
                for r in answers:
                    assert r["state"]["asked_count"] == 1
                for i in (0,2):
                    old, new = (v["state"] for v in answers[i:i+2])
                    assert old["workflow_id"] == new["workflow_id"]
                    assert (old["total_cost"], new["total_cost"]) == (3,4)
                    assert "LN" not in old["pending_actions"] and "LN" in new["pending_actions"]
                    assert new["withdrawn_action_ids"] == [old["priority_id"]]
                assert answers[-1]["state"]["total_cost"] == 4
            print("PASS", width, note, row["actual_state"], row["gate"], row["run_id"])
    print("PASS", trial["mode"], trial["wall"], "s", len(seen), "UI runs, 27 negatives", reg["assertions"], "assertions")


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) < 2:
        raise SystemExit("Use python scripts/check_judge_run.py <trial directory> ... without -O")
    for path in sys.argv[1:]:
        verify(Path(path))
