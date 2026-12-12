"""Offline integrity and separation checks. Run with python -m scripts.verify_r03."""
import json
import re
import sys
from collections import Counter
from hashlib import sha256
from xml.etree import ElementTree

from backend.app.schemas import Handoff, LockReceipt, ReviewInput
from backend.app.schemas.common import utc
from backend.app.snapshots import BENCHMARKS, FIRST, LATER, ROOT, Snapshots
from scripts.group_pool import DEV, encoded, group, previous_development
from scripts.import_osm import BASE, PHOTO, PRIVATE, SEARCH

FIX = ROOT / "fixtures"
CASES = FIX / "cases"
TESTS = ROOT / "backend/tests/data"
TIMELINE = [
    ("opened", "2025-08-24T11:50:45Z"), ("closed", "2026-09-23T09:34:44Z"),
    ("reopened", "2026-09-23T10:55:16Z"), ("commented", "2026-09-23T10:57:17Z"),
    ("commented", "2026-09-23T17:57:24Z"),
]


def check(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_bytes())


def manifest():
    paths = [FIX / p for p in FIRST.values()]
    for folder in (CASES, FIX / "media"):
        paths.extend(p for p in folder.rglob("*") if p.is_file() and p != CASES / "manifest.json")
    hashes = {p.relative_to(FIX).as_posix(): sha256(p.read_bytes()).hexdigest() for p in sorted(set(paths))}
    cases = {}
    for note, name in FIRST.items():
        data = read(FIX / name)
        item = ReviewInput.from_benchmark(data) if note in DEV else ReviewInput.model_validate(data)
        cases[str(note)] = dict(source_tag=item.source_tag, group_id=f"event-{note}", path=name,
                                cutoff_utc=item.cutoff_utc, input_fingerprint=item.input_fingerprint)
    return dict(version="r03.1", initial=cases, later_fingerprint=read(FIX / LATER)["input_fingerprint"],
                evaluation_events=[], sha256=hashes)


def verify_source(review, source):
    comments = source["comments"]
    check(review.note_id == source["note_id"] and review.coordinates.model_dump() == source["coordinates"],
          "SOURCE_ID_OR_POSITION")
    dates = [utc(c["visible_at_utc"]) for c in comments]
    check(dates == sorted(dates) and comments[0]["event"] == "opened", "SOURCE_ORDER")
    visible = [c for c in comments if c["visible_at_utc"] <= review.cutoff_utc]
    check(visible and visible[-1]["visible_at_utc"] == review.cutoff_utc, "CUTOFF")
    for s in review.allowed_segments:
        check(any((s.visible_at_utc, s.event) == (c["visible_at_utc"], c["event"])
                  and (s.text in c["text"] if s.text else not c["text"]) for c in visible),
              "NOT_A_VISIBLE_QUOTE " + s.segment_id)
    check(all(any(obj in c["text"] for c in visible) for obj in review.object_refs), "OBJECT_REFERENCE")
    photos = [(c["source_id"], url) for c in comments for url in dict.fromkeys(PHOTO.findall(c["text"]))]
    check(photos == [(a["source_id"], a["url"]) for a in source["attachments"]
                     if a["status"] == "not_verified" and a["local_copy"] is None], "PHOTO_METADATA")
    shown = [url for key, url in photos if key in {c["source_id"] for c in visible}]
    check([(a.url, a.status) for a in review.attachment_refs] == [(u, "not_verified") for u in shown],
          "PHOTO_VISIBILITY")


def verify_pool(rows, log):
    ids = {r["note_id"] for r in rows}
    check(len(ids) == len(rows) == 160 and set(DEV) <= ids, "POOL_IDS")
    for row in rows:
        utc(row["opened_at_utc"])
        check(-0.30 <= row["lon"] <= 0.04 and 51.42 <= row["lat"] <= 51.62, "WINDOW")
        check(set(row["keywords"]) <= {"crossing", "crosswalk", "zebra"}, "UNKNOWN_KEYWORD")
    check(log == group(rows, previous_development()), "GROUP_LOG_MISMATCH")
    check(log["keyword_hits"] == 127 and log["sealed_events"] == 0, "COUNT_OR_RELEASE")
    groups = {r["note_id"]: r for r in log["decisions"]}
    check(groups[4694596]["group_id"] == groups[5643106]["group_id"], "DUPLICATE_SPLIT")
    for n in DEV:
        row = next(r for r in rows if r["note_id"] == n)
        source = read(CASES / f"dev_benchmarks/{n}.json")
        check(source["coordinates"] == {k: row[k] for k in ("lat", "lon")}
              and row["opened_at_utc"] == source["comments"][0]["visible_at_utc"], "MISALIGNED_SEED")
        check("DEV_GROUP" in groups[n]["excluded"], "DEV_RELEASE")
    check(all("EXPOSED_SCREENING_INDEX" in r["excluded"] for r in groups.values()), "EXPOSED")
    print("PASS London handbook=160/129 (historical), capture=160/127, groups=", log["groups"],
          "dev-blocked=", log["blocked_by_dev_group"], "screening only, sealed=0")


