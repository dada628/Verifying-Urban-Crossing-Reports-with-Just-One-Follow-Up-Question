"""R14 integration. Each example starts from a certified, unsent M3 draft."""
from fastapi import Response
from backend import main
from backend.tests.test_t03 import KEY, SAMPLES, open_lock
from backend.tests.test_workbench import local_db


def test_progress_then_retract(local_db):
    from backend.app.workflow import command
    lock=open_lock()
    trace=[]
    for action,text in [("LOCK",None),("SIMULATE_SEND",None),("ANSWER",SAMPLES[0]),
                        ("SUPPLEMENT","现场确认是相邻另一处设施")]:
        req=command(lock,action,text)
        view=main.workflow(KEY,req,Response())
        trace.append(view.steps[-1].state)
    assert [s.total_cost for s in trace]==[4,4,3,4]
    assert [s.asked_count for s in trace]==[0,1,1,1]
    assert trace[2].pending_actions==["L0","T","R"]
    assert trace[3].phase=="WAIT" and trace[3].question_id is None
    assert trace[3].withdrawn_action_ids==[trace[2].priority_id]
    assert view.steps[-1].restored_action_ids==["LN"]
    assert view.steps[-1].withdrawal.old_reply_id==trace[2].reply_ids[0]
    assert view.steps[-1].withdrawal.new_reply_id==trace[3].reply_ids[1]
