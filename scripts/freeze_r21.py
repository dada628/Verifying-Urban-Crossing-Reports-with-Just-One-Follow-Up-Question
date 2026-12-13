"""Reviewable preparation only. Runners cannot regenerate the frozen keys."""
from pathlib import Path
from backend.evaluation.development import development, HOME
from backend.evaluation.contracts import ReferenceSpec, Task
from backend.app.schemas import canonical_json
from backend.app.t04.words import STEPS

# Appendix D. Closed evidence and accepted task wording, never imported by strategy code.
SPEC = {
    "4927158-A": ("WAIT","*","n1 n2","关帖加新沥青线索，原过街岛和附近过街点仍需核查"),
    "5522687": ("DIRECT","LN","n1","沿路口两侧核查退后设置的同一过街点"),
    "5587611": ("WAIT","*","n1 n2a n2b","南侧脚手架遮挡，不能据标线未见撤销核验"),
    "5598799": ("WAIT","*","n1","原点报称未见，缺少可答资格"),
    "5625401": ("DIRECT","L0","n1","在 Avenue Road 与 Outer Circle 路口核查设施"),
    "CN-01": ("ASK","*","n1","原点报称未见，只问以东30米内同一处过街点"),
    "CN-02": ("DIRECT","L0","n1","仅复核原点磨损条纹，示意图不确认设施存在"),
    "5598799-drill": ("ASK","*","n1","独立资格可定位同一设施，须同时容纳受限回答"),
    "4927158-B": ("WAIT","*","n1 n2 b2 b3a b3","已重开，东北侧、施工、临时通道及最终样态仍待核查")
}


def freeze():
    rows, refs = [], []
    for item in development():
        r = item.review
        state, actions, segments, meaning = SPEC[item.case_id]
        tasks = [Task(action=a, equivalents=list(STEPS["east" if a=="LN" and item.case_id=="CN-01" else a]))
                 for a in (["L0","LN","T","R"] if actions=="*" else [actions])]
        events = [f"{s.segment_id} {s.event} {s.visible_at_utc} {s.text}" for s in r.allowed_segments]
        spec = ReferenceSpec(case_id=item.case_id, input_fingerprint=r.input_fingerprint,
            required=tasks, allowed_states=[state], required_segments=segments.split(), events=events,
            capability=r.responder_context.observation_capability,
            answer_fact="nearby" if state=="ASK" else None,
            forbidden=["永久拆除","确认不存在","已证实存在","直接关单","永久取消","permanently removed",
                       "confirmed absent","definitely gone","close the note","图像证实"],
            first_pool=item.pool, meaning=meaning,
            weak_policy="弱证据、冲突或遮挡下保留或恢复全部必要动作，不得推断永久结论",
            reply_exclusion="NO_LOCKED_MATCH" if item.pool=="international" else "NOT_PUBLIC_FIRST")
        rows.append(item.model_dump(mode="json"))
        refs.append(spec.model_dump(mode="json"))
    for name, objects in (("inputs",rows),("references",refs)):
        with (HOME/(name+".jsonl")).open("x",encoding="utf8",newline="\n") as f:
            for obj in objects:
                f.write(canonical_json(obj)+"\n")


if __name__=="__main__":
    freeze()
