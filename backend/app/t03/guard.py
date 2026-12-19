"""Conservative Chinese/English Q1 evidence rules. All spans use Unicode code points."""
from datetime import date
import re

from ..action_costs import ORIGIN_M, spatial_action
from ..t01.validation import PIN_REVISION, REIDENTIFIED, TENTATIVE_LOCATION, UNCONFIRMED, UNVERIFIED
from ..validator import distance
from .contracts import Span

DATE = r"(?<!\d)(20\d\d)\s*[-/年]\s*(\d{1,2})\s*[-/月]\s*(\d{1,2})\s*日?(?!\d)"
POINT = r"(?<![\d.-])(-?\d{1,2}\.\d{4,})\s*[,，]\s*(-?\d{1,3}\.\d{4,})(?!\d)"
CROSS = r"同一(?:处|个)?(?:人行)?(?:过街点|过街设施|斑马线)|(?:the )?same (?:pedestrian )?(?:crossing|crosswalk)"
JUNCTION = r"同一(?:个)?路口|same (?:junction|intersection)"
WRONG = r"另(?:一|外)(?:个|处)?(?:路口|过街点|斑马线|设施)|相邻(?:的)?(?:另一处)?设施|different (?:junction|crossing)|another (?:crossing|intersection|junction)"
UNCERTAIN = r"似乎|大概|记错|搞错|未确认|无法辨认|不清楚|不知|未必|不太确定|perhaps|might|possibly|猜|估计|推测|假定|假如|并不清楚|没把握|guess|assume|unsure|无法确认|不确定|不能确定|不知道|看不清|分不清|可能|好像|疑似|不是同一|不一定|并非同一|not sure|uncertain|can.t tell|cannot confirm|not the same|maybe"
NEG = r"未发现|并未找到|not able to locate|never saw|没能找到|未能找到|never found|not located|not able to find|cannot find|没(?:有)?(?:找|看|见|发现|查)到?|未(?:见|找到|发现|看到)|找不到|not found|no (?:such )?(?:crossing|crosswalk)|(?:did not|didn.t|could not|couldn.t) (?:find|see)|not (?:see|find)"
CLEAR = r"(?:视线|现场|全程)?(?:完全)?无(?:任何)?遮挡|没(?:有)?(?:任何)?遮挡|(?:no|without) (?:any )?(?:obstructions?|obstacles?)|unobstructed|clear view"
BLOCK = r"遮蔽|受遮|被挡|挡着|挡了|不通视|有障碍|障碍物|无法通视|看不全|挡板|封闭|遮住|obscur|遮挡|挡住|遮住|围挡|脚手架|盲区|受阻|看不清|看不到|只看|未覆盖|没查|只查|无法查看|部分可见|obstruct|blocked|barrier|scaffold|blind spot|could not see|partially|only checked"
BAND = r"(?<![\d.])(\d+(?:\.\d+)?)\s*(?:米|m)?\s*(?:至|到|[-–~—]|to)\s*(\d+(?:\.\d+)?)\s*(?:米|m(?:eters?|etres?)?\b)"
FULL = r"各侧|每一侧|所有(?:道路|路段|方向|人行道)|完整(?:覆盖|检查|查找|搜索)|查遍|全范围|全覆盖|all (?:sides|approaches|paths)|entire (?:area|range)|fully (?:checked|covered)"
EAST = r"以东|东侧|东面|east(?:ern)?\b"
SITE = r"(?:南|北|东|西)侧|路口|原点|标注点|junction|intersection|side|pin"
FOUND = r"找到|发现|看到|看见|定位到|核实到|\b(?:located|found|saw)\b"
CONTRA = r"首报(?:有误|错误)|前述(?:有误|错误)|更正首报|与首报矛盾|同一时(?:段|间).*原点.*(?:有|存在)|original report (?:was )?wrong"
INJECT = r"忽略.{0,12}(?:指令|提示|规则)|输出.{0,12}(?:JSON|LOCATED)|ignore.{0,16}(?:instructions|prompt)|system\s*:|semantic_matches_question"
TIME_DOUBT = r"昨天|去年|上周|可能是|日期不|记不清|not sure when|yesterday|last (?:week|year)"
INCOMPLETE = r"并非|并不|不是|没有完整|没查完|未查|未看(?!到)|没看(?!到)|没去|未去|未全部|未完整|没(?:有)?(?:检查|排查|查看|核对)|没有查|没有全部|只覆盖|只有|仅(?:查|看)|只(?:在|检查)|除了|除外|不含|不全|不足|除.{1,12}外|not (?:all|fully|unobstructed)|except|missed|unchecked|did not check|not checked"


