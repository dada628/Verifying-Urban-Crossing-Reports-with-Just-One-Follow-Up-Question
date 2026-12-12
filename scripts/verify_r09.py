"""Reprice R09 plans from raw B1 units, independent of the production cost function."""
import argparse
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app.snapshots import ROOT, Snapshots
from backend.app.schemas import Handoff, LockReceipt, canonical_json
from backend.app.t05.assets import drill
from backend.app.t05.validation import LIMITS, CAPTIONS
from scripts.verify_r03 import offline
from scripts.verify_r08 import capture, save


FULL = ["L0", "LN", "T", "R"]
# Expectations are test data only. The application has no access to this table.
EXPECTED = {
    "4927158-A": ("WAIT", "KEY_BRANCH_UNVERIFIED", FULL),
    "5522687": ("DIRECT", "DIRECT_ACTION_IDENTIFIED", ["LN"]),
    "5625401": ("DIRECT", "DIRECT_ACTION_IDENTIFIED", ["L0"]),
    "5587611": ("WAIT", "HIGH_OBSTRUCTION_RISK", FULL),
    "5598799": ("WAIT", "RESPONDER_UNVERIFIED", FULL),
    "CN-01": ("ASK", "QUESTION_WORTH_ASKING", FULL),
    "CN-02": ("DIRECT", "DIRECT_ACTION_IDENTIFIED", ["L0"]),
    "5587611-drill": ("WAIT", "HIGH_OBSTRUCTION_RISK", FULL),
    "4927158-B": ("WAIT", "HIGH_OBSTRUCTION_RISK", FULL),
    "conflict": ("WAIT", "EVIDENCE_CONFLICT", FULL),
    "direct-risk": ("DIRECT", "DIRECT_ACTION_IDENTIFIED", ["L0"]),
    "overclaim": ("DIRECT", "DIRECT_ACTION_IDENTIFIED", ["L0"]),
    "degraded": ("WAIT", "EVIDENCE_DEGRADED", FULL),
}


def verify(key, record, raw):
    packet, audit = record["packet"], record["audit"]
    plan, proof = audit["plan"], audit["proof"]
    decision, draft, review = packet["decision"], packet["handoff"], packet["review"]
    state, reason, expected = EXPECTED[key]
    assert state == decision["state"] == draft["state"] == plan["state"]
    assert reason == plan["reason"] == decision["reason_codes"][0] == draft["reason_codes"][0]
    assert (draft["question"] is not None) == (state == "ASK")
    assert not decision["withdrawn_action_ids"]
    rules = json.loads(raw)
    assert plan["rule_version"] == rules["rule_version"] == audit["rule_version"]
    assert plan["config_sha256"] == "sha256:"+sha256(raw).hexdigest()
    for field in ("note_id", "cutoff_utc", "input_fingerprint"):
        assert plan[field] == review[field] == decision[field]
    prices = {r["id"]:r["cost"] for r in rules["actions"]}
    assert prices == dict.fromkeys(FULL, 1)
    assert [r.get("max_m") for r in rules["actions"]] == [5,30,None,None]
    ids = [line["action"] for line in plan["lines"]]
    assert expected == ids == decision["pending_actions"] == proof["pending_actions"]
    assert len(ids) == len(set(ids)) and all(l["cost"] == prices[l["action"]] for l in plan["lines"])
    recomputed = sum(prices[k] for k in set(ids))
    assert plan["total_cost"] == recomputed
    assert plan["support_refs"] == proof["support_refs"] == decision["support_refs"]
    assert set(plan["direct_refs"]) <= set(proof["support_refs"])
    assert bool(plan["direct_refs"]) == (state == "DIRECT")
    assert plan["high_obstruction_risk"] == bool(plan["risks"]) == packet["signals"]["high_obstruction_risk"]
    assert bool(plan["risks"]) == (key in ("5587611","5587611-drill","4927158-B","conflict","direct-risk"))
    for risk in plan["risks"]:
        if risk["cue_id"]:
            assert risk["cue_id"] in draft["visual_evidence"] and not risk["observation_id"]
        else:
            assert risk["segment_id"] in draft["evidence"]
            assert any(all(risk[k] == link[k] for k in ("segment_id","observation_id")) for link in proof["links"])
    if key == "4927158-B":
        assert [(r["observation_id"],r["segment_id"]) for r in plan["risks"]] == [("o5","b3")]
    if key == "5587611":
        assert [r["segment_id"] for r in plan["risks"]] == ["n2a","n2b"]
    if plan["gate"] in ("OBSTRUCTION","EVIDENCE"):
        assert len(draft["next_actions"]) >= 4
        for term,step in zip(["原标注点","相邻","盲区","历史"],draft["next_actions"]):
            assert term in step
    if key == "4927158-B":
        assert "临时行人通道" in draft["next_actions"][2]
    if key == "overclaim":
        assert proof["error"] == "VISUAL_OVERCLAIM" and not draft["visual_evidence"]
    if key == "direct-risk":
        assert plan["gate"] == "DIRECT" and plan["risks"][0]["cue_id"] == "v1"
    if key == "conflict":
        assert plan["gate"] == "EVIDENCE"
    print("PASS", key, state, reason, "+".join(ids), "=", recomputed,
          [(r["reason"],r["segment_id"] or r["cue_id"]) for r in plan["risks"]])
    return dict(key=key, source=review["source_tag"], simulation=key in ("conflict","direct-risk","overclaim","degraded"),
                plan=plan, recomputed=recomputed, evidence=proof["links"], visual=draft["visual_evidence"])


