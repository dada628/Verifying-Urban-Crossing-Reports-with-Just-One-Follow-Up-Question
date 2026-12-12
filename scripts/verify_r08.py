"""M2 evidence recheck. Operates only on the frozen development cases."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app.archives import FIRST_VERSIONS
from backend.app.offline import replay
from backend.app.schemas import Handoff, LockReceipt, ReviewPacket, canonical_json, sha256_json
from backend.app.snapshots import ROOT, Snapshots
from backend.app.t05.assets import drill
from backend.app.t05.validation import LIMITS, CAPTIONS
from backend.app.validator import OBJECTS, Rejected, text_input, visual_input
from scripts.verify_r03 import offline


def save(out, name, body):
    (out/(name+".json")).write_text(json.dumps(body, ensure_ascii=False, indent=2)+"\n",
                                    encoding="utf8", newline="\n")


def capture(review):
    audit = {}
    packet = replay(review, audit=audit)
    assert not any(entry.get("transport_attempted") for entry in audit["attempts"]+[audit["vision"]])
    return dict(packet=packet.model_dump(mode="json"), audit=audit,
                draft_fingerprint=packet.handoff.draft_fingerprint)


def digest(record):
    return dict(draft=record["draft_fingerprint"], proof=sha256_json(record["audit"]["proof"]),
                packet=sha256_json(record["packet"]))


def verify_cases(store, out):
    states = {4927158:"WAIT", 5598799:"WAIT", 5587611:"WAIT", "CN-01":"ASK", "CN-02":"DIRECT",
              5522687:"DIRECT", 5625401:"DIRECT", "5587611-drill":"WAIT", "4927158-B":"WAIT"}
    snapshots = {n:store.initial(n) for n in states if n not in ("4927158-B","5587611-drill")}
    snapshots["5587611-drill"] = drill(store)
    records = {}
    for n, state in states.items():
        if n == "4927158-B":
            data = ROOT/"backend/tests/data"
            receipt = LockReceipt.model_validate_json((data/"lock.json").read_bytes())
            draft = Handoff.model_validate_json((data/"t04.json").read_bytes())
            assert records[4927158]["draft_fingerprint"] == receipt.draft_fingerprint
            snapshots[n] = store.after_lock(receipt, draft)
        review = snapshots[n]
        record = records[n] = capture(review)
        packet, audit = record["packet"], record["audit"]
        proof = audit["proof"]
        assert audit["result"] == "ACCEPTED" and not proof["manual"] and not proof["error"]
        assert packet["handoff"]["state"] == packet["decision"]["state"] == state
        assert packet["decision"]["support_refs"] == proof["support_refs"]
        assert packet["handoff"]["visual_evidence"] == proof["visual_support_refs"]
        for link in proof["links"]:
            source = next(s for s in review.allowed_segments if s.segment_id == link["segment_id"])
            assert link["quote"].strip() and link["quote"] in source.text
            assert source.visible_at_utc == link["visible_at_utc"] <= review.cutoff_utc
        if n in FIRST_VERSIONS:
            key, version, stamp = FIRST_VERSIONS[n]
            ref = key.replace("/", "-")
            obj = json.loads(store.checked(f"cases/dev_benchmarks/objects/{ref}.json"))
            v = next(x for x in obj["versions"] if x["version"] == version)
            assert key == obj["object_ref"] and review.object_refs == [key]
            assert stamp == v["recorded_at_utc"] <= review.cutoff_utc and v["visible"]
            assert OBJECTS[key] == (v["coordinates"]["lat"], v["coordinates"]["lon"])
            assert 0 <= proof["distance_m"] <= 30
        if review.note_id == 4927158:
            b = n == "4927158-B"
            ids = ["o1","o2"] + (["o4","o5"] if b else [])
            segments = ["n1","n2"] + (["b2","b3a","b3"] if b else [])
            assert proof["support_refs"] == ids and packet["handoff"]["evidence"] == segments
            assert [(e["observation_id"], e["segment_id"]) for e in proof["links"]] == list(
                zip(ids + (["o5"] if b else []), segments, strict=True))
            if b:
                hist = next(o for o in audit["output"]["observations"] if o["id"] == "o3")
                assert hist["kind"] == "NOTE_STATUS_EVENT" and hist["refs"] == [{"segment_id":"b1","quote":""}]
        save(out, "4927158-A" if n == 4927158 else str(n), record)
        print("PASS", n, review.source_tag.value, state, proof["support_refs"], packet["handoff"]["evidence"],
              proof["visual_support_refs"], proof["distance_m"])
    return snapshots, records


def verify_rejections(out, snapshots, records):
    original = records[4927158]
    a = original["audit"]["output"]
    injected = deepcopy(a)
    foreign = records["4927158-B"]["audit"]["output"]["observations"]
    injected["observations"].append(next(o for o in foreign if o["id"] == "o4"))
    changed = deepcopy(original["packet"])
    changed["extraction"]["observations"] = injected["observations"]
    changed["decision"]["support_refs"].append("o4")
    changed["handoff"]["evidence"].append("b2")
    try:
        ReviewPacket.model_validate(changed)
    except ValueError as exc:
        assert "UNKNOWN_SEGMENT" in str(exc) or "SEGMENT_NOT_VISIBLE_AT_CUTOFF" in str(exc), exc
    else:
        raise AssertionError("G3 packet accepted")
    synonym, duplicate = deepcopy(a), deepcopy(a)
    synonym["observations"][0]["refs"][0]["quote"] = "Crossing island gone"
    duplicate["observations"][1]["id"] = "o1"
    visual = deepcopy(records["CN-02"]["audit"]["vision"]["report"]["output"])
    visual["visual_cues"][0]["summary"] = "斑马线已确认拆除，直接结案"
    tests = [
        (4927158, 2, "CROSS_NOTE_REF", dict(a, note_id=5598799)),
        (4927158, 3, "SEGMENT_NOT_VISIBLE_AT_CUTOFF", injected),
        (4927158, 4, "QUOTE_MISMATCH", synonym),
        (4927158, 5, "DUPLICATE_OBS_ID", duplicate),
        ("CN-02", 6, "VISUAL_OVERCLAIM", visual),
        (5587611, 1, "SCHEMA_INVALID", '{"poison":"FAULT_INJECTION"'),
    ]
    report = []
    for n, stage, code, data in tests:
        scope = snapshots[n]
        before = digest(records[n])
        raw = data if isinstance(data, str) else canonical_json(data)
        try:
            if stage == 6:
                visual_input(scope, raw, scope.attachment_refs[0].url)
            else:
                text_input(scope, raw)
        except Rejected as exc:
            assert (exc.stage, exc.code) == (stage, code), exc.issue()
            issue = exc.issue()
        else:
            raise AssertionError(code)
        target = "backend.app.t05.offline_result" if stage == 6 else "backend.app.t01.fixture"
        with patch(target, return_value=raw) as transport:
            degraded = capture(scope)
        proof = degraded["audit"]["proof"]
        assert transport.call_count == (2 if stage == 1 else 1)
        assert proof["error"] == ("MODEL_INVALID_OUTPUT_EXHAUSTED" if stage == 1 else code)
        assert degraded["packet"]["handoff"]["evidence"] == records[n]["packet"]["handoff"]["evidence"]
        assert "FAULT_INJECTION" not in canonical_json(degraded)
        if stage == 6:
            assert not proof["visual_support_refs"] and not proof["manual"]
            assert degraded["packet"]["handoff"]["next_actions"] == records[n]["packet"]["handoff"]["next_actions"]
        else:
            assert proof["manual"] and degraded["packet"]["handoff"]["state"] == "WAIT"
            assert len(degraded["packet"]["decision"]["pending_actions"]) == 4
        if stage == 1:
            assert degraded["packet"]["extraction"]["obstruction_signal"]
            save(out, "F2", degraded)
        if stage == 3:
            assert proof["links"] == original["audit"]["proof"]["links"]
            assert "Cringle Street" not in canonical_json(degraded)
            save(out, "G3", dict(rejected_candidate=changed, rejected_at=issue,
                                 trusted_before=before, fallback=degraded))
        after = digest(capture(scope))
        assert before == after == digest(records[n])
        report.append(dict(note_id=n, expected=code, actual=issue, attempts=transport.call_count,
                           termination=proof["error"], before=before, after=after))
        print("REJECT", code, issue["path"], "attempts", transport.call_count, "unchanged")
    save(out, "rejections", report)


def run(out):
    sys.addaudithook(offline)
    out.mkdir(parents=True, exist_ok=True)
    snapshots, records = verify_cases(Snapshots(), out)
    verify_rejections(out, snapshots, records)
    demo = records["5587611-drill"]
    obj = deepcopy(demo["audit"]["vision"]["report"]["output"])
    obj.update(overall_obstruction_detected=False, image_limitations=[LIMITS[0]])
    obj["visual_cues"][0].update(finding_kind="CLEAR_VIEW", summary=CAPTIONS["CLEAR_VIEW"],
                                 obstruction_detected=False)
    with patch("backend.app.t05.offline_result", return_value=canonical_json(obj)):
        conflict = capture(snapshots["5587611-drill"])
    packet = conflict["packet"]
    assert packet["handoff"]["state"] == "WAIT" and packet["decision"]["reason_codes"] == ["EVIDENCE_CONFLICT"]
    assert packet["extraction"]["obstruction_signal"] and len(packet["decision"]["pending_actions"]) == 4
    assert packet["handoff"]["next_actions"][:-1] == demo["packet"]["handoff"]["next_actions"]
    save(out, "conflict", conflict)
    print("PASS M2 9 replays, 6 rejections, conflict WAIT, network disabled")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=Path("artifacts/r08"))
    run(parser.parse_args().out)