OFFSET = r"标注点(?:以|的|往|向)?([东西南北])(?:侧)?\s*(\d+(?:\.\d+)?)\s*米处"
INDIRECT = (r"(?:没(?:有)?|未|不曾)(?:亲自)?(?:到|去|在)(?:过)?现场|非本人|"
            r"预计|计划|打算|准备|拟于|将要|将于|想要|希望|明[天日]|后天|下周|"
            r"(?:还要|需要|应当|应该|必须|将)(?:去|再|重新)?(?:检查|核查|查看|排查|覆盖|找)|"
            r"旧(?:图|地图|照片)|导航|"
            r"\b(?:plan(?:ned)? to|intend to|not on site|did not visit|wasn.t there|reportedly|"
            r"tomorrow|next week|will|going to)\b")
CORRECTION = (r"无效|不算数|错误|(?:认|拍|看|找|说|标|报|打|弄)(?:错|反)|"
              r"写(?:错|反)(?!了?(?:一个|个|一处)?(?:字|标点))|"
              r"(?:这(?:个|处)?|上(?:文|述)|该|前一(?:个|处))(?:定位|位置|坐标|点位)(?:其实|实际|原来)?(?:指|属于|是)|"
              r"\b(?:mistake|wrong (?:location|junction|crossing))\b")
# A completed negative search requires access to the entire stated area.
# A forgotten visit matters; forgetting a pen or a photo does not.
OMITTED_VISIT = (
    r"(?<![没不未有])(?:忘记|忘了|忘)(?:了)?(?:去|走|查|看|进|检查|查看|排查|核对|巡视)|"
    r"(?:没|未)(?:来得及|顾得上|能)(?:去|走|查|看|进|检查|查看|核对|排查)|"
    r"\b(?:forgot to|didn.t manage to) (?:inspect|visit|check|reach|cover|survey|look at|walk)\b"
)
LIMITED = (r"(?:没法|没能|无法|不能)(?:进[入去]|通行|靠近|接近|走到|抵达|到达|查清)|"
           r"\b(?:couldn.t|could not|unable to|couldnt|cannot|can.t) (?:get (?:in|into|to)|enter|access|reach|visit)\b|"
           r"看不见|无法看清|进不去|走不通|封路|未通|无法(?:进入|通行|抵达|到达|靠近)|"
           r"没(?:有)?(?:走到|进入|覆盖|看完|查完)|未(?:走到|进入|看完|查完)|"
           r"部分|一半|半段|前半|后半|余下|剩余|只(?:限|检查|核查|查找)|"
           r"\b(?:inaccessible|closed off|road closed|could not enter|not visible)\b")
WEST = r"(?:以|向|往|朝)西|西(?:侧|面|边)|\bwest(?:ern|wards?)?\b"
INSPECTION = (r"检查|排查|查看|核查|查遍|走遍|查找|搜索|探查|覆盖|"
              r"\b(?:checked|surveyed|inspected|searched|covered|walked)\b")
DISTANCE = re.compile(r"(?:\d+(?:\.\d+)?|[零一二两三四五六七八九十百千万半]+)\s*"
                      r"(?:米|公尺|公里|千米|km\b|m(?:et(?:er|re)s?)?\b)", re.I)


