"""Untrusted manual-entry regressions. No database, network, provider or frozen cases."""
import pytest

from backend import custom_input, custom_review
from backend.app.t01.validation import negative_in
from backend.tests.test_r28 import NOW, RUN, form


def evaluate(text):
    review, snapshot = custom_input.freeze(form(text=text), NOW)
    result = dict(custom_review.stages(review, snapshot, RUN))
    assert result["rank"]["calls"] == result["gate"]["asked_count"] == 0
    for lang in ("zh", "en"):
        sheet = result["T04"][lang]
        assert text in sheet["markdown"]
        assert [task["action"] for task in sheet["tasks"]] == result["rank"]["actions"]
        assert sum(task["cost"] for task in sheet["tasks"]) == result["rank"]["total_cost"]
    return result


@pytest.mark.parametrize("text", [
    "斑马线未偏离路口。",
    "斑马线不偏离路口。",
    "斑马线并不偏离路口。",
    "斑马线从来不曾偏离路口。",
    "斑马线是否偏离路口，待确认。",
    "斑马线偏离路口。更正，刚才说错了，不在这里。",
    "斑马线偏离路口，离标注点约80米。",
    "斑马线偏离路口，距离原标注点2米。",
    "原标注点无残留白色条纹，请核对斑马线。",
    "斑马线偏离路口，离标注点30.01米。",
    "斑马线偏离路口，距离原标注点5米。",
    "Crossing set back from junction by 72 metres.",
    "斑马线偏离路口仍是猜测。",
    "斑马线偏离路口，离原标注点有六十米。",
    "斑马线偏离路口的说法不属实。",
    "尚不清楚斑马线是否真的偏离路口。",
    "斑马线偏离路口。更新，现场确认斑马线就在原位。",
    "斑马线偏离路口，距离原标注点0.1公里。",
    "现在还不能断定斑马线偏离路口。",
    "我不认为斑马线偏离路口。",
    "传言说斑马线偏离路口，但我没去现场。",
    "斑马线偏离路口，早期记录如此，后来已移回原点。",
    "斑马线偏离路口，距标注点约40公尺。",
    "The report that a crossing is set back from the junction is false.",
    "斑马线偏离路口。补充：我其实没去过。",
    "听人说斑马线偏离路口。",
    "这句文字只是举例：斑马线偏离路口。",
    "斑马线偏离路口一说已被证伪。",
    "原标注点没有斑马线。斑马线偏离路口的消息为假。",
    "据说斑马线偏离路口。",
    "斑马线偏离路口。该说法目前尚未证实。",
    "斑马线偏离路口，离原标注点超过30米。",
])
def test_uncertain_or_inconsistent_offset_keeps_all_work(text):
    value = evaluate(text)["rank"]
    assert value["state"] == "WAIT"
    assert value["actions"] == ["L0", "LN", "T", "R"] and value["total_cost"] == 4


@pytest.mark.parametrize("text,action", [
    ("斑马线偏离路口。", "LN"),
    ("斑马线偏离路口，距标注点5.01米。", "LN"),
    ("斑马线偏离路口，离标注点30米。", "LN"),
    ("斑马线偏离路口，现场有施工围挡。", "LN"),
    ("斑马线偏离路口，距原标注点十二米。", "LN"),
    ("斑马线偏离路口，距离原标注点0.015公里。", "LN"),
    ("地铁口的斑马线已经偏离路口，距原标注点二十五米。", "LN"),
    ("斑马线偏离路口，距离原标注点12.5米。", "LN"),
    ("斑马线偏离路口，原标注点以东12米。补充，标线清晰可见。", "LN"),
    ("Crossing set back from junction by 14 metres. Good visibility.", "LN"),
    ("原标注点有残留白色条纹，核对斑马线。", "L0"),
    ("Crossing set back from junction by 14 metres.", "LN"),
])
def test_explicit_verified_instruction_keeps_priority(text, action):
    value = evaluate(text)["rank"]
    assert value["state"] == "DIRECT" and value["actions"] == [action]
    assert value["total_cost"] == 1


@pytest.mark.parametrize("text", [
    "原标注点有斑马线。没看到公交车。",
    "原标注点有斑马线。没看到施工围挡。",
    "我没看到围挡，原标注点附近有斑马线。",
    "原标注点有斑马线，我没看到工作人员。",
])
def test_unrelated_negation_is_not_crossing_absence(text):
    value = evaluate(text)
    assert "REPORTED_ABSENCE" not in [o["kind"] for o in value["T01"]["observations"]]
    assert value["gate"]["risks"] == []


@pytest.mark.parametrize("text", [
    "地铁口有斑马线，今天没看到。",
    "地铁路口没看到斑马线，现场有围挡。",
    "原标注点附近斑马线我没看到。",
    "No crossing here.",
])
def test_absence_of_the_actual_crossing_is_retained(text):
    assert negative_in(text)
    value = evaluate(text)
    assert "REPORTED_ABSENCE" in [o["kind"] for o in value["T01"]["observations"]]
    assert value["rank"]["total_cost"] == 4


def test_negation_does_not_cancel_an_independent_obstruction():
    raw = "原标注点没看到施工围挡，但过街点东面有脚手架。"
    result = evaluate(raw)
    assert [r["reason"] for r in result["gate"]["risks"]] == ["SCAFFOLD"]
    cite = result["gate"]["risks"][0]["observation_id"]
    assert [o["kind"] for o in result["T01"]["observations"] if o["id"] == cite] == ["WORKS_CLUE"]
    assert result["rank"]["reason"] == "HIGH_OBSTRUCTION_RISK"


def test_denying_the_offset_keeps_the_separate_report_of_absence():
    first = "原标注点没有斑马线。"
    value = evaluate(first + "斑马线偏离路口的消息为假。")
    claims = [o for o in value["T01"]["observations"] if o["kind"] == "REPORTED_ABSENCE"]
    assert len(claims) == 1 and claims[0]["source_level"] == "REPORTER_CLAIM"
    assert [ref["quote"] for ref in claims[0]["refs"]] == [first]
    assert value["rank"]["state"] == "WAIT" and value["rank"]["total_cost"] == 4
