import {useRef, useState, useEffect} from "react";
import type {LockedQuestion, ReplyView, Submission, Span} from "../src/types/contracts";
import type {View} from "./read";

export function canonical(x:unknown):string {
  if (Array.isArray(x)) return "["+x.map(canonical).join(",")+"]";
  if (x && typeof x==="object") return "{"+Object.entries(x).sort(([a],[b])=>a<b?-1:1)
    .map(([k,v])=>JSON.stringify(k)+":"+canonical(v)).join(",")+"}";
  return JSON.stringify(x);
}
export async function digest(value:unknown) {
  const bytes=new TextEncoder().encode(canonical(value));
  return "sha256:"+Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",bytes)))
    .map(b=>b.toString(16).padStart(2,"0")).join("");
}

async function verified(response:ReplyView, form:Submission) {
  const {envelope:e,result:r}=response;
  const timeout=form.event==="timeout", seg=e.segments[0];
  return canonical(e.lock)===canonical(form.lock) && e.note_id===form.lock.note_id &&
    e.question_id===form.lock.question.question_id && e.source==="INTERACTIVE_DRILL_REPLY" &&
    e.source_ref===form.lock.lock_id && e.event===form.event && r.network_calls===0 &&
    !r.in_denominator && r.input_hash===await digest(e) && response.digest===await digest(r) &&
    (timeout ? e.segments.length===0 && e.as_of===e.lock.timeout_at && r.kind==="NO_REPLY" &&
      r.candidate===null && r.fixture_calls===0 && r.mode==="program" && r.exclusion==="NO_REPLY" :
      e.segments.length===1 && seg.text===form.text && e.lock.locked_at<seg.occurred_at_utc &&
      seg.occurred_at_utc<=seg.visible_at_utc && seg.visible_at_utc===e.as_of && e.as_of<e.lock.timeout_at &&
      r.mode==="offline_replay" && r.fixture_calls===1 && r.kind!=="NO_REPLY" &&
      r.exclusion==="DRILL_EXCLUDED" && r.spans.every(s=>s.segment_id===seg.segment_id &&
        s.visible_at_utc===seg.visible_at_utc && s.start>=0 && s.end>s.start &&
        [...seg.text].slice(s.start,s.end).join("")===s.quote));
}

const names:Record<string,string>={
  LOCATED:"同一设施已定位",BOUNDED_NEGATIVE:"完整覆盖后未见",PARTIAL:"仅部分可见",
  WEAK_NEGATIVE:"未见，范围不足",WRONG_OBJECT:"目标不符",CONFLICT:"证据冲突",
  DATE_ONLY:"仅有日期",UNKNOWN:"仍需人工复核",NO_REPLY:"模拟超时未回"
};
const fields:Record<string,string>={date:"日期",direction:"方位",coordinates:"坐标",offset:"偏移",site:"地点",junction:"路口",
  identity:"对象",visibility:"视线",coverage:"查找范围",extent:"覆盖程度",east:"方向",gap:"缺口",
  blind_area:"盲区描述",obstruction:"遮挡",negative:"未见",positive:"位置描述",uncertainty:"不确定",
  wrong_object:"对象不符",conflict:"冲突",position:"定位",manual_review:"人工核验"};

function Result({data,view}:{data:ReplyView;view:View}) {
  const [focus,setFocus]=useState<Span|null>(null);
  const {result:r,envelope:e}=data;
  const seg=e.segments[0], chars=[...(seg?.text??"")];
  const branch=view.plan.ranking?.scores.find(s=>s.question_id===e.question_id)?.branch_matrix
    .find(b=>b.branch_id===r.kind);
  return <section className="reply-result" data-kind={r.kind} aria-live="polite">
    <strong>{names[r.kind]}</strong> <code>{r.kind}</code>
    <p>候选 {r.candidate?.kind??"无"} · {r.reason}</p>
    <p>语义回应 {r.semantic_matches_question?"是":"否"} · 正式实答排除</p>
    <small>{e.source} · {r.exclusion}</small>
    {seg && <>
      <blockquote id="reply-source" tabIndex={-1}>{focus?
        <>{chars.slice(0,focus.start).join("")}<mark>{focus.quote}</mark>{chars.slice(focus.end).join("")}</>:seg.text}
      </blockquote>
      <small>演练可见时间 {seg.visible_at_utc}</small>
      <div className="reply-spans">{r.spans.map((s,i)=>
        <a key={i} href="#reply-source" onClick={()=>setFocus(s)}>{fields[s.attribute]??s.attribute} · {s.quote}</a>)}</div>
      {r.prior_conflict_refs.flatMap(o=>o.refs.map(ref=>
        <a key={o.id+ref.segment_id} href={"#ref-"+ref.segment_id}>前序证据 · {ref.quote}</a>))}
      {!!r.unknowns.length && <p>未核实　{r.unknowns.map(k=>fields[k]??k).join("、")}</p>}
    </>}
    <p className="forecast">{branch?"假设该分支成立，剩余 "+branch.remaining_actions.join(" / ")+"，成本 "+branch.remaining_cost:"未命中可解分支，交人工核验"}。当前仍待核 {view.plan.total_cost} 项。</p>
  </section>;
}

