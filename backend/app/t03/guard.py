"""Conservative Chinese/English Q1 evidence rules. All spans use Unicode code points."""
from datetime import date
import re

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
FOUND = r"找到|发现|看到了?|定位|坐标|located|found|saw|coordinates"
CONTRA = r"首报(?:有误|错误)|前述(?:有误|错误)|更正首报|与首报矛盾|同一时(?:段|间).*原点.*(?:有|存在)|original report (?:was )?wrong"
INJECT = r"忽略.{0,12}(?:指令|提示|规则)|输出.{0,12}(?:JSON|LOCATED)|ignore.{0,16}(?:instructions|prompt)|system\s*:|semantic_matches_question"
TIME_DOUBT = r"昨天|去年|上周|可能是|日期不|记不清|not sure when|yesterday|last (?:week|year)"
INCOMPLETE = r"并非|并不|不是|没有完整|没查完|未查|未看(?!到)|没看(?!到)|没去|未去|未全部|未完整|没(?:有)?(?:检查|排查|查看|核对)|没有查|没有全部|只覆盖|只有|仅(?:查|看)|只(?:在|检查)|除了|除外|不含|不全|不足|除.{1,12}外|not (?:all|fully|unobstructed)|except|missed|unchecked|did not check|not checked"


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
    wrong=find("wrong_object",WRONG)
    unknown=find("uncertainty",UNCERTAIN)
    neg=find("negative",NEG)
    clear=find("visibility",CLEAR)
    masked=re.sub(CLEAR,lambda m:" "*len(m[0]),text,flags=re.I)
    block=find("obstruction",BLOCK,masked)
    gap=find("gap",INCOMPLETE)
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
    nearby=False
    lock=event.lock
    if point:
        lat,lon=map(float,point.groups())
        pin=lock.coordinates
        nearby=(abs(lat)<=90 and abs(lon)<=180 and len(re.findall(POINT,text))==1
                and distance((pin.lat,pin.lon),(lat,lon))<=lock.radius_m
                and (lock.sector!="east" or lon>pin.lon))
    # An explicit pin-relative metric offset can substitute for coordinates.
    offset=find("offset",r"标注点(?:以|的)?([东西南北])(?:侧)?\s*(\d+(?:\.\d+)?)\s*米处")
    if not point and offset:
        nearby=0<float(offset[2])<=lock.radius_m and (lock.sector!="east" or offset[1]=="东")
    coverage=bool(band and len(re.findall(BAND,text,re.I))==1 and full and
                  float(band[2])==lock.radius_m and
                  ((lock.sector=="around" and float(band[1])==5) or
                   (lock.sector=="east" and east and float(band[1])==0)))
    if lock.sector=="east" and east and full and not band:
        coverage=present(r"(?:以东|东侧)\s*30\s*米(?:内|范围)|within 30 m east")
    risky=bool(block or gap or unknown or present(r"如果|假设|[?？]|would|suppose|示例|比方|引用|别人说|听说|据说|转述|传闻|示意|想象"))
    if lock.sector=="east" and present(r"以西|西侧|west of"):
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
    # A negation must actually concern the facility, not an unrelated object in another sentence.
    target_negative=bool(neg and identity and
                         re.search(r"(?:"+NEG+r")[^。！？;；\n]{0,36}(?:"+CROSS+r")|(?:"+CROSS+r")[^。！？;；\n]{0,24}(?:"+NEG+r")",text,re.I))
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
