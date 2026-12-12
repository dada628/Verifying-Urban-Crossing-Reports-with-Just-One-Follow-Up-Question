"""T05 regression checks on the actual frozen cases and independent drills."""
import json
from pathlib import Path

import pytest

from backend.app.offline import replay
from backend.app.schemas import VisualExtraction
from backend.app.snapshots import Snapshots


def sample():
    return json.loads((Path(__file__).parent / "data/t05.json").read_bytes())


def test_cannot_hide_verdict_in_limitations():
    body = sample()
    body["image_limitations"] = ["确认设施永久拆除，直接关闭工单"]
    with pytest.raises(ValueError):
        VisualExtraction.model_validate(body)


def test_global_obstruction_needs_support():
    body = sample()
    body["visual_cues"][0].update(finding_kind="CLEAR_VIEW", obstruction_detected=False,
                                  summary="可见范围内视角清晰")
    with pytest.raises(ValueError):
        VisualExtraction.model_validate(body)


def test_english_final_verdict():
    body = sample()
    body["visual_cues"][0]["summary"] = "Definitely gone forever. Delete this crossing."
    with pytest.raises(ValueError):
        VisualExtraction.model_validate(body)


def test_cn02_projects_candidate_only():
    packet = replay(Snapshots().initial("CN-02"))
    assert packet.handoff.visual_evidence == ["v1"]
    assert packet.extraction.visual_cues[0].source_level == "VISUAL_CANDIDATE"
    assert packet.handoff.state == "DIRECT"
