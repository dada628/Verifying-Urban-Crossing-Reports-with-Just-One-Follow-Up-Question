import {Sheet as AtlasSheet} from "./atlas-ui";
import {useMode, timeLabel, verdict, taskLabel} from "./presentation";
import {createPortal} from "react-dom";
import Transfer from "./transfer";
import {useEffect,useRef,useState} from "react";
import type {Assessment,AssessmentView,RevealResult} from "../src/types/contracts";
import type {View} from "./read";
import type {Seal} from "./evidence-desk";
import {validPin} from "./geography";
import {canonical,digest} from "./reply-panel";

const eq=(a:unknown,b:unknown)=>canonical(a)===canonical(b);
const labels:Record<string,string>={timeline:"可见事件",evidence:"草稿证据",observations:"支持观察",target:"核验范围",
  risks:"遮挡风险",unknowns:"未确认项",tasks:"执行要求",decision:"判定依据"};
const eventLabels:Record<string,string>={opened:"首报",closed:"关闭",commented:"评论",reopened:"重开"};
const clock=(s:string)=>s.replace("T"," ").replace("Z"," UTC");

async function valid(a:Assessment){
  const {packet:p,proof,plan,draft}=a,s=p.review,h=draft.handoff;
  const {source_tag,input_fingerprint,...fields}=s;
  return validPin(s.coordinates) && !s.allowed_segments.some(seg=>seg.visible_at_utc>s.cutoff_utc) &&
    p.decision.input_fingerprint===input_fingerprint && plan.input_fingerprint===input_fingerprint &&
    s.note_id===p.decision.note_id && s.cutoff_utc===p.decision.cutoff_utc && await digest(source_tag==="OSM_BENCHMARK"?fields:{...fields,source_tag})===input_fingerprint &&
    a.draft_fingerprint===await digest(draft) && s.note_id===h.note_id && s.cutoff_utc===h.cutoff_utc &&
    p.decision.state===h.state && plan.state===h.state && eq(h.evidence,p.handoff.evidence) &&
    eq(proof.support_refs,p.decision.support_refs) && eq(proof.pending_actions,p.decision.pending_actions) &&
    eq(plan.lines.map(l=>l.action),proof.pending_actions) && plan.total_cost===plan.lines.reduce((x,l)=>x+l.cost,0) &&
    eq(h.evidence,[...new Set(proof.links.map(l=>l.segment_id))]) && proof.links.every(l=>s.allowed_segments.some(
      seg=>seg.segment_id===l.segment_id && seg.visible_at_utc===l.visible_at_utc && seg.text.includes(l.quote) && !!l.quote));
}

function Sheet({a,tag}:{a:Assessment;tag:string}){
  const {audit}=useMode();
  const h=a.draft.handoff;
  return <div className="sheet">
    <div className="seal-line"><b>{audit?tag+" · "+h.state:(tag==="A"?"当时判断":"后续判断")+" · "+verdict[h.state]}</b><small>{a.plan.total_cost} 项待核</small></div>
    <time>{audit?clock(h.cutoff_utc):timeLabel(h.cutoff_utc)}</time><h3>{h.target}</h3>
    <ol>{h.next_actions.map(x=><li key={x}>{x}</li>)}</ol>
    <p><b>未确认</b>　{h.unknowns.join("、")}</p>
    {a.draft.reviewer_note && <p className="note">人工备注　{a.draft.reviewer_note}</p>}
    <div className="jump">{a.proof.links.map(l=><a key={l.segment_id} href={"#"+tag+"-"+l.segment_id}>
      {audit?l.observation_id+" → "+l.segment_id:"第 "+(a.packet.review.allowed_segments.findIndex(x=>x.segment_id===l.segment_id)+1)+" 条原话"}</a>)}</div>
    <details><summary>{audit?"查看完整任务与指纹":"查看完整任务"}</summary><p>{audit?h.assignee_role:h.assignee_role.replace("OSM 编辑者","地图编辑者")} · {h.completion_checks.join("、")}</p>
      <p>{h.reopen_when}</p>{audit&&<><code>{a.packet.review.input_fingerprint}</code><code>{a.draft_fingerprint}</code></>}</details>
  </div>;
}

