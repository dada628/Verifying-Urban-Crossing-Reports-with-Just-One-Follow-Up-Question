"""Synthetic, editable drill material only. Never supplied to assessment or classification."""
import json
from pathlib import Path
from ..schemas.common import Contract, Fingerprint, Id
from ..t03.binding import check


class SampleSet(Contract):
    workflow_id: Id
    input_fingerprint: Fingerprint
    source: str
    texts: list[str]


def samples(flow):
    state = flow.steps[-1].state
    check(state.phase in ("AWAITING_REPLY", "PRIORITIZED") and state.asked_count == 1, "NOT_IN_DRILL")
    lock = flow.steps[0].event.command.lock
    if lock.sector == "east":
        source = "中文东侧迁移演练 · R18 合成"
        texts = [
            "2026年12月10日，我在同一路口标注点以东找到同一处过街点，定位是 31.23456, 121.45690。",
            "2026年12月10日，我在同一路口标注点以东30米内完整检查了各侧道路，无遮挡，没有找到同一处过街点。",
            "2026年12月10日，我只看清同一路口标注点以东6到12米的人行道，没有找到同一处过街点。脚手架挡住了其余范围。",
        ]
    else:
        source = "附录 H 原文 · R18 脚手架与反证演练"
        texts = json.loads((Path(__file__).resolve().parents[3]/"fixtures/t03/samples.json").read_bytes())[:3]
    texts += ["我拍到的是另一路口的另一处过街点。", "首报有误，同一时间原点仍有同一处过街点。"]
    if lock.sector == "around":
        texts.append(texts[2].replace("围挡", "脚手架"))
    return SampleSet(workflow_id=state.workflow_id, input_fingerprint=state.input_fingerprint,
                     source=source, texts=texts)
