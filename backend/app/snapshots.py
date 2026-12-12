"""Only open explicitly allowed review inputs. Source archives are for offline audit."""
import json
from hashlib import sha256
from pathlib import Path

from .schemas import Handoff, LockReceipt, ReviewInput, input_fingerprint

ROOT = Path(__file__).resolve().parents[2]
BENCHMARKS = (4927158, 5522687, 5587611, 5598799, 5625401)
DEMOS = ("CN-01", "CN-02")
FIRST = {n: f"replay/{n}.json" for n in BENCHMARKS}
FIRST[4927158] = "replay/4927158-A.json"
FIRST.update({n: f"cases/domain_extensions/{n}.json" for n in DEMOS})
LATER = "cases/dev_benchmarks/4927158-B.json"


class Snapshots:
    def __init__(self, root=ROOT / "fixtures"):
        self.root = root
        self.manifest = json.loads((root / "cases/manifest.json").read_bytes())

    def checked(self, relative):
        digest = self.manifest["sha256"][relative]
        data = (self.root / relative).read_bytes()
        if sha256(data).hexdigest() != digest:
            raise ValueError(f"CONTENT_MISMATCH {relative}")
        return data

    def initial(self, note, *, unavailable=()):
        if note not in FIRST:
            raise ValueError("NOT_A_DEVELOPMENT_CASE")
        data = json.loads(self.checked(FIRST[note]))
        original = (ReviewInput.from_benchmark(data) if note in BENCHMARKS
                    else ReviewInput.model_validate(data))
        expected = "OSM_BENCHMARK" if note in BENCHMARKS else "DOMAIN_EXTENSION_DEMO"
        if original.note_id != note or original.source_tag != expected:
            raise ValueError("CASE_OR_SOURCE_MISMATCH")
        record = self.manifest["initial"][str(note)]
        if original.input_fingerprint != record["input_fingerprint"] or record["source_tag"] != expected:
            raise ValueError("INPUT_MISMATCH")
        derived = original.model_dump(mode="json")
        for ref in derived["attachment_refs"]:
            url = ref["url"]
            if url in unavailable:
                ref["status"] = "unavailable"
            elif url.startswith("fixtures/media/"):
                try:
                    self.checked(url.removeprefix("fixtures/"))
                except (KeyError, OSError, ValueError):
                    ref["status"] = "unavailable"
        derived["input_fingerprint"] = input_fingerprint(derived)
        return ReviewInput.model_validate(derived)

    def after_lock(self, receipt: LockReceipt, draft: Handoff):
        """Local fixture consistency only. Server-side authorization belongs to a later round."""
        a = self.initial(4927158)
        receipt.check_against(a, draft)
        if receipt.lock_id != "lock-4927158-A":
            raise ValueError("WRONG_LOCK")
        b = ReviewInput.from_benchmark(json.loads(self.checked(LATER)))
        if (b.note_id != a.note_id or b.cutoff_utc <= a.cutoff_utc
                or b.allowed_segments[:len(a.allowed_segments)] != a.allowed_segments
                or b.input_fingerprint != self.manifest["later_fingerprint"]):
            raise ValueError("INVALID_EXTENSION")
        return b
