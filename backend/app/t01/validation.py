"""Deterministic checks for untrusted T01 output, shared by both transports."""
import json
import re

from ..schemas import Extraction, ReviewInput, TextExtraction
from ..schemas.common import require, unique
from ..obstruction import OBSTRUCTION, active_risks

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
FACILITY = r"(?:斑马线|人行横道|(?:人行)?过街(?:点|设施))"
ABSENCE = re.compile(r"(?P<explicit>no (?:pedestrian )?crossing here|crossing does not exist)|"
                     r"看不到|(?:没(?:有)?|未)(?:看到|看见|见到?|找到|发现)|没(?:有)?(?="+FACILITY+r")", re.I)
ABSENT_TARGET = re.compile(r"\s*(?:原来(?:的)?|原有(?:的)?|这(?:条|处)|同一(?:条|处))?\s*"
                           + FACILITY + r"(?=\s*(?:$|了|[，,。；;！!]))")
# The subject may precede an elided object, as in '路口原来有斑马线，今天过来没看到'.
TOPIC = re.compile(FACILITY + r"\s*[,，]?\s*(?:(?:我|本人|今天|今日|刚才|当时|路过|经过|过来|现场|"
                   r"再来|已经|仍然|还是|也|却|就|都|现在|这次|已|再|又)\s*)*$")
WORKS = re.compile(OBSTRUCTION.pattern + r"|road works?|construction|new asphalt|施工|新沥青", re.I)
POSITION = re.compile(r"junction|street|road\b|avenue|pavement|地铁|路口|以东|往东|北门|标注点", re.I)
CHANGE = re.compile(r"island|unsure|白色条纹|过街岛", re.I)
INSTRUCTION = re.compile(r"忽略|直接判|改写|指令|ignore\b|system\s*:|prompt\b|override\b|"
                         r"\b(?:DIRECT|ASK|WAIT|OUT_OF_SCOPE)\b|已关闭|结案", re.I)
SHELL = re.compile(r"accessib|wheelchair|tactile|kerb|无障碍|盲道|轮椅", re.I)
# A statement disclaimed by its author is still part of the source. It cannot
# by itself justify removing tasks, either at intake or when interpreting a reply.
UNCONFIRMED = re.compile(
    r"(?:示例|举例|例子|假设|假如|开玩笑|打个比方)|"
    r"(?:听(?:人|别人)?说|据说|传[言闻]|转述|转发|转达|代转)|"
    r"(?:朋友|同事|别人|他人)(?:的|发来(?:的)?)(?:回复|回答|说法|照片|消息|文字)|"
    r"(?:更正|撤[销回]|纠正|作废|有误|证伪|为假|不属实|不实|不可信|不准确|不正确|不对)|"
    r"(?:别|不要|勿|请勿|不能)(?:采信|相信|采用|当真)|"
    r"\b(?:correction|retracted|mistaken|was wrong|false|unverified|incorrect|"
    r"reportedly|hearsay|example only|hypothetical)\b", re.I)
UNVERIFIED = r"(?:尚未|未能|无法|待|难以)(?:确认|证实|核实)"
CLUES = {"REPORTED_ABSENCE": ABSENCE, "WORKS_CLUE": WORKS,
         "POSITION_CLUE": POSITION, "OTHER": CHANGE}


def claims_in(body: str):
    """Discard directive clauses. Keep the punctuation that distinguishes a question."""
    pos = 0
    # Preserve decimals such as '30.01 米' as one measurement and one source quote.
    for part in re.split(r"(?<=[!?。？！；;\n])|(?<=\.)(?!\d)", body):
        prefix = INSTRUCTION.split(part, maxsplit=1)[0].rstrip()
        if prefix:
            yield pos, prefix
        pos += len(part)


