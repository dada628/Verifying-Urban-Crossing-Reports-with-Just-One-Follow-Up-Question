import type {StageEvent, ReviewInput} from "../src/types/contracts";
import type {View} from "./read";
import {canonical,digest} from "./digest";

export const stages=["snapshot","T01","T05","gate","rank","T04"] as const;
const keys="actions adapter attempts case_id cutoff_utc draft_fingerprint elapsed_ms evidence_refs fallback fixture_calls input_fingerprint network_calls ranking reason run_id seq source stage status terminal total_cost";
const ids=(v:unknown)=>Array.isArray(v)&&v.length<=64&&new Set(v).size===v.length&&
  v.every(x=>typeof x==="string" && /^[A-Za-z0-9_.-]{1,80}$/.test(x));
const invalid=():never=>{throw Error("MISMATCH");};

function parse(frame:string,run:string,route:string,s:ReviewInput,n:number):StageEvent {
  const [id,type,line,...extra]=frame.split("\n");
  if(extra.length||id!=="id: "+run+":"+n||type!=="event: stage"||!line?.startsWith("data: ")) invalid();
  let x:StageEvent;
  try { x=JSON.parse(line.slice(6)); } catch { return invalid(); }
  const pending=n===1||(n===2&&x?.status==="error");
  if(!x||n>12||Object.keys(x).sort().join(" ")!==keys||x.run_id!==run||x.seq!==n||x.case_id!==route||
    x.stage!==stages[Math.floor((n-1)/2)]||!["started","completed","blocked","skipped","error"].includes(x.status)||
    (x.status==="started")!==(n%2===1)||x.terminal!==(n===12||x.status==="error")||
    x.input_fingerprint!==(pending?null:s.input_fingerprint)||x.source!==(pending?null:s.source_tag)||
    x.cutoff_utc!==(pending?null:s.cutoff_utc)||!Number.isFinite(x.elapsed_ms)||x.elapsed_ms<0||
    !Number.isInteger(x.fixture_calls)||x.fixture_calls<0||x.fixture_calls>(n===4?2:[6,10].includes(n)?1:0)||
    !ids(x.actions)||(x.actions.length? !Number.isInteger(x.total_cost):x.total_cost!==null)||!ids(x.evidence_refs)||!["online","local","offline","missing_key"].includes(x.adapter??"")||
    !Array.isArray(x.attempts)||x.attempts.length!==x.network_calls||x.network_calls>2||
    (x.network_calls>0&&(x.fixture_calls>0||!["local","online"].includes(x.adapter!)))||
    (x.fallback!==null&&!/^[A-Za-z0-9_.-]{1,80}$/.test(x.fallback??""))||
    x.attempts.some((a,i)=>Object.keys(a).sort().join(" ")!=="end_ms outcome remaining_ms repair start_ms task"||
      a.task!==({4:"T01",6:"T05",10:"T02"} as Record<number,string>)[n]||a.repair!==!!i||
      !["RECEIVED","FORMAT_ERROR","MODEL_TIMEOUT","MODEL_FAILURE","MODEL_INVALID_OUTPUT_EXHAUSTED","CASE_SWITCH_CANCELLED"].includes(a.outcome)||
      ![a.start_ms,a.end_ms,a.remaining_ms].every(z=>Number.isInteger(z)&&z>=0)||
      a.end_ms<a.start_ms||a.remaining_ms>(n===6?3000:8000))||typeof x.reason!=="string"||
    !/^[A-Z0-9_]{1,80}$/.test(x.reason)||(x.ranking!==null)!==(n===10&&x.status==="completed")||
    (x.draft_fingerprint!==null)!==(n===12&&x.status==="completed")||
    (n%2===1&&(x.reason!=="START"||x.elapsed_ms!==0||x.actions.length||x.evidence_refs.length))||
    (n<10&&x.actions.length)) invalid();
  if(x.status==="error") throw Error(x.reason);
  return x;
}

