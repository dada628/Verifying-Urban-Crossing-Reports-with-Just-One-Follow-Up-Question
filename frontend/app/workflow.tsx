import {useMode, timeLabel, taskLabel} from "./presentation";
import {Glyph,ReplyArt} from "./atlas-ui";
import {createPortal} from "react-dom";
import Transfer from "./transfer";
import {useEffect,useRef,useState} from "react";
import type {Language} from "./reply-panel";
import type {SampleSet,Command,LockedQuestion,WorkflowView} from "../src/types/contracts";
import type {View} from "./read";
import {canonical,digest} from "./reply-panel";

const equal=(a:unknown,b:unknown)=>canonical(a)===canonical(b);
const titles={LOCK:"问句已锁定",SIMULATE_SEND:"模拟发问",ANSWER:"收到答复",TIMEOUT:"模拟超时",SUPPLEMENT:"追加证据"};
const phases={LOCKED:"等待模拟发问",AWAITING_REPLY:"等待答复",PRIORITIZED:"优先核验",WAIT:"退回人工核验",SELECTED:"问句已选"};
const offset={LOCK:0,SIMULATE_SEND:1,ANSWER:60,SUPPLEMENT:120,TIMEOUT:86400};
const clock=(lock:LockedQuestion,action:Command["action"])=>
  new Date(Date.parse(lock.locked_at)+1000*offset[action]).toISOString().replace(".000Z","Z");

async function valid(w:WorkflowView,view:View,id:string,posted?:Command) {
  let prev=w.initial;
  if (!w.steps.length || w.steps.length>4 || await digest(w.steps)!==w.digest ||
      prev.version!==0 || prev.phase!=="SELECTED" || prev.workflow_id!==id ||
      prev.input_fingerprint!==view.snapshot.input_fingerprint || prev.asked_count!==0 ||
      !equal(prev.matrix,view.plan.ranking?.scores.find(s=>s.question_id===prev.question_id)?.branch_matrix) ||
      (posted && !equal(posted,w.steps[w.steps.length-1].event.command))) return false;
  for (const step of w.steps) {
    const {event:e,state:s}=step,c=e.command,lock=c.lock,r=e.reply?.result;
    const version=prev.version+1, paid=version>1;
    const strong=!!r && ["LOCATED","BOUNDED_NEGATIVE"].includes(r.kind);
    const left=strong?["L0","T","R"]:["L0","LN","T","R"];
    if (c.workflow_id!==id || lock.lock_id!==id || s.workflow_id!==id || lock.source!=="INTERACTIVE_DRILL_REPLY" ||
        lock.input_fingerprint!==view.snapshot.input_fingerprint || s.input_fingerprint!==lock.input_fingerprint ||
        !equal(lock.question,view.handoff.question) || !equal(c.object_refs,view.snapshot.object_refs) ||
        s.note_id!==view.snapshot.note_id || lock.note_id!==s.note_id || lock.draft_fingerprint!==view.draft_fingerprint ||
        s.lock_hash!==await digest(lock) || prev.lock_hash!==s.lock_hash ||
        e.version!==version || s.version!==version || c.expected_version!==prev.version ||
        ![[],["LOCK"],["SIMULATE_SEND"],["ANSWER","TIMEOUT"],["SUPPLEMENT"]][version].includes(c.action) ||
        c.visible_at_utc!==clock(lock,c.action) || c.occurred_at_utc!==c.visible_at_utc ||
        s.visible_at_utc!==c.visible_at_utc || s.asked_count!==Number(paid) ||
        s.question_id!==(paid?null:lock.question.question_id) || s.total_cost!==left.length ||
        !equal(s.pending_actions,left) || !equal(s.discharged_actions,strong?["LN"]:[]) ||
        !equal(s.history,[...prev.history,c.event_id]) || !equal(s.matrix,prev.matrix) ||
        step.before_hash!==await digest(prev) || step.state_hash!==await digest(s) ||
        step.before_cost!==prev.total_cost || step.gain!==step.before_cost-s.total_cost ||
        step.draft_hash!==await digest(step.draft) || !!r!==(version>=3) ||
        s.phase!==(version===1?"LOCKED":version===2?"AWAITING_REPLY":strong?"PRIORITIZED":"WAIT") ||
        s.priority_id!==(strong?"priority-"+r?.reply_id:null) ||
        !equal(step.discharged_action_ids,strong?["LN"]:[]) ||
        !equal(step.restored_action_ids,version===4?["LN"]:[]) ||
        !equal(s.withdrawn_action_ids,version===4?[prev.priority_id]:[])) return false;
    if(e.reply && r) {
      const a=e.reply.envelope;
      if (!equal(a.lock,lock) || r.input_hash!==await digest(a) || e.reply.digest!==await digest(r) ||
          r.in_denominator || r.network_calls || a.as_of!==c.visible_at_utc || r.kind!==s.reason ||
          (a.segments[0]?.text??null)!==c.text || a.source!==lock.source ||
          !equal(s.reply_ids,[...prev.reply_ids,r.reply_id])) return false;
    }
    const wd=step.withdrawal;
    if(version===4 ? !wd || !prev.priority_id || strong || wd.priority_id!==prev.priority_id ||
       wd.reason!==r?.kind || wd.new_reply_id!==r?.reply_id || wd.old_reply_id!==prev.reply_ids[0] : !!wd) return false;
    prev=s;
  }
  return true;
}

