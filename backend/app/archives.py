"""Adapters for the r03.1 projections. Full OSM events are for offline audit / post-lock only."""
from .schemas import ReviewInput
from .snapshot_builder import History

# Frozen offsets in the original Unicode comments, in code points, not translated summaries.
RANGES = {
    4927158: {"c1": [("n1", 0, 57)], "c2": [("n2", 0, 43)], "c3": [("b1", 0, 0)],
              "c4": [("b2", 152, 56)], "c5": [("b3a", 55, 9), ("b3", 91, 71)]},
    5522687: {"c1": [("n1", 0, 31)]},
    5587611: {"c1": [("n1", 167, 23)], "c2": [("n2a", 73, 47), ("n2b", 135, 54)]},
    5598799: {"c1": [("n1", 164, 16)]},
    5625401: {"c1": [("n1", 0, 137)]},
}

# Only pre-cutoff versions. Checked independently against the archived histories in verify_replay.
FIRST_VERSIONS = {5598799: ("node/13246837222", 2, "2026-05-16T02:11:59Z"),
                  5587611: ("node/8373690824", 5, "2025-07-17T21:36:33Z")}


def stamp(review, when, captured):
    # Public event timestamps are publication times. No earlier field observation time is inferred.
    return dict(note_id=review.note_id, source_tag=review.source_tag, publication_floor_utc=when,
                occurred_at_utc=when, visible_at_utc=when, captured_at_utc=captured)


def first_history(review: ReviewInput, captures: dict, demo_created: str) -> History:
    """The public route consumes only signed-off first slices, never the full note."""
    n = review.note_id
    captured = captures[str(n)]["retrieved_utc"] if isinstance(n, int) else demo_created
    comments = []
    for s in review.allowed_segments:
        comments.append(dict(**stamp(review, s.visible_at_utc, captured), event=s.event, source_id=s.segment_id,
                             text=s.text, quotes=[dict(segment_id=s.segment_id, start=0, length=len(s.text))]))
    opening = next(c for c in comments if c["event"] == "opened")
    photos = [dict(**stamp(review, opening["visible_at_utc"], captured),
                   source_id=opening["source_id"], attachment=a) for a in review.attachment_refs]
    versions = []
    if n in FIRST_VERSIONS:
        ref, version, when = FIRST_VERSIONS[n]
        versions.append(dict(**stamp(review, when, captures[ref.replace("/", "")]["retrieved_utc"]),
                             object_ref=ref, version=version, source_id=opening["source_id"],
                             verified=True, present=True))
    return History(note_id=n, source_tag=review.source_tag, coordinates=review.coordinates,
                   responder_context=review.responder_context, asked_count=review.asked_count,
                   comments=comments, photos=photos, versions=versions)


def archive_history(review: ReviewInput, note: dict, objects: list[dict], captures: dict) -> History:
    """Rebuild from the original comments, without consulting an expected B or its delta."""
    n = review.note_id
    if note["note_id"] != n or review.source_tag != "OSM_BENCHMARK":
        raise ValueError("SOURCE_MISMATCH")
    captured = captures[str(n)]["retrieved_utc"]
    comments, photos, versions = [], [], []
    for c in note["comments"]:
        key = c["source_id"]
        quotes = [dict(segment_id=segment, start=start, length=length)
                  for segment, start, length in RANGES[n].get(key, [])]
        comments.append(dict(**stamp(review, c["visible_at_utc"], captured), source_id=key,
                             event=c["event"], text=c["text"], quotes=quotes))
    parents = {c["source_id"]: c for c in comments}
    for p in note["attachments"]:
        key = p["source_id"]
        parent = parents.get(key)
        if parent is None or p["url"] not in parent["text"]:
            raise ValueError("UNBOUND_ATTACHMENT")
        photos.append(dict(**stamp(review, parent["visible_at_utc"], captured), source_id=key,
                           attachment=dict(url=p["url"], status=p["status"])))
    for obj in objects:
        ref = obj["object_ref"]
        if ref not in parents["c1"]["text"]:
            raise ValueError("UNBOUND_OBJECT")
        retrieved = captures[ref.replace("/", "")]["retrieved_utc"]
        for v in obj["versions"]:
            versions.append(dict(**stamp(review, v["recorded_at_utc"], retrieved), object_ref=ref,
                                 source_id="c1", version=v["version"], changeset=v["changeset"],
                                 verified=True, present=v["visible"]))
    return History(note_id=n, source_tag=review.source_tag, coordinates=note["coordinates"],
                   responder_context={"observation_capability": "unknown"}, asked_count=0,
                   comments=comments, photos=photos, versions=versions)
