"""Round 03. Adversarial tests use temporary copies and synthetic events."""
import math
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic_core import PydanticCustomError

from backend.app.schemas import Extraction, Handoff, LockReceipt, ReviewInput, input_fingerprint
from backend.app.snapshots import FIRST, LATER, ROOT, Snapshots
from backend.tests.test_contracts import ALL, candidate, extraction, packet, signals
from scripts.group_pool import DEV, edges, group
from scripts.verify_r03 import CASES, FIX, TESTS, privacy, read, verify, verify_pool, verify_source


def test_frozen_audit():
    verify()


def test_cn01_partial_drill_is_separate():
    store = Snapshots()
    review = store.initial("CN-01")
    q = candidate(zh="请注明观察日期，标注点东侧 30 米内同一处过街设施的核查结果是什么？",
                  en="With your observation date, what did you find for the same crossing within 30 m east of the pin?")
    initial = packet(review, extraction(review), signals(), q)
    assert initial.handoff.state == "ASK"
    reply = read(CASES / "domain_extensions/CN-01-reply.json")
    assert "东边被挡住看不清" in reply["text"]
    drill = review.model_dump(mode="json")
    drill.update(source_tag=reply["source_tag"], cutoff_utc=reply["visible_at_utc"], asked_count=1)
    drill["allowed_segments"].append({k: reply[k] for k in ("event", "segment_id", "text", "visible_at_utc")})
    drill["input_fingerprint"] = input_fingerprint(drill)
    after = ReviewInput.model_validate(drill)
    item = packet(after, extraction(after, True), signals(fallback_received="PARTIAL"), q)
    assert item.handoff.state == "WAIT" and item.handoff.question is None
    assert item.decision.pending_actions == ALL and store.initial("CN-01") == review
    print("CN-01 given PARTIAL signal: ASK -> WAIT", ALL)


def test_cn02_text_support_and_illustration():
    review = Snapshots().initial("CN-02")
    facts = extraction(review).model_dump()
    facts["visual_cues"] = [dict(cue_id="v1", attachment_url=review.attachment_refs[0].url,
                                source_level="VISUAL_CANDIDATE", finding_kind="MARKING_TRACE",
                                summary="图上可见白色条纹残迹，需到场复核", obstruction_detected=False,
                                confidence_band="MEDIUM")]
    item = packet(review, Extraction.model_validate(facts), signals(direct_action="L0"))
    assert item.handoff.state == "DIRECT" and item.decision.support_refs == ["o1"]
    print("CN-02 given L0 and original text: DIRECT, cue is only VISUAL_CANDIDATE")


def test_no_socket_allowed():
    probe = subprocess.run([sys.executable, "-c", "import socket,sys; from scripts.verify_r03 import offline; "
                            "sys.addaudithook(offline); socket.socket()"], cwd=ROOT,
                           capture_output=True)
    assert probe.returncode != 0 and b"NETWORK_DISABLED" in probe.stderr


def test_a_reads_no_history_or_candidates(monkeypatch):
    store = Snapshots()
    reads = []
    original = Path.read_bytes

    def watch(path):
        reads.append(path)
        return original(path)

    monkeypatch.setattr(Path, "read_bytes", watch)
    a = store.initial(4927158)
    assert reads == [FIX / FIRST[4927158]]
    assert [s.segment_id for s in a.allowed_segments] == ["n1", "n2"]
    assert all(x not in a.model_dump_json() for x in ("Cringle Street", "Moat Street", "temporary pedestrian paths"))


@pytest.mark.parametrize("note", ["4927158-B", "CN-01-reply", "../holdout_pool/index", 4694596])
def test_initial_allowlist(note):
    with pytest.raises(ValueError, match="NOT_A_DEVELOPMENT_CASE"):
        Snapshots().initial(note)