function Choices({url,fingerprint,id,fill,disabled}:{url:string;fingerprint:string;id:string;fill:(text:string)=>void;disabled:boolean}){
  const {audit}=useMode();
  const [sample,set]=useState<SampleSet|null>(null);
  const [error,fail]=useState(false);
  useEffect(()=>{
    const ctrl=new AbortController();
    fetch(url+"/"+encodeURIComponent(id)+"/samples",{cache:"no-store",signal:ctrl.signal})
      .then(r=>r.json()).then((data:SampleSet)=>{
        if(data.workflow_id!==id||data.input_fingerprint!==fingerprint||![5,6].includes(data.texts?.length)||
          !data.texts.every(t=>typeof t==="string"&&t.length<=1200))throw Error();
        if(!ctrl.signal.aborted)set(data);
      }).catch(()=>{if(!ctrl.signal.aborted)fail(true);});
    return ()=>ctrl.abort();
  },[url,id,fingerprint]);
  const labels=["准确定位","完整覆盖未见",sample?.texts.length===6?"围挡部分观察":"脚手架遮挡","错对象","与首报冲突","脚手架遮挡"];
  return <div>{sample?<><small>{audit?sample.source:"模拟回答"} · 仅填入，可改写后提交</small>
    <div className="choices">{sample.texts.map((t,i)=>
      <button key={i} disabled={disabled} onClick={()=>fill(t)}>{labels[i]}</button>)}</div></>:
    <small>{error?"样例暂不可用，仍可手动输入":"读取演练样例…"}</small>}</div>;
}

