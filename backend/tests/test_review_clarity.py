"""Review corrections. Exercise the public local-input route, without credentials."""
import pytest

from backend import custom_input, custom_review
from backend.app.obstruction import active_risks, hazards
from backend.tests.test_r28 import form, NOW, RUN


def submit(body):
    return dict(custom_review.stages(*custom_input.freeze(form(text=body), NOW), RUN))


@pytest.mark.parametrize("text", [
    "路口的斑马线没有被围挡挡住。",
    "路口的斑马线没有被围挡挡住，看得很清楚。",
    "路口的斑马线没被施工围挡遮住。",
    "路口的斑马线未被围挡遮挡。",
    "路口施工已经结束，围挡也拆除了，今天经过时没找到斑马线。",
    "地铁口的围挡已经拆除了。现在可以清楚看到路口的斑马线。",
    "路口的斑马线没有围挡，视线清晰。",
    "路口的斑马线旁，围挡已全部拆除。",
    "路口的斑马线旁有施工围挡，但并未遮挡视线。",
    "路口的斑马线旁有围挡，不过并不遮挡视线。",
    "路口的斑马线旁围挡已被拆除。",
    "路口的斑马线没让围挡遮住。",
    "路口的斑马线旁，围挡已于昨天拆除。",
    "路口的斑马线旁，围挡已经撤走。",
    "路口的斑马线没被围挡挡住，脚手架也已拆除。",
])
def test_clear_sight_has_no_obstruction_claim(text):
    packet = submit(text)
    assert packet["gate"]["reason"] == "RESPONDER_CAPABILITY_UNKNOWN"
    assert packet["gate"]["risks"] == []
    assert packet["rank"]["state"] == "WAIT"
    assert packet["rank"]["actions"] == ["L0", "LN", "T", "R"]
    assert packet["rank"]["calls"] == 0


@pytest.mark.parametrize("text", [
    "路口的斑马线被围挡挡住。",
    "路口的斑马线被围挡挡住了一半。",
    "路口的斑马线没有被围挡完全挡住。",
    "路口的斑马线没有被围挡挡住全部标线，还有一半看不清。",
    "路口的斑马线旁，围挡没有拆除。",
    "路口斑马线的围挡已经拆除一半。",
    "路口斑马线的围挡已经拆除了一部分。",
    "路口斑马线的围挡尚未完全撤走。",
    "路口斑马线的围挡没有完全拆除。",
    "路口的斑马线没有被围挡挡住，但在南侧脚手架挡住了人行道。",
    "路口的斑马线一侧围挡已拆除，另一侧围挡仍在。",
    "路口的斑马线旁围挡已移除，但仍有临时行人通道。",
    "路口的斑马线旁，围挡并没有撤走。",
    "路口的斑马线附近并不是没有施工围挡。",
    "路口的斑马线旁，施工围挡。",
    "路口的斑马线一侧没有围挡，东侧视线受阻。",
])
def test_qualification_does_not_disarm_real_risks(text):
    packet = submit(text)
    assert packet["gate"]["reason"] == "HIGH_OBSTRUCTION_RISK"
    assert packet["rank"]["state"] == "WAIT"
    assert packet["rank"]["total_cost"] == 4
    assert not packet["rank"]["calls"]


def test_sliced_quote_cannot_invent_obstruction():
    assert not active_risks("围挡", ["过街点没有被围挡挡住。"])
    assert not active_risks("围挡", ["围挡也拆除了。"])
    assert not active_risks("围挡", ["道路围挡已经拆除了吗？"])
    assert list(hazards("没有围挡，施工脚手架仍在。")) == ["SCAFFOLD"]
