import {useEffect,useRef,useState} from "react";
import {t02Rules} from "../src/types/contracts";
import type {Intake,Result} from "./custom-stream";

type Draft={source:string;zh:string;en:string;scope:string;binding:string;question_id:string};

// This optional read-only pass can only match an existing, pinned local record.
// The browser cannot submit a credential or replace an observer with a checkbox.
export function SiteCheck({result,form,audit}:{result:Result;form:Intake;audit:boolean}){
  const [message,set]=useState("");
  const [draft,show]=useState<Draft|null>(null);
  const [busy,working]=useState(false);
  const controller=useRef<AbortController|null>(null);
  useEffect(()=>()=>controller.current?.abort(),[]);
  const run=result.T04.receipt.run;
  if(form.kind!=="MANUAL"||form.photo||form.allow_model||result.snapshot.external_media||
      result.snapshot.unverified_objects.length||result.gate.reason!=="RESPONDER_CAPABILITY_UNKNOWN")return null;
  async function recheck(){
    if(controller.current)return;
    const current=new AbortController();
    controller.current=current;
    working(true);show(null);set("");
    const timer=setTimeout(()=>current.abort(),6000);
    try{
      const res=await fetch("/api/custom/site-draft",{method:"POST",signal:current.signal,cache:"no-store",
        headers:{"Content-Type":"application/json"},body:JSON.stringify({...form,run})});
      if(!res.ok)throw Error();
      const v=await res.json();
      current.signal.throwIfAborted();
      if(v.run!==run)throw Error();
      if(v.state==="UNCHANGED"){set("未匹配到有效的独立凭据。仍按原核验单到现场查。");return;}
      const template=t02Rules.forms.find(x=>x.sector===v.scope&&x.question_id===v.question_id&&x.question_id!=="q_works");
      if(!template||template.pair[0]!==v.zh||template.pair[1]!==v.en||v.state!=="ASK"||
         v.original!==result.snapshot.input_fingerprint||!/^sha256:[a-f0-9]{64}$/.test(v.binding)||
         !["INDEPENDENT_FIELD_LOG","SYNTHETIC_TEST"].includes(v.source)||v.min_gain!==1||
         v.sent!==false||v.asked_count!==0||v.network_calls!==0||v.offline_calls!==1||
         JSON.stringify(v.actions)!==JSON.stringify(result.rank.actions))throw Error();
      show(v);
    }catch{set("无法核对凭据。请保留原核验单。");}
    finally{clearTimeout(timer);controller.current=null;working(false);}
  }
  return <details className="site-check">
    <summary>另有到场记录，可以补问吗？</summary>
    <p>首轮只看留言。若站点已独立核实报错、观察者、时间和范围，可另拟一句草稿。勾选到场或粘贴原话均不能代替凭据。</p>
    <button disabled={busy} onClick={recheck}>{busy?"核对中…":"核对本站独立凭据"}</button>
    {message&&<p role="status">{message}</p>}
    {draft&&<div role="status" data-question={draft.question_id}>
      <b>{draft.source==="SYNTHETIC_TEST"?"合成凭据演练":"本站记录复核"} · 离线草稿 · 未发送</b>
      <p>{draft.zh}</p>
      <small>仅供志愿者复核。尚无答复，原核验单全部保留。</small>
      {audit&&<><p>{draft.en}</p><code>{draft.binding}</code></>}
    </div>}
  </details>;
}
