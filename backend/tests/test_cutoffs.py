"""Round 05. Tampering tests operate on temporary fixtures, never on the original archive."""
import json
import shutil
from hashlib import sha256
from pathlib import Path

import pytest
from pydantic_core import PydanticCustomError

from backend.app.schemas import Handoff, LockReceipt, input_fingerprint
from backend.app.snapshots import FIRST, LATER, ROOT, Snapshots
from backend.app.snapshot_builder import Comment, ObjectVersion, SnapshotBuilder, cache_key, model_payload
from backend.app.schemas import canonical_json, sha256_json
from scripts.verify_replay import A, B, EXPECTED, audit_history, verify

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


SECOND = "2026-09-23T09:34:45Z"


def test_all_consumers():
    verify()


def material(**changes):
    row = dict(note_id=4927158, source_tag="OSM_BENCHMARK", occurred_at_utc=A, visible_at_utc=SECOND,
               captured_at_utc="2026-12-12T08:21:11Z", event="commented", source_id="extra",
               text="road work", quotes=[dict(segment_id="x1", start=0, length=9)])
    return Comment.model_validate({**row, **changes})


@pytest.mark.parametrize("event", ["commented", "reopened", "closed", "recorded_edit"])
def test_dynamic_future_events_are_byte_invariant(event):
    source = audit_history(Snapshots(), 4927158)
    before = SnapshotBuilder(source).build(A)
    source.comments.append(material(event=event))
    source.versions.append(ObjectVersion(note_id=4927158, source_tag="OSM_BENCHMARK",
        source_id="c1", occurred_at_utc=A, visible_at_utc=SECOND, captured_at_utc=B,
        object_ref="node/567", verified=True, present=True, version=5, changeset=67890))
    source.photos.append(source.photos[0].model_copy(update={
        "visible_at_utc": SECOND, "attachment": {"url": "https://example.invalid/after.jpg", "status": "verified"}}))
    source.comments.reverse()
    after = SnapshotBuilder(source).build(A)
    assert canonical_json(before.allowed_segments[0]) == canonical_json(after.allowed_segments[0])
    assert canonical_json(before.model_dump()["allowed_segments"]).encode() == canonical_json(
        after.model_dump()["allowed_segments"]).encode()
    assert model_payload(before) == model_payload(after)
    assert before.input_fingerprint == after.input_fingerprint == EXPECTED[A]
    assert cache_key(before) == cache_key(after)
    print(event, "late comment/edit/photo byte invariant", after.input_fingerprint)


def test_equal_cutoff_and_one_second_late():
    source = audit_history(Snapshots(), 4927158)
    source.comments.append(material())
    builder = SnapshotBuilder(source)
    a, late = builder.build(A), builder.build(SECOND)
    assert [s.segment_id for s in a.allowed_segments] == ["n1", "n2"]
    assert [s.segment_id for s in late.allowed_segments] == ["n1", "n2", "x1"]
    assert late.allowed_segments[-1].visible_at_utc == SECOND
    print("equal included n2; +1 second excluded x1 until", SECOND)


def test_stable_same_time_ranges():
    source = audit_history(Snapshots(), 4927158)
    source.comments.reverse()
    for comment in source.comments:
        comment.quotes.reverse()
    b = SnapshotBuilder(source).build(B)
    assert [s.segment_id for s in b.allowed_segments][-2:] == ["b3a", "b3"]
    assert b.input_fingerprint == EXPECTED[B]


@pytest.mark.parametrize("change", [dict(note_id=5522687), dict(source_tag="OSM_HOLDOUT"),
                                    dict(source_tag="SYNTHETIC_DRILL")])
def test_foreign_rows_do_not_affect_payload(change):
    source = audit_history(Snapshots(), 4927158)
    source.comments.append(material(visible_at_utc=A, **change))
    source.photos.append(source.photos[0].model_copy(update=change))
    assert SnapshotBuilder(source).build(A).input_fingerprint == EXPECTED[A]


