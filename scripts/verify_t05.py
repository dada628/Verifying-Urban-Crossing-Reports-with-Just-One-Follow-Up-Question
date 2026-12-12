"""Offline verification for seven first snapshots, locked B and the #5587611 drill."""
import argparse
import json
from pathlib import Path
import sys

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.offline import replay
from backend.app.schemas import Handoff, LockReceipt
from backend.app.snapshots import FIRST, ROOT, Snapshots
from backend.app.t05 import CAUTION, SYSTEM
from backend.app.t05.assets import drill
from scripts.verify_r03 import offline

KEYS = {str(n): n for n in FIRST}
DEMO = "5587611-drill"


def run(out, live, fetch):
    if not live:
        sys.addaudithook(offline)
        print("OFFLINE Python sockets disabled, T01 and T05 fixtures")
    else:
        print("Explicit live vision request; T01 offline; public photo fetch enabled:", fetch)
    store = Snapshots()
    out.mkdir(parents=True, exist_ok=True)
    for key in ([live] if live else [*KEYS, DEMO, "4927158-B"]):
        if key == DEMO:
            review = drill(store)
        elif key == "4927158-B":
            tests = ROOT / "backend/tests/data"
            receipt = LockReceipt.model_validate_json((tests / "lock.json").read_bytes())
            draft = Handoff.model_validate_json((tests / "t04.json").read_bytes())
            review = store.after_lock(receipt, draft)
        else:
            review = store.initial(KEYS[key])
        audit = {}
        packet = replay(review, audit=audit, live_vision=bool(live), fetch=fetch)
        vision = audit["vision"]
        report = vision["report"]
        assert vision["run_id"] == audit["run_id"]
        assert report["input_fingerprint"] == review.input_fingerprint
        assert report["source_tag"] == review.source_tag
        assert packet.decision.visual_support_refs == packet.handoff.visual_evidence
        assert packet.extraction.obstruction_signal == (
            audit["output"]["obstruction_hint"] or report["visual_obstruction_signal"])
        if report["output"]:
            assert report["visible_at_utc"] <= review.cutoff_utc and report["status"] == "verified"
            assert all(c.source_level == "VISUAL_CANDIDATE" for c in packet.extraction.visual_cues)
            assert (CAUTION in packet.handoff.completion_checks) == report["visual_obstruction_signal"]
        else:
            assert not packet.handoff.visual_evidence and not packet.extraction.visual_cues
        if not live:
            assert not vision["transport_attempted"] and not vision["vision_model_id"]
            assert bool(report["output"]) == (key in (DEMO, "CN-02"))
            assert report["visual_obstruction_signal"] == (key == DEMO)
            if key == DEMO:
                assert packet.handoff.state == "WAIT" and packet.review.source_tag == "SYNTHETIC_DRILL"
            if key in ("4927158", "4927158-B", "5587611"):
                assert report["reason"] == "NO_CACHED_IMAGE"
                assert report["visible_at_utc"] == review.allowed_segments[0].visible_at_utc
                assert packet.handoff.state == "WAIT"
        print(key, report["source_tag"], report["origin"], report["status"], report["reason"],
              "T01", audit["output"]["obstruction_hint"], "T05", report["visual_obstruction_signal"],
              "merged", packet.extraction.obstruction_signal, packet.handoff.state, packet.handoff.visual_evidence)
        trace = dict(audit=audit, system_prompt=SYSTEM, frozen_input=review.model_dump(mode="json"),
                     merged_fingerprint=packet.review.input_fingerprint, decision=packet.decision.model_dump(),
                     handoff=packet.handoff.model_dump(), draft_fingerprint=packet.handoff.draft_fingerprint)
        (out / f"{key}.json").write_text(json.dumps(trace, ensure_ascii=False, indent=2) + "\n",
                                        encoding="utf-8", newline="\n")
        if live and not report["output"]:
            print("TEXT ONLY; live vision NOT verified. transport_attempted =", vision["transport_attempted"])
            return 1
    print("PASS", "live vision" if live else "9 projections; 2 diagrams; 0 field photos; 0 VLM calls")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", choices=[*KEYS, DEMO])
    parser.add_argument("--allow-public-photo", action="store_true")
    parser.add_argument("--out", type=Path, default=Path("artifacts/t05"))
    args = parser.parse_args()
    if args.allow_public_photo and not args.live:
        parser.error("--allow-public-photo requires --live")
    sys.exit(run(args.out, args.live, args.allow_public_photo))