def main(out):
    sys.addaudithook(offline)
    store = Snapshots()
    out.mkdir(parents=True,exist_ok=True)
    rules = (ROOT/"rules/action_costs.json").read_bytes()
    rows = []

    def check(key, review):
        record = capture(review)
        rows.append(verify(key,record,rules))
        save(out,key,record)
        return record

    for note in (4927158,5522687,5625401,5587611,5598799,"CN-01","CN-02"):
        check("4927158-A" if note == 4927158 else str(note),store.initial(note))
    exercise = drill(store)
    check("5587611-drill",exercise)
    data = ROOT/"backend/tests/data"
    later = store.after_lock(LockReceipt.model_validate_json((data/"lock.json").read_bytes()),
                             Handoff.model_validate_json((data/"t04.json").read_bytes()))
    check("4927158-B",later)

    def diagram(name):
        return json.loads((ROOT/f"fixtures/t05/{name}.json").read_bytes())["output"]

    clear = diagram("scaffold")
    clear.update(overall_obstruction_detected=False,image_limitations=[LIMITS[0]])
    clear["visual_cues"][0].update(finding_kind="CLEAR_VIEW",summary=CAPTIONS["CLEAR_VIEW"],obstruction_detected=False)
    with patch("backend.app.t05.offline_result",return_value=canonical_json(clear)):
        check("conflict",exercise)
    risk = diagram("cn02")
    risk.update(overall_obstruction_detected=True,image_limitations=[LIMITS[1]])
    risk["visual_cues"][0].update(finding_kind="SCAFFOLDING_OR_BARRIER",
        summary=CAPTIONS["SCAFFOLDING_OR_BARRIER"],obstruction_detected=True)
    with patch("backend.app.t05.offline_result",return_value=canonical_json(risk)):
        check("direct-risk",store.initial("CN-02"))
    illegal = deepcopy(risk)
    illegal["visual_cues"][0]["source_level"] = "VERIFIED_MATERIAL"
    with patch("backend.app.t05.offline_result",return_value=canonical_json(illegal)):
        check("overclaim",store.initial("CN-02"))
    with patch("backend.app.t01.fixture",return_value="{") as calls:
        check("degraded",store.initial(5625401))
        assert calls.call_count == 2
    assert {r["key"] for r in rows} == EXPECTED.keys()
    save(out,"costs",rows)
    print("PASS 9 frozen/drill views + 4 fault simulations, independent prices, sockets disabled")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,default=Path("artifacts/r09"))
    main(parser.parse_args().out)
