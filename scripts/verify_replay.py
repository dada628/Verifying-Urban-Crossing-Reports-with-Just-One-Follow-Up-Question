"""Reproduce Appendix A from frozen sources, without calling any network service."""
import argparse
import json
import sys
from pathlib import Path

if __name__=="__main__" and "--m5" in sys.argv:
    from r20 import main as run_m5
    raise SystemExit(run_m5())

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import Response
from backend import main
from backend.app.archives import archive_history, first_history
from backend.app.offline import replay
from backend.app.schemas import Handoff, LockReceipt, canonical_json
from backend.app.snapshot_builder import SnapshotBuilder, cache_key, model_payload
from backend.app.snapshots import BENCHMARKS, DEMOS, ROOT, Snapshots
from scripts.verify_r03 import offline

A = "2026-09-23T09:34:44Z"
B = "2026-09-23T17:57:24Z"
MARKERS = ("Cringle Street", "Moat Street", "NE", "road work", "temporary pedestrian paths", "reopened")
EXPECTED = {
    A: "sha256:17bff50a3908fa84e631631d847d0a39c54ce8242da95701bb32a678288dc1c5",
    B: "sha256:01398d97829fb7f7fb35b42f8205cdcd8516da175dc897a34ab363f20a49fc0b",
}


def require(condition, label):
    if not condition:
        raise ValueError(label)


def scan(label, raw):
    counts = {m: raw.count(m.encode()) for m in MARKERS}
    print(label, counts)
    require(not any(counts.values()), "FUTURE_MARKER")


def audit_history(store, n):
    review = store.initial(n)
    if n in DEMOS:
        return first_history(review, store.captures, store.demo_created)
    note = json.loads(store.checked(f"cases/dev_benchmarks/{n}.json"))
    objects = [json.loads(store.checked("cases/dev_benchmarks/objects/" + ref.replace("/", "-") + ".json"))
               for ref in review.object_refs]
    return archive_history(review, note, objects, store.captures)


def verify(out=None):
    store = Snapshots()
    initial = store.initial(4927158)
    a_payload = model_payload(initial)
    scan("A model", a_payload)
    front = main.snapshot("4927158", Response())
    api = front.model_dump_json().encode()
    scan("A API", api)
    require(front.cache_key == cache_key(initial), "A_API_KEY")
    draft = Handoff.model_validate_json((ROOT / "backend/tests/data/t04.json").read_bytes())
    receipt = LockReceipt.model_validate_json((ROOT / "backend/tests/data/lock.json").read_bytes())
    require(replay(initial).handoff == draft, "A_DRAFT")
    later = store.after_lock(receipt, draft)
    for n in (*BENCHMARKS, *DEMOS):
        review = store.initial(n)
        source = audit_history(store, n)
        builder = SnapshotBuilder(source)
        audit = builder.build(review.cutoff_utc)
        rule = replay(review).review
        transport = main.snapshot(str(n), Response())
        wire = model_payload(review)
        require(canonical_json(review) == canonical_json(rule) == canonical_json(audit)
                == canonical_json(transport.snapshot), "CONSUMER_DRIFT")
        expected_wire = {key: review.model_dump(mode="json")[key] for key in
                         ("note_id", "cutoff_utc", "coordinates", "object_refs", "allowed_segments")}
        expected_wire["attachment_refs"] = [{"status": a.status} for a in review.attachment_refs]
        require(wire == canonical_json(expected_wire).encode(), "T01_PROJECTION_DRIFT")
        require(not builder.pending, "UNEXPECTED_PENDING")
        require(cache_key(audit) == transport.cache_key == cache_key(rule), "KEY_DRIFT")
        print("PASS shared model/rule/evaluation/API", n, review.source_tag.value, review.input_fingerprint)
        if n == 4927158:
            for cutoff, expected in ((A, initial), (B, later)):
                result = builder.build(cutoff)
                require(result == expected and result.input_fingerprint == EXPECTED[cutoff], "APPENDIX_A")
                print("PASS", cutoff, [s.segment_id for s in result.allowed_segments],
                      result.input_fingerprint, "cache", cache_key(result))
    require(cache_key(initial) != cache_key(later) and
            cache_key(initial) != cache_key(initial, "live_model"), "CACHE_COLLISION")
    if out:
        out.mkdir(parents=True, exist_ok=True)
        for name, data in (("A.model.json", a_payload), ("A.api.json", api), ("B.model.json", model_payload(later))):
            (out / name).write_bytes(data)
    print("PASS 7 cases, 2 cutoffs, offline only; B kept outside public API")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", choices=["4927158"], default="4927158")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--q1-replies", action="store_true")
    args = parser.parse_args()
    sys.addaudithook(offline)
    if args.q1_replies:
        from scripts.verify_r13 import verify as verify_replies
        verify_replies(args.out)
    else:
        verify(args.out)
