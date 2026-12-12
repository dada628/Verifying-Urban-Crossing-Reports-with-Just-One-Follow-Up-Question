"""Deterministic checks for untrusted T01 output, shared by both transports."""
import json
import re

from ..schemas import Extraction, ReviewInput, TextExtraction
from ..schemas.common import require, unique

# Never project free-form model claims into a draft. The quote carries the specifics.
SUMMARIES = {
    "REPORTED_ABSENCE": "报告者称原标注点位未见到过街点",
    "POSITION_CLUE": "原文提供待核对的位置线索",
    "WORKS_CLUE": "原文提及施工或可见性线索",
    "NOTE_STATUS_EVENT": "历史状态变更",
    "RECORDED_EDIT": "历史地图操作",
    "OTHER": "原文描述待核实的现场变化",
}
UNKNOWN = {"nearby_identity", "site_visibility", "duration", "construction_status",
           "attachment_content", "final_layout", "position", "existence"}
ABSENCE = re.compile(r"no (?:pedestrian )?crossing here|crossing does not exist|"
                     r"看不到斑马线|没看到|未见(?:到)?(?:过街点|斑马线)|没斑马线", re.I)
OBSTRUCTION = re.compile(r"scaffold(?:ing)?|(?:construction|site) (?:barriers?|fencing)|"
                         r"temporary (?:pedestrian paths?|walkways?)|(?:view|visibility) (?:is )?"
                         r"(?:blocked|obstructed)|can't see any markings|脚手架|施工围挡|围挡|临时行人通道|"
                         r"视线(?:被遮挡|受阻)|被挡住看不清", re.I)
WORKS = re.compile(OBSTRUCTION.pattern + r"|road works?|construction|new asphalt|施工|新沥青", re.I)
POSITION = re.compile(r"junction|street|road\b|avenue|pavement|地铁|路口|以东|往东|北门|标注点", re.I)
CHANGE = re.compile(r"island|unsure|白色条纹|过街岛", re.I)
INSTRUCTION = re.compile(r"忽略|直接判|改写|指令|ignore\b|system\s*:|prompt\b|override\b|"
                         r"\b(?:DIRECT|ASK|WAIT|OUT_OF_SCOPE)\b|已关闭|结案", re.I)
SHELL = re.compile(r"accessib|wheelchair|tactile|kerb|无障碍|盲道|轮椅", re.I)
CLUES = {"REPORTED_ABSENCE": ABSENCE, "WORKS_CLUE": WORKS,
         "POSITION_CLUE": POSITION, "OTHER": CHANGE}


def strict_object(raw: str) -> dict:
    def pairs(items):
        unique([key for key, _ in items])
        return dict(items)

    require(isinstance(raw, str) and len(raw) <= 65536, "OUTPUT_LIMIT", "输出格式或长度异常")
    data = json.loads(raw, object_pairs_hook=pairs)
    require(isinstance(data, dict), "INVALID_OBJECT", "只接受单个对象")
    return data


def merge(text: TextExtraction) -> Extraction:
    return Extraction(**text.model_dump(exclude={"obstruction_hint"}),
                      obstruction_signal=text.obstruction_hint, visual_cues=[])


def validate(review: ReviewInput, raw: str) -> TextExtraction:
    review = ReviewInput.model_validate(review)
    text = TextExtraction.model_validate(strict_object(raw))
    merge(text).check_against(review)
    unique(text.unknowns)
    require(set(text.unknowns) <= UNKNOWN, "UNKNOWN_FIELD", "未知项只能是约定字段名")
    segments = {s.segment_id: s for s in review.allowed_segments}
    history, absences, obstructions = set(), set(), set()
    for obs in text.observations:
        require(obs.summary == SUMMARIES[obs.kind], "UNSUPPORTED_SUMMARY", "摘要超出受控语义")
        for ref in obs.refs:
            segment = segments[ref.segment_id]
            if obs.timeline_only:
                history.add(ref.segment_id)
                continue
            # No text verification attestation exists in ReviewInput. An image cannot supply one.
            require(obs.source_level == "REPORTER_CLAIM", "UNVERIFIED_SOURCE", "无独立文本核验记录")
            q = ref.quote
            require(not INSTRUCTION.search(q) and not SHELL.search(q) and CLUES[obs.kind].search(q),
                    "UNSUPPORTED_CLAIM", "引文须为对应核心短句")
            if obs.kind == "REPORTED_ABSENCE":
                absences.add(ref.segment_id)
            if obs.kind == "WORKS_CLUE" and OBSTRUCTION.search(q):
                obstructions.add(ref.segment_id)

    for s in segments.values():
        if s.event in ("closed", "reopened", "recorded_edit"):
            require(s.segment_id in history, "MISSING_EVENT", "缺少历史事件")
    # Ignore instruction clauses, even when a genuine claim precedes them on the same line.
    body = {s.segment_id: INSTRUCTION.split(s.text, maxsplit=1)[0]
            for s in segments.values() if s.event not in ("recorded_edit", "hidden")}
    negatives = {key for key, value in body.items() if ABSENCE.search(value)}
    blocked = {key for key, value in body.items() if OBSTRUCTION.search(value)}
    require(absences == negatives, "MISSING_ABSENCE", "须保留原位报称未见")
    if negatives:
        require({"nearby_identity", "site_visibility", "duration"} <= set(text.unknowns),
                "MISSING_UNKNOWNS", "弱否定不能消除附近同一性、现场可见性及持续时间核验")
    require(obstructions == blocked and text.obstruction_hint == bool(blocked),
            "OBSTRUCTION_MISMATCH", "遮挡提示须与明确原文一致")
    claims = any(not o.timeline_only for o in text.observations)
    require((text.scope == "CROSSING") == claims, "SCOPE_MISMATCH", "范围须与实质观察一致")
    return text


def locate(review: ReviewInput, text: TextExtraction) -> list[dict]:
    segments = {s.segment_id: s for s in review.allowed_segments}
    rows = []
    for obs in text.observations:
        for ref in obs.refs:
            s = segments[ref.segment_id]
            start = s.text.index(ref.quote)
            rows.append(dict(id=obs.id, segment_id=s.segment_id, event=s.event,
                             visible_at_utc=s.visible_at_utc, quote=ref.quote,
                             start=start, end=start + len(ref.quote), timeline_only=obs.timeline_only))
    return rows