def privacy(data):
    if isinstance(data, dict):
        for k, v in data.items():
            check(k.lower() not in {"uid", "user", "user_url", "author", "email", "phone", "html",
                                    "username", "display_name", "address", "account"}, "IDENTITY_FIELD")
            privacy(v)
    elif isinstance(data, list):
        for item in data:
            privacy(item)
    elif isinstance(data, str):
        check(not PRIVATE.search(data), "SENSITIVE_TEXT")


def verify():
    store = Snapshots()
    check(BENCHMARKS == DEV and store.manifest == manifest(), "MANIFEST_MISMATCH")
    privacy(store.manifest)
    for name in store.manifest["sha256"]:
        body = store.checked(name)
        if name.endswith(".json"):
            privacy(json.loads(body))
        else:
            check(name in ("media/cn01-reply.svg", "media/cn02-markings.svg"), "UNEXPECTED_ASSET")
            for element in ElementTree.fromstring(body).iter():
                check(element.tag.split("}")[-1] not in {"script", "metadata", "image", "foreignObject"}
                      and all(not k.startswith("on") and (not k.endswith("href") or v.startswith("#"))
                              for k, v in element.attrib.items()), "NONLOCAL_IMAGE")
    sources = read(CASES / "sources.json")
    endpoints = {str(n): f"notes/{n}.json" for n in DEV}
    endpoints["pool"] = SEARCH
    for node in (8373690824, 13246837222):
        endpoints[f"node{node}"] = f"node/{node}/history.json"
        history = read(CASES / f"dev_benchmarks/objects/node-{node}.json")
        check(history["object_ref"] == f"node/{node}" and history["purpose"] == "recorded_edit_only", "HISTORY")
        times = [utc(v["recorded_at_utc"]) for v in history["versions"]]
        check(times and times == sorted(times), "HISTORY_ORDER")
    for key, endpoint in endpoints.items():
        meta = sources["capture"][key]
        utc(meta["retrieved_utc"])
        check(meta["url"] == BASE + endpoint and meta["http_status"] == 200
              and re.fullmatch("[a-f0-9]{64}", meta["source_sha256"]), "SOURCE_META")
    print("PASS hashes", len(store.manifest["sha256"]), "files; 8 provenance records; privacy scan")
    for n in FIRST:
        item = store.initial(n)
        if n in DEV:
            source = read(CASES / f"dev_benchmarks/{n}.json")
            verify_source(item, source)
            check(source["comments"][-1]["visible_at_utc"] <= sources["capture"][str(n)]["retrieved_utc"],
                  "AFTER_COLLECTION")
        print("PASS", n, item.source_tag, item.cutoff_utc, item.input_fingerprint)
    a = store.initial(4927158)
    main = read(CASES / "dev_benchmarks/4927158.json")
    check([(c["event"], c["visible_at_utc"]) for c in main["comments"]] == TIMELINE, "HISTORY_DRIFT")
    check(a.cutoff_utc == TIMELINE[1][1] and len(a.allowed_segments) == 2, "A_LEAK")
    b = store.after_lock(LockReceipt.model_validate(read(TESTS / "lock.json")),
                         Handoff.model_validate(read(TESTS / "t04.json")))
    verify_source(b, main)
    delta = read(TESTS / "delta.json")
    check(b.cutoff_utc == TIMELINE[-1][1] and b.input_fingerprint == delta["input_fingerprint"]
          and b.model_dump()["allowed_segments"][2:] == delta["added_segments"], "B_DRIFT")
    print("PASS A=2 B=6 segments", b.input_fingerprint, "timeline", TIMELINE)
    lost = store.initial(4927158, unavailable={a.attachment_refs[0].url})
    check(lost.attachment_refs[0].status == "unavailable" and lost.allowed_segments == a.allowed_segments
          and a == store.initial(4927158) and lost.input_fingerprint != a.input_fingerprint, "ATTACHMENT_FAILURE")
    print("PASS simulated unavailable attachment; text retained, original unchanged")
    demo = store.initial("CN-01")
    reply = read(CASES / "domain_extensions/CN-01-reply.json")
    check(demo.note_id == reply["note_id"] and reply["source_tag"] == "SYNTHETIC_DRILL"
          and utc(reply["visible_at_utc"]) > demo.cutoff_utc and not demo.attachment_refs
          and "围挡" not in demo.model_dump_json() and "围挡" in reply["text"], "REPLY_LEAK")
    check(store.initial("CN-02").attachment_refs[0].status == "verified", "LOCAL_MEDIA")
    print("PASS CN-01 T0 isolated from simulated T1; CN-02 local illustration bound")
    verify_pool(read(CASES / "holdout_pool/index.json"), read(CASES / "holdout_pool/exclusions.json"))


def offline(event, args):
    if event.startswith("socket."):
        raise RuntimeError("NETWORK_DISABLED")


if __name__ == "__main__":
    sys.addaudithook(offline)
    print("OFFLINE Python socket operations disabled")
    verify()