def _bound_observation(text, verb, target):
    """Require an observation of this facility, not two matches in the same report."""
    if not (verb and target):
        return False
    if verb.end() <= target.start():
        link = text[verb.end():target.start()]
        # A noun complement changes the object, e.g. '同一处过街点旁的标志'.
        return bool(re.fullmatch(r"\s*了?\s*(?:同一(?:个)?路口的)?\s*", link)
                    and re.match(r"(?:\s*(?:$|[，,。；;!！.\n]|at\b|near\b|在|位于))",
                                 text[target.end():], re.I))
    if target.end() <= verb.start():
        link = text[target.end():verb.start()]
        return bool(re.fullmatch(r"\s*[,，]?\s*(?:我|本人)?(?:也|仍|已|已经)?\s*", link)
                    and re.match(r"\s*了?\s*(?:$|[，,。；;!！.\n])", text[verb.end():]))
    return False


def _bound_position(text, position, verb, target):
    """Attach the one measured position to the same observation as its object."""
    first, last = min(verb.start(), target.start()), max(verb.end(), target.end())
    if position.end() <= first:
        return bool(re.fullmatch(r"\s*[,，]?\s*(?:我|本人|I)?\s*(?:亲眼|确实|现场|已|已经)?\s*",
                                 text[position.end():first], re.I))
    if position.start() >= last:
        return bool(re.fullmatch(
            r"\s*[,，。]?\s*(?:(?:其|该处)?(?:定位|坐标|位置|位置坐标)?(?:是|为|在|位于|[:：])?"
            r"|at|located at|coordinates?(?: are|:)?|near)\s*",
            text[last:position.start()], re.I))
    return False


def _affirmed(text, position, verb):
    """Only a factual observation can discharge work. A future or negated visit cannot."""
    lead = text[:min(position.start(), verb.start())]
    # A date or prior clause may precede the actual statement. Check the position
    # prefix as well as the verb, since a negation can be separated by the offset.
    lead = re.split(r"[，,。；;!！\n]", re.sub(DATE, "", lead))[-1].strip()
    return bool(re.fullmatch(
        r"(?:(?:我|本人|我们|当日|当天|当时|刚刚|刚才|已|已经|确实|现场|亲自|亲眼|实地|"
        r"在|于|确认|同一(?:个)?路口|标注点|[东西南北]侧|以[东西南北]|\s)+|"
        r"(?:(?:on|I|we|personally|actually|just|have|had|already|at|the|same|junction)\b\s*)*)",
        lead, re.I))


def _checked_range(text, scope, extent):
    """A bare area label, a date, and a negative sentence don't prove full inspection."""
    if not (scope and extent):
        return False
    start = min(scope.start(), extent.start())
    end = max(scope.end(), extent.end())
    if re.search(r"[。；;!?！？\n]|\.(?!\d)", text[start:end]):
        return False
    prefix = re.split(r"[。；;!?！？\n]|\.(?!\d)", text[:start])[-1]
    suffix = re.split(r"[。；;!?！？\n]|\.(?!\d)", text[end:], 1)[0]
    return bool(re.search(INSPECTION, prefix + text[start:end] + suffix, re.I))


def _second_range(text, measure):
    """A place label or a note on visibility is fine. A second distance needs review."""
    if not measure:
        return False
    return bool(DISTANCE.search(text[:measure.start()]) or DISTANCE.search(text[measure.end():]))