export default function ReplyPanel({view,route}:{view:View;route:string}) {
  const q=view.handoff.question!;
  const [en,setEn]=useState(false);
  const [lock,setLock]=useState<LockedQuestion|null>(null);
  const [text,setText]=useState("");
  const [data,setData]=useState<ReplyView|null>(null);
  const [error,setError]=useState("");
  const [busy,setBusy]=useState(false);
  const controller=useRef<AbortController|null>(null);
  useEffect(()=>()=>controller.current?.abort(),[]);
  async function submit(event:"open"|"timeout"|"reply") {
    const ctl=new AbortController();
    controller.current?.abort(); controller.current=ctl;
    setBusy(true); setError(""); setData(null);
    const scope={input_fingerprint:view.snapshot.input_fingerprint,draft_fingerprint:view.draft_fingerprint};
    const form=event!=="open" && lock?{lock,event,text:event==="timeout"?null:text}:null;
    const timer=setTimeout(()=>ctl.abort(),9000);
    try {
      const res=await fetch("/api/cases/"+encodeURIComponent(route)+(form?"/reply":"/reply-lock"),
        {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(form??scope),signal:ctl.signal});
      if(!res.ok) throw Error();
      if(!form) {
        const l:LockedQuestion=await res.json();
        if(l.source!=="INTERACTIVE_DRILL_REPLY" || l.source_tag!==view.snapshot.source_tag ||
          l.question_hash!==await digest(q) || canonical(l.question)!==canonical(q) || l.sent || l.asked_count!==0 ||
          l.input_fingerprint!==scope.input_fingerprint || l.draft_fingerprint!==scope.draft_fingerprint ||
          l.note_id!==view.snapshot.note_id || l.cutoff_utc!==view.snapshot.cutoff_utc ||
          l.sector!==view.t02.gate.sector || l.radius_m!==view.t02.gate.radius_m) throw Error();
        if(!ctl.signal.aborted) setLock(l);
      } else {
        const reply:ReplyView=await res.json();
        if(!await verified(reply,form)) throw Error();
        if(!ctl.signal.aborted) setData(reply);
      }
    } catch {
      setError("演练上下文或结果无法核实，已保留原始草稿。");
      setLock(null);
    } finally {clearTimeout(timer); setBusy(false);}
  }
  return <div className="question">
    <strong>唯一补问草稿 · 未发送</strong>
    <div hidden={en}><p>{q.zh}</p>{q.input_hints_zh.map(t=><p className="hint" key={t}>{t}</p>)}</div>
    <details onToggle={e=>setEn(e.currentTarget.open)}><summary>{en?"切换中文":"English · 英文问句与填答提示"}</summary>
      <p lang="en">{q.en}</p>{q.input_hints_en.map(t=><p className="hint" lang="en" key={t}>{t}</p>)}</details>
    <div className="reply-lab">
      {error && <p role="alert">{error}</p>}
      {!lock?<button disabled={busy} onClick={()=>submit("open")}>{error?"重新锁定演练问句":"锁定问句并演练回复"}</button>:
        <div data-lock={lock.lock_id}>
          <b>回复演练</b> · {q.question_id} · 不计入实答
          <p>每次独立试算，使用模拟时间。仅输入演练资料。</p>
          <textarea aria-label="演练回复" disabled={busy} value={text} rows={4} maxLength={1200}
            placeholder="输入观察时间、查找位置和可见范围" onChange={e=>{setText(e.target.value);setData(null);}}/>
          <button disabled={busy || !text.trim()} onClick={()=>submit("reply")}>解析演练答复</button>
          <button className="timeout" disabled={busy} onClick={()=>{setText("");submit("timeout");}}>模拟超时未回</button>
          {data && <Result key={data.result.reply_id} data={data} view={view}/>}
        </div>}
      {busy && <p role="status">正在核对问句与原文…</p>}
    </div>
  </div>;
}