@pytest.mark.parametrize("change", ["draft", "lock", "note"])
def test_bad_lock_never_touches_b(change, monkeypatch):
    store = Snapshots()
    lock, draft = read(TESTS / "lock.json"), read(TESTS / "t04.json")
    if change == "draft":
        draft["target"] = "换一个路口"
    elif change == "lock":
        lock["lock_id"] = "different"
    else:
        lock["note_id"] = 5598799
    original = store.checked

    def before(name):
        assert name != LATER
        return original(name)

    monkeypatch.setattr(store, "checked", before)
    with pytest.raises((ValueError, PydanticCustomError)):
        store.after_lock(LockReceipt.model_validate(lock), Handoff.model_validate(draft))


def test_forged_time_for_future_quote():
    a = Snapshots().initial(4927158)
    forged = a.allowed_segments[0].model_copy(update={"text": "Cringle Street"})
    with pytest.raises(ValueError, match="NOT_A_VISIBLE_QUOTE"):
        verify_source(a.model_copy(update={"allowed_segments": [forged]}), read(CASES / "dev_benchmarks/4927158.json"))


def test_corrupt_snapshot_rejected(tmp_path):
    folder = shutil.copytree(FIX, tmp_path / "fixtures")
    path = folder / FIRST[4927158]
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="CONTENT_MISMATCH"):
        Snapshots(folder).initial(4927158)


@pytest.mark.parametrize("damage", ["missing", "corrupt"])
def test_single_image_damage_keeps_text_and_other_cases(tmp_path, damage):
    folder = shutil.copytree(FIX, tmp_path / "fixtures")
    store = Snapshots(folder)
    expected = {n: store.initial(n) for n in FIRST}
    file = folder / "media/cn02-markings.svg"
    if damage == "missing":
        file.unlink()
    else:
        file.write_bytes(b"invalid")
    changed = store.initial("CN-02")
    assert changed.attachment_refs[0].status == "unavailable"
    assert changed.input_fingerprint != expected["CN-02"].input_fingerprint
    assert changed.allowed_segments == expected["CN-02"].allowed_segments
    assert all(store.initial(n) == expected[n] for n in FIRST if n != "CN-02")


def record(n, metres=0, **fields):
    return {**dict(note_id=n, lat=math.degrees(metres/6371000), lon=0, keywords=[],
                   signals={"site": False, "attribute": False}, threads=[], changesets=[], objects=[]), **fields}


def test_radius_and_transitive_dev_isolation():
    assert "WITHIN_50M" in edges(record(1), record(2, 50))
    assert not edges(record(1), record(2, 50.001))
    rows = [record(DEV[0]), record(2, 49), record(3, 98), record(4, 154)]
    result = group(rows, [])["decisions"]
    assert ["DEV_GROUP" in r["excluded"] for r in result] == [True, True, True, False]


@pytest.mark.parametrize("ref", [dict(objects=["node/1"]), dict(threads=[88]), dict(changesets=[123])])
def test_distant_shared_event(ref):
    log = group([record(DEV[0], **ref), record(55, 1000, **ref)], [])
    assert log["groups"] == 1 and log["blocked_by_dev_group"] == 2


def test_no_promotion_or_group_split():
    rows = read(CASES / "holdout_pool/index.json")
    for field, value in [("sealed_events", 129), ("sealed_events", 1)]:
        log = read(CASES / "holdout_pool/exclusions.json")
        log[field] = value
        with pytest.raises(ValueError, match="GROUP_LOG_MISMATCH"):
            verify_pool(rows, log)
    log = read(CASES / "holdout_pool/exclusions.json")
    next(r for r in log["decisions"] if r["note_id"] == 4694596)["group_id"] = "separate"
    with pytest.raises(ValueError, match="GROUP_LOG_MISMATCH"):
        verify_pool(rows, log)


@pytest.mark.parametrize("data", [{"uid": 1}, {"user": "demo"}, {"text": "sample@example.com"},
                                  {"text": "https://www.openstreetmap.org/user/demo"}])
def test_privacy(data):
    with pytest.raises(ValueError):
        privacy([data])
