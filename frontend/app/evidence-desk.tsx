import {useMode, timeLabel, translated} from "./presentation";
import {useEffect,useRef,useState,type MouseEvent,type KeyboardEvent} from "react";
import type {Assessment,WorkflowView} from "../src/types/contracts";
import type {View} from "./read";
import {local,geometry,validPin,type Point} from "./geography";
import {actionRules} from "../src/types/contracts";

export type Seal={later:Assessment|null;stage:string;laterLock?:string};
const events={opened:"首报",closed:"关帖记录",commented:"评论",reopened:"重开",hidden:"隐藏记录",recorded_edit:"地图编辑记录"};
type Jump={anchor:HTMLAnchorElement;key:string;segment:string;visual:boolean;later:boolean};

export function useDesk(view:View){
  const {audit}=useMode();
  const [seal,setSeal]=useState<Seal>({later:null,stage:"首判未锁定"});
  const [flow,setFlow]=useState<WorkflowView|null>(null);
  const [assist,setAssist]=useState(false);
  const [photo,showPhoto]=useState(!!view.vision.output);
  const [jump,setJump]=useState<Jump|null>(null);
  const last=flow?.steps.at(-1);
  const status=last?.state;
  const b=seal.later;
  const snapshot=b?.packet.review??view.snapshot;
  const handoff=b?.draft.handoff??view.handoff;
  const plan=b?.plan??view.plan;
  const actions=status?.pending_actions??plan.lines.map(l=>l.action);
  const scope=(later:boolean)=>{
    const s=later?b!.packet.review:view.snapshot;
    return [s.note_id,s.cutoff_utc,s.input_fingerprint].join("|");
  };
  const validJump=jump&&(!jump.later||b)&&jump.key===scope(jump.later)?jump:null;
  const previous=!!b&&!!validJump&&!validJump.later;
  const showing=previous?view.snapshot:snapshot;
  const observations=!previous&&b?b.packet.extraction.observations:view.extraction.observations;
  const links=previous?view.proof.links:b?.proof.links??view.proof.links;
  const prefix=showing===view.snapshot?"ref-":"later-";
  const selected=validJump?.segment??"";
  let priority:Point|null=null;
  if(status?.phase==="PRIORITIZED"&&status.reason==="LOCATED"){
    const result=last?.event.reply?.result;
    const value=result?.spans.find(x=>x.attribute==="coordinates")?.quote;
    if(value&&last?.event.command.text?.includes(value)&&/^-?\d+(\.\d+)?,\s*-?\d+(\.\d+)?$/.test(value)){
      const [lat,lon]=value.split(",").map(Number);
      const g=geometry(snapshot.coordinates,actionRules);
      if(validPin({lat,lon})&&(view.t02.gate.sector!=="east"||lon>snapshot.coordinates.lon)&&Math.hypot(...local(g,[lat,lon]))<=g.far)priority=[lat,lon];
    }
  }

  useEffect(()=>{
    if(!validJump)return;
    const id=(validJump.visual?"cue-":prefix)+validJump.segment;
    const node=document.getElementById(id);
    if(!node)return;
    node.focus({preventScroll:true});
    node.scrollIntoView({block:"center",behavior:matchMedia("(prefers-reduced-motion: reduce)").matches?"instant":"smooth"});
  },[validJump,prefix]);
  useEffect(()=>{
    const clear=()=>{if(location.hash)history.replaceState(history.state,"",location.pathname+location.search);};
    clear();setJump(null);
    if(b){
      const region=document.querySelector<HTMLElement>(".context");
      region?.focus({preventScroll:true});
      region?.scrollIntoView({block:"start",behavior:"instant"});
    }
    return clear;
  },[b]);

  function visit(e:MouseEvent){
    const a=(e.target as Element).closest<HTMLAnchorElement>("a[href^='#']");
    const match=a?.hash.match(/^#(ref|cue|task-base|task-flow|task-locked|task-later|A|B|later)-(.+)$/);
    if(!match||!a)return;
    e.preventDefault();
    const [,channel,segment]=match;
    const later=["B","task-later","later"].includes(channel);
    if(later&&!b)return;
    const approved=later?b!.draft.handoff:view.handoff;
    const visual=approved.visual_evidence.includes(segment);
    const allowed=(later?b!.packet.review:view.snapshot).allowed_segments.some(s=>s.segment_id===segment);
    if(!(visual||allowed)||channel==="cue"&&!visual)return;
    if(channel==="ref"||channel==="cue")location.replace(a.hash);
    else history.replaceState(history.state,"",a.hash);
    showPhoto(visual);
    setJump({anchor:a,key:scope(later),segment,visual,later});
    return true;
  }
  function back(){
    const a=validJump?.anchor;
    setJump(null);
    history.replaceState(history.state,"",location.pathname+location.search);
    const restore=()=>{if(a?.isConnected){a.focus({preventScroll:true});a.scrollIntoView({block:"nearest"});}};
    // The link is inert until the evidence layer is closed.
    if(audit)restore();else requestAnimationFrame(restore);
  }
  const anchor=validJump?.anchor;
  const backLabel=audit?"返回草稿":anchor?.closest(".transfer-sheet")?"返回核验单":
    anchor?.closest(".reason-sheet")?"返回说明":anchor?.closest(".review-sheet")?"返回首判":
    anchor?.closest(".draft-sheet")?"返回草稿":"返回报错";
  const tabs=useRef<HTMLDivElement>(null);
  function choose(value:boolean){showPhoto(value);setJump(null);}
  function keys(e:KeyboardEvent){
    if(!["ArrowLeft","ArrowRight","Home","End"].includes(e.key))return;
    e.preventDefault();
    const value=e.key==="Home"?false:e.key==="End"?true:!photo;
    choose(value);tabs.current?.querySelectorAll("button")[Number(value)].focus();
  }
  const toolbar=<>
    <div className="evidence-tabs" role="tablist" aria-label="现场依据" ref={tabs} onKeyDown={keys}>
      {(audit?["原文时间线","图像证据"]:["现场原话","现场照片"]).map((title,i)=><button key={i} id={"tab-"+i} role="tab"
        tabIndex={i===Number(photo)?0:-1} aria-controls={"panel-"+i} aria-selected={i===Number(photo)}
        onClick={()=>choose(!!i)}>{title} <small>{i?view.vision.output?.visual_cues.length??0:showing.allowed_segments.length}</small></button>)}
      {validJump&&<button className="go-back" onClick={back}>↩ {backLabel}</button>}
    </div>
    {audit&&!photo&&snapshot.source_tag==="OSM_BENCHMARK"&&<label className="assist">
      <input type="checkbox" checked={assist} onChange={e=>setAssist(e.target.checked)}/>显示中文观察摘要</label>}
    {b&&<p className="view-caption">{audit?(previous?"正在回查 A · 原始截点":"B · 揭晓后可见"):(previous?"当时记录":"后续记录")}　{audit?showing.cutoff_utc:timeLabel(showing.cutoff_utc)}</p>}
  </>;
  const timeline=<div id="panel-0" role="tabpanel" aria-labelledby="tab-0" hidden={photo}>
    <div className="timeline">{showing.allowed_segments.map(seg=>{
      const id=seg.segment_id,rows=links.filter(r=>r.segment_id===id);
      const fresh=b&&!view.snapshot.allowed_segments.some(r=>r.segment_id===id);
      return <section id={prefix+id} key={prefix+id} tabIndex={-1} data-selected={id===selected}
        data-new={fresh||undefined} data-binding={scope(prefix==="later-")}>
        <div className="event"><strong>{events[seg.event]}</strong>
          <time dateTime={seg.visible_at_utc}>{!audit?timeLabel(seg.visible_at_utc):seg.visible_at_utc.replace("T"," ").replace("Z"," UTC")}</time>
          {audit&&<code>{id}</code>}{fresh&&<small>新增</small>}</div>
        {!audit&&translated(seg.text)&&<p className="translation">{translated(seg.text)}</p>}
        {!audit&&fresh&&seg.text&&!translated(seg.text)&&observations.filter(o=>o.refs.some(r=>r.segment_id===id)).map(o=>
          <p key={o.id} className="translation">{o.summary}</p>)}
        <blockquote lang={translated(seg.text)?"en":snapshot.source_tag==="DOMAIN_EXTENSION_DEMO"?"zh-CN":"en"}>{seg.text}</blockquote>
        {audit&&assist&&seg.text&&observations.filter(o=>o.refs.some(r=>r.segment_id===id)).map(o=>
          <p className="gloss" key={o.id}>辅助摘要 · {o.summary}</p>)}
        {!seg.text&&<small>无正文 · 仅时间线事件</small>}
        {audit&&rows.length>0&&<div className="observation">{rows.map((r,i)=>
          <span key={i}>{r.observation_id}{selected===id&&<q>{r.quote}</q>}</span>)}</div>}
      </section>;
    })}</div>
  </div>;
  return {seal,setSeal,setFlow,b,status,last,actions,priority,snapshot,handoff,plan,visit,back,selected,photo,showPhoto,toolbar,timeline};
}
