"""Round 05. Tampering tests operate on temporary fixtures, never on the original archive."""
import json
import shutil
from hashlib import sha256
from pathlib import Path

import pytest
from pydantic_core import PydanticCustomError

from backend.app.schemas import Handoff, LockReceipt, input_fingerprint
from backend.app.snapshots import FIRST, LATER, ROOT, Snapshots

DATA = Path(__file__).parent / "data"


def example(name):
    return json.loads((DATA / f"{name}.json").read_bytes())


def test_changed_draft_and_recomputed_receipt_must_not_unlock(monkeypatch):
    store = Snapshots()
    draft = Handoff.model_validate({**example("t04"), "target": "另一个路口"})
    receipt = LockReceipt.model_validate({**example("lock"), "draft_fingerprint": draft.draft_fingerprint})
    opened = []
    read = store.checked
    monkeypatch.setattr(store, "checked", lambda name: opened.append(name) or read(name))
    with pytest.raises((ValueError, PydanticCustomError)):
        store.after_lock(receipt, draft)
    assert LATER not in opened and "cases/dev_benchmarks/4927158.json" not in opened


@pytest.mark.parametrize("attack", ["backdate", "switch_cutoff", "attachment"])
def test_rehashed_tampering_must_not_replace_frozen_authority(tmp_path, attack):
    root = shutil.copytree(ROOT / "fixtures", tmp_path / "fixtures")
    path = root / FIRST[4927158]
    data = json.loads(path.read_bytes())
    if attack == "backdate":
        future = example("delta")["added_segments"][1]
        data["allowed_segments"].append(dict(future, visible_at_utc=data["cutoff_utc"]))
    elif attack == "attachment":
        data["attachment_refs"].append({"url": "https://example.invalid/future.jpg", "status": "verified"})
    else:
        data = json.loads((root / LATER).read_bytes())
    data["input_fingerprint"] = input_fingerprint(data)
    path.write_bytes(json.dumps(data).encode())
    manifest = root / "cases/manifest.json"
    ledger = json.loads(manifest.read_bytes())
    ledger["sha256"][FIRST[4927158]] = sha256(path.read_bytes()).hexdigest()
    ledger["initial"]["4927158"]["input_fingerprint"] = data["input_fingerprint"]
    manifest.write_bytes(json.dumps(ledger).encode())
    with pytest.raises(ValueError, match="MANIFEST"):
        Snapshots(root).initial(4927158)