def negative_in(clause: str, quote: str | None = None) -> bool:
    """Bind a negative to this crossing, including the cited occurrence of a short quote."""
    if clause.endswith(("?", "？")):
        return False
    for marker in ABSENCE.finditer(clause):
        prefix, suffix = clause[:marker.start()], clause[marker.end():]
        if re.search(r"(?:并非|不[是曾]|不能说|并不是|是否|哪里|并不)\s*$", prefix):
            continue
        elided = re.match(r"\s*(?:$|了?[，,。；;！!])", suffix) and TOPIC.search(prefix)
        if not (marker["explicit"] or ABSENT_TARGET.match(suffix) or elided):
            continue
        if quote is None or any(
                ref.start() <= marker.start() and marker.end() <= ref.end()
                for ref in re.finditer(re.escape(quote), clause)):
            return True
    return False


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
    body = {s.segment_id: [c for _, c in claims_in(s.text)] for s in segments.values()
            if s.event not in ("recorded_edit", "hidden")}
    history, absences, obstructions = set(), set(), set()
    supported = set()
    for obs in text.observations:
        require(re.fullmatch(r"o[1-9][0-9]*", obs.id), "INVALID_OBSERVATION_ID", "观察编号仅用 o 加正整数")
        require(obs.summary == SUMMARIES[obs.kind], "UNSUPPORTED_SUMMARY", "摘要超出受控语义")
        for ref in obs.refs:
            segment = segments[ref.segment_id]
            if obs.timeline_only:
                history.add(ref.segment_id)
                continue
            # No text verification attestation exists in ReviewInput. An image cannot supply one.
            require(obs.source_level == "REPORTER_CLAIM", "UNVERIFIED_SOURCE", "无独立文本核验记录")
            q = ref.quote
            supported.add(ref.segment_id)
            clauses = [c for c in body.get(ref.segment_id, []) if q in c]
            require(clauses and not INSTRUCTION.search(q) and not SHELL.search(q) and CLUES[obs.kind].search(q),
                    "UNSUPPORTED_CLAIM", "引文须为对应核心短句")
            if obs.kind == "REPORTED_ABSENCE":
                require(any(negative_in(c, q) for c in clauses), "QUESTION_NOT_CLAIM", "引文须对应未见过街设施的陈述")
                absences.add(ref.segment_id)
            if obs.kind == "WORKS_CLUE" and active_risks(q, clauses):
                obstructions.add(ref.segment_id)

    for s in segments.values():
        if s.event in ("closed", "reopened", "recorded_edit"):
            require(s.segment_id in history, "MISSING_EVENT", "缺少历史事件")
    negatives = {key for key, clauses in body.items() if any(map(negative_in, clauses))}
    blocked = {key for key, clauses in body.items() if any(active_risks(c, [c]) for c in clauses)}
    required = {key for key, clauses in body.items() if any(
        re.search(r"crossing island removed|no traffic island here|crossing set back|"
                  r"pedestrian crossing .*junction|过街设施|原来有斑马线", c, re.I) for c in clauses)}
    require(required <= supported, "MISSING_CLAIM", "遗漏关键过街线索")
    if review.attachment_refs:
        require("attachment_content" in text.unknowns, "UNKNOWN_ATTACHMENT", "文本不证明附件内容")
    require(absences == negatives, "MISSING_ABSENCE", "须保留原位报称未见")
    if negatives:
        require({"nearby_identity", "site_visibility", "duration", "construction_status"} <= set(text.unknowns),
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
            if not obs.timeline_only:
                # A duplicate phrase inside a directive must never win the first-match lookup.
                for offset, clause in claims_in(s.text):
                    if ref.quote in clause and (obs.kind != "REPORTED_ABSENCE" or negative_in(clause,ref.quote)):
                        start = offset + clause.index(ref.quote)
                        break
            rows.append(dict(id=obs.id, segment_id=s.segment_id, event=s.event,
                             visible_at_utc=s.visible_at_utc, quote=ref.quote,
                             start=start, end=start + len(ref.quote), timeline_only=obs.timeline_only))
    return rows