@pytest.mark.parametrize("field", ["visible_at_utc", "occurred_at_utc"])
def test_unknown_times_are_pending_only(field):
    source = audit_history(Snapshots(), 4927158)
    source.comments.append(material(**{field: None, **({"visible_at_utc": A} if field == "occurred_at_utc" else {})}))
    setattr(source.photos[0], field, None)
    builder = SnapshotBuilder(source)
    view = builder.build(A)
    assert not view.attachment_refs and len(view.allowed_segments) == 2
    assert builder.pending == {"extra": "TIME_UNKNOWN", source.photos[0].attachment.url: "TIME_UNKNOWN"}
    assert b"TIME_UNKNOWN" not in model_payload(view)


@pytest.mark.parametrize("change", [{"occurred_at_utc": SECOND}, {"captured_at_utc": "2026-09-22T01:00:00Z"}])
def test_impossible_clocks_rejected(change):
    source = audit_history(Snapshots(), 4927158)
    source.comments.append(material(visible_at_utc=A, **change))
    with pytest.raises(ValueError, match="EVENT_TIME_ORDER"):
        SnapshotBuilder(source).build(A)


def test_capture_is_not_a_visibility_gate():
    source = audit_history(Snapshots(), 4927158)
    for row in source.comments:
        row.captured_at_utc = "2027-01-01T00:00:00Z"
    assert SnapshotBuilder(source).build(A).input_fingerprint == EXPECTED[A]


def test_photo_publication_and_parent_are_both_required():
    source = audit_history(Snapshots(), 4927158)
    picture = source.photos[0]
    picture.visible_at_utc = SECOND
    builder = SnapshotBuilder(source)
    assert not builder.build(A).attachment_refs
    assert builder.build(SECOND).attachment_refs[0].status == "not_verified"
    picture.source_id = "c5"
    builder = SnapshotBuilder(source)
    assert not builder.build(SECOND).attachment_refs
    assert builder.pending[picture.attachment.url] == "ATTACHMENT_SOURCE_UNVERIFIED"


@pytest.mark.parametrize("n,ref,edit", [(5587611,"node/8373690824",190755461),
                                        (5598799,"node/13246837222",191000665)])
def test_map_version_isolation(n, ref, edit):
    store = Snapshots()
    initial = store.initial(n)
    history = audit_history(store, n)
    last = history.versions[-1]
    assert last.changeset == edit and last.visible_at_utc > initial.cutoff_utc
    assert SnapshotBuilder(history).build(initial.cutoff_utc) == initial
    assert str(edit).encode() not in model_payload(initial)
    assert initial.object_refs == [ref]
    history.versions[-2].verified = False
    builder = SnapshotBuilder(history)
    pending = builder.build(initial.cutoff_utc)
    assert not pending.object_refs and builder.pending[ref] == "VERSION_UNVERIFIED"
    assert pending.input_fingerprint != initial.input_fingerprint


def test_cache_key_dimensions():
    store = Snapshots()
    a = store.initial(4927158)
    assert cache_key(a) == sha256_json([a.note_id, A, "offline_replay", EXPECTED[A]])
    other = store.initial(4927158, unavailable={a.attachment_refs[0].url})
    assert len({cache_key(a), cache_key(other), cache_key(a, "live_model"),
                cache_key(store.initial("CN-01")), cache_key(SnapshotBuilder(audit_history(store, 4927158)).build(B))}) == 5
    with pytest.raises(ValueError):
        cache_key(a, "unknown")


def test_no_report_before_publication():
    with pytest.raises(ValueError, match="NO_VISIBLE_REPORT"):
        SnapshotBuilder(audit_history(Snapshots(), 4927158)).build("2025-08-24T11:50:44Z")


def test_backdating_both_clocks_cannot_publish_c4():
    history = audit_history(Snapshots(), 4927158)
    comment = next(c for c in history.comments if c.source_id == "c4")
    comment.occurred_at_utc = comment.visible_at_utc = A
    with pytest.raises(ValueError, match="SOURCE_TIME_MISMATCH"):
        SnapshotBuilder(history).build(A)


def test_unknown_capture_time_is_pending():
    history = audit_history(Snapshots(), 4927158)
    history.photos[0].captured_at_utc = None
    builder = SnapshotBuilder(history)
    assert not builder.build(A).attachment_refs
    assert builder.pending[history.photos[0].attachment.url] == "TIME_UNKNOWN"
