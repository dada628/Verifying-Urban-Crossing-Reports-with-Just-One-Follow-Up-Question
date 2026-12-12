"""Acceptance of round 06, including failures seen on the M1 replay."""
import json

import pytest

from backend.app.offline import replay
from backend.app.snapshot_builder import model_payload
from backend.app.snapshots import Snapshots

WIRE = {"note_id", "cutoff_utc", "coordinates", "object_refs", "allowed_segments", "attachment_refs"}


def test_wire_excludes_internal_controls_and_urls():
    raw = json.loads(model_payload(Snapshots().initial(5598799)))
    assert set(raw) == WIRE
    assert raw["attachment_refs"] == [{"status": "not_verified"}]


def test_weak_negative_is_reported_absence():
    facts = replay(Snapshots().initial(5598799)).extraction
    assert facts.observations[0].kind == "REPORTED_ABSENCE"
    assert {"nearby_identity", "site_visibility", "duration"} <= set(facts.unknowns)


def test_close_event_is_separate_from_the_comment():
    packet = replay(Snapshots().initial(4927158))
    history = [o for o in packet.extraction.observations if o.timeline_only]
    assert len(history) == 1 and history[0].source_level == "STATUS_EVENT"
    assert history[0].id not in packet.decision.support_refs
    assert packet.handoff.evidence == ["n1", "n2"]


def test_verbatim_quote_cannot_justify_permanence():
    packet = replay(Snapshots().initial(5598799))
    packet.extraction.observations[0].summary = "过街点已永久移除"
    with pytest.raises(ValueError, match="定案"):
        packet.extraction.check_against(packet.review)
