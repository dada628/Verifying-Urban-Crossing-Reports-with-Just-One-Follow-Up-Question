"""Project trusted decisions into a bilingual task, then confine any rewrite to approved wording."""
from hashlib import sha256
from pathlib import Path
import re
from ..schemas import canonical_json,sha256_json
from ..action_costs import cost
from ..t01.validation import strict_object
from ..t03.binding import check
from ..t05.assets import binding,local_image
from .contracts import Citation,Passage,TaskHandoff,VisualEntry,FieldSheet,ReplyFact
from .words import TERMS,STATUS,STEPS,CHECK,REOPEN,GRADES

TEMPLATE=Path(__file__).with_name("template.txt").read_bytes()
TEMPLATE_SHA=sha256(TEMPLATE).hexdigest()
check(TEMPLATE_SHA=="b847f1d62b2e8baf13b9c2f7265c88bf1fd86b175cd026a621febdd896fedda5","T04_TEMPLATE_DRIFT")
SECRET=re.compile(r"sk-[a-z0-9_-]{5}|bearer\s|token|cookie|password|api.?key|secret|session|authorization|密钥|忽略.*指令|ignore.*instructions|system\s*:|[\x00-\x08\x0b-\x1f\u202a-\u202e]",re.I)


def project(packet,handoff):
    review=packet.review
    dec=packet.decision
    check((dec.note_id,dec.cutoff_utc,dec.input_fingerprint)==
          (review.note_id,review.cutoff_utc,review.input_fingerprint) and
          (handoff.note_id,handoff.cutoff_utc)==(review.note_id,review.cutoff_utc),"SCOPE_MISMATCH")
    type(review).model_validate(review.model_dump(mode="json"))
    check((packet.extraction.note_id,packet.extraction.cutoff_utc)==(review.note_id,review.cutoff_utc)
          and handoff.state==dec.state and handoff.question==packet.handoff.question
          and handoff.reason_codes==dec.reason_codes,"UNTRUSTED_HANDOFF")
    sources={s.segment_id:s for s in review.allowed_segments}
    observations={o.id:o for o in packet.extraction.observations if not o.timeline_only}
    check(list(observations)==dec.support_refs,"OBSERVATION_MISMATCH")
    grouped={}
    for key in dec.support_refs:
        for r in observations[key].refs:
            s=sources.get(r.segment_id)
            check(s and s.visible_at_utc<=review.cutoff_utc,"SEGMENT_NOT_VISIBLE_AT_CUTOFF")
            check(r.quote.strip() and r.quote in s.text,"QUOTE_NOT_VERBATIM")
            item=Citation(observation_id=key,quote=r.quote)
            dest=grouped.setdefault(r.segment_id,[])
            if item not in dest:
                dest.append(item)
    index=[Passage(segment_id=k,visible_at_utc=s.visible_at_utc,citations=grouped[k])
           for k,s in sources.items() if k in grouped]
    check(handoff.evidence==[p.segment_id for p in index],"PROJECTION_MISMATCH")
    cues={c.cue_id:c for c in packet.extraction.visual_cues}
    check(list(cues)==dec.visual_support_refs==handoff.visual_evidence,"VISUAL_SCOPE")
    visual=[]
    for k,cue in cues.items():
        photo=binding(review)
        check(photo.visible_at_utc<=review.cutoff_utc and photo.source_tag==review.source_tag
              and photo.attachment.url==cue.attachment_url and photo.attachment.status=="verified"
              and photo.source_id in sources and cue.source_level=="VISUAL_CANDIDATE","UNVERIFIED_PHOTO")
        local_image(photo.attachment.url)
        visual.append(VisualEntry(cue_id=k,source_id=photo.source_id,visible_at_utc=photo.visible_at_utc,
                      level=cue.source_level,summary=cue.summary))
    return index,visual


