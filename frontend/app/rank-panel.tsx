import type {View} from "./read";
import type {Score} from "../src/types/contracts";

import {useState} from "react";
const features:Record<string,string>={date:"日期",identify_same_crossing:"辨认设施",bound_search:"查找范围",
  distinguish_temporary_route:"分辨临时通道"};

function Matrix({s,view,control}:{s:Score;view:View;control:boolean}) {
  const rank=view.plan.ranking!;
  const [expanded,toggle]=useState(false);
  const selected=!control && rank.winner===s.question_id;
  return <div className="rank-matrix" data-id={s.question_id}>
    <div className="rank-header">
      <strong>{control?"Q2 · 仅问日期":s.missing_fact==="works_location"?"施工定位":"Q1 · 同一设施定位"}</strong>
      <span>{selected?"唯一入选":s.reason==="NO_INFORMATIVE_GAIN"?"零收益淘汰":"未入选"}</span>
    </div>
    <p>{control?"隔离诊断 · 不进入对外草稿":"生产候选"}　最低收益 <b>{s.min_informative_gain}</b> · 难度 {s.difficulty}</p>
    <small>{s.question_id}　{ s.difficulty_features.map(k=>features[k]).join(" ＋ ") }　依据
      {s.evidence_refs.map(id=><a key={id} href={"#ref-"+view.proof.links.find(l=>l.observation_id===id)?.segment_id}>{id}</a>)}
    </small>
    {control && <p>仅补日期，仍需核完全部动作。最低收益未达到 1。</p>}
    <button className="conditions" type="button" aria-expanded={expanded} onClick={()=>toggle(!expanded)}>
      {expanded?"收起":"展开"}成立条件与成本复算
    </button>
    <table aria-label={s.question_id+" 假设分支"}>
      <thead><tr><th>假设答复</th><th>层级</th><th>剩余动作</th><th>成本</th><th>收益</th></tr></thead>
      <tbody>{s.branch_matrix.map(b=><tr key={b.branch_id} data-tier={b.tier} title={b.branch_id}>
        <td>{b.name}{expanded && <div className="assumption">
          {b.condition}<strong>{b.strategy} · {b.total_cost} − {b.remaining_cost} = {b.gain}</strong>
        </div>}</td><td>{b.tier==="INFORMATIVE"?"可解":"回退"}</td>
        <td>{b.remaining_actions.join(" · ")}</td><td>{b.remaining_cost}</td><td>{b.gain}</td>
      </tr>)}</tbody>
    </table>
  </div>;
}

export function RankPanel({view}:{view:View}) {
  const r=view.plan.ranking!;
  return <details className="ranking" data-result={r.reason}>
    <summary>单句收益复算 <span>{r.winner?"入选 1 条":r.gate==="ELIGIBLE"?"无合格候选":"前置拦截"}</span></summary>
    <p>当前待核 <strong>{r.total_cost} 单元</strong> · {r.full_actions.join(" / ")}，尚未撤销动作。</p>
    {r.scores.length>0 ? <>
      <p>仅取可解分支的最低收益。所有回退分支保留全部动作，收益为 0。</p>
      {r.scores.map(s=><Matrix key={s.question_id} s={s} view={view} control={false}/>)}
      {r.diagnostic.map(s=><Matrix key={"control-"+s.question_id} s={s} view={view} control/>)}
      <p>优先取最低收益较高者，同分依次比较较低难度和问句编号。</p>
    </> : <p>未执行候选排序。{r.reason}</p>}
    <small>{r.rule_version} · {r.matrix_version} · {r.reason}</small>
  </details>;
}
