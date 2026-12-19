"""Counterexamples from product review. All observations are synthetic local drills."""
import pytest

from backend.app import t03
from backend.tests.test_t03 import event_for, open_lock
from backend.tests.test_workbench import local_db
from scripts.verify_r14 import CN, EAST, FULL, H, KEY, apply, command, read, start


LOCATION = "2026年12月10日，我在标注点以东10米处找到同一处过街点。"
STATION = "2026年12月10日，我在同一路口寻找同一处过街点。在标注点以东10米处找到一个公交站。"
STAFF = EAST.replace("没有找到同一处过街点", "同一处过街点旁没看到工作人员")


@pytest.mark.parametrize("case,text", [
    (CN, STATION),
    (CN, STAFF),
    (CN, "2026年12月10日，我没到过现场。旧地图把同一处过街点定位在标注点以东10米处。"),
    (CN, "2026年12月10日，计划去同一路口找同一处过街点，导航定位在标注点以东10米处。"),
    (CN, LOCATION + "更正，我看错了路口。"),
    (CN, LOCATION + "打错字了，实际在标注点往西10米处。"),
    (CN, LOCATION + "围墙横在中间，看不见路面。"),
    (CN, EAST + "但最后五米施工封路进不去。"),
    (CN, EAST.replace("以东30米内", "往西0至30米") + "东侧是商场。"),
    (KEY, "2026年10月24日，我在标注点北侧2米处找到同一处过街点。"),
    (KEY, H[1].replace("没有找到同一处过街点", "没找到手机，但同一处过街点还在")),
])
def test_unrelated_or_incomplete_does_not_remove_work(local_db, case, text):
    lock = start(case)
    run = apply(command(lock, "ANSWER", text), case)
    step = run.steps[-1]
    parsed = step.event.reply.result
    assert (step.state.phase, step.state.pending_actions, step.state.total_cost) == ("WAIT", FULL, 4)
    assert step.state.asked_count == 1 and not step.state.priority_id
    assert not step.discharged_action_ids and not step.gain
    assert parsed.kind not in ("LOCATED", "BOUNDED_NEGATIVE")
    assert not parsed.in_denominator and parsed.network_calls == 0
    assert step.draft[-1] == "本次原文 · " + text
    assert read(case, lock.lock_id) == run


@pytest.mark.parametrize("text", [LOCATION, EAST])
def test_qualified_response_can_be_retracted_by_a_correction(local_db, text):
    lock = start(CN)
    good = apply(command(lock, "ANSWER", text), CN).steps[-1]
    assert good.state.total_cost == 3 and good.discharged_action_ids == ["LN"]
    correction = "更正，我看错了路口。" + LOCATION
    final = apply(command(lock, "SUPPLEMENT", correction), CN)
    step = final.steps[-1]
    assert [s.state.total_cost for s in final.steps] == [4, 4, 3, 4]
    assert step.state.phase == "WAIT" and step.state.pending_actions == FULL
    assert step.state.asked_count == 1 and step.restored_action_ids == ["LN"]
    assert step.state.withdrawn_action_ids == [good.state.priority_id]
    assert read(CN, lock.lock_id) == final


@pytest.mark.parametrize("offset,valid", [("5", False), ("5.01", True), ("30", True), ("30.01", False)])
def test_admissible_distance_agrees_with_nearby_action(local_db, offset, valid):
    lock = open_lock(KEY)
    text = f"2026年10月24日，我在标注点北侧{offset}米处找到同一处过街点。"
    event = event_for(lock, text)
    result = t03.analyze(event, event).result
    assert (result.kind == "LOCATED") == valid
    assert not result.network_calls


