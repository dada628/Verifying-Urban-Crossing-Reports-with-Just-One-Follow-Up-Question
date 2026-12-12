"""Offline by default. Explicit --live accepts one initial case, never the later archive."""
import argparse
import json
import sys
from pathlib import Path

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.offline import replay
from backend.app.schemas import Handoff, LockReceipt
from backend.app.snapshots import FIRST, ROOT, Snapshots
from backend.app.t01 import extract, messages
from scripts.verify_r03 import offline
from scripts.verify_replay import MARKERS

CASES = {str(n): n for n in FIRST}


def run(live_case, out):
    if not live_case:
        sys.addaudithook(offline)
    store = Snapshots()
    print("LIVE REQUESTED" if live_case else "OFFLINE fixtures, Python sockets disabled")
    if out:
        out.mkdir(exist_ok=True, parents=True)
    counts = []
    for key in ([live_case] if live_case else [*CASES, "4927158-B"]):
        if key == "4927158-B":
            data = ROOT / "backend/tests/data"
            receipt = LockReceipt.model_validate_json((data / "lock.json").read_bytes())
            draft = Handoff.model_validate_json((data / "t04.json").read_bytes())
            review = store.after_lock(receipt, draft)
        else:
            review = store.initial(CASES[key])
        prompt = messages(review)
        if key == "4927158":
            assert not any(m in prompt[1]["content"] for m in MARKERS)
        if key == "CN-01":
            assert "绿色施工围挡" not in prompt[1]["content"] and "东边被挡住" not in prompt[1]["content"]
        audit = {}
        try:
            text = extract(review, audit=audit, data_snapshot=store.manifest["version"], live=bool(live_case))
        except ValueError as err:
            print("REJECTED", key, str(err))
            return 1
        finally:
            record = dict(audit=audit, messages=prompt)
            if out:
                (out / f"{key}.json").write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n",
                                                 encoding="utf-8", newline="\n")
            elif live_case:
                print(json.dumps(record, ensure_ascii=False))
        segments = {s.segment_id: s for s in review.allowed_segments}
        for row in audit["locations"]:
            segment = segments[row["segment_id"]]
            assert row["visible_at_utc"] == segment.visible_at_utc <= review.cutoff_utc
            assert segment.text[row["start"]:row["end"]] == row["quote"]
            if not row["quote"]:
                assert segment.text == "" and segment.event in ("closed", "reopened") and row["timeline_only"]
        if not live_case:
            trace = {}
            packet = replay(review, audit=trace)
            assert text.model_dump() == trace["wire_output"] and audit["locations"] == trace["wire_locations"]
            assert trace["output"]["observations"] == [o.model_dump() for o in packet.extraction.observations]
            assert not any(o.timeline_only and o.id in packet.decision.support_refs
                           for o in packet.extraction.observations)
            assert text.obstruction_hint == (key in {"4927158-B", "5587611"})
            if key == "4927158-B":
                assert packet.decision.state == "WAIT" and "b1" not in packet.handoff.evidence
                assert {"b2", "b3a", "b3"} <= set(packet.handoff.evidence)
                assert "final_layout" in text.unknowns
        counts.extend(audit["locations"])
        print("PASS", key, review.cutoff_utc, review.source_tag.value, audit["model_mode"],
              "refs", len(audit["locations"]), "obstruction", text.obstruction_hint,
              "unknowns", ",".join(text.unknowns))
    print("PASS", len(counts), "locations:", sum(bool(r["quote"]) for r in counts), "nonempty,",
          sum(not r["quote"] for r in counts), "empty status events")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path)
    parser.add_argument("--live", choices=CASES)
    args = parser.parse_args()
    sys.exit(run(args.live, args.out))
