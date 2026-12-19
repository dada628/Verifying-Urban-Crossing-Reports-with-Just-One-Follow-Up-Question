"""A range, a look at a recording and a visit are three different kinds of evidence."""
from contextlib import closing
import json
import sqlite3
import pytest

from backend.tests.test_jury_intake import evaluate
from backend.tests.test_workbench import local_db
from backend.tests.test_r28 import form
from backend.tests.test_r35_custom import collect, server
from scripts.verify_r14 import CN, EAST, FULL, apply, command, start

LOCATION = "2026年12月10日，我在标注点以东12米处找到了同一处过街点。"
COVERED = "2026年12月10日，同一路口标注点以东30米内各侧人行道我都检查过了，无遮挡，没找到同一处过街点。"
OFFSET = "斑马线偏离路口，离原标注点"
DIRECT = OFFSET + "三十米。"


@pytest.mark.parametrize("distance", [
    "30米以外", "三十多米", "三十几米", "30 米开外", "三十米外",
    "30余米", "30米往外", "30米以上", "30米多一点", "30m+", "0.03公里以外",
    "二十至四十米", "4到12米", "十二到十五米以外", "5.1 至 35 米",
    "20米不到", "十二米以内", "少于20米", "零点零四公里", "半公里",
])
def test_range_cannot_be_read_as_an_exact_in_range_point(distance):
    result = evaluate(OFFSET + distance + "。")
    assert "先复核坐标" in result["T04"]["zh"]["markdown"]
    assert "recheck the pin" in result["T04"]["en"]["markdown"]
    rank = result["rank"]
    assert (rank["state"], rank["actions"], rank["total_cost"]) == ("WAIT", FULL, 4)


@pytest.mark.parametrize("body", [
    "Crossing set back from the junction by 30 metres or more.",
    "Crossing set back from the junction by 30+ m.",
    "Crossing set back from junction by 2 to 14 metres.",
    "Crossing set back from junction by 0.04 kilometres.",
    "斑马线偏离路口20米。后来看出走错地方了。",
    "斑马线偏离路口20米。我人在家里，视频是朋友发来的。",
    "斑马线偏离路口20米。看的是三年前的视频。",
])
def test_indeterminate_offset_keeps_all_tasks(body):
    rank = evaluate(body)["rank"]
    assert (rank["state"],rank["actions"]) == ("WAIT", FULL)


@pytest.mark.parametrize("distance", [
    "5.01米", "约十米", "30米", "三十米", "0.03公里", "十米处，外侧是车位",
    "二十米，路边有三十多辆车", "十米。看完我回家了", "12米，外卖员站在旁边",
])
def test_finite_position_is_still_useful(distance):
    rank = evaluate(OFFSET + distance + "。")["rank"]
    assert (rank["state"],rank["actions"],rank["total_cost"]) == ("DIRECT",["LN"],1)


@pytest.mark.parametrize("prefix,correction,kind", [
    (COVERED,"路口的东南角我忘了去。","PARTIAL"),
    (COVERED,"但是东侧施工区域没法进去。","PARTIAL"),
    (COVERED,"有一条人行道没能进去。","PARTIAL"),
    (COVERED,"还剩东侧的一角没来得及看。","PARTIAL"),
    (COVERED,"忘记检查靠学校的一侧了。","PARTIAL"),
    (COVERED,"I forgot to check the south-east corner.","PARTIAL"),
    (COVERED,"I couldn't get into the construction area.","PARTIAL"),
    (LOCATION,"我人在家里，视频是朋友发来的。","UNKNOWN"),
    (LOCATION,"看的是三年前的视频。","UNKNOWN"),
    (LOCATION,"这是去年拍的旧照片。","UNKNOWN"),
    (LOCATION,"后来发现走错地方了。","WRONG_OBJECT"),
    (LOCATION,"拍摄的是别人发过来的视频。","UNKNOWN"),
    (LOCATION,"It was footage from three years ago.","UNKNOWN"),
])
def test_correction_same_answer_and_later_disclosure(local_db,prefix,correction,kind):
    step=apply(command(start(CN),"ANSWER",prefix+correction),CN).steps[-1]
    res=step.event.reply.result
    assert (step.state.pending_actions,step.state.total_cost,step.state.asked_count)==(FULL,4,1)
    assert res.kind==kind and res.spans and not res.in_denominator
    assert any(span.quote in correction for span in res.spans)
    # The same correction submitted separately must revoke the old recommendation too.
    lock=start(CN)
    good=apply(command(lock,"ANSWER",prefix),CN).steps[-1]
    assert good.state.total_cost==3
    rev=apply(command(lock,"SUPPLEMENT",correction),CN).steps[-1]
    assert rev.restored_action_ids==["LN"] and rev.withdrawal
    assert (rev.state.pending_actions,rev.state.total_cost,rev.state.asked_count)==(FULL,4,1)


@pytest.mark.parametrize("prefix,extra,kind", [
    (COVERED,"东南角也查过了。","BOUNDED_NEGATIVE"),
    (COVERED,"我没有忘记检查东南角。","BOUNDED_NEGATIVE"),
    (COVERED,"我忘了带笔，后来用手机记录。","BOUNDED_NEGATIVE"),
    (COVERED,"只忘了给东南角拍照。","BOUNDED_NEGATIVE"),
    (LOCATION,"我当时在现场，用视频记录了位置。","LOCATED"),
    (LOCATION,"旁边的路牌写错了一个字。","LOCATED"),
    (LOCATION,"看完到家后我把视频发给了朋友。","LOCATED"),
    (LOCATION,"这是我今天亲自拍的视频。","LOCATED"),
    (LOCATION,"我在家附近的这个路口每天经过。","LOCATED"),
])
def test_ordinary_details_do_not_disqualify_observations(local_db,prefix,extra,kind):
    step=apply(command(start(CN),"ANSWER",prefix+extra),CN).steps[-1]
    assert (step.event.reply.result.kind,step.state.total_cost)==(kind,3)


@pytest.mark.parametrize("faults,n", [(["bad","bad"],2),(["state"],1),(["close"],1),(["foreign"],1)])
def test_failed_t01_cannot_commit_a_one_action_handoff(server,tmp_path,faults,n):
    server.faults=list(faults)
    rows=collect(tmp_path,form(text=DIRECT,allow_model=True))
    assert rows[-1]["stage"]=="T04"
    data=rows[-1]["data"]
    receipt=data["receipt"]
    assert receipt["model"]["mode"]=="manual" and server.hits==["T01"]*n
    assert (receipt["state"],receipt["actions"],receipt["total_cost"],receipt["calls"])==("WAIT",FULL,4,0)
    assert rows[2]["data"]["manual"] and [s["seq"] for s in rows]==list(range(7))
    assert not rows[5]["data"]["matrix"]
    for lang in ("zh","en"):
        assert DIRECT in data[lang]["markdown"]
        assert [s["action"] for s in data[lang]["tasks"]]==FULL
    with closing(sqlite3.connect(tmp_path/"demo.db.custom.sqlite3")) as db:
        status,stored=db.execute("select status,receipt from custom_runs").fetchone()
    assert status=="finished" and json.loads(stored)==receipt


def test_ordinary_offline_mode_still_accepts_explicit_direction(tmp_path):
    data=collect(tmp_path,form(text=DIRECT,allow_model=False))[-1]["data"]["receipt"]
    assert (data["state"],data["actions"],data["model"]["mode"])==("DIRECT",["LN"],"offline")
