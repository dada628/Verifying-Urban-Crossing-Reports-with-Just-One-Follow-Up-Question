"""Offline evidence, gate, T02 fixture and handoff reconciliation. No network or held-out data."""
import argparse
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app import t02
from backend.app.schemas import Handoff, LockReceipt, ReviewPacket, canonical_json, sha256_json
from backend.app.snapshots import ROOT, Snapshots
from backend.app.t02.gate import observer_drill
from backend.app.t02.validation import validate
from scripts.verify_r03 import offline
from scripts.verify_r08 import capture, save

CASES = [
    ("4927158-A", "WAIT", "RESPONDER_CAPABILITY_UNKNOWN"),
    ("5598799", "WAIT", "RESPONDER_CAPABILITY_UNKNOWN"),
    ("5598799-drill", "ASK", "ELIGIBLE"),
    ("CN-01", "ASK", "ELIGIBLE"),
    ("5587611", "WAIT", "HIGH_OBSTRUCTION_RISK"),
    ("5522687", "DIRECT", "DIRECT_ACTION_IDENTIFIED"),
    ("5625401", "DIRECT", "DIRECT_ACTION_IDENTIFIED"),
    ("CN-02", "DIRECT", "DIRECT_ACTION_IDENTIFIED"),
    ("4927158-B", "WAIT", "HIGH_OBSTRUCTION_RISK"),
]


def main(out):
    sys.addaudithook(offline)
    store = Snapshots()
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    data = ROOT/"backend/tests/data"
    for key, state, reason in CASES:
        if key.endswith("-B"):
            lock = LockReceipt.model_validate_json((data/"lock.json").read_bytes())
            assert rows[0]["draft"] == lock.draft_fingerprint
            r = store.after_lock(lock, Handoff.model_validate_json((data/"t04.json").read_bytes()))
        elif key.endswith("-drill"):
            r = observer_drill(store)
            original = store.initial(5598799)
            assert r.input_fingerprint != original.input_fingerprint
            for attr in ("allowed_segments","object_refs","coordinates","attachment_refs","cutoff_utc"):
                assert getattr(r,attr) == getattr(original,attr)
        else:
            r = store.initial(key if key.startswith("CN") else int(key.split("-")[0]))
        with patch.object(t02,"fixture",wraps=t02.fixture) as spy, patch.object(t02,"request_completion") as net:
            record = capture(r)
            net.assert_not_called()
        a = record["audit"]
        p = ReviewPacket.model_validate(record["packet"])
        receipt = t02.T02Receipt.model_validate(a["t02"])
        gate = receipt.gate
        assert receipt.run_id == a["run_id"] and gate.reason == reason
        assert gate.input_fingerprint == p.decision.input_fingerprint == r.input_fingerprint
        assert gate.note_id == r.note_id and gate.cutoff_utc == r.cutoff_utc and gate.source_tag == r.source_tag
        assert p.decision.state == p.handoff.state == a["plan"]["state"] == state
        assert gate.asked_count == receipt.sent == receipt.replies == receipt.network_calls == 0
        assert gate.remaining == 1 and not p.decision.withdrawn_action_ids
        assert a["proof"]["pending_actions"] == p.decision.pending_actions
        assert [line["action"] for line in a["plan"]["lines"]] == p.decision.pending_actions
        assert a["plan"]["total_cost"] == len(p.decision.pending_actions) == (1 if state=="DIRECT" else 4)
        assert receipt.fixture_calls == spy.call_count == len(receipt.candidates) == int(reason=="ELIGIBLE")
        if reason=="ELIGIBLE":
            assert gate.verified and gate.proof and gate.proof.observed_at <= r.cutoff_utc
            payload,prompt=t02.messages(gate,p.extraction)
            assert spy.call_args.args==(payload,) and sha256_json(prompt)==receipt.prompt_hash
            assert not any(k in canonical_json(prompt) for k in ("expected","reply_text","http:","https:",
                                                                  "allowed_segments","decision","holdout"))
            record["runtime_messages"]=prompt
            wire=canonical_json(dict(note_id=r.note_id,candidates=[q.model_dump() for q in receipt.candidates]))
            assert validate(wire,payload)==(receipt.candidates,receipt.checks)
            q,=receipt.candidates
            assert q==p.candidate and q.question_id==p.decision.question_id==p.handoff.question.question_id
            assert set(q.evidence_refs)<=set(a["proof"]["support_refs"])==set(p.decision.support_refs)
            assert set(q.fallback_branches)=={"PARTIAL","WEAK_NEGATIVE","WRONG_OBJECT","CONFLICT","NO_REPLY"}
            for oid in q.evidence_refs:
                assert any(x["observation_id"]==oid and x["segment_id"] in p.handoff.evidence and
                           x["visible_at_utc"]<=r.cutoff_utc for x in a["proof"]["links"])
        else:
            assert not (receipt.checks or receipt.prompt_hash or p.candidate or p.handoff.question)
        save(out,key,record)
        rows.append(dict(case=key,source=r.source_tag,capability=r.responder_context.observation_capability,
                         reason=reason,state=state,calls=spy.call_count,asked=gate.asked_count,
                         cost=a["plan"]["total_cost"],draft=record["draft_fingerprint"]))
        print("PASS",key,r.source_tag,r.responder_context.observation_capability,reason,state,
              "fixture",spy.call_count,"sent",receipt.sent,"cost",rows[-1]["cost"])
    assert sum(x["calls"] for x in rows)==2
    save(out,"summary",rows)
    print("PASS 9 views, 7 blocked, 2 T02 offline fixture calls, 0 live, 0 sent, 0 replies, sockets disabled")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,default=Path("artifacts/r10-verify"))
    main(parser.parse_args().out)