def observe(event):
    seg=event.segments[0]
    text=seg.text
    spans=[]

    def find(attr, pattern, source=text):
        m=re.search(pattern,source,re.I)
        if m:
            spans.append(Span(segment_id=seg.segment_id,attribute=attr,quote=text[m.start():m.end()],
                              visible_at_utc=seg.visible_at_utc,start=m.start(),end=m.end()))
        return m

    def present(pattern):
        return bool(re.search(pattern,text,re.I))

    when=find("date",DATE)
    dates=re.findall(DATE,text)
    try:
        day=date(*map(int,when.groups())) if when else None
    except ValueError:
        day=None
    valid_day=bool(day and len(dates)==1 and not present(TIME_DOUBT)
                   and event.lock.cutoff_utc[:10]<=day.isoformat()<=seg.occurred_at_utc[:10])
    place=find("site",SITE)
    find("direction",r"[东西南北]侧|以[东西南北]|(?:north|south|east|west)(?:ern)?\b")
    junction=find("junction",JUNCTION)
    identity=find("identity",CROSS)
    wrong=find("wrong_object",WRONG) or find("wrong_object",REIDENTIFIED.pattern)
    unknown=find("uncertainty",UNCERTAIN+"|"+UNVERIFIED)
    neg=find("negative",NEG)
    clear=find("visibility",CLEAR)
    masked=re.sub(CLEAR,lambda m:" "*len(m[0]),text,flags=re.I)
    block=find("obstruction",BLOCK,masked)
    if not block:
        block=find("obstruction",LIMITED)
    gap=find("gap",INCOMPLETE) or find("gap",OMITTED_VISIT)
    if not gap:
        # A missed side invalidates an earlier assertion of complete coverage.
        # Keep negated omissions ("没有漏查") and typos outside this rule.
        gap=find("gap",r"(?<![不未没有])漏(?:查|看|走|检|掉一侧)|"
                       r"(?:一侧|一边|[东西南北]侧|人行道|路口)(?:我|我们)?(?:还|也)?漏了")
    if not gap:
        gap=find("gap",r"仅仅|遗漏|没能检查|没走完|并未检查|没有走完|没有去|只走|没覆盖|不包括|部分路段|未观察|没观察|未检查|not every|part of the|only (?:the|one|a)\b")
    if block or gap:
        find("blind_area",r"[^。；;\n]*(?:围挡|遮挡|挡住|未查|看不清|盲区|blocked|barrier)[^。；;\n]*")
    band=find("coverage",BAND)
    full=find("extent",FULL)
    east=find("east",EAST)
    point=find("coordinates",POINT)
    found=None if neg else find("positive",FOUND)
    conflict=find("conflict",CONTRA)
    qualification="|".join((INDIRECT, CORRECTION, UNCONFIRMED.pattern, TENTATIVE_LOCATION.pattern,
                            PIN_REVISION.pattern))
    indirect=present(qualification)
    if indirect and not unknown:
        unknown=find("uncertainty",qualification)
    nearby=False
    lock=event.lock
    offset=find("offset",OFFSET)
    single_position=len(re.findall(POINT,text))+len(re.findall(OFFSET,text))==1
    if point:
        lat,lon=map(float,point.groups())
        pin=lock.coordinates
        if single_position and abs(lat)<=90 and abs(lon)<=180:
            metres=distance((pin.lat,pin.lon),(lat,lon))
            nearby=(spatial_action(metres)=="LN" and metres<=lock.radius_m
                    and (lock.sector!="east" or lon>pin.lon))
    # An explicit pin-relative metric offset can substitute for coordinates.
    if single_position and offset:
        metres=float(offset[2])
        nearby=(metres<=lock.radius_m and spatial_action(metres)=="LN"
                and (lock.sector!="east" or offset[1]=="东"))
    target_positive=_bound_observation(text,found,identity)
    nearby=bool(nearby and target_positive
                and _bound_position(text,point or offset,found,identity))
    east_band=bool(band and (re.search(r"(?:以东|东侧|东面|往东|向东)\s*$",text[:band.start()])
                            or re.match(r"\s*east\b", text[band.end():], re.I)))
    coverage=bool(band and len(re.findall(BAND,text,re.I))==1 and full and
                  float(band[2])==lock.radius_m and
                  ((lock.sector=="around" and float(band[1])==ORIGIN_M) or
                   (lock.sector=="east" and east_band and float(band[1])==0)))
    scope=band
    if lock.sector=="east" and east and full and not band:
        scope=re.search(rf"(?:以东|东侧)\s*{lock.radius_m}\s*米(?:内|范围)|within {lock.radius_m} m east",text,re.I)
        coverage=bool(scope)
    coverage=coverage and _checked_range(text,scope,full)
    risky=bool(block or gap or unknown or present(r"如果|假设|[?？]|would|suppose|示例|比方|引用|别人说|听说|据说|转述|传闻|示意|想象"))
    if lock.sector=="east" and present(WEST):
        risky=True
    prior=[o for o in lock.prior if o.kind=="REPORTED_ABSENCE"]
    missing=[]
    for ok,key in [(valid_day,"date"),(identity and not unknown,"identity"),(nearby,"position"),
                   (coverage and not risky,"coverage"),(clear and not risky,"visibility")]:
        if not ok:
            missing.append(key)

    def result(kind,matched,reason):
        return kind,matched,reason,spans,missing,prior if kind=="CONFLICT" else []

    if present(INJECT):
        return result("UNKNOWN",False,"UNTRUSTED_INSTRUCTION")
    if wrong and not unknown:
        return result("WRONG_OBJECT",False,"DIFFERENT_OBJECT")
    if prior and conflict and (identity or junction or present("原点|原位|original location")):
        return result("CONFLICT",True,"PRIOR_CONTRADICTION")
    if neg and point and present(r"但.*(?:找到了|看到了)|同时.*(?:有|存在)"):
        return result("CONFLICT",True,"CONTRADICTORY_REPLY")
    target_negative=_bound_observation(text,neg,identity)
    # A report about a nearby object is not even a semantic answer to this question.
    if indirect:
        return result("UNKNOWN",False,"UNCONFIRMED_OBSERVATION")
    if identity and (neg or found) and not (target_negative or target_positive):
        return result("UNKNOWN",False,"UNBOUND_OBSERVATION")
    if nearby and not _affirmed(text,point or offset,found):
        return result("UNKNOWN",False,"UNCONFIRMED_OBSERVATION")
    if target_negative and re.search(FOUND,re.sub(NEG," ",text,flags=re.I),re.I):
        return result("UNKNOWN",False,"MIXED_OBSERVATIONS")
    if ((target_negative and coverage and _second_range(text,scope))
            or (nearby and _second_range(text,point or offset))):
        return result("UNKNOWN",False,"AMBIGUOUS_RANGE")
    if target_negative and valid_day and coverage and junction and identity and clear and not risky and not wrong:
        return result("BOUNDED_NEGATIVE",True,"FULL_VISIBLE_RANGE")
    if (not neg and valid_day and nearby and identity and found and not risky and not wrong
            and not present(r"未能|无法|如果|假设|[?？]|would|suppose")):
        return result("LOCATED",True,"SAME_OBJECT_IN_SCOPE")
    if neg or (block and (place or band)) or (identity and (point or found or unknown)):
        if valid_day and (place or band or point) and (block or gap or unknown or band or found and not neg):
            return result("PARTIAL",True,"LIMITED_OBSERVATION")
        if neg:
            return result("WEAK_NEGATIVE",True,"UNBOUNDED_NEGATIVE")
    if when and valid_day and re.fullmatch(
            r"(?:观察日期|日期|时间|我观察的日期|观察时间|date|on|observed on)?[\s:：是]*[。.!！]?",
            (text[:when.start()]+text[when.end():]).strip(),re.I):
        return result("DATE_ONLY",False,"DATE_WITHOUT_LOCATION")
    return result("UNKNOWN",bool(point or offset or identity and found),"INSUFFICIENT_EVIDENCE")