export default function Workflow({view,route,onFlow,language,slot}:{slot:HTMLDivElement|null;language:Language;view:View;route:string;onFlow:(v:WorkflowView|null)=>void}) {
  const {audit}=useMode();
  const root="/api/cases/"+encodeURIComponent(route);
  const storage="r14-"+view.snapshot.input_fingerprint;
  const [flow,setFlow]=useState<WorkflowView|null>(null);
  useEffect(()=>onFlow(flow),[flow,onFlow]);
  const [saved,setSaved]=useState("");
  const [text,setText]=useState("");
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [hint,stage]=useState("");
  const ctl=useRef<AbortController|null>(null);
  const latest=flow?.steps[flow.steps.length-1], s=latest?.state;
  useEffect(()=>{setSaved(sessionStorage.getItem(storage)??"");return ()=>ctl.current?.abort();},[storage]);
  async function submit(action:Command["action"]|"READ"|"RETRY",scene?:"locate"|"blocked"|"reverse"|"custom"|"correct") {
    if (ctl.current) return;
    const controller=new AbortController();
    ctl.current=controller; setBusy(true); setError("");
    const timer=setTimeout(()=>controller.abort(),12000);
    async function call(path:string,body?:unknown) {
      const res=await fetch(root+path,{method:body?"POST":"GET",signal:controller.signal,cache:"no-store",
        headers:{"Content-Type":"application/json"},body:body?JSON.stringify(body):undefined});
      controller.signal.throwIfAborted();
      if(!res.ok) throw Error((await res.json()).detail);
      return res.json();
    }
    try {
      let id=saved, current=flow;
      const post=async(kind:Command["action"],answer?:string)=>{
        const lock:LockedQuestion=kind==="LOCK"?await call("/reply-lock",{
          input_fingerprint:view.snapshot.input_fingerprint,draft_fingerprint:view.draft_fingerprint}):current!.steps[0].event.command.lock;
        controller.signal.throwIfAborted();
        if(!equal(lock.question,view.handoff.question) || lock.input_fingerprint!==view.snapshot.input_fingerprint ||
           lock.source!=="INTERACTIVE_DRILL_REPLY" || lock.sent || lock.asked_count) throw Error();
        id=lock.lock_id;
        const time=clock(lock,kind);
        const req:Command={lock,workflow_id:id,event_id:crypto.randomUUID(),expected_version:kind==="LOCK"?0:current!.steps.length,
          occurred_at_utc:time,visible_at_utc:time,object_refs:view.snapshot.object_refs,action:kind,
          text:kind==="ANSWER"||kind==="SUPPLEMENT"?answer??text:null};
        if(kind==="LOCK"){sessionStorage.setItem(storage,id);setSaved(id);}
        const next:WorkflowView=await call("/workflow",req);
        if(!await valid(next,view,id,req)|| (kind!=="LOCK"&&!equal(current!.steps,next.steps.slice(0,-1))))throw Error();
        controller.signal.throwIfAborted();
        current=next;setFlow(next);
        return next.steps[next.steps.length-1].state;
      };
      const samples=async()=>{
        const sample:SampleSet=await call("/workflow/"+encodeURIComponent(id)+"/samples");
        controller.signal.throwIfAborted();
        if(sample.workflow_id!==id||sample.input_fingerprint!==view.snapshot.input_fingerprint||
          ![5,6].includes(sample.texts.length)||!sample.texts.every(t=>typeof t==="string"&&!!t.trim()&&t.length<=1200))throw Error();
        return sample.texts;
      };
      if(scene==="correct"){
        if(action!=="SUPPLEMENT"||s?.phase!=="PRIORITIZED"||!flow||id!==flow.steps[0].event.command.workflow_id)throw Error();
        stage("正在核对本次演练的更正");
        await post("SUPPLEMENT",(await samples())[3]);
      }else if(scene){
        stage("正在锁定问句");
        await post("LOCK");
        stage("模拟发问一次");
        await post("SIMULATE_SEND");
        let reply=text, correction="";
        if(scene!=="custom"){
          const texts=await samples();
          reply=scene==="blocked"?texts[2].replace("脚手架","围挡"):texts[0];
          correction=texts[3];
        }
        stage("正在核对答复");
        const answer=await post("ANSWER",reply);
        if(scene==="reverse"&&answer.phase==="PRIORITIZED"){
          stage("已暂缓周边搜寻，即将追加更正");
          // Count the reading time after the changed task list reaches the screen.
          // Network completion precedes the parent view's update and its first paint.
          await new Promise<void>((resolve,reject)=>{
            const signal=controller.signal;
            let timer=0, frame=0;
            const stop=()=>{clearTimeout(timer);cancelAnimationFrame(frame);reject(signal.reason)};
            signal.addEventListener("abort",stop,{once:true});
            const visible=()=>{
              if(signal.aborted)return stop();
              const updated=document.querySelector('.patrol [data-change="paused"]')||
                document.querySelector('.flow[data-phase="PRIORITIZED"] .flow-bill');
              if(!updated){frame=requestAnimationFrame(visible);return;}
              frame=requestAnimationFrame(()=>{
                timer=window.setTimeout(()=>{signal.removeEventListener("abort",stop);resolve()},1300);
              });
            };
            frame=requestAnimationFrame(visible);
          });
          controller.signal.throwIfAborted();
          await post("SUPPLEMENT",correction);
        }
      }else if(action==="RETRY"||action==="READ"){
        const req=action==="RETRY"?latest!.event.command:undefined;
        const next:WorkflowView=await call(req?"/workflow":"/workflow/"+encodeURIComponent(id),req);
        if(!await valid(next,view,id,req))throw Error();
        controller.signal.throwIfAborted();
        setFlow(next);
      }else await post(action);
      setText("");
    }catch(err){
      setFlow(null);
      setError(err instanceof Error && err.message==="VERSION_CONFLICT"?"版本已更新，请读取最新记录。":
        "演练已停止。保留最后核对过的记录，请先读取进度。");
    }finally{clearTimeout(timer);ctl.current=null;setBusy(false);stage("");}
  }
  const supplemental=s?.phase==="PRIORITIZED";
  const history=<>
    <div className="flow-title"><b>{audit?"连续核验演练 · 回复沙箱":"连续演练 · 查看任务变化"}</b><small>本地模拟 · 无外发</small></div>
    {audit&&!s && <p>从上方未发送的问句建立独立时间线。单条试算不会写入此流程。</p>}
    {error && <p role="alert">{error}</p>}
    {flow && latest && s && <>
      <div className="flow-stats"><b>{phases[s.phase]}</b><span>已用 {s.asked_count} / 1 次</span></div>
      <div className="flow-bill"><strong>{s.total_cost}</strong> 项待核
        {s.full_actions.map(a=><span key={a} data-active={s.pending_actions.includes(a)}>{audit?a:taskLabel[a]}</span>)}</div>
      {s.priority_id && <p>优先核验 · {s.reason==="LOCATED"?"按回复点位核查同一设施":"仅在已查范围内记录未见"}，{audit?"暂时核销 LN":"暂缓搜寻周边 30 米"}。</p>}
      {s.phase==="WAIT"&&<div className="guard-result" role="status" data-conflict={["WRONG_OBJECT","CONFLICT"].includes(s.reason)}>
        <b>{s.reason==="WRONG_OBJECT"?"目标不符":s.reason==="CONFLICT"?"证据冲突":"证据不足"}{audit?" · "+s.reason:""}</b>
        <p>{latest.withdrawal?(audit?"撤回旧优先项，恢复 LN":"旧线索作废，已恢复周边排查"):"保留全部核查任务"}。已用一次发问预算，转人工。</p>
        {audit&&<code>withdrawn_action_ids = {JSON.stringify(s.withdrawn_action_ids)}</code>}
      </div>}
      {latest.withdrawal && <div className="restore"><b>{audit?"已撤回优先项 · 恢复 LN":"已撤回旧依据，恢复周边搜寻"}</b>
        <p>{s.reason==="WRONG_OBJECT"?"新证据指向另一处设施。":"新证据不足以维持优先项。"}原答复不再用于缩小范围。</p>
        <a href={"#ev-"+latest.withdrawal.old_reply_id}>查看旧依据</a>
        <a href={"#ev-"+latest.withdrawal.new_reply_id}>查看新依据</a>
      </div>}
      <div className="timeline">{flow.steps.map(t=><div key={t.event.command.event_id}>
        <small>{audit?"v"+t.state.version+" · "+t.state.visible_at_utc.slice(11,19)+" UTC":timeLabel(t.state.visible_at_utc)}</small>
        <b>{titles[t.event.command.action]}　{t.before_cost} → {t.state.total_cost}</b>
        {t.event.reply && <>{audit&&<code>{t.state.reason}</code>}<blockquote id={"ev-"+t.event.reply.result.reply_id} tabIndex={-1}>
          {t.event.command.text??"模拟截止时间内未获答复"}</blockquote></>}
      </div>)}</div>
      {((s.phase==="AWAITING_REPLY"&&(audit||!busy)) || (audit&&supplemental)) && <>
        <p>{supplemental?"同一流程追加反证 · 不再发问":"演练回复 · 不计入实答"}</p>
        <Choices key={s.workflow_id} id={s.workflow_id} url={root+"/workflow"} fingerprint={s.input_fingerprint} fill={setText} disabled={busy}/>
        <textarea aria-label="流程证据" disabled={busy}
        placeholder={supplemental?"输入复核发现的反证，无须再次发问":"粘贴本轮答复，包含日期和地点"} value={text}
        rows={3} maxLength={1200} onChange={e=>setText(e.target.value)}/></>}
      {s.phase==="LOCKED" && <button disabled={busy} onClick={()=>submit("SIMULATE_SEND")}>模拟发问一次</button>}
      {s.phase==="AWAITING_REPLY" && <>
        <button disabled={busy||!text.trim()} onClick={()=>submit("ANSWER")}>接收流程答复</button>
        <button className="quiet" disabled={busy} onClick={()=>submit("TIMEOUT")}>记录模拟超时</button></>}
      {audit&&supplemental && <button disabled={busy||!text.trim()} onClick={()=>submit("SUPPLEMENT")}>追加复核证据</button>}
      <details><summary>演练交接清单{audit?" · v"+s.version:""}</summary>
        {audit&&<>{latest.draft.map((d,i)=><p key={i}>{d}</p>)}
        <small>{s.workflow_id} · {s.rule_version}</small></>}{!audit&&s.pending_actions.map(a=><p key={a}>{taskLabel[a]}</p>)}
        <button className="quiet" disabled={busy} onClick={()=>submit("RETRY")}>重送末次事件</button>
      </details>
    </>}
  </>;
  const done=!!s&&(s.phase==="PRIORITIZED"||s.phase==="WAIT");
  const costs=flow?[flow.initial.total_cost,...flow.steps.filter(step=>["ANSWER","SUPPLEMENT","TIMEOUT"].includes(step.event.command.action)).map(step=>step.state.total_cost)]:[];
  return <div className="flow" aria-busy={busy} data-phase={s?.phase} data-version={s?.version}>
    {slot&&!audit&&createPortal(<section className="try-reply" aria-label="一键演练" aria-busy={busy}>
      {done&&<div className="reply-receipt" aria-live="polite">
        <div><b>目击者回复</b><strong>待核任务 {costs.join(" → ")} 项</strong></div>
        {latest?.event.command.text&&<blockquote>{latest.event.command.text}</blockquote>}
        {!busy&&supplemental&&<button type="button" className="correct-reply" onClick={e=>{if(e.detail<2)void submit("SUPPLEMENT","correct")}}>
          对方更正了路口 <span>追加更正 <Glyph name="next" size={16}/></span>
        </button>}
      </div>}
      <div className="reply-heading"><b>{done?"换一种回复，重新演练":"试选一种目击者回复"}</b>
        <small>仅本地模拟</small></div>
      <div className="scenes" data-done={done}>
        {([["locate","准确定位","找到了，能指出具体位置"],["blocked","围挡遮挡","有遮挡，只看清一部分"],["reverse","先定位后认错","给出位置后，发现看错了路口"]] as const).map(([key,title,detail])=>
          <button key={key} data-scene={key} disabled={busy} onClick={e=>{if(e.detail<2)void submit("LOCK",key)}}>
          <ReplyArt type={key}/><span><b>{title}</b><small>{detail}</small></span><Glyph name="right" size={17}/></button>)}
      </div>
      {(busy||error||s||saved)&&<div className="reply-progress" aria-live="polite"><span>{busy?hint||"核对中…":error||(s?"本次已模拟发问 "+s.asked_count+" 次":"可继续上次演练")}</span>
        {busy?<button onClick={()=>ctl.current?.abort()}>停止</button>:saved&&<>
          {s&&done?<button type="button" onClick={()=>{setFlow(null);setText("");setError("")}}><Glyph name="refresh" size={14}/>回到首报</button>:
          <button onClick={()=>submit("READ")}>读取演练记录</button>}
        </>}</div>}
      {!busy&&<details className="write-reply"><summary><Glyph name="note" size={16}/>自定义回复</summary>
        <textarea rows={2} aria-label="自定义回复" maxLength={1200} placeholder="写下观察日期、位置和看到的情形" value={text} onChange={e=>setText(e.target.value)}/>
        <button disabled={!text.trim()} onClick={()=>submit("LOCK","custom")}>用这条回复新建演练</button>
        {supplemental&&<button disabled={!text.trim()} onClick={()=>submit("SUPPLEMENT")}>在本次演练追加反证</button>}
      </details>}
    </section>,slot)}
    {audit||s&&!done?history:done&&<details className="history-fold"><summary>查看这次演练的完整记录</summary>{history}</details>}
    {!busy&&!error&&!s&&(!audit||!saved)&&<Transfer run={view.sheets?view.trace[0].run_id:undefined} language={language} route={route} context={{scope:"base"}} fingerprint={view.snapshot.input_fingerprint}/>}
    {!busy && latest&&s&&(s.phase==="WAIT"||s.phase==="PRIORITIZED")&&<Transfer key={latest.state_hash} route={route}
      context={{scope:"flow",workflow_id:s.workflow_id,state_hash:latest.state_hash}} fingerprint={s.input_fingerprint}/>}
    {busy && <p role="status">正在核对版本和原文…</p>}
    {audit&&(!s || s.phase==="WAIT" || supplemental) && <button disabled={busy} onClick={()=>submit("LOCK")}>新建演练并锁定</button>}
    {audit&&saved && <button className="quiet" disabled={busy} onClick={()=>submit("READ")}>读取演练记录</button>}
  </div>;
}