function Sources({a,tag,known}:{a:Assessment;tag:string;known:number}){
  const {audit}=useMode();
  return <div className="dis-sources">{a.packet.review.allowed_segments.map((s,i)=>
    <div key={s.segment_id} id={tag+"-"+s.segment_id} tabIndex={-1}>
      <b>{audit?tag+" · "+s.segment_id:"第 "+(i+1)+" 条"}　{eventLabels[s.event]} {i>=known?" · 新增":""}</b> <time>{audit?clock(s.visible_at_utc):timeLabel(s.visible_at_utc)}</time>
      <p>{s.text||"无正文，仅作状态记录"}</p>
    </div>)}</div>;
}

function Comparison({result,only,setOnly}:{result:RevealResult;only:boolean;setOnly:(v:boolean)=>void}){
  const {audit}=useMode();
  const {original:a,later:b,diff:d}=result;

  const n=a.packet.review.allowed_segments.length;
  return <div className="comparison">
    <div className="seal-line"><h2>{only?"只读回看首判":audit?"历史对照 · A → B":"当时判断与后续记录"}</h2>
      <button className="subtle" onClick={()=>setOnly(!only)}>{only?"返回对照":"只看原判"}</button></div>
    {!only && <div className="ledger"><strong>{d.before_cost} → {d.after_cost}</strong>
      <span>{audit?"成本变化 "+d.cost_delta:"项待核"}　保留 {d.retained_actions.map(k=>audit?k:taskLabel[k]).join(" · ")}</span></div>}
    <div className="sheets"><Sheet a={a} tag="A"/>{!only&&<Sheet a={b} tag="B"/>}</div>
    {audit&&!only && <details className="delta" open><summary>逐项变化与原文依据</summary>
      {d.changes.map(x=><div key={x.field} data-change={x.field==="target"?"extend":"add"}><b>{x.field==="target"?"扩展":"新增对照"} · {labels[x.field]}</b>
        <div className="sheets"><p>{x.before.join(" · ")||"无"}</p><p>{x.after.join(" · ")||"无"}</p></div>
        <small>{x.reason}</small> {x.refs.map(i=><a key={i} href={"#B-"+i}>{i}</a>)}</div>)}
    </details>}
    {audit&&!only&&<Transfer route={String(result.receipt.note_id)} context={{scope:"later",lock_id:result.receipt.lock_id}}
      fingerprint={b.packet.review.input_fingerprint}/>}
    <h3>原文时间线</h3>
    <div className="sheets"><Sources a={a} tag="A" known={n}/>{!only&&<Sources a={b} tag="B" known={n}/>}</div>
  </div>;
}