def describe(result,lang):
    # Translate controlled span types only. Never infer directions from an unparsed string.
    attrs={s.attribute:s.quote for s in result.spans}
    side={"南侧":"south","北侧":"north","东侧":"east","西侧":"west"}
    note=GRADES[result.kind][lang]
    if result.kind=="WRONG_OBJECT" and attrs.get("wrong_object")=="相邻另一处设施":
        note+=(" 对象是相邻的另一处设施。"," The other facility is next to the intended one.")[lang]
    date=attrs.get("date","")
    if re.fullmatch(r"\d{4} 年 \d{1,2} 月 \d{1,2} 日",date):
        note+=" "+"-".join(re.findall(r"\d+",date))
    if result.kind=="LOCATED" and re.fullmatch(r"-?\d+(?:\.\d+)?,\s*-?\d+(?:\.\d+)?",attrs.get("coordinates","")):
        note+=" · "+attrs["coordinates"]
        direction=attrs.get("direction")
        if direction in side:
            note+=" · "+(side[direction] if lang else direction)
    if result.kind=="PARTIAL" and attrs.get("direction") in side:
        span=re.fullmatch(r"(\d+) 到 (\d+) 米",attrs.get("coverage",""))
        blind=re.fullmatch(r"围挡挡住了([东西南北]侧)和其余路段.*",attrs.get("blind_area",""))
        if span and blind:
            a,b=span.groups()
            seen,hidden=attrs["direction"],blind[1]
            note+=" · "+(f"仅看清{seen}约 {a}–{b} 米。围挡遮住{hidden}和其余路段，需补查。",
                         f"Only the {side[seen]} side at about {a}–{b} m was visible. Recheck the {side[hidden]} side and remaining stretches behind barriers.")[lang]
    return note


def history(flow,lang):
    facts=[]
    if not flow:
        return facts
    for step in flow.steps:
        if not step.event.reply:
            continue
        r=step.event.reply.result
        quote=step.event.command.text or ""
        if SECRET.search(quote) or r.kind=="UNKNOWN":
            quote=("未公开未核实文本","Unverified text withheld")[lang]
        facts.append(ReplyFact(visible_at_utc=step.state.visible_at_utc,kind=r.kind,quote=quote,
             explanation=describe(r,lang),withdrawn=step.state.priority_id in flow.steps[-1].state.withdrawn_action_ids))
    return facts


def wording(h,actions,lang,brief,facts,phase,index):
    def tr(text):
        if not lang:
            return text
        if text in TERMS:
            return TERMS[text]
        if "路口东北侧" in text:
            area=text.split("、")[-1].split(" 路口")[0].replace("／"," and ")
            return (("Whether this is the same facility northeast of " if "是否" in text else
                     "Original pin, nearby crossings and the area northeast of ")+area+" junction")
        raise ValueError("UNAPPROVED_WORDING")
    target=tr(h.target)
    east="以东" in h.target
    steps=[]
    for unit in actions:
        phrase=STEPS["east" if unit=="LN" and east else unit][lang]
        if h.state=="DIRECT" and len(actions)==1:
            phrase=tr(h.next_actions[0])+" "+phrase
        if unit=="L0" and any("island" in c.quote.lower() for p in index for c in p.citations):
            phrase+=(" 核对过街安全岛是否仍在。"," Check whether the pedestrian refuge island remains.")[lang]
        if unit=="LN" and "路口东北侧" in h.target:
            phrase+=(" 分开核对原点与东北侧是否为同一设施。"," Check whether the pin and northeast site refer to the same facility.")[lang]
        if unit=="T" and any("脚手架" in line for line in h.next_actions):
            phrase+=(" 标出脚手架遮挡的区域。"," Mark the area blocked by scaffolding.")[lang]
        if unit=="L0" and east:
            phrase+=(" 东侧观察不代表西侧。"," East-side evidence does not cover the west.")[lang]
        steps.append(unit+" · "+phrase)
    checks=[CHECK[lang]]
    if h.visual_evidence:
        checks.append(("图片仅提供线索，到场核实标线或盲区。","Images are clues only. Verify markings or blind spots on site.")[lang])
    if facts:
        checks.append(facts[-1].explanation)
        if facts[-1].kind=="BOUNDED_NEGATIVE":
            checks.append((("仅限标注点以东 30 米内。","Only within 30 m east of the pin.") if east else
                           ("仅限 5 至 30 米环带。","Only the 5–30 m ring was covered."))[lang])
        if any(f.withdrawn for f in facts):
            checks.append(("撤回优先核对上一答复位置的建议，恢复邻近查找 LN。","Withdraw priority for the previously reported location and restore nearby search LN.")[lang])
        if phase=="PRIORITIZED" and facts[-1].kind=="LOCATED":
            target+=(" · 优先复查下列答复中的位置"," · Prioritise the location in the reply below")[lang]
    return TaskHandoff.model_validate(dict(h.model_dump(),state=phase,assignee_role=tr(h.assignee_role),
        target=target,next_actions=steps,unknowns=[tr(x) for x in h.unknowns],completion_checks=checks,
        reopen_when=REOPEN[int(brief)][lang],question=h.question if phase=="ASK" else None,
        reason_codes=[facts[-1].kind] if facts else h.reason_codes))


