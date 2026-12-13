"""Read-only check of a complete three-width R20 offline evidence package. No services required."""
import json
import random
import sys
from collections import Counter
from pathlib import Path


def read(path):
    return json.loads(path.read_bytes())


def verify(root):
    draw = read(root/"draw.json")
    rng = random.Random(draw["seed"])
    assert [len(pool) for pool in draw["pools"]] == [5, 2]
    assert [rng.choice(pool) for pool in draw["pools"]] == draw["selected"]
    cases = [case for pool in draw["pools"] for case in pool] + ["5598799-drill"]
    assert len(set(cases)) == 8
    samples = read(root/"sample.json")
    assert draw == samples["draw"]
    sample = {r["case_id"]:r for r in samples["records"] if r["mode_requested"] == "offline"}
    assert set(sample) == set(draw["selected"])
    print("DRAW", draw)
    runs, identities, calls = set(), {}, Counter()
    for width in (1440, 1280, 390):
        group = root/f"offline-{width}"
        for case in cases:
            folder = group/case
            row = read(folder/"receipt.json")
            ports = read(folder/"ports.json")
            assert row["status"] == "PASS" and row["width"] == width and row["ports"] == ports
            assert row["case_id"] == case and row["actual_state"] == row["expected_state"]
            assert not row["asked_count"] and not row["network_calls"]
            assert set(ports) == {"ui", "sqlite", "sse", "markdown"}
            ui = ports["ui"]
            assert len(ui) == 9 and all(p == ui for p in ports.values())
            if width == 1440 and case in sample:
                assert sample[case]["ports"] == ports and sample[case]["run_id"] == row["run_id"]
            assert row["run_id"] not in runs
            runs.add(row["run_id"])
            identity = (ui["input_fingerprint"], ui["draft_fingerprint"])
            assert identities.setdefault(case, identity) == identity
            events = [json.loads(l[6:]) for l in (folder/"stream.sse").read_bytes().splitlines() if l.startswith(b"data: ")]
            assert [e["seq"] for e in events] == list(range(1,13))
            assert all(e["run_id"] == row["run_id"] and not e["network_calls"] for e in events)
            assert events[-1]["draft_fingerprint"] == identity[1]
            assert events[-1]["input_fingerprint"] == identity[0]
            for e in events:
                calls[e["stage"]] += e["fixture_calls"]
            for lang in ("zh", "en"):
                scopes = ["locked","later"] if case == "4927158" else ["base"]
                for scope in scopes:
                    raw = (folder/f"{scope}-{lang}.md").read_text("utf8")
                    sheet = read(folder/f"{scope}-{lang}.json")
                    meta = dict(l.strip().split(" = ",1) for l in raw.splitlines()[-9:])
                    expected = ui if scope != "later" else read(folder/"diff.json")["after"]
                    assert meta == expected and sheet["input_fingerprint"] == meta["input_fingerprint"]
                    assert sheet["language"] == lang and sheet["confirmed"] and sheet["handoff"]["state"] == meta["state"]
                    assert sheet["pending_actions"] == meta["pending_actions"].split(",")
                    assert sheet["total_cost"] == int(meta["total_cost"]) and "q_date" not in raw
                    if case == "4927158":
                        if lang == "en":
                            task = "- T · From a safe position record works, temporary pedestrian paths, barriers, blind spots and unchecked areas."
                            assert raw.splitlines().count(task) == 1
                            raw = raw.replace(task, "", 1)
                        for quote in ("NE of the junctions", "road work", "temporary pedestrian paths",
                                      "unsure what this will eventually become"):
                            assert (quote in raw) == (scope == "later"), (lang, scope, quote)
                            if scope == "later":
                                assert any(quote in l for l in raw.splitlines() if l.startswith("    "))
                    if case == "5587611":
                        assert "scaffolding over the pavement on the south side" in raw and "I can't see any markings" in raw
                    if case == "CN-01":
                        assert "30 m east" in sheet["handoff"]["question"]["en"]
                        assert "以东 30 米内" in sheet["handoff"]["question"]["zh"]
            if row["question_id"]:
                steps = read(folder/"sandbox.json")
                assert [s["kind"] for s in steps] == ["LOCATED","WRONG_OBJECT","BOUNDED_NEGATIVE","CONFLICT","PARTIAL"]
                assert [s["state"]["total_cost"] for s in steps] == [3,4,3,4,4]
                assert all(s["state"]["asked_count"] == 1 for s in steps)
                for i in (0,2):
                    old, new = [s["state"] for s in steps[i:i+2]]
                    assert new["workflow_id"] == old["workflow_id"] and new["withdrawn_action_ids"] == [old["priority_id"]]
                calls["T03"] += sum(s["fixture_calls"] for s in steps)
            print("PASS", width, case, row["actual_state"], row["total_cost"], *identity)
        print("NETWORK", width, read(group/"network.json"))
    assert identities["5598799"][0] != identities["5598799-drill"][0]
    print("PASS", len(runs), "distinct runs, 4 sources x 9 fields, 108 downloads, selected fixtures", calls)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    verify(Path(sys.argv[1]))