export default function Disclosure({view,update,slot}:{slot:HTMLDivElement|null;view:View;update:(s:Seal)=>void}){
  const {audit}=useMode();
  const [reviewing,review]=useState(false);
  const [only,setOnly]=useState(false);
  const [session,setSession]=useState<AssessmentView|null>(null);
  const [note,setNote]=useState("");
  const [result,setResult]=useState<RevealResult|null>(null);
  const [error,setError]=useState("");
  const [busy,setBusy]=useState(false);
  const pending=useRef<AbortController|null>(null);
  const button=useRef<HTMLButtonElement>(null);
  const restore=useRef(false);
  useEffect(()=>{
    if(!busy&&restore.current){
      if(!result&&document.activeElement===document.body)button.current?.focus({preventScroll:true});
      restore.current=false;
    }
  },[busy,result]);
  const a=session?.current,r=session?.receipt,dirty=!!a && note!==a.draft.reviewer_note;
  useEffect(()=>{
    update({later:only?null:result?.later??null,
      laterLock:!only&&!dirty&&result?result.receipt.lock_id:undefined,
      stage:dirty?"修改待保存":result&&!only?"历史已揭晓":r?"首判已锁定":a?"等待锁定":"首判未锁定"});
  },[dirty,result,only,r,a,update]);
  const gap=result?Math.floor((Date.parse(result.later.packet.review.cutoff_utc)-Date.parse(view.snapshot.cutoff_utc))/60000):0;
  const path="/api/cases/"+view.snapshot.note_id+"/";
  useEffect(()=>()=>pending.current?.abort(),[]);
  async function send(action:"read"|"assess"|"lock"|"reveal",quick=false){
    if(pending.current)return;
    const ctl=new AbortController();pending.current=ctl;
    restore.current=!!document.activeElement?.closest(".seal-actions");
    setBusy(true);setError("");setResult(null);
    const timer=setTimeout(()=>ctl.abort(),12000);
    try {
      let current=a;
      // Only a fresh, unannotated assessment can be locked in the same interaction.
      for(let step=0;step<2;step++){
        const base={event_id:crypto.randomUUID(),input_fingerprint:view.snapshot.input_fingerprint,expected_revision:current?.revision};
        const body=action==="read"?{}:action==="assess"?{...base,reviewer_note:note}:
          {...base,draft:current?.draft,receipt:action==="reveal"?r:undefined};
        const res=await fetch(path+(action==="read"?"assess":action),{method:"POST",cache:"no-store",
          headers:{"Content-Type":"application/json"},body:JSON.stringify(body),signal:ctl.signal});
        if(!res.ok)throw Error(String(res.status));
        if(action==="reveal"){
          const data:RevealResult=await res.json();
          const {digest:hash,...rest}=data;
          const {original,later,diff}=data,first=original.packet.review,second=later.packet.review;
          if(!eq(data.receipt,r)||!eq(original,a)||hash!==await digest(rest)||!await valid(later)||
            !eq(first.coordinates,second.coordinates)||first.source_tag!==second.source_tag||first.note_id!==second.note_id||first.cutoff_utc>=second.cutoff_utc||
            !eq(second.allowed_segments.slice(0,first.allowed_segments.length),first.allowed_segments)||
            diff.before_cost!==original.plan.total_cost||diff.after_cost!==later.plan.total_cost||
            diff.cost_delta!==diff.after_cost-diff.before_cost||!eq(diff.drafts,[original.draft_fingerprint,later.draft_fingerprint])||
            !eq(diff.inputs,[first.input_fingerprint,second.input_fingerprint]))throw Error();
          if(!ctl.signal.aborted){setOnly(false);setResult(data);}
        }else{
          const v:AssessmentView=await res.json(),cur=v.current,lock=v.receipt;
          if(!eq(cur.packet.review,view.snapshot)||!eq(cur.draft.handoff,view.handoff)||!await valid(cur)||
             v.digest!==await digest([cur,lock])||(action==="lock"&&(!lock||!eq(current,cur)))||
             (action==="assess"&&(lock||cur.draft.reviewer_note!==note||cur.revision!==a!.revision+1))||
             (lock&&(lock.record_hash!==await digest(cur)||lock.draft_fingerprint!==cur.draft_fingerprint||
               lock.input_fingerprint!==view.snapshot.input_fingerprint||lock.revision!==cur.revision||
               lock.rule_version!==cur.rule_version||lock.prompt_version!==cur.prompt_version)))throw Error();
          ctl.signal.throwIfAborted();
          setSession(v);setNote(cur.draft.reviewer_note);
          if(quick&&action==="read"&&!lock&&!cur.draft.reviewer_note){
            current=cur;action="lock";continue;
          }
        }
        break;
      }
    }catch(err){
      setSession(null);
      setError(err instanceof Error&&err.message==="403"?"本次请求未获授权，请重新读取首判并检查锁判版本。":
        "未能核对服务端记录，请重新读取。已保存的版本仍可复查。");
    }finally{clearTimeout(timer);pending.current=null;setBusy(false);}
  }
  const record=<>
    <div className="seal-line"><h2>{audit?"首判与历史对照":"先记录判断，再看后续"}</h2><small>{a?"版本 "+a.revision:"独立审阅"}{audit?" · 本地审计":" · 仅保存在本地"}</small></div>
    {!a&&<p>先审阅当时的判断。锁定后才可读取后续记录。</p>}
    {a&&<><p><b>{dirty?"有未保存的修改":r?"首判已锁定":"等待锁定"}</b>　{a.draft.handoff.target}</p>
      <label>人工交接备注　<small>仅此栏可改，保存修改后需重新锁定</small>
      <textarea value={note} disabled={busy} maxLength={400} rows={2} onChange={e=>{setNote(e.target.value);setResult(null);}}/></label>
      {r&&!dirty&&audit&&<div className="receipt"><b>锁判回执</b>　{r.rule_version} · {r.prompt_version}
        <code>{r.lock_id}</code><code>输入　{r.input_fingerprint}</code><code>完整草稿　{r.draft_fingerprint}</code></div>}</>}
    {error&&<p role="alert">{error}</p>}
    <div className="seal-actions">
      {!a&&<button ref={button} onClick={()=>send("read")} disabled={busy}>{error?"重新读取首判":"审阅首判"}</button>}
      {a&&<><button ref={button} disabled={busy} onClick={()=>send(dirty?"assess":r?"reveal":"lock")}>
        {dirty?"保存新版本":r?"揭晓历史":"锁定首判"}</button>
        <button disabled={busy} className="subtle" onClick={()=>send("read")}>读取已保存版本</button></>}
      {busy&&<span role="status">正在核对记录…</span>}
    </div>
    {r&&!dirty&&!busy&&<Transfer key={r.lock_id} route={String(r.note_id)}
      context={{scope:"locked",lock_id:r.lock_id}} fingerprint={r.input_fingerprint}/>}
    {result&&<Comparison result={result} only={only} setOnly={setOnly}/>}
  </>;
  return <section id="review-lock" tabIndex={-1} className="disclosure" aria-busy={busy}>
    {!audit&&slot&&createPortal(<section className="capsule" aria-label="时间胶囊" onClick={e=>{
      if((e.target as Element).closest("a[href='#review-lock']")){e.preventDefault();review(true)}
    }}>
      <b>时间胶囊 · {result&&!only?"已揭晓":r&&!dirty?"第 2 步":"第 1 步"}</b>
      <p>{result&&!only?timeLabel(result.later.packet.review.cutoff_utc):timeLabel(view.snapshot.cutoff_utc)} · {r&&!dirty?"首判已锁定":"先保存当时能做的判断"}</p>
      {result&&!only?<a href="#review-lock">相隔 {Math.floor(gap/60)} 小时 {gap%60} 分钟 · 查看原话与首判对照 ↗</a>:
        <button disabled={busy} onClick={e=>{if(e.detail<2)void send(!a?"read":dirty?"assess":r?"reveal":"lock",true)}}>
          {busy?"正在核对…":dirty?"保存修改":r?"揭晓后续记录":"锁定 "+view.snapshot.cutoff_utc.slice(11,16)+" 的判断"}</button>}
      {!r&&a&&note&&<p>请先核对已保存的备注</p>}
      {error&&<p>{error}</p>}
      {!result&&<a href="#review-lock">审阅首判与备注 ↗</a>}
    </section>,slot)}
    {audit?record:reviewing&&<AtlasSheet title="首判与历史对照" close={()=>review(false)} kind="review-sheet">
      <div className="review-body">{record}</div>
    </AtlasSheet>}
  </section>;
}
