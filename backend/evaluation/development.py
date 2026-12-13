"""Explicit nine-view allowlist. No discovery or pool traversal."""
from pathlib import Path
from backend.app.snapshots import Snapshots, ROOT
from backend.app.schemas import Handoff, LockReceipt
from backend.app.t02.gate import observer_drill
from backend.app.t02.validation import catalogs, CATALOG_SHA
from backend.app.action_costs import load_rules, VERSION, DIGEST
from .contracts import EvaluationInput, Parameters

HOME = Path(__file__).parent
CASES = ("4927158-A","5522687","5587611","5598799","5625401","CN-01","CN-02",
         "5598799-drill","4927158-B")


def development():
    load_rules()
    catalogs()
    store = Snapshots()
    for key in CASES:
        if key.endswith("-B"):
            data = ROOT/"backend/tests/data"
            lock = LockReceipt.model_validate_json((data/"lock.json").read_bytes())
            draft = Handoff.model_validate_json((data/"t04.json").read_bytes())
            review = store.after_lock(lock, draft)
            pool = "history"
        elif key.endswith("-drill"):
            review, pool = observer_drill(store), "synthetic"
        elif key.startswith("CN-"):
            review, pool = store.initial(key), "chinese"
        else:
            review, pool = store.initial(int(key.removesuffix("-A"))), "international"
        yield EvaluationInput(case_id=key, pool=pool, event_group_id=f"event-{review.note_id}",
            review=review, parameters=Parameters(), rule_version=VERSION,
            action_cost_version="sha256:"+DIGEST, branch_catalog_version="sha256:"+CATALOG_SHA)
