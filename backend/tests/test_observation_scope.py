"""A coordinate needs first-hand evidence. A claimed full survey cannot omit a side."""
import pytest

from backend.tests.test_jury_intake import evaluate
from backend.tests.test_workbench import local_db
from scripts.verify_r14 import CN, EAST, FULL, apply, command, start

POS = "2026年12月10日，我在标注点以东14米处找到了同一处过街点。"


@pytest.mark.parametrize("note", [
    "我把过街天桥的楼梯当成斑马线了。",
    "把减速带看成过街点了。",
    "发现我将停车场边线误当作了人行横道。",
    "我人在外地，看的街景。",
    "这个是同事让我转告的。",
])
def test_explicit_disclaimer_at_intake(note):
    rank = evaluate("斑马线偏离路口十二米。" + note)["rank"]
    assert (rank["state"], rank["actions"], rank["total_cost"]) == ("WAIT", FULL, 4)


@pytest.mark.parametrize("prefix,note,kind", [
    (POS,"我是看的街景，人在外地。","UNKNOWN"),
    (POS,"我看的只是街景。","UNKNOWN"),
    (POS,"这是同事让我转告的，他在现场，我在办公室。","UNKNOWN"),
    (POS,"我本人当时不在现场。","UNKNOWN"),
    (POS,"我是替朋友转告的。","UNKNOWN"),
    (POS,"放大照片才发现我把地上的导流线当成斑马线了。","WRONG_OBJECT"),
    (POS,"那次把车位边线错当成了人行横道。","WRONG_OBJECT"),
    (EAST,"对了，靠学校那一侧我漏了。","PARTIAL"),
    (EAST,"我漏看了一边。","PARTIAL"),
    (EAST,"南侧漏查了。","PARTIAL"),
])
def test_disclaimer_affects_original_answer_and_same_flow_supplement(local_db,prefix,note,kind):
    answer=apply(command(start(CN),"ANSWER",prefix+note),CN).steps[-1]
    r=answer.event.reply.result
    assert r.kind==kind and r.spans and not r.in_denominator
    assert (answer.state.pending_actions,answer.state.total_cost,answer.state.asked_count)==(FULL,4,1)
    lock=start(CN)
    good=apply(command(lock,"ANSWER",prefix),CN).steps[-1]
    assert good.state.total_cost==3
    revision=apply(command(lock,"SUPPLEMENT",note),CN).steps[-1]
    assert revision.restored_action_ids==["LN"] and revision.withdrawal
    assert (revision.state.pending_actions,revision.state.total_cost,revision.state.asked_count)==(FULL,4,1)


@pytest.mark.parametrize("text,kind",[
    (POS+"我就在现场，跟街景上一样。","LOCATED"),
    (POS+"我和同事都从这儿过了马路。","LOCATED"),
    (POS+"我到现场看了，街景和现在不太一样。","LOCATED"),
    (POS+"我把地上的导流线和斑马线分开看了。","LOCATED"),
    (POS+"导流线在斑马线的另一边。","LOCATED"),
    (POS+"没把车位线当成斑马线。","LOCATED"),
    (POS+"我把斑马线当成参照物。","LOCATED"),
    (EAST+"我把漏了一个字的路牌也记下了。","BOUNDED_NEGATIVE"),
    (EAST+"没有漏查任何一侧。","BOUNDED_NEGATIVE"),
])
def test_personal_confirmation_and_unrelated_remarks(local_db,text,kind):
    step=apply(command(start(CN),"ANSWER",text),CN).steps[-1]
    assert step.event.reply.result.kind==kind and step.state.total_cost==3
