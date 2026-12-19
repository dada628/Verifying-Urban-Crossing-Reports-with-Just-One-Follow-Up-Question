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
# Reject provenance reversals, including clauses after an otherwise complete
# statement. A video recorded by the observer today has no such implication.
_MEDIA = r"(?:视频|录像|录影|照片|图片|影像)"
_SENDERS = r"(?:朋友|同事|邻居|亲友|别人|他人|网友)"
_AGE = r"(?:(?:\d+|[一二两三四五六七八九十几]+)(?:年|个?月|周)前|去年|前年|早年|以前|从前)"
_SECOND_HAND = (
    rf"{_MEDIA}(?:(?:其实|只是|原来|后来|是|由)){{0,3}}{_SENDERS}(?:给我)?(?:拍|录|传|发|提供)|"
    rf"{_SENDERS}(?:给我)?(?:发|传|拍|录|提供)(?:过来|来|给我|摄|下)?的?{_MEDIA}|"
    rf"{_AGE}(?:所|就|曾)?(?:录制|拍摄|拍|录|拍下)?的?(?:旧|老)?{_MEDIA}|(?:旧|老){_MEDIA}|"
    r"(?:我们?|我人|本人|人在)(?:当时|其实|一直)?(?:在)?家里(?=[，。,；;！!\s]|$)|"
    r"\b(?:footage|video|photo|picture|image)s? (?:from|taken|recorded|filmed) "
    r"(?:(?:a|an|\d+|one|two|three|four|five|six|seven|eight|nine|ten|several) "
    r"(?:months?|weeks?|years?) ago|last year|by (?:a|my) (?:friend|colleague))\b"
)
UNCONFIRMED = re.compile(
    _SECOND_HAND + "|"
    r"(?:示例|举例|例子|假设|假如|开玩笑|打个比方)|"
    r"(?:听(?:人|别人)?说|据说|传[言闻]|转述|转发|转达|代转)|"
    r"(?:请|让|托|要)我(?:帮忙)?转告|(?:替|帮)[^。；！？，,\n]{1,8}转告|"
    r"(?:我(?:本人)?|本人|(?<![别人他同])人)(?:当时|一直|还|并)?(?:不在现场|(?:在|身在)外地)|"
    r"(?:^|[。！？，,；\n])\s*(?:我是|我|是)?(?:仅凭|只有|就|光|只|仅)?看(?:到)?的(?:只是|是|仅是)?(?:地图上的?)?街景(?:图|照片)?(?=[，。！,；\s]|$)|"
    r"(?:朋友|同事|别人|他人)(?:的|发来(?:的)?)(?:回复|回答|说法|照片|消息|文字)|"
    r"(?:更正|撤[销回]|纠正|作废|有误|证伪|为假|不属实|不实|不可信|不准确|不正确|不对)|"
    r"(?:别|不要|勿|请勿|不能)(?:采信|相信|采用|当真)|"
    r"\b(?:correction|retracted|mistaken|was wrong|false|unverified|incorrect|"
    r"reportedly|hearsay|example only|hypothetical)\b", re.I)
UNVERIFIED = r"(?:尚未|未能|无法|待|难以)(?:确认|证实|核实)"
# A later identification needs both a reference back to the reported feature
# and a replacement object. "Next to a parking bay" alone supplies neither.
# Share the same matching span with T03 so the handoff can quote the revision.
_LINES = r"(?:白色?|黄色?)?(?:实线|虚线|横线|条纹|线条|线|标线|标记)"
_VISIT = (r"(?:我们?|本人)?(?:刚才|当时|之前)?(?:说|走|指|查|检查|提到|经过|到|去|核对|"
          r"拍到|拍|看见|看到|找到|挪动?|移动|偏离路口)(?:过)?的")
_SUBJECT = (rf"(?:[这那](?:些|一|几)?(?:排|道|条|处|块|个)?(?:{_LINES})?|它|{_LINES}|"
            rf"{_VISIT})")
