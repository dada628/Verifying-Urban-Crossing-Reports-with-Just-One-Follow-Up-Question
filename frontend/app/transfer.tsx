import {useMode, timeLabel, taskLabel} from "./presentation";
import {useEffect,useRef,useState} from "react";
import type {TransferCommand,TransferView} from "../src/types/contracts";
import {digest} from "./reply-panel";

import type {Language} from "./reply-panel";
type Props={run?:string;language?:Language;route:string; context:Omit<TransferCommand,"operation">; fingerprint:string};

export default function Transfer({run,route,context,fingerprint,language}:Props){
  const {audit}=useMode();
  const [v,setV]=useState<TransferView|null>(null);
  const [local,toggle]=useState(false);
  const {en,setEn}=language??{en:local,setEn:toggle};
  const [busy,setBusy]=useState(false);
  const [notice,setNotice]=useState("");
  const pending=useRef<AbortController|null>(null);
  useEffect(()=>()=>pending.current?.abort(),[]);
  const t=(zh:string,english:string)=>en?english:zh;
  // Format generated instructions only. Never rewrite quotations or signed exports.
  function instruction(text:string) {
    if(audit)return text;
    const words:Record<string,string>=en?{L0:"Original pin",LN:"Nearby search",T:"Construction",R:"History"}:taskLabel;
    return text.replace(/^(L0|LN|T|R) · /,(_,id)=>words[id]+" · ")
      .replace("已核销邻近查找 LN","暂缓周边搜寻").replace("已核销 LN","暂缓周边搜寻")
      .replace("恢复邻近查找 LN","恢复周边搜寻").replace("Nearby search LN","Nearby search")
      .replace("nearby search LN","nearby search").replace("LN is discharged","Nearby search is deferred");
  }
  const sheet=en?v?.en:v?.zh,h=sheet?.handoff;
  const id="task-"+context.scope+"-";
  async function act(operation:TransferCommand["operation"],format?:"md"|"json"|"copy"){
    if(pending.current)return;
    const ctrl=new AbortController();
    pending.current=ctrl;setBusy(true);setNotice("");
    const timer=setTimeout(()=>ctrl.abort(),12000);
    try{
      const body:TransferCommand={...context,operation,expected:v?.digest,
        wording:operation==="edit"?(v?.wording==="brief"?"standard":"brief"):undefined};
      const res=await fetch("/api/cases/"+route+"/transfer",{method:"POST",cache:"no-store",
        signal:ctrl.signal,headers:{"Content-Type":"application/json",...(run?{"X-Review-Run":run}:{})},body:JSON.stringify(body)});
      if(!res.ok)throw Error();
      const next:TransferView=await res.json(),{digest:hash,...doc}=next;
      if(![next.markdown_zh,next.markdown_en].every(md=>md.includes("    input_fingerprint = "+fingerprint+"\n"))||
        hash!==await digest(doc)||next.zh.input_fingerprint!==fingerprint||next.en.input_fingerprint!==fingerprint||
        (v&&next.origin_hash!==v.origin_hash)||next.zh.revision!==next.en.revision||
        next.zh.confirmed!==next.en.confirmed||next.zh.handoff.state!==next.en.handoff.state||
        (operation==="export"&&(!next.zh.confirmed||hash!==v?.digest)))throw Error();
      if(ctrl.signal.aborted)return;
      setV(next);
      if(format){
        const data=en?next.en:next.zh;
        const text=format==="json"?JSON.stringify(data,null,2)+"\n":en?next.markdown_en:next.markdown_zh;
        if(format==="copy"){
          await navigator.clipboard.writeText(text);
          setNotice(t("已复制交接单","Task copied"));
        }else{
          const link=document.createElement("a");
          const url=URL.createObjectURL(new Blob([text],{type:format==="md"?"text/markdown;charset=utf-8":"application/json"}));
          link.href=url;
          link.download=["crossing",data.handoff.note_id,context.scope,data.language,"v"+data.revision].join("-")+"."+format;
          link.click();
          setTimeout(()=>URL.revokeObjectURL(url),1500);
        }
      }
    }catch{
      setV(null);setNotice(t("版本或权限已变化，或操作未完成。请重新读取对应记录。","Refresh the source record and try again."));
    }finally{clearTimeout(timer);pending.current=null;setBusy(false);}
  }
  return <div className="transfer" data-scope={context.scope} aria-busy={busy}
       data-confirmed={sheet?.confirmed} data-revision={sheet?.revision} lang={en?"en":"zh-CN"}>
    {!sheet&&<button disabled={busy} onClick={()=>act("read")}>生成双语交接单</button>}
    {sheet&&v&&h&&<>
      <div className="paper-head"><b>{t("现场核验交接单","Field verification")}</b>
        <button className="language" disabled={busy} onClick={()=>{setEn(!en);setNotice("");}}>{en?"中文":"English"}</button></div>
      <div className="paper-info">{audit?"#"+h.note_id:String(h.note_id).replace("CN-","中文 ")}　{audit?h.state+" · v"+sheet.revision:""}　{sheet.confirmed?t("已本地确认","Confirmed locally"):t("待审阅","Draft")}</div>
      <small>{audit?sheet.source+" · "+h.cutoff_utc:timeLabel(h.cutoff_utc)}</small>
      <h3>{h.target}</h3><p>{sheet.coordinates.lat}, {sheet.coordinates.lon}　{audit&&sheet.objects.join(" ")}</p>
      <p>{audit?h.assignee_role:h.assignee_role.replace("OSM 编辑者","地图编辑者").replace("OSM contributor","Map contributor")} · {sheet.status_text}</p>
      <div className="jump">{sheet.evidence_index.map((p,index)=><a key={p.segment_id} href={"#"+id+p.segment_id}>{audit?p.segment_id:t("原文 ","Source ")+(index+1)}</a>)}
        {sheet.visual_index.map((p,index)=><a key={p.cue_id} href={"#"+id+p.cue_id}>{audit?p.cue_id:t("图片 ","Image ")+(index+1)}</a>)}</div>
      <h3>{t("待核动作","Checks")} · {audit?t("成本","Cost")+" ":""}{sheet.total_cost}{audit?"":t(" 项"," tasks")}</h3>
      {h.next_actions.map(x=><p key={x}>{instruction(x)}</p>)}
      {h.question&&<div className="task-question"><b>{en?h.question.en:h.question.zh}</b>
        {(en?h.question.input_hints_en:h.question.input_hints_zh).map(x=><p key={x}>{x}</p>)}</div>}
      <h3>{t("完成判据","Completion criteria")}</h3>{h.completion_checks.map(x=><p key={x}>{instruction(x)}</p>)}
      <h3>{t("未确认项","Open issues")}</h3>{h.unknowns.map(x=><p key={x}>· {x}</p>)}
      <h3>{t("重开条件","When to reopen")}</h3><p>{h.reopen_when}</p>
      {sheet.drill_history.length>0&&<h3>{t("模拟答复 · 已用 1 次预算","Simulated replies · one question used")}</h3>}
      {sheet.drill_history.map(f=><div className="task-fact" key={f.visible_at_utc}>
        <b>{audit?f.kind+" · ":""}{f.withdrawn?t("已撤回，仅供追溯","Withdrawn, for reference only"):instruction(f.explanation)}</b>
        <p>{f.quote}</p><time>{audit?f.visible_at_utc:timeLabel(f.visible_at_utc)}</time></div>)}
      <h3>{t("原文依据","Source evidence")}</h3>
      {sheet.evidence_index.map((p,index)=><div key={p.segment_id} id={id+p.segment_id} className="task-fact" tabIndex={-1}>
        <b>{audit?p.segment_id:t("原文 ","Source ")+(index+1)}</b> <time>{audit?p.visible_at_utc:timeLabel(p.visible_at_utc)}</time>
        {p.citations.map((c,i)=><p key={i}>{audit?c.observation_id+" · ":""}{c.quote}</p>)}</div>)}
      {sheet.visual_index.map((p,index)=><div key={p.cue_id} id={id+p.cue_id} className="task-fact" tabIndex={-1}>
        <b>{audit?p.cue_id+" · ":t("图片 ","Image ")+(index+1)+" · "}{t("示意图线索，待核","Illustration, verify on site")}</b>
        <p>{p.summary}</p><time>{audit?p.visible_at_utc:timeLabel(p.visible_at_utc)}</time></div>)}
      <div className="paper-actions">
        <button disabled={busy} className="language" onClick={()=>act("edit")}>{v.wording==="brief"?t("恢复标准措辞","Use standard wording"):t("精简重开条件","Shorten reopening text")}</button>
        {!sheet.confirmed?<button disabled={busy} onClick={()=>act("confirm")}>{t("确认草稿","Confirm draft")}</button>:<>
          <button disabled={busy} onClick={()=>act("export","copy")}>{t("复制交接单","Copy task")}</button>
          <button disabled={busy} onClick={()=>act("export","md")}>Markdown</button>
          <button disabled={busy} onClick={()=>act("export","json")}>{audit?"JSON":t("结构化数据","Data")}</button></>}
      </div>
    </>}
    {busy&&<p role="status">{t("核对版本与证据…","Checking evidence…")}</p>}
    {notice&&<p role="status">{notice}</p>}
  </div>;
}
