"""Trusted seven-case policy. Never populated from model output."""
from dataclasses import dataclass

from .schemas import QuestionCandidate
from .schemas.decision import Action
from .t05 import CAUTION


@dataclass(frozen=True)
class Example:
    title: str
    target: str
    actions: tuple[str, ...]
    unknowns: tuple[str, ...]
    direct: Action | None = None
    obstruction: bool = False


EXAMPLES = {
    4927158: Example("过街岛变动", "原报错点及其邻近过街位置",
                     ("核对原点与邻近过街设施", "记录施工状态、视线与查找范围"),
                     ("附近同一设施是否存在", "施工变化是否临时或持续")),
    5598799: Example("原位未见过街点", "原标注点与沿街邻近位置",
                     ("复查原点，沿相邻路段查找同一设施", "记录观察日期、施工遮挡与未查区域"),
                     ("报料者的观察范围", "设施是否移位")),
    5522687: Example("过街点与路口偏移", "路口与退后设置的过街点",
                     ("沿路口两侧查找同一过街设施，标注相对位置",), ("实际偏移距离",), "LN"),
    5587611: Example("施工区域过街点", "原标注位置与南侧人行道",
                     ("核对原点与邻近标线位置", "记录脚手架遮挡范围，待视线恢复后复查"),
                     ("施工期限", "过街设施是否仍在使用"), obstruction=True),
    5625401: Example("路口过街设施核对", "Avenue Road 与 Outer Circle 交叉口",
                     ("到路口原点核对是否有人行过街设施并记录位置",), ("过街设施是否存在",), "L0"),
    "CN-01": Example("地铁口过街改道", "地铁 3 号口南侧及标注点以东 30 米内",
                     ("请报料人补充同一设施的位置和观察日期", "回复前保留原点、东侧和施工情况的核验范围"),
                     ("斑马线是否移位", "原点与东侧的可见范围")),
    "CN-02": Example("高校路口标线磨损", "高校北门西侧原标注点",
                     ("到原点核对残留条纹与过街设施的对应关系",), ("现场设施是否仍在使用",), "L0"),
}


def location_question(chinese):
    return QuestionCandidate(
        question_id="q_location", catalog_id="cat_nearby_location_1.0", missing_fact="nearby_identity_location",
        responder_requirement="近期经过且能辨认同一设施", evidence_refs=["o1"],
        zh=("请注明观察日期，标注点以东 30 米内同一处过街设施的核查结果是什么？" if chinese
            else "你对标注点附近同一处过街点的定位核查结果是什么？"),
        en=("Including the date, what did you find for the same crossing within 30 m east of the pin?" if chinese
            else "What did your location check find for the same crossing near this map pin?"),
        input_hints_zh=["找到时标注位置和观察日期。", "未见时注明日期、已查范围和遮挡区域。"],
        input_hints_en=["If found, give position and date.", "If unseen, give date, coverage and obstructions."],
        informative_branches=["LOCATED", "BOUNDED_NEGATIVE"],
        fallback_branches=["PARTIAL", "WEAK_NEGATIVE", "WRONG_OBJECT", "CONFLICT", "NO_REPLY"])


def handoff_policy(n, status, visual):
    example = EXAMPLES[n]
    actions, target = list(example.actions), example.target
    if status == "degraded" and n == 5587611:
        target = "OSM node/8373690824 原标注点、相邻过街候选位置与南侧施工区域"
        actions = ["在原标注点及相邻可达区域定位同一过街设施并记录查找范围",
                   "从安全位置记录南侧脚手架围挡与视线盲区，约定盲区复核条件"]
    elif status != "usable" and n == "CN-01":
        actions = ["到原点及东侧 30 米内查找同一设施", "记录施工、遮挡与未查区域"]
    if status == "conflict":
        actions.append("现场核对图文差异、观察日期和视线范围，保留全部待核动作")
    checks = ["逐处留可回查位置、观察日期、设施状态和施工可见性"]
    if visual.visual_obstruction_signal:
        checks.append(CAUTION)
    return dict(target=target, next_actions=actions, unknowns=list(example.unknowns),
                assignee_role="现场巡检员" if isinstance(n, str) else "可到场的 OSM 编辑者",
                completion_checks=checks, reopen_when="收到可核验的地点、对象及观察时间后复核")