_CLAUSE = r"(?:^|(?<=[。，、？！；：,.!?;:\n]))[ \t]*"
_RECHECK = r"(?:才(?:知道|发现|看清|确认)|后来发现|确认后|仔细看后发现)"
# Distinguish "原来是停车场" from "旁边原来是停车场". Keep the matched
# substring intact for the original Unicode offsets in the reply.
_REFERENCE = (rf"(?:{_CLAUSE}(?:但|却|而)?(?:原来|其实|实际(?:上)?)?{_SUBJECT}?|"
              rf"{_RECHECK}{_SUBJECT}?|(?:拍到|看到|看见|找到|挪动?|移动)的)"
              r"(?:其实|实际上?|原来|才|却)?")
_OTHER = (r"(?:(?:隔壁那?|相邻|另外|另|[上下])一?[个处条]?(?:街口?|路口|路段|道路|斑马线|过街点)|"
          r"(?:停车场|车库)(?:出入口|入口|出口)?(?:处|上|旁边?)?的?(?:导流线|标线|白线|标记)|"
          r"(?:路边|路旁|路侧|街边)?(?:停车[格位]|车位|车道|自行车道|非机动车道|公交车道|停车区|停车场)(?:的?(?:标线|白线|边线|线))?|"
          r"减速(?:带|线|标线|条)|导流(?:线|带)|停止线|路面箭头|人行道砖|红绿灯|信号灯|指示牌|公交站)")
# A landmark followed by a relative position still describes the crossing.
_NOT_LANDMARK = r"(?!的?(?:旁|边上|附近|隔壁|对面|前面|后面|[东南西北]侧))"
REIDENTIFIED = re.compile(
    r"(?<![没未不有])(?:跑|走|去|拍|看|找|认)错(?:了)?(?:地方|路口|地点|位置|街口)|"
    rf"(?<![没未不有])(?:把|将)[^。，,；;！!\n]{{1,22}}?(?:(?:错|误)?当[成作]|看成|认成)(?:了)?(?:同一处)?{FACILITY}线?(?!旁|边|附|的)|"
    rf"{_REFERENCE}(?:是|属于|为|指的是|只是)\s*(?:一[段条个处排]|旁边的)?{_OTHER}{_NOT_LANDMARK}|"
    rf"{_REFERENCE}(?:根本)?(?:不是|并非)(?:同一处)?{FACILITY}线?(?=[。，,；;！!\s]|$)|"
    r"\b(?:those (?:white )?(?:lines|stripes|markings)|it|they|that|these markings) "
    r"(?:(?:was|were|is|are) (?:actually |just )?|turned out to be )(?:a |the )?"
    r"(?:parking (?:spaces?|bays?|lines?)|speed bumps?|stop lines?|another crossing)\b", re.I)
TENTATIVE_LOCATION = re.compile(
    r"(?:以为|猜想|猜测|怀疑|猜是|推测)[^，,。！？!?；;\n]{0,22}"
    rf"(?:{FACILITY}|偏离|退后设置|标注点|白线)|"
    r"(?:这|那|以上|上述|刚才|之前|前面|只|仅|纯属|是)[^，,。！？!?；;\n]{0,10}"
    r"(?:猜想|猜测|猜的|猜出来的|估计)|"
    r"\b(?:I thought|assumed|suspected|guessed) (?:that )?(?:the )?(?:crossing|crosswalk)\b", re.I)
# The omitted subject in "今年已经移回原位" is the crossing. An explicit
# landmark, e.g. "公交站还在原位", has its own subject and is not a correction.
PIN_REVISION = re.compile(
    rf"(?:{_CLAUSE}|{FACILITY}|复查|核实后|看清|发现|才知道|一看)"
    r"(?:其实|实际(?:上)?|原来|现在|现在看|今年|近期|今天|这次|已经|后来|但|又|仍然|仍|还|就|却|已|确实|并|也){0,5}"
    r"(?:(?:是|在|移回|回到|恢复至|返回)(?:了)?(?:原标注点|原点|原位|原地|老地方|原来(?:的)?位置|原位置)"
    r"(?!附近|旁|以?[东西南北])|(?:没有|并未|尚未|未|没)(?:移动|移位|改动|挪动?|搬走|变动?))|"
    r"(?:未|没(?:有)?|不)(?:再)?偏离路口|\bstill at (?:the )?pin\b", re.I)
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
