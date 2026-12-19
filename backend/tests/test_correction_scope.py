"""Cross-clause corrections must refer to the crossing, not an unrelated landmark."""
import pytest

from backend.tests.test_jury_intake import evaluate
from backend.tests.test_workbench import local_db
from scripts.verify_r14 import CN, FULL, apply, command, read, start

POS = "2026年12月10日，我在标注点以东12米处找到了同一处斑马线。"
EN = "2026-12-10 I found the same crossing at 31.23456, 121.45690. "


@pytest.mark.parametrize("text", [
    "我以为过街点偏离路口，走近发现还在原地。",
    "原先猜想斑马线偏离路口，走近才看清。",
    "斑马线偏离路口。复查才发现，挪的是红绿灯。",
    "斑马线偏离路口。这只是我的猜想。",
    "斑马线偏离路口。过街点其实还在老地方。",
    "过街点偏离路口。那是隔壁路口的过街点。",
    "斑马线偏离路口，后来发现白线原来是停车位的。",
    "过街点偏离路口。原来是减速带。",
    "斑马线偏离路口。实际看到的是导流线。",
    "斑马线偏离路口。仔细看后发现不是斑马线。",
    "I thought the crossing was set back from the junction. Crossing set back from junction? Unsure.",
    "Crossing set back from junction. Those lines were actually parking bays.",
])
def test_claim_is_revised_in_the_same_visible_segment(text):
    plan = evaluate(text)["rank"]
    assert (plan["state"], plan["actions"], plan["total_cost"]) == ("WAIT", FULL, 4)


@pytest.mark.parametrize("text", [
    "斑马线偏离路口约十米。旁边是停车位。",
    "斑马线偏离路口，旁边的信号灯还在原地。",
    "斑马线偏离路口，公交站还在原位。",
    "过街点偏离路口，离标注点十米。现在的过街点旁边是停车场出口。",
    "我以为要下雨。今天实地确认斑马线偏离路口九米。",
    "斑马线偏离路口，附近原来是停车场。",
    "斑马线偏离路口。过街点旁边的停车位没动。",
    "Crossing set back from junction. A parking bay is next to it.",
])
def test_landmarks_and_other_topics_do_not_cancel_a_valid_dispatch(text):
    plan = evaluate(text)["rank"]
    assert (plan["state"], plan["actions"], plan["total_cost"]) == ("DIRECT", ["LN"], 1)


@pytest.mark.parametrize("text", [
    POS+"回看照片，那几条白线是停车位的。",
    POS+"走近才知道，拍到的是车位线。",
    POS+"回来看视频，原来那是停车场出口的导流线。",
    POS+"仔细看才发现是减速标线。",
    POS+"其实那是隔壁路口的。",
    POS+"那些白线其实不是人行横道线。",
    POS+"白线原来属于停车格。",
    EN+"Those white lines were actually parking spaces.",
    EN+"It turned out to be a speed bump.",
])
def test_explicit_reidentification_rejects_position_and_quotes_the_correction(local_db, text):
    lock = start(CN)
    run = apply(command(lock, "ANSWER", text), CN)
    step = run.steps[-1]
    result = step.event.reply.result
    assert result.kind == "WRONG_OBJECT" and not result.semantic_matches_question
    assert (step.state.phase, step.state.pending_actions, step.state.total_cost) == ("WAIT", FULL, 4)
    assert not result.network_calls and not result.in_denominator and step.state.asked_count == 1
    spans = [s for s in result.spans if s.attribute == "wrong_object"]
    assert len(spans) == 1 and spans[0].quote == text[spans[0].start:spans[0].end]
    assert not step.discharged_action_ids and not step.state.priority_id
    assert read(CN, lock.lock_id) == run


@pytest.mark.parametrize("text", [
    POS+"停车位就在斑马线的旁边。",
    POS+"停车位旁还有一块标志，白线很清楚。",
    POS+"路边的公交站还在原地。",
    POS+"附近原来是停车场。",
    POS+"隔壁路口也有斑马线。",
    EN+"There are parking bays just next to it.",
])
def test_landmark_does_not_retract_a_valid_observation(local_db, text):
    lock = start(CN)
    step = apply(command(lock, "ANSWER", text), CN).steps[-1]
    assert step.event.reply.result.kind == "LOCATED"
    assert step.state.pending_actions == ["L0","T","R"] and step.state.asked_count == 1


def test_followup_recantation_restores_search_and_invalidates_priority(local_db):
    lock = start(CN)
    first = apply(command(lock, "ANSWER", POS), CN).steps[-1]
    update = "回去一看，那几条白线其实是停车格的。"
    final = apply(command(lock, "SUPPLEMENT", update), CN)
    step = final.steps[-1]
    assert step.event.reply.result.kind == "WRONG_OBJECT"
    assert [v.state.total_cost for v in final.steps] == [4,4,3,4]
    assert step.state.asked_count == 1 and step.restored_action_ids == ["LN"]
    assert step.state.withdrawn_action_ids == [first.state.priority_id]
    assert step.state.pending_actions == FULL and read(CN, lock.lock_id) == final


@pytest.mark.parametrize("part", [
    "刚刚核对门牌，我指的是下一个路口的过街点。",
    "我查的是上一个路口。",
    "斑马线的地标写反了，实际指的是另一条街。",
    "回头一看，原来是路旁车位的边线。",
])
def test_corrected_reference_at_intake_does_not_dispatch_only_nearby(part):
    plan = evaluate("斑马线偏离路口。" + part)["rank"]
    assert plan["state"] == "WAIT" and plan["actions"] == FULL


@pytest.mark.parametrize("part", [
    "刚想起来，我走的是隔壁路口。",
    "核对了照片，我说的是下一个路口。",
    "我指的其实是上个路口的过街点。",
])
def test_a_different_junction_defeats_both_kinds_of_strong_answer(local_db, part):
    from scripts.verify_r14 import EAST
    for body in (POS, EAST):
        lock = start(CN)
        step = apply(command(lock, "ANSWER", body + part), CN).steps[-1]
        assert step.event.reply.result.kind == "WRONG_OBJECT"
        assert step.state.pending_actions == FULL and step.state.asked_count == 1


@pytest.mark.parametrize("part", [
    "那些横线是减速带。",
    "原来是路边停车位的边线。",
    "我说的是隔壁那条街的斑马线。",
])
def test_revision_of_the_identified_marking(local_db, part):
    step = apply(command(start(CN), "ANSWER", POS + part), CN).steps[-1]
    assert step.event.reply.result.kind == "WRONG_OBJECT" and step.state.pending_actions == FULL


@pytest.mark.parametrize("part", [
    "那是停车位旁边的斑马线。",
    "隔壁的过街点也有信号灯。",
    "路边那排白线是停车位的，过街线在它对面。",
    "我走的是地铁口旁的人行道。",
    "那几条线是斑马线，旁边才是减速带。",
    "我说的是路边停车位旁边的过街点。",
])
def test_landmark_and_target_are_distinct_even_in_a_clarification(local_db, part):
    step = apply(command(start(CN), "ANSWER", POS + part), CN).steps[-1]
    assert step.event.reply.result.kind == "LOCATED" and step.discharged_action_ids == ["LN"]