export async function stream(base:string,route:string,s:ReviewInput,signal:AbortSignal,
                             update?:(rows:StageEvent[])=>void){
  const run=crypto.randomUUID().replaceAll("-",""), rows:StageEvent[]=[];
  const dataLines:string[]=[];
  if(typeof window!=="undefined")signal.addEventListener("abort",()=>{
    if(rows.length<12) void fetch(base+"/api/cases/"+encodeURIComponent(route)+"/stream-cancel",
      {method:"POST",headers:{"X-Review-Run":run},keepalive:true}).catch(()=>{});
  },{once:true});
  for(let attempt=0;attempt<2;attempt++){
    const headers:Record<string,string>={"X-Review-Run":run,Accept:"text/event-stream"};
    if(attempt)headers["Last-Event-ID"]=run+":"+rows.length;
    const res=await fetch(base+"/api/cases/"+encodeURIComponent(route)+"/stream-assess",
      {headers,cache:"no-store",signal});
    if(!res.ok||!res.body||!res.headers.get("content-type")?.startsWith("text/event-stream")||
       res.headers.get("x-review-run")!==run)throw Error("INTERRUPTED");
    const reader=res.body.getReader(), decoder=new TextDecoder("utf-8",{fatal:true});
    let buf="";
    try {
      while(true){
        const part=await reader.read().catch(()=>null);
        if(!part||part.done) break;
        buf+=decoder.decode(part.value,{stream:true});
        if(buf.length>524288)invalid();
        let end;
        while((end=buf.indexOf("\n\n"))>=0){
          dataLines.push(buf.slice(buf.indexOf("data: ")+6,end));
          rows.push(parse(buf.slice(0,end),run,route,s,rows.length+1));
          buf=buf.slice(end+2);
          if(!signal.aborted) update?.([...rows]);
        }
      }
      signal.throwIfAborted();
      if(rows.length===12){
        if(buf||decoder.decode())invalid();
        return {rows,receipt:await digest(dataLines)};
      }
      if(!rows.length)break;
    } finally { await reader.cancel().catch(()=>{}); }
  }
  throw Error("INTERRUPTED");
}

export function verifyTrace(rows:StageEvent[],v:View){
  const [a,t,i,g,r,h]=rows.filter(e=>e.seq%2===0);
  const same=(x:unknown,y:unknown)=>canonical(x)===canonical(y);
  const allowed=v.t02.gate.reason==="ELIGIBLE";
  const segs=[...new Set(v.extraction.observations.flatMap(o=>o.refs.map(ref=>ref.segment_id)))];
  const actions=v.plan.lines.map(l=>l.action);
  const live=a.adapter==="online"||a.adapter==="local";
  if(rows.some(e=>e.adapter!==a.adapter||(live&&e.fixture_calls!==0))||
    rows.flatMap(e=>e.attempts??[]).filter(a=>a.repair).length>1||
    live!==(v.t02.mode==="live_model")||a.reason!=="FROZEN"||a.status!=="completed"||a.evidence_refs.length||
    t.status!==(v.proof.manual?"blocked":"completed")||t.reason!==(v.proof.manual?"MANUAL_TEXT":"VERBATIM")||
    !same(t.evidence_refs,segs)||(live?t.network_calls||((t.fallback==="MODEL_TIMEOUT"&&v.proof.attempts===0)?0:1):t.fixture_calls)!==v.proof.attempts||
    i.reason!==v.vision.reason||i.status!==({absent:"skipped",verified:"completed",unavailable:"blocked"})[v.vision.status]||
    !same(i.evidence_refs,v.vision.output?.visual_cues.map(c=>c.cue_id)??[])||
    g.reason!==v.t02.gate.reason||g.status!==(allowed?"completed":"blocked")||!same(g.evidence_refs,segs)||
    r.reason!==v.plan.ranking?.reason||r.status!==(allowed?"completed":"skipped")||
    !same(r.ranking,allowed?v.plan.ranking:null)||!same(r.actions,actions)||r.evidence_refs.length||
    r.fixture_calls!==v.t02.fixture_calls||r.network_calls!==v.t02.network_calls||(!allowed&&(r.fixture_calls+r.network_calls)!==0)||
    h.total_cost!==v.plan.total_cost||r.total_cost!==v.plan.total_cost||!same(h.actions,actions)||h.reason!==v.handoff.state||h.status!=="completed"||
    !same(h.evidence_refs,[...v.handoff.evidence,...v.handoff.visual_evidence])||
    h.draft_fingerprint!==v.draft_fingerprint)invalid();
}
