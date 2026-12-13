import type {StageEvent} from "../src/types/contracts";
import type {View} from "./read";
import {stages} from "./stage-stream";
import "./pipeline.css";

const labels=["冻结截点","原文逐字核对","图像候选","规则门控","单句收益","交接与证据"];
const state={started:"执行中",completed:"完成",blocked:"拦截",skipped:"跳过",error:"异常",pending:"等待"};
const icon={started:"●",completed:"✓",blocked:"!",skipped:"–",error:"×",pending:"○"};

function Gate({view:v}:{view:View}){
  const gate=v.t02.gate, plan=v.plan, rank=plan.ranking!;
  const stop=plan.gate==="EVIDENCE"?0:plan.gate==="DIRECT"?1:plan.gate==="OBSTRUCTION"?2:
    !gate.verified?3:gate.asked_count?4:!v.t02.candidates.length?5:rank.winner?7:6;
  const reasons=["证据失效或冲突","明确动作，转人工直核","高遮挡，保留全范围","观察资格不足","发问次数已用尽",
    "候选未通过校验","可解收益不足","唯一问句已选，尚未发送"];
  return <div className="gates" data-gate-stop={stop}>
    <strong>{reasons[stop]}</strong>
    <div>{["证据","无直核","无高遮挡","观察资格","预算","目录覆盖","收益"].map((name,i)=>
      <span key={i} data-outcome={i<stop?"completed":i===stop?"blocked":"skipped"}>
        {i<stop?"✓ ":i===stop?"! ":"– "}{name}</span>)}</div>
    <small>{gate.reason} · T02 夹具 {v.t02.fixture_calls} 次 · 在线 {v.t02.network_calls} 次</small>
    <p>人工待核　{plan.lines.map(l=>l.action).join(" / ")} · {plan.total_cost} 单元</p>
    {rank.winner&&<button type="button" onClick={()=>{
      const panel=document.querySelector<HTMLDetailsElement>(".ranking");
      if(panel){panel.open=true;panel.querySelector("summary")?.focus();panel.scrollIntoView({block:"center"});}
    }}>比较可解与回退分支 ↗</button>}
  </div>;
}

export function Pipeline({rows,view}:{rows:StageEvent[];view?:View}){
  const done=rows.filter(e=>e.status!=="started").length;
  return <details className="pipeline" open data-run={rows[0]?.run_id}>
    <summary>AI 透明流水线 <small>{view?"已核对":"正在接收"} · {done}/6</small></summary>
    <div className="pipeline-body">
      <ul aria-live="polite">{stages.map((k,i)=>{
        const e=rows[i*2+1]??rows[i*2],status=e?.status??"pending";
        return <li key={k} data-outcome={status} data-step={k}>
          <span className="signal" aria-hidden>{icon[status]}</span>
          <div><b>{labels[i]}</b> <em>{state[status]}</em>
            {view&&e&&<div className="stage-meta">
              {k==="snapshot"?<span title={e.input_fingerprint!}>{e.cutoff_utc} · {e.input_fingerprint?.slice(7,15)}</span>:
                k==="T05"?e.status==="skipped"?"无图 · 仅核对文本":e.status==="blocked"?"附件不可用 · 仅核对文本":"VISUAL_CANDIDATE · 待人工复核":
                k==="rank"&&e.ranking?.winner?e.ranking.winner+" · 最低收益 "+e.ranking.scores.find(s=>s.question_id===e.ranking?.winner)?.min_informative_gain:
                e.reason}
              {e.attempts?.map((a,i)=><small key={i} title={a.outcome}>
                {a.repair?"格式修复":"模型调用"} {a.start_ms}–{a.end_ms} ms · {({
                  RECEIVED:"已接收",FORMAT_ERROR:"格式错误",MODEL_TIMEOUT:"超时",MODEL_FAILURE:"调用失败",
                  MODEL_INVALID_OUTPUT_EXHAUSTED:"修复耗尽",CASE_SWITCH_CANCELLED:"已取消"
                })[a.outcome]}</small>)}
              {e.fallback&&!view.proof.manual&&k==="T05"&&<small>{e.fallback}</small>}
              {e.evidence_refs.map(id=><a key={id} href={(view.handoff.visual_evidence.includes(id)?"#cue-":"#ref-")+id}>{id} ↗</a>)}
            </div>}
          </div><time>{e&&status!=="started"?e.elapsed_ms.toFixed(2)+" ms":"—"}</time>
        </li>;
      })}</ul>
      {view&&<Gate view={view}/>}
    </div>
  </details>;
}
