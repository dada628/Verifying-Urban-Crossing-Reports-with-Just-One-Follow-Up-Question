import type {StageEvent, ReviewInput} from "../src/types/contracts";
import type {View} from "./read";
import {canonical,digest} from "./digest";

export const stages=["snapshot","T01","T05","gate","rank","T04"] as const;
const keys="actions case_id cutoff_utc draft_fingerprint elapsed_ms evidence_refs fixture_calls input_fingerprint network_calls ranking reason run_id seq source stage status terminal";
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
    !ids(x.actions)||!ids(x.evidence_refs)||x.network_calls!==0||typeof x.reason!=="string"||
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
  if(a.reason!=="FROZEN"||a.status!=="completed"||a.evidence_refs.length||
    t.status!==(v.proof.manual?"blocked":"completed")||t.reason!==(v.proof.manual?"MANUAL_TEXT":"VERBATIM")||
    !same(t.evidence_refs,segs)||t.fixture_calls!==v.proof.attempts||
    i.reason!==v.vision.reason||i.status!==({absent:"skipped",verified:"completed",unavailable:"blocked"})[v.vision.status]||
    !same(i.evidence_refs,v.vision.output?.visual_cues.map(c=>c.cue_id)??[])||
    g.reason!==v.t02.gate.reason||g.status!==(allowed?"completed":"blocked")||!same(g.evidence_refs,segs)||
    r.reason!==v.plan.ranking?.reason||r.status!==(allowed?"completed":"skipped")||
    !same(r.ranking,allowed?v.plan.ranking:null)||!same(r.actions,actions)||r.evidence_refs.length||
    r.fixture_calls!==v.t02.fixture_calls||(!allowed&&r.fixture_calls!==0)||
    !same(h.actions,actions)||h.reason!==v.handoff.state||h.status!=="completed"||
    !same(h.evidence_refs,[...v.handoff.evidence,...v.handoff.visual_evidence])||
    h.draft_fingerprint!==v.draft_fingerprint)invalid();
}
