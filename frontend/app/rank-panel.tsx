import {useMode, taskLabel} from "./presentation";
import type {View} from "./read";
import type {Score} from "../src/types/contracts";

import {useState} from "react";
const features:Record<string,string>={date:"日期",identify_same_crossing:"辨认设施",bound_search:"查找范围",
  distinguish_temporary_route:"分辨临时通道",observe_works_boundary:"辨认施工边界",clear_origin_view:"看清原位"};
const labels:Record<string,string>={nearby_identity_location:"同一设施定位",crossing_coverage:"原位覆盖",
  works_scope:"施工范围",works_location:"施工定位",observation_date:"仅问日期"};

export function LocationCheck({view}:{view:View}){
  const rank=view.plan.ranking;
  const picked=rank?.scores.find(s=>s.question_id===rank.winner);
  const date=rank?.diagnostic.find(s=>s.missing_fact==="observation_date");
  if(!rank||!date||!picked||picked.missing_fact!=="nearby_identity_location")return null;
  const branches=picked.branch_matrix.filter(row=>row.tier==="INFORMATIVE");
  const fallback=picked.branch_matrix.filter(row=>row.tier==="DEGRADED_FALLBACK");
  const spared=rank.full_actions.filter(id=>branches.every(row=>!row.remaining_actions.includes(id)));
  return <div className="location-check" aria-label="为什么问位置">
    <div><b>同一条报错，为什么问位置？</b><small>演练对照</small></div>
    {[date,picked].map(s=><div className="location-variant" data-picked={s===picked} key={s.question_id}>
      <div><b>{s===picked?"核对同一处设施的位置":"只问日期"}</b>
        <small>{s===picked?"位置或覆盖范围明确，暂缓"+spared.map(id=>taskLabel[id]).join("、"):"仅供比较，仍不知道该去哪里找"}</small></div>
      <strong>少查 {s.min_informative_gain} 项</strong>
    </div>)}
    <p>上面比较的是答复充分时的结果。日期仍要记。{fallback.every(row=>row.gain===0)&&"答复不完整或有冲突，仍保留全部 "+rank.full_actions.length+" 项。"}</p>
  </div>;
}

function Comparison({view}:{view:View}) {
  const {audit}=useMode();
  const rank=view.plan.ranking!;
  const rows=rank.order.map(id=>rank.scores.find(s=>s.question_id===id)!);
  const [focus,select]=useState(rank.winner);
  const score=rows.find(s=>s.question_id===focus)??rows[0];
  const q=view.t02.candidates.find(c=>c.question_id===score.question_id)!;
  const first=rows[0], second=rows[1];
  const tie=first.min_informative_gain!==second.min_informative_gain?"最低收益更高":
    first.difficulty!==second.difficulty?"同等收益下，可答难度更低":"收益与难度均相同，按问句编号字典序优先";
  const simple=first.min_informative_gain!==second.min_informative_gain?"它能省下更多现场工作。":
    first.difficulty!==second.difficulty?"能省下的任务一样多，这个问题更容易回答。":"两个问题能省下的工作相同，回答难度也相同。系统按固定顺序选出一个，避免重复打扰。";
  return <section className="comparison" aria-label={audit?"生产候选对照":"比较可补问的问题"}>
    <h2>{audit?"只选一句":"为什么只选这一句"} <small>内部比较 · 未发送</small></h2>
    <p>当前保留 {rank.total_cost} 项任务。{audit?"下表仅展示收到可解答复后的变化。":"点选下方问题，比较答复明确后能少查什么。"}</p>
    {!audit?<div className="compare-paths">{rows.map(s=>{
      const solved=s.branch_matrix.filter(b=>b.tier==="INFORMATIVE");
      const saved=rank.full_actions.filter(k=>solved.every(b=>!b.remaining_actions.includes(k)));
      return <button type="button" key={s.question_id} data-candidate={s.question_id} data-winner={rank.winner===s.question_id}
        aria-pressed={s.question_id===score.question_id} onClick={()=>select(s.question_id)}>
        <small>{rank.winner===s.question_id?"✓ 唯一入选":"备选"}</small><b>{labels[s.missing_fact]}</b>
        <strong>至少省 {s.min_informative_gain} 项</strong><span>暂缓{saved.map(k=>taskLabel[k]).join("、")||"项随答复而定"}</span>
        <span>难度 {s.difficulty} · {s.difficulty_features.map(k=>features[k]).join("、")}</span>
      </button>
    })}</div>:<table aria-label="排序依据">
      <thead><tr><th>候选</th><th>可暂缓</th><th>{audit?"最低收益":"至少省几项"}</th><th>难度</th><th>结果</th></tr></thead>
      <tbody>{rows.map(s=>{
        const solved=s.branch_matrix.filter(b=>b.tier==="INFORMATIVE");
        const saved=rank.full_actions.filter(k=>solved.every(b=>!b.remaining_actions.includes(k)));
        return <tr key={s.question_id} data-candidate={s.question_id} data-winner={rank.winner===s.question_id}>
          <th><button aria-pressed={s.question_id===score.question_id} onClick={()=>select(s.question_id)}>
            {labels[s.missing_fact]}</button></th><td>{saved.map(k=>audit?k:taskLabel[k]).join(" · ")}</td>
          <td>{s.min_informative_gain}</td><td>{s.difficulty}</td>
          <td>{rank.winner===s.question_id?"入选":"未选"}</td></tr>;
      })}</tbody>
    </table>}
    <p><b>{labels[first.missing_fact]}</b>入选。{audit?"与次选相比，"+tie+"。":simple}</p>
    <div className="comparison-detail" aria-live="polite">
      <small>点击候选切换试算 · 草稿保持不变</small>
      <p>{q.zh}</p>
      <details><summary>查看中英文问句与填答提示</summary>
        {q.input_hints_zh.map(h=><p key={h}>{h}</p>)}
        <p lang="en">{q.en}</p>
        {q.input_hints_en.map(h=><p lang="en" key={h}>{h}</p>)}
      </details>
      {audit&&<Matrix key={q.question_id} s={score} view={view} control={false}/>}
    </div>
    <small>{audit?"受限答复均保留全部动作，收益为 0。规则 "+rank.rule_version:"看不清或答非所问时，仍须完成全部任务。"}</small>
  </section>;
}

function Matrix({s,view,control}:{s:Score;view:View;control:boolean}) {
  const rank=view.plan.ranking!;
  const [expanded,toggle]=useState(false);
  const selected=!control && rank.winner===s.question_id;
  return <div className="rank-matrix" data-id={s.question_id}>
    <div className="rank-header">
      <strong>{control?"Q2 · 仅问日期":rank.scores.length===1 && s.missing_fact==="nearby_identity_location"?"Q1 · 同一设施定位":labels[s.missing_fact]}</strong>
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
  if (r.order.length>1) return <Comparison view={view}/>;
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