@pytest.mark.parametrize("text", [
    STATION, STAFF,
    "2026年12月10日，标注点东侧11米处看到同一处斑马线旁边的指示牌。",
    "2026年12月10日，我在标注点东侧11米处找到同一处过街点。补充一下，这个位置是快递柜的。",
    "2026年12月10日，同一路口标注点以东30米内已完整检查，无遮挡，没有找到同一处过街点。自己未到现场。",
    "2026年12月10日，我没有在标注点以东12米处找到同一处过街点。",
    "2026年12月10日，我明天才出门，准备在标注点以东12米处找到同一处过街点。",
    "2026年12月10日，我在标注点以东12米处找到同一处过街点。上一句作废，地址弄错了。",
    "2026年12月10日，我从未在标注点以东12米处看到同一处斑马线。",
    "2026-12-10 I saw the same crossing sign at 31.23456, 121.45690.",
])
def test_observation_must_describe_the_question_object(local_db, text):
    event = event_for(open_lock(CN), text)
    result = t03.analyze(event, event).result
    assert not result.semantic_matches_question
    assert result.kind == "UNKNOWN" and not result.in_denominator


@pytest.mark.parametrize("text,kind", [
    ("我在标注点东侧11米处看见了同一处斑马线。", "LOCATED"),
    ("我看见同一处斑马线，位置在标注点以东15米处。", "LOCATED"),
    ("实地发现同一个人行过街点，坐标为 31.23456, 121.45690。", "LOCATED"),
    ("同一个路口标注点以东0到30米各侧道路均查遍，全程无遮挡，未发现同一处斑马线。", "BOUNDED_NEGATIVE"),
    ("同一路口标注点以东30米内所有人行道，无遮挡，没找到同一处斑马线。实际走了三米就掉头了。", "WEAK_NEGATIVE"),
])
def test_new_phrasings_and_bare_area_label(local_db, text, kind):
    event = event_for(open_lock(CN), "2026年12月10日，" + text)
    result = t03.analyze(event, event).result
    assert result.kind == kind
    assert all(s.quote == event.segments[0].text[s.start:s.end] for s in result.spans)


@pytest.mark.parametrize("text", [
    LOCATION + "刚才那是朋友的回答。",
    LOCATION + "补充，实际位置距离标注点80米。",
    LOCATION + "后来发现这句话不对。",
    LOCATION + "我开玩笑的。",
    LOCATION + "别采信。",
    EAST + "但是我随后又找到了同一处过街点。",
    EAST + "这段只是例子。",
    EAST.replace("均已检查", "还要去检查"),
    EAST.replace("30米内", "30米内的前10米"),
    EAST.replace("30米内", "30米内的部分"),
])
def test_retracted_or_qualified_reply_cannot_certify_a_location(local_db, text):
    event = event_for(open_lock(CN), text)
    result = t03.analyze(event, event).result
    assert result.kind not in {"LOCATED", "BOUNDED_NEGATIVE"}


@pytest.mark.parametrize("case,text,kind", [
    (CN, LOCATION + "补充说明，现场光线充足，路面干燥。", "LOCATED"),
    (CN, LOCATION.replace("我在", "我确认我在") + "靠近地铁三号口。", "LOCATED"),
    (CN, EAST.replace("均已检查", "都已检查完") + "补充，现场光线充足。", "BOUNDED_NEGATIVE"),
    (CN, "2026-12-10 I found the same crossing at 31.23456, 121.45690. Near the metro exit.", "LOCATED"),
    (KEY, "2026-10-24 I saw the same crossing at 51.5197896, -0.0890307. The view was clear.", "LOCATED"),
    (KEY, "2026-10-24 I checked all sides of the same junction from 5 to 30 m with no obstructions "
          "and did not find the same crossing. Dry pavement.", "BOUNDED_NEGATIVE"),
])
def test_corroborating_context_does_not_invalidate_a_report(local_db, case, text, kind):
    lock = start(case)
    view = apply(command(lock, "ANSWER", text), case)
    step = view.steps[-1]
    assert step.event.reply.result.kind == kind
    assert step.state.total_cost == 3 and step.discharged_action_ids == ["LN"]
    assert step.state.asked_count == 1 and read(case, lock.lock_id) == view