def rewrite(approved,index,visual,adapter=None):
    # The model never receives a parent packet, session, untrusted note, or stored response.
    body=dict(decision=approved.model_dump(mode="json"),evidence_index=[p.model_dump() for p in index],
              visual_index=[v.model_dump() for v in visual])
    prompt=TEMPLATE.decode().replace("{{handoff_input_json}}",canonical_json(body))
    audit=dict(template="t04-1.0",template_sha=TEMPLATE_SHA,prompt_hash=sha256_json(prompt),
               mode="adapter" if adapter else "offline_template",attempts=int(adapter is not None),
               error=None,field=None)
    try:
        raw=adapter(prompt) if adapter else canonical_json(approved)
        if not isinstance(raw,str):
            raise ValueError("INVALID_OUTPUT")
        data=strict_object(raw)
        if data.keys()!=body["decision"].keys():
            audit["field"]="$"
            raise ValueError("SCHEMA")
        for field,want in body["decision"].items():
            if canonical_json(data[field])!=canonical_json(want):
                audit["field"]=field
                raise ValueError("MUTATION")
        return TaskHandoff.model_validate(data),audit
    except (ValueError,TypeError,RuntimeError,OSError,RecursionError,KeyError) as exc:
        audit["error"]=("TIMEOUT" if isinstance(exc,TimeoutError) else "NO_KEY" if isinstance(exc,KeyError)
                        else "UNAUTHORIZED_CHANGE" if audit["field"] else "INVALID_OUTPUT")
        audit["field"]=audit["field"] or "$"
        return approved,audit


def render(packet,h,flow=None,*,revision=1,confirmed=False,brief=False,adapter=None):
    index,visual=project(packet,h)
    s=packet.review
    phase=h.state
    actions=packet.decision.pending_actions
    asked=s.asked_count
    if flow:
        final=flow.steps[-1].state
        check(final.input_fingerprint==s.input_fingerprint and final.phase in ("PRIORITIZED","WAIT")
              and final.asked_count==1 and not final.question_id,"STALE_FLOW")
        phase,actions,asked=final.phase,final.pending_actions,final.asked_count
    sheets=[]
    for lang in (0,1):
        facts=history(flow,lang)
        task=wording(h,actions,lang,brief,facts,phase,index)
        if not lang:
            task,audit=rewrite(task.model_copy(deep=True),index,visual,adapter)
        images=[v.model_copy(update=dict(summary=TERMS[v.summary])) if lang else v for v in visual]
        sheets.append(FieldSheet(language=("zh","en")[lang],source=s.source_tag,coordinates=s.coordinates,
            input_fingerprint=s.input_fingerprint,objects=s.object_refs,handoff=task,evidence_index=index,
            visual_index=images,drill_history=facts,pending_actions=actions,total_cost=cost(actions),
            asked_count=asked,revision=revision,confirmed=confirmed,status_text=STATUS[phase][lang]))
    return *sheets,audit
